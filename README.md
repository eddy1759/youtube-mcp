# YouTube MCP

Local-first YouTube channel management and media automation. The connected AI client supplies reasoning; this Python/FastMCP server supplies typed tools, persistent state and independent execution.

**Development preview.** Private uploads require local approval. Remote HTTP is experimental and disabled by default. See [implementation tracker](docs/IMPLEMENTATION_TRACKER.md) for unfinished capabilities.

## Install

Install Python 3.12, uv, and FFmpeg (including FFprobe) on PATH. On Windows, run the following in PowerShell from the repository:

```powershell
uv sync
uv run pytest -q
uv run ruff check .
```

The app stores state outside the repository in the platform application-data directory. Set an absolute YT_MCP_DATA_DIR if you want a different location. Run the worker and desktop clients as the same OS user.

## Google authorization

Enable YouTube Data API v3 and YouTube Analytics API in Google Cloud. Configure the OAuth consent screen and, if in testing mode, add the Google account as a test user. Create a Desktop app OAuth client. Keep its downloaded JSON outside the repository.

```powershell
uv run yt-mcp auth add --alias the-yesterday-shelf --client-secrets "$HOME\Downloads\client_secret.json" --upload --analytics --manage
uv run yt-mcp auth list
uv run yt-mcp auth default the-yesterday-shelf
```

The extra flags request additional scopes; omit unneeded flags. Use auth reconnect instead of auth add for an existing alias. Reconnect requests the scopes specified on that command, so include all required flags. Google may require reauthorization for testing-mode refresh tokens. The local OAuth client must select the intended YouTube channel. Tokens stay in an OS-backed keyring.

## Run

Start the worker in a separate terminal:

```powershell
uv run yt-mcp-worker
```

MCP clients launch the stdio server. Command: uv. Arguments: ["--directory", "ABSOLUTE_REPO_PATH", "run", "yt-mcp-server"]. Do not manually type JSON-RPC into the server.

For Codex TOML:

```toml
[mcp_servers.youtube_mcp]
command = "uv"
args = ["--directory", "C:/absolute/path/youtube-mcp", "run", "yt-mcp-server"]
```

## Local asset and private upload

```powershell
uv run yt-mcp assets add "C:\Videos\test.mp4"
uv run yt-mcp assets list
```

Ask the MCP host to prepare a private upload using the returned asset ID. Review the exact approval payload, then run:

```powershell
uv run yt-mcp approvals inspect APPROVAL_ID
uv run yt-mcp approvals approve APPROVAL_ID
```

The CLI asks for confirmation. The worker owns the resulting job; query yt_get_upload_progress and yt_get_job_result. Use a disposable test asset and test channel for initial live verification.

## Optional cloud transcription

```powershell
uv sync --extra transcription
uv run yt-mcp transcription set-key
```

This requires a separate Gemini API key, not the YouTube OAuth JSON. Audio leaves your machine only after owner approval. The default model is gemini-transcribe-1; YT_MCP_TRANSCRIPTION_MODEL can select a supported alternative. Generated subtitles require review. Failed remote file cleanup can be inspected with yt-mcp transcription cleanup-list. Model and billing availability must be verified on your Google account.

## Remote access

See [remote OAuth setup](docs/REMOTE_SETUP.md). Do not expose the experimental endpoint before negative security and live interoperability tests pass. It uses a separate Web OAuth client, not your downloaded desktop client.

## Known gaps

Full video editing, public/scheduled publishing, post-upload thumbnail/caption/playlist writes, URL imports, Reporting API, live experiments, advanced growth scores, complete credential revocation/retention, and full release testing are not finished. No general-purpose LLM API is needed.
