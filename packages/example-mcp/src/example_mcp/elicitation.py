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
    "android_phone": "Android phone",
    "ios_phone": "iPhone",
    "tablet": "Tablet",
    "emulator": "Emulator",
}

Suite = Literal["smoke", "login", "checkout", "performance"]
SUITE_TITLES = {
    "smoke": "Smoke",
    "login": "Login and accounts",
    "checkout": "Checkout and payment",
    "performance": "Performance",
}

Cause = Literal["product", "test", "environment", "unknown"]
CAUSE_TITLES = {
    "product": "Product bug",
    "test": "Broken or flaky test",
    "environment": "Device or environment",
    "unknown": "Not clear yet",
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
        title="Version under test",
        description="A release or build number, e.g. 2.4.0-rc1",
        min_length=1,
        max_length=40,
    )
    repo_url: HttpUrl = Field(
        title="Test case repository", description="e.g. https://github.com/acme/app-tests"
    )
    device_type: Annotated[
        DeviceType, WithJsonSchema({"type": "string", "oneOf": _titled(DEVICE_TITLES)})
    ] = Field(title="Device type")
    suites: list[Annotated[Suite, WithJsonSchema({"anyOf": _titled(SUITE_TITLES)})]] = Field(
        title="Suites",
        description="Pick one to three",
        min_length=1,
        max_length=3,
        json_schema_extra={"default": ["smoke", "checkout"]},
    )
    retries: int = Field(
        title="Retries per failed case", ge=0, le=5, json_schema_extra={"default": 1}
    )
    record_video: bool = Field(
        default=False, title="Record video", description="Keeps a recording of each failed case"
    )
    notify_email: str | None = Field(
        default=None, title="Send the report to", json_schema_extra={"format": "email"}
    )


class AnalysisForm(BaseModel):
    cause: Annotated[Cause, WithJsonSchema({"type": "string", "oneOf": _titled(CAUSE_TITLES)})] = (
        Field(title="Main cause")
    )
    bug_cases: list[str] = []  # `ask_analysis` narrows it to the run's failed cases
    severity: Literal["P0", "P1", "P2", "P3"] = Field(
        title="Severity", json_schema_extra={"default": "P1"}
    )
    min_pass_rate: float = Field(
        title="Pass rate needed to release (%)",
        ge=0,
        le=100,
        json_schema_extra={"default": 97.5},
    )
    fix_by: date = Field(title="Fix by")
    retest_at: AwareDatetime | None = Field(
        default=None, title="Retest at", description="Leave empty to schedule it later"
    )
    notes: str | None = Field(default=None, title="Notes", max_length=200)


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
    return Elicit("Check the settings of this test run.", form)


def ask_analysis(version: str, pass_rate: float, failed_cases: list[str]) -> Elicit[AnalysisForm]:
    # The choices are only known now, so this form's class is made for the call.
    class Form(AnalysisForm):
        bug_cases: list[Literal[tuple(failed_cases)]] = Field(  # type: ignore[valid-type]
            default_factory=list,
            title="File bugs for",
            description="Leave empty to file none",
            json_schema_extra={"default": list(failed_cases)},
        )

    return Elicit(
        f"{version} passed {pass_rate:g}% of its cases, {len(failed_cases)} failed. "
        "How should they be handled?",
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
