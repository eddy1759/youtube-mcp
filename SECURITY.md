# Security Policy

## Reporting a Vulnerability

If you discover a security issue in YouTube MCP, please report it privately rather than opening a public GitHub issue:

- **Contact:** `edetasuquo23@gmail.com` (or use GitHub Private Vulnerability Reporting if enabled on the repository).
- **Include:** affected component (`portal`, `remote`, `worker`, `auth`, `assets`), reproduction steps, and impact.

Please avoid testing against production channels or third-party user accounts.

## Security Model & Boundaries

YouTube MCP is a **single-owner, local-first** MCP server and worker architecture:

1. **Owner Approval Boundary:** Consequential YouTube mutations and publishing workflows are staged as immutable approval records (`approvals` table). No MCP tool can approve its own request.
2. **Passphrase Protection (Local CLI & Local UI):** Running `yt-mcp approvals set-passphrase` requires an scrypt-verified passphrase for terminal confirmations and local browser (`/portal`) approvals.
3. **Separate OAuth Clients (Remote Mode):** Remote owner identity (`YT_MCP_REMOTE_CLIENT_SECRETS`) and YouTube channel linking (`YT_MCP_REMOTE_CHANNEL_CLIENT_SECRETS`) require distinct Google OAuth Web client IDs and exact HTTPS callback URIs.
4. **OS Credential Vault:** YouTube refresh tokens and optional external provider keys (Gemini, Keyword Tool) are stored in the OS keyring (`keyring`), never printed in logs or web UI pages.
5. **Browser Hardening:** Owner portal routes enforce `Content-Security-Policy` (`default-src 'none'; style-src 'self'; img-src 'self'`), `X-Frame-Options: DENY`, `Referrer-Policy: same-origin`, same-origin `Origin` header checks, CSRF tokens, and rate-limited passphrase verification.
6. **SSRF & Media Isolation:** Remote URL media imports validate public DNS resolution and redirects and are scoped by asset ID and SHA-256 hash.

## Out of Scope / Known Pre-Release Gates

- Do not expose remote mode (`YT_MCP_ENABLE_REMOTE=1`) on public production channels before completing independent security review, live Google OAuth verification, and authenticated load testing.
- Running an autonomous agent under the **same OS user account** with unrestricted shell access can access local files and SQLite state; isolate untrusted agents under a separate OS user.
