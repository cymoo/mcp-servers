"""Command-line entry shared by every server: `--transport stdio` (default) or `http`."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from mcp.server import MCPServer

from .http_app import MCP_PATH, build_http_app, load_tokens

TOKENS_ENV = "MCP_AUTH_TOKENS"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def run(server: MCPServer[Any], argv: Sequence[str] | None = None) -> None:
    """Parse the command line and serve `server` over stdio or Streamable HTTP.

    Options fall back to `MCP_TRANSPORT` / `MCP_HOST` / `MCP_PORT` / `MCP_STATEFUL=1`, which
    suits containers.
    HTTP needs `MCP_AUTH_TOKENS` (comma-separated); tokens never go on the command line,
    where they would show up in the process list.
    """
    args = _parser(server.name).parse_args(argv)
    if args.transport == "stdio":
        server.run()
        return

    import uvicorn

    tokens = http_tokens(host=args.host, no_auth=args.no_auth, environ=os.environ)
    app = build_http_app(server, host=args.host, tokens=tokens, stateful=args.stateful)
    print(f"{server.name}: serving http://{args.host}:{args.port}{MCP_PATH}", file=sys.stderr)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


def http_tokens(*, host: str, no_auth: bool, environ: Mapping[str, str]) -> list[str] | None:
    """Return the accepted tokens, or None for `--no-auth`; exit with a hint when misconfigured."""
    if no_auth:
        if host not in LOOPBACK_HOSTS:
            raise SystemExit(
                f"--no-auth is only allowed on a loopback host, not {host!r}.\n"
                f"Hint: set {TOKENS_ENV} instead, or bind to 127.0.0.1 for local testing."
            )
        return None
    tokens = load_tokens(environ.get(TOKENS_ENV))
    if not tokens:
        raise SystemExit(
            f"HTTP transport needs at least one token in {TOKENS_ENV} (comma-separated).\n"
            "Hint: generate one with\n"
            "  python -c 'import secrets; print(secrets.token_urlsafe(32))'\n"
            "or pass --no-auth for local testing on 127.0.0.1."
        )
    return tokens


def _parser(prog: str) -> argparse.ArgumentParser:
    env = os.environ
    p = argparse.ArgumentParser(prog=prog)
    p.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default=env.get("MCP_TRANSPORT", "stdio"),
        help="stdio for a local client; http for remote access (default: stdio)",
    )
    p.add_argument("--host", default=env.get("MCP_HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=int(env.get("MCP_PORT", "8000")))
    p.add_argument("--no-auth", action="store_true", help="HTTP without auth; loopback host only")
    p.add_argument(
        "--stateful",
        action="store_true",
        default=env.get("MCP_STATEFUL") == "1",
        help="HTTP: keep a session per client, so tools can ask the user through a form",
    )
    return p
