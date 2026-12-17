"""End to end over real HTTP: uvicorn on a free port, a real MCP client sending the token."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator

import httpx2
import pytest
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from example_mcp.server import build_server
from mcp_servers_common import build_http_app

TOKEN = "test-token"


@pytest.fixture
def base_url() -> Iterator[str]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = build_http_app(build_server(), host="127.0.0.1", tokens=[TOKEN])
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("uvicorn did not start")
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


async def test_client_with_token_lists_and_calls_tools(base_url: str) -> None:
    headers = {"Authorization": f"Bearer {TOKEN}"}
    async with (
        httpx2.AsyncClient(headers=headers) as http,
        Client(streamable_http_client(f"{base_url}/mcp", http_client=http)) as client,
    ):
        names = {t.name for t in (await client.list_tools()).tools}
        result = await client.call_tool("example_now", {"tz": "UTC"})
    assert names == {"example_now", "example_convert_time"}
    assert not result.is_error


async def test_request_without_token_is_rejected(base_url: str) -> None:
    async with httpx2.AsyncClient() as http:
        r = await http.post(f"{base_url}/mcp", json={})
        health = await http.get(f"{base_url}/healthz")
    assert r.status_code == 401
    assert health.status_code == 200
