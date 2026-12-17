from __future__ import annotations

import pytest

from mcp_servers_common.cli import TOKENS_ENV, http_tokens


def test_tokens_from_env() -> None:
    env = {TOKENS_ENV: "a,b"}
    assert http_tokens(host="0.0.0.0", no_auth=False, environ=env) == ["a", "b"]


def test_http_without_tokens_exits_with_hint() -> None:
    with pytest.raises(SystemExit, match=TOKENS_ENV):
        http_tokens(host="127.0.0.1", no_auth=False, environ={})


def test_no_auth_on_loopback() -> None:
    assert http_tokens(host="127.0.0.1", no_auth=True, environ={}) is None


def test_no_auth_refused_off_loopback() -> None:
    with pytest.raises(SystemExit, match="loopback"):
        http_tokens(host="0.0.0.0", no_auth=True, environ={})
