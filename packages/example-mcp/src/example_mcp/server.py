"""Example MCP server. The patterns to copy are in the tool definitions, not in what they do:

- tool names carry the server prefix (`example_`) so they don't collide with other servers;
- every parameter has a description and an example value;
- annotations tell the client which tools only read;
- anticipated failures raise `ToolError` with a message the model can act on.

Tools that ask the user through a form are in `elicitation.py`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_servers_common import run

from .elicitation import add_elicitation_tools

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)

TimeZone = Annotated[str, Field(description="IANA time zone name, e.g. 'Asia/Shanghai' or 'UTC'")]


def build_server() -> MCPServer[Any]:
    """Build a fresh server; tests call this too, so keep it free of global state."""
    server: MCPServer[Any] = MCPServer(
        "example",
        instructions=(
            "Time-zone helpers: use IANA zone names such as 'Europe/Berlin'. "
            "Test runs (simulated): the tools ask the user for their settings in a form, "
            "so don't ask for them in chat first."
        ),
    )
    add_elicitation_tools(server)

    @server.tool(annotations=READ_ONLY)
    def example_now(tz: TimeZone = "UTC") -> str:
        """Return the current date and time in a time zone, as ISO 8601 with offset."""
        return datetime.now(_zone(tz)).isoformat(timespec="seconds")

    @server.tool(annotations=READ_ONLY)
    def example_convert_time(
        time: Annotated[
            str, Field(description="Wall-clock time without offset, e.g. '2026-12-08T09:30'")
        ],
        from_tz: TimeZone,
        to_tz: TimeZone,
    ) -> str:
        """Convert a wall-clock time between time zones; returns ISO 8601 with offset."""
        try:
            naive = datetime.fromisoformat(time)
        except ValueError:
            raise ToolError(
                f"Cannot parse time {time!r}. Use ISO 8601 without offset, e.g. '2026-12-08T09:30'."
            ) from None
        if naive.tzinfo is not None:
            raise ToolError("Pass `time` without an offset; give the zone in `from_tz` instead.")
        converted = naive.replace(tzinfo=_zone(from_tz)).astimezone(_zone(to_tz))
        return converted.isoformat(timespec="minutes")

    return server


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ToolError(
            f"Unknown time zone {name!r}. Use an IANA name such as 'Europe/Berlin' or 'UTC'."
        ) from None


def main() -> None:
    run(build_server())
