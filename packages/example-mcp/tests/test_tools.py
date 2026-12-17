"""In-process protocol tests: the same list_tools / call_tool a real client sends, no network."""

from __future__ import annotations

import json
import os
from pathlib import Path

from mcp import Client
from mcp.types import TextContent

from example_mcp.server import build_server

SNAPSHOT = Path(__file__).parent / "snapshots" / "tools.json"


async def _call(name: str, args: dict[str, str]) -> tuple[bool, str]:
    async with Client(build_server()) as client:
        result = await client.call_tool(name, args)
    first = result.content[0]
    assert isinstance(first, TextContent)
    return bool(result.is_error), first.text


async def test_convert_time() -> None:
    args = {"time": "2026-12-08T09:30", "from_tz": "Asia/Shanghai", "to_tz": "Europe/Berlin"}
    assert await _call("example_convert_time", args) == (False, "2026-12-08T02:30+01:00")


async def test_unknown_zone_is_a_tool_error_the_model_can_read() -> None:
    args = {"time": "2026-12-08T09:30", "from_tz": "Mars/Base", "to_tz": "UTC"}
    is_error, text = await _call("example_convert_time", args)
    assert is_error
    assert "Unknown time zone 'Mars/Base'" in text


async def test_bad_time_is_a_tool_error() -> None:
    args = {"time": "tomorrow", "from_tz": "UTC", "to_tz": "UTC"}
    is_error, text = await _call("example_convert_time", args)
    assert is_error
    assert "Cannot parse time" in text


async def test_now_has_offset() -> None:
    is_error, text = await _call("example_now", {"tz": "Asia/Tokyo"})
    assert not is_error
    assert text.endswith("+09:00")


async def test_tool_schemas_match_snapshot() -> None:
    """Tool names and schemas are this server's public API: changing them must be deliberate.

    After an intended change, refresh with `UPDATE_SNAPSHOTS=1 uv run pytest`.
    """
    async with Client(build_server()) as client:
        tools = (await client.list_tools()).tools
    current = [t.model_dump(mode="json", by_alias=True, exclude_none=True) for t in tools]
    if os.environ.get("UPDATE_SNAPSHOTS") == "1" or not SNAPSHOT.exists():
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n")
    assert current == json.loads(SNAPSHOT.read_text())
