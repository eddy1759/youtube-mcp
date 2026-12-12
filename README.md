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

The initial MCP tools are `yt_health`, `yt_queue_diagnostics`, `yt_get_job`, `yt_list_channels`, `yt_get_quota`, and `yt_list_videos`. Stdio is the default. Streamable HTTP is deliberately disabled until Phase 5 authentication and remote filesystem controls are complete.

Runtime files live in the OS application-data directory by default. Override with an absolute `YT_MCP_DATA_DIR` path.

## Roadmap

See [implementation plan](docs/IMPLEMENTATION_PLAN.md). This is a development bootstrap, not a finished publishing service.


## Connect a test channel (read-only)

Enable YouTube Data API v3 in your Google Cloud project, configure the consent screen and create a desktop OAuth client. Keep the downloaded client JSON outside the repository. An OS-backed keyring must be available.

```sh
uv run yt-mcp auth add --alias my-channel --client-secrets /absolute/path/client_secret.json
uv run yt-mcp auth list
uv run yt-mcp auth default my-channel
uv run yt-mcp-worker
```

The authorization currently requests only the YouTube read-only scope. Select the intended channel in Google's consent flow. Publishing, reconnection and credential revocation are not implemented yet. Quota counts are conservative local estimates, not Google Cloud Console readings.

Use the MCP client's local stdio configuration with command `uv` and arguments `["--directory", "/absolute/path/youtube-mcp", "run", "yt-mcp-server"]`. The worker is a separate process; it currently supports diagnostics only.
