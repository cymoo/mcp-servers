"""The form tools, against a client that answers their forms.

`legacy` is the current protocol (the server asks mid-call), `auto` the 2026-07-28 one (the
call returns the question and is sent again with the answer).
"""

from __future__ import annotations

from typing import Any, Literal

import pytest
from mcp import Client
from mcp.types import CallToolResult, ElicitRequestFormParams, ElicitResult, TextContent

from example_mcp.server import build_server

Mode = Literal["legacy", "auto"]

RUN: dict[str, Any] = {
    "version": "2.4.0-rc1",
    "repo_url": "https://github.com/acme/app-tests",
    "device_type": "ios_phone",
    "suites": ["smoke", "checkout"],
    "retries": 1,
    "record_video": True,
    "notify_email": "qa@example.com",
}
ANALYSIS: dict[str, Any] = {
    "cause": "product",
    "bug_cases": ["checkout::pay_timeout"],
    "severity": "P0",
    "min_pass_rate": 97.5,
    "fix_by": "2026-12-24",
    "retest_at": "2026-12-25T01:30:00.000Z",
    "notes": "Check the callback queue first",
}
FAILED_RUN = {
    "version": "2.4.0-rc1",
    "pass_rate": 94.4,
    "failed_cases": ["checkout::pay_timeout", "checkout::coupon_stacking"],
}


async def _call(
    name: str, args: dict[str, Any], answer: ElicitResult, mode: Mode = "legacy"
) -> tuple[CallToolResult, dict[str, Any]]:
    """Call a tool, answering its form with `answer`; returns the result and the form's schema."""
    asked: list[dict[str, Any]] = []

    async def on_form(_: Any, params: Any) -> ElicitResult:
        assert isinstance(params, ElicitRequestFormParams)
        asked.append(params.requested_schema)
        return answer

    async with Client(build_server(), mode=mode, elicitation_callback=on_form) as client:
        result = await client.call_tool(name, args)
    assert len(asked) == 1
    return result, asked[0]


def _accept(content: dict[str, Any]) -> ElicitResult:
    return ElicitResult(action="accept", content=content)


@pytest.mark.parametrize("mode", ["legacy", "auto"])
async def test_start_runs_what_the_form_says(mode: Mode) -> None:
    result, _ = await _call("example_start_test_run", {}, _accept(RUN), mode)
    report = result.structured_content
    assert report is not None and not result.is_error
    assert report["settings"] == RUN
    assert (report["total"], report["passed"], report["pass_rate"]) == (36, 34, 94.4)
    assert [f["case"] for f in report["failed"]] == FAILED_RUN["failed_cases"]


async def test_arguments_prefill_the_form_and_required_fields_stay_required() -> None:
    args = {"version": "2.4.0-rc1", "device_type": "tablet"}
    _, schema = await _call("example_start_test_run", args, _accept(RUN))
    fields = schema["properties"]
    assert fields["version"]["default"] == "2.4.0-rc1"
    assert fields["device_type"]["default"] == "tablet"
    assert "default" not in fields["repo_url"]
    assert {"version", "repo_url", "device_type"} <= set(schema["required"])


@pytest.mark.parametrize("mode", ["legacy", "auto"])
async def test_analysis_files_the_picked_bugs_and_holds_the_release(mode: Mode) -> None:
    result, schema = await _call("example_analyze_test_run", FAILED_RUN, _accept(ANALYSIS), mode)
    report = result.structured_content
    assert report is not None and not result.is_error
    assert schema["properties"]["bug_cases"]["items"]["enum"] == FAILED_RUN["failed_cases"]
    assert report["release"] == "hold"
    assert report["bugs"] == [
        {
            "id": "DEMO-1",
            "case": "checkout::pay_timeout",
            "severity": "P0",
            "fix_by": "2026-12-24",
        }
    ]


async def test_unticking_every_case_files_no_bug() -> None:
    # A client leaves an emptied optional field out.
    content = {k: v for k, v in ANALYSIS.items() if k != "bug_cases"} | {"min_pass_rate": 90}
    result, _ = await _call("example_analyze_test_run", FAILED_RUN, _accept(content))
    assert result.structured_content is not None
    assert result.structured_content["bugs"] == []
    assert result.structured_content["release"] == "go"


async def test_the_forms_use_every_field_type() -> None:
    _, run = await _call("example_start_test_run", {}, _accept(RUN))
    _, analysis = await _call("example_analyze_test_run", FAILED_RUN, _accept(ANALYSIS))
    kinds = set()
    for spec in [*run["properties"].values(), *analysis["properties"].values()]:
        choices = spec.get("items", spec)
        listed = next((k for k in ("enum", "oneOf", "anyOf") if k in choices), None)
        kinds.add((spec["type"], spec.get("format") or listed))
    assert kinds == {
        ("string", None),
        ("string", "uri"),
        ("string", "email"),
        ("string", "date"),
        ("string", "date-time"),
        ("string", "enum"),
        ("string", "oneOf"),
        ("integer", None),
        ("number", None),
        ("boolean", None),
        ("array", "enum"),
        ("array", "anyOf"),
    }


@pytest.mark.parametrize(
    ("action", "said"), [("decline", "The user declined"), ("cancel", "without an answer")]
)
async def test_no_answer_is_a_tool_error_the_model_can_read(
    action: Literal["decline", "cancel"], said: str
) -> None:
    result, _ = await _call("example_start_test_run", {}, ElicitResult(action=action))
    assert result.is_error
    assert isinstance(result.content[0], TextContent)
    assert said in result.content[0].text
