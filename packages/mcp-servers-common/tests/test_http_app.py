from __future__ import annotations

import httpx2
import pytest
from starlette.types import Receive, Scope, Send

from mcp_servers_common import BearerAuth, load_tokens


async def _ok_app(scope: Scope, receive: Receive, send: Send) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"inner"})


def _client(tokens: list[str] | None) -> httpx2.AsyncClient:
    transport = httpx2.ASGITransport(app=BearerAuth(_ok_app, tokens))
    return httpx2.AsyncClient(transport=transport, base_url="http://test")


async def test_rejects_missing_token() -> None:
    async with _client(["s3cret"]) as c:
        r = await c.post("/mcp")
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("header", ["Bearer wrong", "Basic s3cret", "Bearer", "s3cret"])
async def test_rejects_bad_header(header: str) -> None:
    async with _client(["s3cret"]) as c:
        r = await c.post("/mcp", headers={"Authorization": header})
    assert r.status_code == 401


@pytest.mark.parametrize("token", ["old", "new"])
async def test_accepts_any_configured_token(token: str) -> None:
    async with _client(["old", "new"]) as c:
        r = await c.post("/mcp", headers={"Authorization": f"bearer {token}"})
    assert (r.status_code, r.text) == (200, "inner")


async def test_health_needs_no_token() -> None:
    async with _client(["s3cret"]) as c:
        r = await c.get("/healthz")
    assert (r.status_code, r.text) == (200, "ok")


async def test_none_disables_auth() -> None:
    async with _client(None) as c:
        r = await c.post("/mcp")
    assert r.status_code == 200


def test_empty_token_list_is_an_error() -> None:
    with pytest.raises(ValueError, match="at least one token"):
        BearerAuth(_ok_app, [])


def test_load_tokens() -> None:
    assert load_tokens(" a, ,b ,") == ["a", "b"]
    assert load_tokens(None) == []
