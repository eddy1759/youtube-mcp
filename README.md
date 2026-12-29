<div align="center">
  <h1>YouTube MCP</h1>
  <p><strong>Research. Create. Publish.</strong></p>
  <p>Local-first YouTube research, media production, channel management and publishing infrastructure for AI assistants.</p>
  <p>
    <img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white">
    <img alt="FastMCP 4.2.8" src="https://img.shields.io/badge/FastMCP-4.2.8-252A34">
    <img alt="MCP transports" src="https://img.shields.io/badge/MCP-STDIO%20%7C%20Streamable%20HTTP-252A34">
    <img alt="Version" src="https://img.shields.io/badge/version-0.1.0-blue">
    <img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-green.svg">
    <img alt="Development preview" src="https://img.shields.io/badge/status-development%20preview-orange">
  </p>
  <p>
    <a href="#quick-start">Quick start</a> ·
    <a href="#capabilities">Capabilities</a> ·
    <a href="#remote-access-and-owner-portal">Remote access</a> ·
    <a href="#example-workflows">Workflows</a> ·
    <a href="#documentation">Documentation</a>
  </p>
</div>

---

## Overview

YouTube MCP connects an AI assistant to the practical tools required to operate a YouTube creator workspace. It combines official YouTube APIs, competitive research, local media processing, a persistent job worker and owner-approved publishing in one Model Context Protocol server.

Use a connected AI host for research synthesis, scriptwriting, creative direction and editorial decisions. Use this MCP for typed API calls, validated media transformations, durable job execution and controlled changes to your channels. **No general-purpose LLM API key is required.**

The project is designed for creators, faceless content workflows, developer-led automation and research-driven channel operations. It supports local STDIO and opt-in remote Streamable HTTP from the same codebase.

> [!IMPORTANT]
> Version 0.1.0 is a development preview. Source implementation and passing automated tests do not establish production readiness. Live Google OAuth, actual publishing, ChatGPT/Claude interoperability and independent security review remain release gates. Start with a disposable test channel. Remote mode is disabled by default.

## Contents

