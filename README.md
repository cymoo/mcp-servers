# mcp-servers

A set of MCP servers in Python. Each server is its own package and can be deployed on its
own; every server speaks **stdio** (local clients) and **Streamable HTTP** (remote access,
bearer-token auth) from the same code.

```
packages/
├── mcp-servers-common/   # shared bootstrap: transport switch, header auth. No business logic.
└── example-mcp/          # example server; copy it to start a new one
```

## Develop

```bash
uv sync --all-packages      # all packages + dev tools into .venv
uv run pytest               # tests (in-process protocol tests + one real-HTTP test)
uv run ruff check . && uv run ruff format --check .
uv run mypy
```

Interactive debugging with the MCP Inspector:

```bash
npx @modelcontextprotocol/inspector uv run example-mcp
```

## Run a server

**stdio** (default) — the client starts the process:

```bash
uv run example-mcp
```

**HTTP** — tokens come from `MCP_AUTH_TOKENS` (comma-separated, so you can rotate), never
from the command line:

```bash
export MCP_AUTH_TOKENS="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
uv run example-mcp --transport http --host 127.0.0.1 --port 8000
# endpoint: http://127.0.0.1:8000/mcp   health: /healthz (no auth)
```

`--no-auth` is accepted only on a loopback host, for local testing.

**Docker** — build from the repo root:

```bash
docker build -f packages/example-mcp/Dockerfile -t example-mcp .
docker run -p 8000:8000 -e MCP_AUTH_TOKENS=... example-mcp
```

Put TLS in front (a reverse proxy or the platform's load balancer); the server speaks plain HTTP.
The HTTP endpoint is stateless, so replicas need no sticky sessions; with `--stateful` they do.

## Connect a client

Claude Code:

```bash
# local, stdio
claude mcp add example -- uv run --directory /path/to/mcp-servers example-mcp
# remote, HTTP
claude mcp add --transport http example https://mcp.example.com/mcp \
  --header "Authorization: Bearer $TOKEN"
```

Most other clients (Cursor, VS Code, …) take JSON along these lines:

```json
{
  "mcpServers": {
    "example-local": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/mcp-servers", "example-mcp"]
    },
    "example-remote": {
      "url": "https://mcp.example.com/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    }
  }
}
```

## Try the form cards

Two tools of `example-mcp` ask the user through a form in the middle of a call (MCP
*elicitation*). The forms are in Chinese. Nothing real runs; the results are simulated.

| Tool | Its form asks for |
| --- | --- |
| `example_start_test_run` | version (text), case repository (URL), device type (one of a list), suites (one to three of a list), retries (integer), record video (boolean), report address (email) |
| `example_analyze_test_run` | main cause (one of a list), cases to file as bugs (several of a list, taken from the run), severity (one of a list), required pass rate (number), fix-by date (date), retest time (date-time), notes (text) |

Connect the server to a client that supports elicitation, such as `lovia web` 1.1 or later
(Settings → MCP, with the JSON above), and say:

1. "Test version 2.4.0-rc1 on an Android phone." The form opens with both filled in.
2. "Analyze the results."

Over HTTP, start the server with `--stateful` (or `MCP_STATEFUL=1`):

```bash
uv run example-mcp --transport http --stateful --no-auth
```

The default endpoint is stateless and can ask only clients that speak the 2026-07-28 protocol.

## Add a server

1. Copy `packages/example-mcp` to `packages/<name>-mcp`; rename the package, module, script
   and the `example_` tool prefix. Drop `elicitation.py` and its test if no tool needs a form.
2. Add the module to `[tool.mypy] packages` and `[tool.ruff.lint.isort] known-first-party`
   in the root `pyproject.toml`, and the server to the `docker` matrix in `.github/workflows/ci.yml`.
3. Delete `tests/snapshots/tools.json` and run `uv run pytest` to record the new schemas.

## Conventions

- **Tool names and schemas are public API.** `tests/snapshots/tools.json` pins them; after an
  intended change, refresh with `UPDATE_SNAPSHOTS=1 uv run pytest` and review the diff.
- Prefix tool names with the server name; describe every parameter with an example value.
- Raise `ToolError` with an actionable message for anticipated failures; the model reads it.
- In stdio mode stdout is the protocol channel: never `print()` to stdout, log to stderr.
- Secrets come from environment variables, never from arguments or the image.

## Auth: now and later

Today each HTTP server checks a static `Authorization: Bearer <token>` against
`MCP_AUTH_TOKENS` (`mcp_servers_common.http_app.BearerAuth`). That token only grants access
to the MCP server; it is never forwarded upstream. When a server needs per-user identity,
move it to the MCP authorization spec: the SDK's `MCPServer(token_verifier=..., auth=AuthSettings(...))`
validates OAuth tokens issued by an external identity provider.

## License

[MIT](LICENSE)
