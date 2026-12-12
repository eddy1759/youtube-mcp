# Implementation roadmap

1. Foundation, Google OAuth, SQLite migrations, persistent jobs, approvals, asset security, quota and resumable publishing.
2. Channel management, metadata, comments, playlists, analytics/reporting and permitted research.
3. FFmpeg media processing, thumbnails, captions, specialized transcription and Shorts.
4. Policy-gated experiments, automation, recovery and performance/security tests.
5. Authenticated Streamable HTTP, restricted remote tools, stable tunnel and client compatibility.

See IMPLEMENTATION_TRACKER.md for actual progress. Stdio remains the default. Private upload requires owner CLI approval. Experimental remote HTTP is read-only and must not be exposed until security tests pass.

Long-running jobs run independently of the MCP client. Google YouTube OAuth and MCP OAuth are separate. Remote clients must never receive unrestricted filesystem access. The host AI provides creative reasoning, not a mandatory backend LLM API.
