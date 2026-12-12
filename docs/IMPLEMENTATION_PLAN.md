# Implementation roadmap

1. Foundation, Google OAuth, SQLite migrations, persistent jobs, approvals, asset security, quota and resumable publishing.
2. Channel management, metadata, comments, playlists, analytics/reporting and permitted research.
3. FFmpeg media processing, thumbnails, captions, specialized transcription and Shorts.
4. Policy-gated experiments, automation, recovery and performance/security tests.
5. Authenticated Streamable HTTP, restricted remote tools, stable tunnel and client compatibility.

Current scope: Phase 1 bootstrap. No external YouTube write tools or public HTTP endpoints are enabled.

Long-running jobs must run independently of the MCP client. Google OAuth and future MCP OAuth are separate. Remote clients receive asset identifiers, not unrestricted local paths.
