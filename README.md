# YouTube MCP

Local-first YouTube channel management and media automation. The connected AI client supplies reasoning; this Python/FastMCP server supplies typed tools, persistent state and independent execution.

**Development preview.** YouTube mutations require owner CLI approval. Remote HTTP is experimental and disabled by default. See [implementation tracker](docs/IMPLEMENTATION_TRACKER.md) for unfinished capabilities.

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

The extra flags request additional scopes; omit unneeded flags. Add --monetary for authorized revenue analytics (eligible monetized channels only). Use auth reconnect instead of auth add for an existing alias. Reconnect requests the scopes specified on that command, so include all required flags. Google may require reauthorization for testing-mode refresh tokens. The local OAuth client must select the intended YouTube channel. Tokens stay in an OS-backed keyring.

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

## Additional operations

All consequential writes are prepared by the MCP and executed by the independent worker only after the local owner reviews and approves the exact payload. The local CLI is a trust boundary only for MCP-only clients; a coding agent with unrestricted access to the same OS account can also run CLI commands, so require explicit human terminal approval and restrict agent shell permissions.

- yt_prepare_video_update, yt_prepare_visibility and yt_prepare_video_delete: metadata and visibility changes, eligible scheduled publication, permanent deletion.
- yt_prepare_playlist and yt_prepare_comment: playlist mutations and comment moderation/replies.
- yt_compose_thumbnail, yt_validate_media, yt_view_thumbnail and yt_prepare_media_write: crop/pad, validation, image content for host vision, thumbnail and caption writes.
- yt_download_caption: authorized SRT download into the local asset registry.
- yt_channel_profile, yt_prepare_branding and yt_prepare_localizations: supported channel profile, branding and translated metadata.
- yt_save_template, yt_list_templates and yt_apply_template: immutable versions of local footers and tags.
- yt_list_reporting, yt_get_report_rows and yt_prepare_reporting_job: bulk report discovery, bounded CSV queries and approved reporting job lifecycle. Enable YouTube Reporting API in the same Google project.
- yt_analytics with preset revenue_daily: monetary scope required; no revenue values are invented.

For authorized direct HTTPS source media, use the owner-operated CLI:

```powershell
uv run yt-mcp assets import-url "https://example.com/source.mp4" --extension .mp4
```

The importer pins public DNS addresses, validates redirects and enforces time and size limits. It is not a YouTube downloader. Register only media you own or are permitted to use. Imported content still needs actual media validation.

Post-upload actions are presently separate approval jobs; do not assume a single atomic upload-plus-thumbnail/caption/playlist transaction. Complete them while the video remains private, then separately approve visibility.

## Known gaps

A unified publishing saga, complete job cancellation/retry, channel banners and watermarks, advanced thumbnail design and automatic Shorts reframing, local Whisper, full credential revocation and API data retention, arbitrary analytics queries, custom derived metrics/live experiments, persistent recurring workflows, dependency lockfile, full performance/security tests, and real remote client interoperability are unfinished. The HTTP endpoint remains opt-in and read-only. No general-purpose LLM API is needed.