- [Capabilities](#capabilities)
- [Architecture](#architecture)
- [Quick start](#quick-start)
- [Connect an AI client](#connect-an-ai-client)
- [Remote access and owner portal](#remote-access-and-owner-portal)
- [Example workflows](#example-workflows)
- [MCP tool reference](#mcp-tool-reference)
- [Configuration](#configuration)
- [Security and data handling](#security-and-data-handling)
- [Testing and development](#testing-and-development)
- [Release status and limitations](#release-status-and-limitations)
- [Documentation](#documentation)

## Capabilities

| Area | What the MCP provides |
| --- | --- |
| Research and discovery | Topic and niche comparisons, regional music, movies and gaming charts, public channel and competitor audits, high-view video and Shorts candidates |
| Keyword intelligence | Optional licensed Keyword Tool integration for estimated search volume, related terms, questions and monthly history; gated competition and opportunity heuristics |
| Growth intelligence | Official analytics, retention, traffic sources, search terms, reach reports, prior-period comparisons and policy-gated cohort outliers |
| Competitor monitoring | Owner-managed watchlists, daily public-statistics snapshots and bounded retention, subject to applicable policy approval |
| SEO and metadata | Editorial metadata validation, title comparison, explainable draft SEO scoring, versioned templates and translated metadata |
| Shorts production | Transcript-led segment selection, vertical crop/pad rendering, batch jobs, optional sampled face-guided reframing and subtitle burn-in |
| Faceless production | Host-authored storyboards, registered images and clips, local narration, scene assembly, music mixing, supplied captions and headline thumbnails |
| Publishing automation | Private-first resumable uploads, video processing checks, thumbnails, captions, playlist assignment, final visibility and scheduling |
| Channel administration | Video inventory and edits, comments, playlists, captions, branding, supported localizations and channel audience settings |
| Operational reliability | SQLite WAL, atomic job claims, leases and fencing, checkpoints, idempotency, quota-aware deferral and ambiguous-write reconciliation |
| Remote workspace | Branded owner portal, Google OAuth, channel linking, per-client application grants, browser approvals, client revocation and audit activity |

Research results distinguish official statistics, external estimates and local heuristics. The MCP is not a replica of vidIQ's proprietary datasets and does not invent unavailable metrics.

## Architecture

~~~mermaid
flowchart TD
    Host["AI host: reasoning, scripts, strategy"]
    Local["Local STDIO"]
    Remote["Remote HTTPS /mcp"]
    Auth["FastMCP OAuth + client grants"]
    Portal["Owner web portal /portal"]
    Core["Typed MCP tools"]
    DB[("SQLite WAL: jobs, approvals, state")]
    Worker["Independent job worker"]
    Vault["OS credential vault"]
    Assets["Registered local media"]
    Google["YouTube Data / Analytics / Reporting APIs"]
    Media["FFmpeg / FFprobe / Pillow"]
    Optional["Optional Piper / OpenCV / Gemini / Keyword Tool"]
    Host --> Local --> Core
    Host --> Remote --> Auth --> Core
    Portal --> DB
    Core --> DB
    Core --> Google
    DB --> Worker
    Core --> Assets
    Worker --> Assets
    Worker --> Google
    Worker --> Media
    Worker --> Optional
    Core --> Optional
    Vault --> Core
    Vault --> Worker
~~~

The server validates requests, resolves connected channels and prepares operations. The independent worker executes queued jobs. Consequential YouTube changes require the owner to approve the exact payload through the local CLI or authenticated browser portal. Local compute tools and authorized reads follow their own permission boundaries.

**Typical publishing lifecycle:** research → storyboard → registered media → rendering → owner review → private upload → processing → thumbnail/captions/playlists → final visibility → verification.

## Quick start

### 1. Prerequisites

| Requirement | Purpose |
| --- | --- |
| Python 3.12+ and [uv](https://docs.astral.sh/uv/) | Runtime and dependency management |
| [FFmpeg and FFprobe](https://ffmpeg.org/download.html) on PATH | Rendering, media inspection and extraction; libass required for subtitle burn-in |
| OS-backed credential store | Windows Credential Manager, macOS Keychain or a supported Linux keyring |
| Google Cloud project | Official YouTube API access |
| MCP-compatible AI host | Reasoning and tool orchestration |

CI currently exercises Python 3.12 on Ubuntu and Windows. macOS is a supported setup target to verify locally, not a CI-certified platform.

### 2. Install

~~~bash
git clone https://github.com/eddy1759/youtube-mcp.git
cd youtube-mcp
uv python install 3.12
uv sync
~~~

The repository is private; clone access requires an authorized GitHub account. The project is installed from source, not advertised as a published PyPI package.

Install optional features only when needed:

~~~bash
uv sync --extra shorts-auto --extra narration --extra transcription
~~~

| Extra | Enables |
| --- | --- |
| `shorts-auto` | Local OpenCV face-guided framing |
| `narration` | Local Piper text-to-speech; separate licensed voice model required |
| `transcription` | Optional Gemini audio transcription; separate API key required |

Verify dependencies and run environment diagnostics:

~~~bash
ffmpeg -version
ffprobe -version
uv run yt-mcp --help
uv run yt-mcp doctor
~~~

### 3. Authorize a YouTube channel

In [Google Cloud Console](https://console.cloud.google.com/apis/credentials):

1. Enable **YouTube Data API v3**.
2. Enable **YouTube Analytics API** and **YouTube Reporting API** if you need those reports.
3. Configure the OAuth consent screen and add the intended Google test user if the application is in testing mode.
4. Create a **Desktop application** OAuth client and download its JSON outside this repository.

The following example uses PowerShell; replace the path and alias with your own:

~~~powershell
uv run yt-mcp auth add --alias my-channel --client-secrets "C:\Secrets\desktop-client.json" --upload --analytics --manage
uv run yt-mcp auth list
uv run yt-mcp auth default my-channel
~~~

By default, authorization requests read access. Add only the optional flags you need:

| Flag | Access |
| --- | --- |
| `--upload` | Upload videos |
| `--analytics` | Read authorized performance reports |
| `--manage` | Supported channel and content changes |
| `--monetary` | Authorized monetary analytics for eligible channels |

Use `auth reconnect` instead of `auth add` to refresh an existing alias, including every required scope flag. Channel discovery expects exactly one authorized channel per Google response. Google testing-mode credentials may require reauthorization.

### 4. Start the worker

~~~bash
uv run yt-mcp-worker
~~~

Keep the worker running in a separate terminal when rendering media, uploading or executing approved jobs. Run it under the same OS account and data directory as the MCP server.

One worker runs one job at a time, so a long render delays publishing. To avoid that, run two workers instead: `yt-mcp-worker --queue render` and `yt-mcp-worker --queue network` (uploads, approved changes, transcription and tracking).

## Connect an AI client

### Local STDIO

STDIO is the default and recommended starting point. The host launches the MCP server as a subprocess.

**Codex** configuration (TOML):

~~~toml
[mcp_servers.youtube_mcp]
command = "uv"
args = ["--directory", "C:/absolute/path/youtube-mcp", "run", "yt-mcp-server"]
~~~

**Claude Desktop, Claude Code or another compatible local host** (adapt to the client's MCP configuration format):

~~~json
{
  "mcpServers": {
    "youtube-mcp": {
      "command": "uv",
      "args": [
        "--directory",
        "C:/absolute/path/youtube-mcp",
        "run",
        "yt-mcp-server"
      ]
    }
  }
}
~~~

Use the actual absolute path, and an absolute path to the uv executable if your host does not inherit PATH. Configure optional feature dependencies and environment variables in the host launch environment as needed. For Antigravity or other MCP-compatible clients, use their corresponding local STDIO setup.

After restarting the host, ask it to call `yt_health` and `yt_list_channels`. Then try a read-only research or analytics request.

## Remote access and owner portal

The same server can expose an HTTPS Streamable HTTP endpoint to eligible remote clients such as ChatGPT and Claude Web. Local and remote authorization are separate.

### OAuth clients

| Google OAuth client | Purpose | Authorized redirect path |
| --- | --- | --- |
| Desktop application | Local channel authorization and verified owner-subject bootstrap | Local loopback flow |
| Web application: remote identity | MCP OAuth proxy and owner portal sign-in | `/auth/callback`, `/portal/callback` |
| Web application: YouTube channel linking | Browser channel connect and reauthorization | `/portal/channel/callback` |

Use different Web client IDs and secrets for identity and YouTube authorization. Register exact HTTPS callback URLs on the correct client. Keep all JSON files outside the repository.

### Development tunnel with ngrok

Install and authenticate [ngrok](https://ngrok.com/docs/) locally, then start a tunnel:

~~~bash
ngrok http 8000
~~~

Use the assigned stable HTTPS origin. Forward the entire origin, including OAuth discovery, authorization, token exchange and portal routes. Preserve the Host header; disable tunnel request inspection where supported. Cloudflare Tunnel is an alternative, with a [configuration example](deployment/cloudflared/config.example.yml).

Obtain the verified Google owner subject using the Desktop client:

~~~powershell
uv run yt-mcp remote identify-owner --client-secrets "C:\Secrets\desktop-client.json"
~~~

Set remote configuration in the server launch environment. Generate the signing key once using a secure random generator and store it privately and persistently. Do not share it with an AI host.

~~~powershell
$env:YT_MCP_ENABLE_REMOTE = "1"
$env:YT_MCP_REMOTE_BASE_URL = "https://YOUR_NGROK_DOMAIN"
$env:YT_MCP_REMOTE_OWNER_SUB = "YOUR_VERIFIED_GOOGLE_SUBJECT"
$env:YT_MCP_REMOTE_CLIENT_SECRETS = "C:\Secrets\owner-web-client.json"
$env:YT_MCP_REMOTE_CHANNEL_CLIENT_SECRETS = "C:\Secrets\youtube-channel-web-client.json"
$env:YT_MCP_REMOTE_SIGNING_KEY = "YOUR_PERSISTENT_RANDOM_SECRET"
$env:YT_MCP_REMOTE_REDIRECT_URIS = "EXACT_MCP_CLIENT_CALLBACK_URI"
uv run yt-mcp-server --transport streamable-http --port 8000
~~~

A signing key can be generated locally with:

~~~bash
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
~~~

Replace every placeholder. The redirect allowlist accepts exact client callback URLs, comma-separated for multiple clients; these are different from Google's upstream callbacks. Obtain the current callback from each host's configuration. Changing the tunnel domain can require new Google redirect registrations and connector authorization.

| Endpoint | Purpose |
| --- | --- |
| `/` | Branded landing page |
| `/mcp` | Streamable HTTP MCP endpoint |
| `/portal` | Authenticated owner dashboard |
| `/.well-known/oauth-authorization-server` | OAuth server discovery |
| `/.well-known/oauth-protected-resource/mcp` | MCP resource metadata |

Add `https://YOUR_NGROK_DOMAIN/mcp` as a remote MCP connector in the host, where supported by its account and organization. Review the complete [remote setup guide](docs/REMOTE_SETUP.md) before enabling access. The public endpoint has not been provisioned or certified by this project.

### Owner dashboard

The browser portal provides:

- Connect, reauthorize, inspect, select a default and disconnect YouTube channels.
- Review pending immutable operation payloads and explicitly approve them.
- Inspect registered or observed MCP clients and grant individual capabilities.
- Temporarily block/unblock clients or permanently revoke tracked downstream OAuth grants.
- Follow background jobs and today's estimated quota; pause, resume, cancel or retry a publishing job.
- See registered media, remove a file, and delete unused files after reviewing the list. Files are added with the CLI.
- Save, replace or remove the Gemini and Keyword Tool API keys. Saved keys are never shown.
- Review recent administrative activity and revoke owner browser sessions.

New clients receive only default read permissions within the operator's configured ceiling. Additional capabilities require an explicit owner grant. Revenue reports and destructive remote actions remain restricted. See [remote setup](docs/REMOTE_SETUP.md) for the exact capability groups, callbacks and security requirements.

> [!WARNING]
> Remote writes and media computation are opt-in. Do not expose real production channels before live OAuth, permission-boundary and security tests pass. The portal is single-owner, not a multi-tenant SaaS service.

## Example workflows

### Research a niche

Ask your connected host:

> Research the AI infrastructure niche using YouTube MCP. Compare recent and high-view samples, identify promising topics, audit competing channels, find high-view Shorts candidates from distinct creators and propose 10 original video ideas. Include source links, dates, limitations and distinguish estimates from official data.

Relevant tools: `yt_research_niches`, `yt_research_topic`, `yt_competitor_audit`, `yt_find_viral_shorts`, `yt_keyword_research`, `yt_title_analysis`.

Optional licensed keyword estimates:

~~~powershell
uv run yt-mcp keywords set-key
$env:YT_MCP_ENABLE_KEYWORD_PROVIDER = "1"
~~~

A Keyword Tool subscription with YouTube API access is required. This enables potentially billable provider calls; the key stays in the OS credential vault. Missing volumes remain unavailable. See the [research guide](docs/RESEARCH_INTELLIGENCE.md) before enabling policy-gated scoring or competitor tracking.

### Produce a faceless video

Register rights-cleared visual assets, clips, narration or music:

~~~powershell
uv run yt-mcp assets add "C:\Media\scene-01.png"
uv run yt-mcp assets add "C:\Media\narration.wav"
uv run yt-mcp assets list
~~~

Every import and render stays in the workspace until you delete it. `yt-mcp assets remove ASSET_ID` deletes one file, and `yt-mcp assets prune --older-than-days 30` lists every older file, including your imports, and deletes them after confirmation. Files needed by queued jobs, pending approvals or unfinished publishing workflows are kept.

Ask the host to write a factual script and storyboard, then use `yt_render_production` with registered asset IDs, provenance notes, timing and a unique idempotency key. For local generated narration, install the optional Piper extra and configure a licensed ONNX voice model with its matching JSON:

~~~powershell
uv sync --extra narration
$env:YT_MCP_PIPER_MODEL = "C:\Voices\voice.onnx"
uv run --extra narration yt-mcp-worker
~~~

Set the same model path for the MCP host. `yt_render_narrated_storyboard` synthesizes scene narration and assembles the video. `yt_design_thumbnail` creates a headline-based thumbnail; `yt_view_thumbnail` returns image content for compatible host vision.

The host supplies original creative direction and visual assets. Native Blender/Google Colab adapters are not included; their exported renders can be registered as ordinary media.

### Generate Shorts

1. Register a source video and timed transcript (SRT/VTT).
2. Use `yt_shorts_context` to provide duration and transcript context to the host.
3. Select exact start/end timestamps and call `yt_render_shorts_batch` with up to ten segments.
4. Inspect each child job and rendered asset through `yt_get_job_result`.
5. Review framing and captions before preparing publication.

The optional face-guided mode uses sampled frames and a fixed crop, not continuous subject tracking. To generate a transcript with the optional Gemini provider, configure it separately:

~~~bash
uv sync --extra transcription
uv run yt-mcp transcription set-key
~~~

Cloud transcription sends audio to the configured provider only after owner approval. Review the result and any failed file cleanup; provider availability and billing are operator responsibilities.

### Publish with owner approval

Register a test video, thumbnail and captions. Ask the host to prepare `yt_prepare_publish_workflow` using a unique idempotency key, metadata, audience declaration, synthetic-media disclosure, asset IDs, destination playlists and desired final privacy. Keep the initial test private.

Review the exact approval:

~~~bash
uv run yt-mcp approvals inspect APPROVAL_ID
uv run yt-mcp approvals approve APPROVAL_ID
~~~

Run `uv run yt-mcp approvals set-passphrase` once to require a passphrase for every confirmed CLI action. Without it, any program able to open a terminal as you can approve. Never give the passphrase to an AI client.

Or use the screens on this computer: `uv run yt-mcp ui` (or `uv run yt-mcp ui --no-browser`) opens Workspace, Jobs, Media and Keys at `http://127.0.0.1:8765`. It needs no tunnel or Google web client, asks for the owner passphrase to sign in, and asks again for each approval. A lightweight health check is available at `GET /healthz`.

Alternatively, use the authenticated browser portal. The worker performs a resumable private upload in 16 MiB chunks, checks processing, applies the approved optional post-upload operations and changes visibility last. It checkpoints confirmed progress and pauses uncertain outcomes for reconciliation rather than blindly duplicating writes.

Monitor with `yt_publish_workflow_status` or the owner CLI:

~~~bash
uv run yt-mcp publishing status JOB_ID
~~~

Safe-boundary controls include `pause`, `resume`, `cancel` and `retry`. Cancellation does not undo completed provider changes, and it cannot forcibly interrupt an active HTTP request. Do not submit a second upload merely because a previous outcome is uncertain. See the [automation guide](docs/AUTOMATION_WORKFLOWS.md).

## MCP tool reference

The server defines **70 MCP tools** at this revision. The available subset depends on the transport, channel authorization, policy gates and per-client capability grants. The following catalog groups all tool definitions by purpose; use your host's tool discovery for exact argument schemas.

| Category | Tools |
| --- | --- |
| Runtime and jobs | `yt_health`, `yt_queue_diagnostics`, `yt_get_job`, `yt_get_job_result`, `yt_list_jobs`, `yt_get_quota`, `yt_get_upload_progress` |
| Channels and videos | `yt_list_channels`, `yt_channel_profile`, `yt_list_videos`, `yt_get_video`, `yt_prepare_video_update`, `yt_prepare_visibility`, `yt_prepare_video_delete` |
| Publishing | `yt_prepare_publish_workflow`, `yt_publish_workflow_status` |
| Playlists and comments | `yt_list_playlists`, `yt_prepare_playlist`, `yt_list_comments`, `yt_prepare_comment` |
| Branding | `yt_prepare_branding`, `yt_prepare_localizations`, `yt_compose_branding`, `yt_validate_branding`, `yt_prepare_branding_asset`, `yt_prepare_channel_audience` |
| Analytics and reporting | `yt_analytics`, `yt_growth_context`, `yt_growth_reach`, `yt_compare_growth_cohort`, `yt_list_reporting`, `yt_get_report_rows`, `yt_prepare_reporting_job` |
| Research | `yt_research_topic`, `yt_research_niches`, `yt_research_channels`, `yt_competitor_videos`, `yt_popular_videos`, `yt_competitor_audit`, `yt_competitor_outliers`, `yt_find_viral_shorts`, `yt_competitor_watchlist`, `yt_competitor_history` |
| Keywords and SEO | `yt_keyword_research`, `yt_keyword_opportunity`, `yt_seo_audit`, `yt_title_analysis` |
| Metadata and experiments | `yt_preview_metadata`, `yt_metadata_context`, `yt_save_template`, `yt_list_templates`, `yt_apply_template`, `yt_plan_experiment` |
| Assets and thumbnails | `yt_list_assets`, `yt_extract_media`, `yt_compose_thumbnail`, `yt_design_thumbnail`, `yt_view_thumbnail`, `yt_validate_media`, `yt_prepare_media_write` |
| Captions and transcription | `yt_list_captions`, `yt_download_caption`, `yt_prepare_transcription` |
| Shorts | `yt_shorts_context`, `yt_render_shorts_batch` |
| Production | `yt_render_production`, `yt_generate_narration`, `yt_render_narrated_storyboard` |

## Configuration

Configuration is supplied via environment variables and owner-operated CLI commands. No secret values should be committed.

| Environment variable | Purpose |
| --- | --- |
| `YT_MCP_DATA_DIR` | Optional absolute path for local state and workspace; otherwise uses platform application-data directory |
| `YT_MCP_ENABLE_REMOTE` | Set to `1` to allow remote mode |
| `YT_MCP_REMOTE_BASE_URL` | Exact public HTTPS origin |
| `YT_MCP_REMOTE_OWNER_SUB` | Verified Google owner subject |
| `YT_MCP_REMOTE_CLIENT_SECRETS` | Absolute path to the remote identity Web OAuth JSON |
| `YT_MCP_REMOTE_CHANNEL_CLIENT_SECRETS` | Absolute path to the separate YouTube channel Web OAuth JSON |
| `YT_MCP_REMOTE_SIGNING_KEY` | Persistent high-entropy OAuth signing secret |
| `YT_MCP_REMOTE_REDIRECT_URIS` | Exact allowed HTTPS client callback URLs |
| `YT_MCP_REMOTE_CAPABILITIES` | Comma-separated remote capability ceiling; default research and channel reads |
| `YT_MCP_LOCAL_CAPABILITIES` | Optional comma-separated capability groups to load over STDIO, such as `research:read,media:generate`, to use less AI context. Unset loads every tool. Groups are listed in the [remote setup guide](docs/REMOTE_SETUP.md); tools outside them (reporting, transcription, templates, localization, video deletion, competitor history, experiments) load only when unset |
| `YT_MCP_ENABLE_KEYWORD_PROVIDER` | Set to `1` to enable configured external keyword provider |
| `YT_MCP_PIPER_MODEL` | Absolute path to local Piper voice model |
| `YT_MCP_TRANSCRIPTION_MODEL` | Optional supported Gemini transcription model override |
| `YT_MCP_DERIVED_METRICS_APPROVAL_FILE` | Absolute path to the private, project-specific policy-approval attestation |

All optional providers require their own setup. Use the same data directory and relevant configuration in worker and host processes. The OAuth signing key must stay stable across remote server restarts.

## Security and data handling

- **Owner approval:** provider writes are staged as exact immutable approval payloads before the worker acts. There is no MCP tool that can approve its own request.
- **Identity isolation:** remote identity OAuth and YouTube channel OAuth use separate client IDs. Underlying YouTube refresh credentials stay in an OS-backed keyring.
- **Least privilege:** explicit remote tool allowlists, per-client application capability grants and action restrictions supplement Google's scopes.
- **Session controls:** owner sign-in uses PKCE, state and nonce; portal sessions use secure cookies, hashed expiring tokens and same-origin CSRF checks.
- **Revocation:** blocking denies client access and refresh; permanent revocation ends tracked downstream grants, removes dynamic registration and retains a deny record. Individual disconnect does not revoke shared Google application consent because that could affect other channels or clients. App-wide consent can be revoked through [Google Account connections](https://myaccount.google.com/connections).
- **Media isolation:** staged assets are registered by ID and hashed; the URL importer validates public DNS addresses and redirects. It is not a YouTube downloader. Only import media you are permitted to use.
- **Failure handling:** quota-aware deferral, fenced job leases, resumable checkpoints and reconciliation boundaries reduce accidental duplicate effects. No cross-provider atomic transaction is promised.

The CLI approval boundary assumes the MCP client does not have unrestricted access to the owner's OS account. A coding agent with unrestricted shell access can potentially invoke the same CLI commands as the owner. An owner passphrase (`yt-mcp approvals set-passphrase`) stops it from confirming them, but not from editing local files or the database directly; for a full barrier, run the agent under a different OS account. Restrict shell access, protect local secrets and require explicit human review.

Keep the worker, credential vault, OAuth storage and backups under appropriate local permissions. Do not log tokens, authorization codes or tunnel inspection data. Client revocation does not cancel already approved or executing jobs.

### YouTube developer policy

Derived metrics, competitor outliers, historical tracking and additional storage are gated where applicable. The local approval file is an owner attestation of actual project-specific permission, not a grant issued by the MCP. Do not enable features without the necessary approval. Refer to the [YouTube Developer Policies](https://developers.google.com/youtube/terms/developer-policies) and [Derived Metrics Policy](https://developers.google.com/youtube/terms/derived-metrics-policy).

Third-party keyword estimates, sampled title-match competition proxies and editorial SEO scores must not be represented as exact YouTube search counts, proprietary vidIQ scores or ranking/CTR predictions. Shorts duration alone does not verify Shorts format. Historical snapshots start when tracking begins.

## Testing and development

~~~bash
uv sync --extra shorts-auto
uv run --extra shorts-auto ruff check .
uv run --extra shorts-auto pytest -q
uv build
~~~

The [GitHub Actions workflow](.github/workflows/ci.yml) verifies lint, tests and package builds on Ubuntu and Windows. It installs FFmpeg/FFprobe and includes real local media rendering tests, along with OAuth/portal integration tests using controlled fixtures. No test suite performs live YouTube publication.

Run the remote discovery smoke test only against an authorized test deployment:

~~~bash
k6 run -e MCP_ORIGIN=https://YOUR_NGROK_DOMAIN tests/performance/remote.js
~~~

This is not a comprehensive authenticated load or security assessment.

### Project layout

~~~text
youtube-mcp/
├── src/yt_mcp/              # MCP server, CLI, worker and feature modules
│   ├── db/                 # SQLite persistence and versioned migrations
│   ├── server.py            # Tool definitions and transport entry point
│   ├── worker.py            # Job execution
│   ├── auth.py              # Local YouTube authorization
│   ├── remote.py            # Remote OAuth provider and client authorization
│   ├── portal.py            # Owner web routes and administration
│   └── portal_ui.py         # Responsive portal styling and markup
├── tests/                   # Automated tests and k6 smoke script
├── deployment/              # ngrok guide and Cloudflare configuration
├── docs/                    # Setup, workflows and implementation tracker
├── .github/workflows/       # Cross-platform CI
└── pyproject.toml           # Python dependencies and entry points
~~~

Use focused conventional commits, add regression tests for behavioral changes and keep provider-policy and security boundaries explicit. Review [AGENTS.md](AGENTS.md) and the [implementation tracker](docs/IMPLEMENTATION_TRACKER.md) before contributing.

## Release status and limitations

The core workflows and remote administration source are implemented. These are still open release gates or known limitations:

| Area | Remaining work |
| --- | --- |
| Live integration | Google authorization, refresh, restart persistence and private publishing tests; actual ChatGPT and Claude OAuth/CIMD/DCR interoperability |
| Security and performance | Independent review, comprehensive authenticated k6 and fault-injection testing, credential/data lifecycle review |
| Channel management | Brand Account picker when multiple channels are returned; channel name, handle and profile-picture changes remain YouTube Studio operations |
| Advanced research | Live keyword-provider contract verification, actual derived-metric permissions and validation; no proprietary keyword/competitor history backfill |
| Production media | Live Piper/Gemini verification, offline Whisper, native Blender/Colab adapters, continuous subject tracking |
| Automation | General recurring workflows, complete in-flight cancellation/reconciliation tooling and policy-approved live A/B testing |
| Deployment | Production tunnel/service setup, dependency lockfile and multi-tenant isolation |

See the [implementation tracker](docs/IMPLEMENTATION_TRACKER.md) for the current task-by-task status. No hosted public service, production certification, or commercial support commitment is implied by this README.

## Contributing, Security & License

- **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- **Security:** See [SECURITY.md](SECURITY.md) for vulnerability reporting and threat-model boundaries.
- **License:** Released under the [MIT License](LICENSE).
- **Environment template:** Copy [.env.example](.env.example) when configuring optional providers or remote mode.

## Documentation

| Guide | Description |
| --- | --- |
| [Remote OAuth and owner portal](docs/REMOTE_SETUP.md) | Separate OAuth clients, ngrok/Cloudflare, capability grants, channel linking and live verification |
| [Automation workflows](docs/AUTOMATION_WORKFLOWS.md) | Unified publishing, storyboard production, narration and growth intelligence |
| [Research intelligence](docs/RESEARCH_INTELLIGENCE.md) | Keywords, competitor tracking, outliers, Shorts candidates and SEO |
| [Research, Shorts and branding](docs/RESEARCH_SHORTS_BRANDING.md) | Research filters, clip production and channel assets |
| [Implementation plan](docs/IMPLEMENTATION_PLAN.md) | Design and phased development |
| [Implementation tracker](docs/IMPLEMENTATION_TRACKER.md) | Implemented capabilities, constraints and outstanding release gates |
| [ngrok guide](deployment/ngrok/README.md) | Development tunnel |
| [Cloudflare configuration](deployment/cloudflared/config.example.yml) | Named tunnel example |

---

<div align="center">
  <strong>YouTube MCP</strong><br>
  Built for AI-assisted creator workflows, with the owner in control.
</div>
