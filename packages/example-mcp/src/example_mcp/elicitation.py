"""Tools that ask the user through a form in the middle of a call (MCP elicitation).

The scenario is a test run: set one up, then triage its failures. The runs are simulated.
Between them the two forms use every field type MCP allows: text, URL, email, date,
date-time, integer, number, boolean, and one or several of a list, with and without titles.

The patterns to copy:

- a resolver returns `Elicit(message, form)` and `Resolve` hands the tool the answer. This works
  on both the current and the 2026-07-28 protocol, where a plain `ctx.elicit()` does not;
- what the model already knows comes in as tool arguments and only prefills the form;
- starting values live in the schema, not in the model: a client leaves an emptied field out
  of its answer, and a model default would quietly put the old value back.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal, TypeVar

from mcp.server import MCPServer
from mcp.server.elicitation import AcceptedElicitation, DeclinedElicitation, ElicitationResult
from mcp.server.mcpserver import Elicit, Resolve
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, WithJsonSchema

SIMULATED = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)

FormT = TypeVar("FormT", bound=BaseModel)


def _titled(titles: dict[str, str]) -> list[dict[str, str]]:
    return [{"const": value, "title": title} for value, title in titles.items()]


DeviceType = Literal["android_phone", "ios_phone", "tablet", "emulator"]
DEVICE_TITLES = {
    "android_phone": "Android 手机",
    "ios_phone": "iPhone",
    "tablet": "平板",
    "emulator": "模拟器",
}

Suite = Literal["smoke", "login", "checkout", "performance"]
SUITE_TITLES = {
    "smoke": "冒烟测试",
    "login": "登录与账号",
    "checkout": "下单与支付",
    "performance": "性能",
}

Cause = Literal["product", "test", "environment", "unknown"]
CAUSE_TITLES = {
    "product": "产品缺陷",
    "test": "用例失效或不稳定",
    "environment": "设备或环境问题",
    "unknown": "尚不明确",
}

# What each suite "finds": its number of cases, and why the failing ones failed.
RESULTS: dict[Suite, tuple[int, dict[str, str]]] = {
    "smoke": (12, {}),
    "login": (18, {"login::sms_resend": "Resend button still disabled after 60 s"}),
    "checkout": (
        24,
        {
            "checkout::pay_timeout": "Payment callback took 31 s, limit 30 s",
            "checkout::coupon_stacking": "Expected total 80.00, got 88.00",
        },
    ),
    "performance": (8, {"performance::cold_start": "Cold start 2.9 s, limit 2.0 s"}),
}


class RunForm(BaseModel):
    version: str = Field(
        title="待测版本",
        description="版本号或构建号，例如 2.4.0-rc1",
        min_length=1,
        max_length=40,
    )
    repo_url: HttpUrl = Field(
        title="用例仓库地址", description="例如 https://github.com/acme/app-tests"
    )
    device_type: Annotated[
        DeviceType, WithJsonSchema({"type": "string", "oneOf": _titled(DEVICE_TITLES)})
    ] = Field(title="设备类型")
    suites: list[Annotated[Suite, WithJsonSchema({"anyOf": _titled(SUITE_TITLES)})]] = Field(
        title="测试套件",
        description="选择 1 到 3 个",
        min_length=1,
        max_length=3,
        json_schema_extra={"default": ["smoke", "checkout"]},
    )
    retries: int = Field(title="失败用例重试次数", ge=0, le=5, json_schema_extra={"default": 1})
    record_video: bool = Field(
        default=False, title="录制视频", description="保留每个失败用例的录屏"
    )
    notify_email: str | None = Field(
        default=None, title="报告接收邮箱", json_schema_extra={"format": "email"}
    )


class AnalysisForm(BaseModel):
    cause: Annotated[Cause, WithJsonSchema({"type": "string", "oneOf": _titled(CAUSE_TITLES)})] = (
        Field(title="主要原因")
    )
    bug_cases: list[str] = []  # `ask_analysis` narrows it to the run's failed cases
    severity: Literal["P0", "P1", "P2", "P3"] = Field(
        title="严重级别", json_schema_extra={"default": "P1"}
    )
    min_pass_rate: float = Field(
        title="放行所需通过率（%）", ge=0, le=100, json_schema_extra={"default": 97.5}
    )
    fix_by: date = Field(title="修复截止日期")
    retest_at: AwareDatetime | None = Field(
        default=None, title="复测时间", description="留空表示以后再安排"
    )
    notes: str | None = Field(default=None, title="备注", max_length=200)


class FailedCase(BaseModel):
    case: str
    reason: str


class RunReport(BaseModel):
    simulated: Literal[True] = True
    settings: RunForm
    total: int
    passed: int
    pass_rate: float
    failed: list[FailedCase]


class Bug(BaseModel):
    id: str
    case: str
    severity: str
    fix_by: date


class AnalysisReport(BaseModel):
    simulated: Literal[True] = True
    version: str
    pass_rate: float
    release: Literal["go", "hold"]
    decisions: AnalysisForm
    bugs: list[Bug]


def _prefilled(form: type[FormT], **values: Any) -> type[FormT]:
    """`form` starting with `values`; a required field stays required."""

    def add_defaults(schema: dict[str, Any]) -> None:
        for name, value in values.items():
            if value is not None:
                schema["properties"][name]["default"] = value

    config = ConfigDict(json_schema_extra=add_defaults)
    return type(form.__name__, (form,), {"model_config": config, "__module__": __name__})


def _answer(outcome: ElicitationResult[FormT]) -> FormT:
    if isinstance(outcome, AcceptedElicitation):
        return outcome.data
    if isinstance(outcome, DeclinedElicitation):
        raise ToolError("The user declined the form; nothing was done. Ask what to change.")
    raise ToolError("The form was closed without an answer; nothing was done.")


def ask_run(
    version: str | None, repo_url: str | None, device_type: DeviceType | None
) -> Elicit[RunForm]:
    form = _prefilled(RunForm, version=version, repo_url=repo_url, device_type=device_type)
    return Elicit("请确认这次测试的配置。", form)


def ask_analysis(version: str, pass_rate: float, failed_cases: list[str]) -> Elicit[AnalysisForm]:
    # The choices are only known now, so this form's class is made for the call.
    class Form(AnalysisForm):
        bug_cases: list[Literal[tuple(failed_cases)]] = Field(  # type: ignore[valid-type]
            default_factory=list,
            title="要提 bug 的用例",
            description="不选则不提",
            json_schema_extra={"default": list(failed_cases)},
        )

    return Elicit(
        f"{version} 的通过率为 {pass_rate:g}%，有 {len(failed_cases)} 个用例失败。怎么处理？",
        Form,
    )


def add_elicitation_tools(server: MCPServer[Any]) -> None:
    @server.tool(
        annotations=SIMULATED,
        description=(
            "Start a (simulated) test run and return its results. The user sets the run up in a "
            "form that this tool shows. Call it right away: pass what the user has already told "
            "you to prefill the form, and leave out the rest."
        ),
    )
    def example_start_test_run(
        answer: Annotated[ElicitationResult[RunForm], Resolve(ask_run)],
        version: Annotated[
            str | None, Field(description="Version to test, e.g. '2.4.0-rc1'")
        ] = None,
        repo_url: Annotated[
            str | None,
            Field(description="Test case repository, e.g. 'https://github.com/acme/app-tests'"),
        ] = None,
        device_type: Annotated[
            DeviceType | None, Field(description="Device to test on, e.g. 'android_phone'")
        ] = None,
    ) -> RunReport:
        settings = _answer(answer)
        total = sum(RESULTS[suite][0] for suite in settings.suites)
        failed = [
            FailedCase(case=case, reason=reason)
            for suite in settings.suites
            for case, reason in RESULTS[suite][1].items()
        ]
        passed = total - len(failed)
        return RunReport(
            settings=settings,
            total=total,
            passed=passed,
            pass_rate=round(100 * passed / total, 1),
            failed=failed,
        )

    @server.tool(
        annotations=SIMULATED,
        description=(
            "Triage the failures of a test run: file (simulated) bugs and decide on the release. "
            "The user decides in a form that this tool shows. Before calling it, tell the user "
            "what you make of the failures; then pass the figures from `example_start_test_run`."
        ),
    )
    def example_analyze_test_run(
        answer: Annotated[ElicitationResult[AnalysisForm], Resolve(ask_analysis)],
        version: Annotated[str, Field(description="Version that was tested, e.g. '2.4.0-rc1'")],
        pass_rate: Annotated[
            float, Field(description="Pass rate of the run in percent, e.g. 94.4", ge=0, le=100)
        ],
        failed_cases: Annotated[
            list[str],
            Field(description="Failed cases, e.g. ['checkout::pay_timeout']", min_length=1),
        ],
    ) -> AnalysisReport:
        decisions = _answer(answer)
        return AnalysisReport(
            version=version,
            pass_rate=pass_rate,
            release="go" if pass_rate >= decisions.min_pass_rate else "hold",
            decisions=decisions,
            bugs=[
                Bug(id=f"DEMO-{n}", case=case, severity=decisions.severity, fix_by=decisions.fix_by)
                for n, case in enumerate(decisions.bug_cases, start=1)
            ],
        )
