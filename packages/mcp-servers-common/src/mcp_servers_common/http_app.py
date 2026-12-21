"""The Streamable HTTP app every server shares: the MCP endpoint behind bearer-token auth."""

from __future__ import annotations

import hmac
from collections.abc import Iterable
from typing import Any

from mcp.server import MCPServer
from starlette.types import ASGIApp, Receive, Scope, Send

MCP_PATH = "/mcp"
HEALTH_PATH = "/healthz"


def load_tokens(raw: str | None) -> list[str]:
    """Parse a comma-separated token list; several tokens allow rotation without downtime."""
    return [t.strip() for t in (raw or "").split(",") if t.strip()]


class BearerAuth:
    """Require `Authorization: Bearer <token>` on every HTTP request except the health check.

    `tokens=None` disables the check (local development only; `cli.run` enforces that).
    Lifespan and other non-HTTP scopes pass straight through, so the MCP session manager
    still starts and stops with the server.
    """

    def __init__(self, app: ASGIApp, tokens: Iterable[str] | None) -> None:
        self.app = app
        self._tokens = None if tokens is None else [t.encode() for t in tokens]
        if self._tokens is not None and not self._tokens:
            raise ValueError("BearerAuth needs at least one token, or tokens=None to disable auth")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope["path"] == HEALTH_PATH:
            await _respond(send, 200, b"ok")
            return
        if self._tokens is not None and not self._authorized(scope):
            challenge = [(b"www-authenticate", b"Bearer")]
            await _respond(send, 401, b"missing or invalid bearer token", challenge)
            return
        await self.app(scope, receive, send)

    def _authorized(self, scope: Scope) -> bool:
        assert self._tokens is not None
        header = dict(scope["headers"]).get(b"authorization", b"")
        scheme, _, presented = header.partition(b" ")
        if scheme.lower() != b"bearer" or not presented:
            return False
        # Check every token so timing does not reveal which one matched.
        matches = [hmac.compare_digest(presented.strip(), t) for t in self._tokens]
        return any(matches)


async def _respond(
    send: Send, status: int, body: bytes, extra_headers: list[tuple[bytes, bytes]] | None = None
) -> None:
    headers = [(b"content-type", b"text/plain; charset=utf-8"), *(extra_headers or [])]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def build_http_app(
    server: MCPServer[Any], *, host: str, tokens: Iterable[str] | None, stateful: bool = False
) -> ASGIApp:
    """Wrap `server` as a Streamable HTTP app at `/mcp`, guarded by `BearerAuth`.

    Stateless by default: no per-client session lives in this process, so replicas can sit
    behind a plain load balancer. `stateful` keeps a session per client, which a tool needs to
    ask the user something mid-call (elicitation) before protocol 2026-07-28. When `host` is
    loopback the SDK also turns on Host/Origin checks (DNS-rebinding protection).
    """
    app = server.streamable_http_app(
        streamable_http_path=MCP_PATH, stateless_http=not stateful, host=host
    )
    return BearerAuth(app, tokens)
