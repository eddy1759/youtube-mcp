# YouTube MCP

Local-first YouTube channel management and media automation. Codex, Claude Code, Claude Desktop and Antigravity provide the intelligence; this server provides execution and persistent state.

## Development

Requires Python 3.12 and uv.

```sh
uv sync
uv run yt-mcp-server
uv run pytest
uv run ruff check .
```

The initial MCP tool is `yt_health`. Stdio is the default. Streamable HTTP is deliberately disabled until Phase 5 authentication and remote filesystem controls are complete.

Runtime files live in the OS application-data directory by default. Override with an absolute `YT_MCP_DATA_DIR` path.

## Roadmap

See [implementation plan](docs/IMPLEMENTATION_PLAN.md). This is a development bootstrap, not a finished publishing service.
