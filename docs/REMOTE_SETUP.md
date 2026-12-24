# Remote MCP and owner portal (development preview)

Local stdio remains the default. Remote mode is owner-only, opt-in, and bound to loopback behind a TLS tunnel. The same app works with ngrok or Cloudflare Tunnel. Do not expose production channels until live auth and negative tests pass. The portal and MCP OAuth are separate; Google YouTube refresh tokens remain in the local OS keyring.

## 1. Start ngrok

Install the agent and configure its authtoken locally (see https://ngrok.com/docs/). Run:

    ngrok http 8000

Use the exact assigned HTTPS domain. Prefer a stable development domain; changing domains requires new Google redirect registration and connector reauthorization. Forward the entire origin, not just /mcp. Preserve Host, disable request inspection where supported, and avoid adding a second authentication gate that blocks discovery. For production Cloudflare see deployment/cloudflared/config.example.yml.

## 2. Google OAuth

Keep the existing Desktop OAuth client for local CLI channel linking and the one-time owner-subject bootstrap. Create two separate Web application OAuth clients:
1. **Remote identity client:** used by FastMCP and the owner portal sign-in. Register `/auth/callback` and `/portal/callback`.
2. **YouTube channel client:** used only for channel linking/reauthorization and YouTube refresh tokens. Register `/portal/channel/callback`. Its JSON must include `project_id` and use a different client ID.

Use separate client IDs and secrets. The server rejects a shared client ID so YouTube API scopes and refresh credentials remain isolated from the MCP identity provider.

Remote identity client — authorized redirect URIs:
    https://YOUR_NGROK_DOMAIN/auth/callback
    https://YOUR_NGROK_DOMAIN/portal/callback

YouTube channel client — authorized redirect URI:
    https://YOUR_NGROK_DOMAIN/portal/channel/callback

Set both OAuth JSON paths outside the repository:
```powershell
$env:YT_MCP_REMOTE_CLIENT_SECRETS = "C:\Secrets\owner-web-client.json"
$env:YT_MCP_REMOTE_CHANNEL_CLIENT_SECRETS = "C:\Secrets\youtube-channel-web-client.json"
```

Configure the Google consent screen, test user and app identity. Enable YouTube Data API v3 and YouTube Analytics API as needed, and configure the requested YouTube scopes on the consent screen. The MCP client callback URLs are separate and must not be added as Google upstream redirect URIs. Download the Web JSON outside the repo. Obtain the verified owner subject using the Desktop JSON:

    uv run yt-mcp remote identify-owner --client-secrets "C:\Secrets\desktop.json"

The command verifies Google's signed ID token and nonce and prints the subject. Only the intended owner should complete sign-in. No bootstrap credentials are saved.

## 3. Configure and start

PowerShell example. Replace all placeholders with actual values. Keep the signing key stable across restarts and private; generate it once and store in a local secret manager. Do not paste it into an AI prompt or commit it.

    $env:YT_MCP_ENABLE_REMOTE = "1"
    $env:YT_MCP_REMOTE_BASE_URL = "https://YOUR_NGROK_DOMAIN"
    $env:YT_MCP_REMOTE_OWNER_SUB = "YOUR_VERIFIED_SUBJECT"
    $env:YT_MCP_REMOTE_CLIENT_SECRETS = "C:\Secrets\owner-web-client.json"
    $env:YT_MCP_REMOTE_CHANNEL_CLIENT_SECRETS = "C:\Secrets\youtube-channel-web-client.json"
    $env:YT_MCP_REMOTE_SIGNING_KEY = "YOUR_PERSISTENT_RANDOM_SECRET"
    $env:YT_MCP_REMOTE_REDIRECT_URIS = "https://claude.ai/api/mcp/auth_callback,EXACT_CHATGPT_CALLBACK"
    uv run yt-mcp-server --transport streamable-http --port 8000

Generate a new random secret with a local Python process, for example:
    uv run python -c "import secrets; print(secrets.token_urlsafe(48))"

Copy the exact ChatGPT callback from its connector configuration; new connections may use a callback-ID-specific path. Only exact HTTPS client redirect URIs are accepted (no wildcard). If the ChatGPT UI only reveals its callback after initial setup, configure the exact URI then restart. The proxy supports DCR and enables CIMD; never override advertised auth methods or bypass signature checks. Live registration and exchange with both hosts must be tested.

FastMCP handles consent, PKCE, token issuance, refresh and its encrypted disk-backed OAuth storage using the configured signing key and upstream credentials. Retain the provider's persistent data directory and keys, restrict filesystem permissions, and use a single server process. Changing keys/host may invalidate existing connections. Actual restart persistence and live refresh are release gates. The separate portal stores hashed 30-minute session tokens and 5-minute one-use login transactions in SQLite. No Google password is collected.

## 4. Connect and use

MCP endpoint: https://YOUR_NGROK_DOMAIN/mcp
Portal: https://YOUR_NGROK_DOMAIN/portal

Add the endpoint as a custom connector in Claude or ChatGPT (where supported by account/organization). Follow the branded native consent screen and Google login. The portal is separately authenticated and displays connected YouTube channels, registered/observed MCP clients, pending immutable operations, active browser sessions and recent security activity. Sign in with the same designated owner. For writes, review the complete payload and type APPROVE; the background worker executes the queued job. No approval MCP tool exists.

From the owner portal you can:
- Connect another YouTube channel through a separate Google authorization-code + PKCE flow. Read-only scope is always requested; upload, analytics, channel-management and monetary analytics scopes are opt-in. The ID token must identify the configured owner. YouTube refresh tokens are stored in the local OS keyring, never in SQLite or the repository. Current discovery expects exactly one YouTube channel to be returned for the selected Google identity; if one identity exposes multiple Brand Account channels, the portal does not yet offer a channel picker and the connection is rejected rather than choosing one arbitrarily.
- Reauthorize a channel to add or remove permissions. Only the ticked permissions are requested; anything you untick is dropped from the stored credential.
- Set the default channel or disconnect a channel. Disconnection is refused while pending approvals, queued/running jobs or reconciliation-required jobs reference that channel. On disconnect the channel is detached from the registry and its OS keyring credential is deleted. The app deliberately does not revoke Google app-level consent for one channel because multiple linked channels may share the same Google user/application grant; doing so could disconnect the others. Use Google Account third-party access to revoke app-wide consent if required.
- Change each AI client's application capability grants under the server-wide ceiling; temporarily block/unblock it; permanently revoke it; permanently revoked records remain as tombstones so stale tokens cannot be reaccepted. Permanent revocation blocks the client, removes its DCR registration and ends every tracked downstream FastMCP grant. It deliberately does not revoke the shared Google upstream app grant, which could disrupt other AI clients using the same Google OAuth application. Revoked records are retained as tombstones. If local grant cleanup fails, the dashboard offers a retry action; it never silently clears the deny record.
- Use the Jobs screen to follow background work and pause, resume, cancel or retry a publishing job. Retry is refused while YouTube may already have accepted the last change.
- Use the Media screen to remove a file or delete unused ones. Files needed by active work are kept, and cleanup deletes only the exact list you reviewed. Add files with `yt-mcp assets add`.
- Use the Keys screen to save, replace or remove the Gemini and Keyword Tool keys in the OS keyring. A key you type passes through your tunnel, so turn off request inspection first or use the CLI `set-key` commands.
- Revoke all browser sessions and inspect the local administrative audit log. Sessions expire after 30 minutes and are capped at ten per owner. Audit events are retained for 180 days.

Blocking is temporary and does not revoke upstream tokens. A blocked client cannot refresh while blocked; unblocking restores its still-valid grant. Permanent revocation is the token-lifecycle action. Neither action cancels a job that was already approved or already executing; inspect jobs and stop the worker if an emergency requires stopping in-flight work. The portal is single-owner, not multi-tenant SaaS.

Default capabilities: research:read,channel:read. Set YT_MCP_REMOTE_CAPABILITIES to a comma-separated list for additional access:
    research:read,channel:read,analytics:read,keyword:read,media:read,media:generate,videos:write,videos:publish,channel:write,workflows:read

These are application capability groups, not independently negotiated OAuth scopes. The environment sets a server-wide ceiling. Newly observed clients receive only the default read capabilities within that ceiling. In the authenticated owner portal, select the permitted capabilities for each client and type GRANTS to save. Reconnect or refresh tool discovery after changing grants. Enable only what is needed. Sensitive local assets, job results, metered keyword provider access and mutation preparations require opt-in. Revenue reports, deletion, moderation and watermark removal remain local-only. All provider writes require exact owner approval. Media generation is an opt-in local compute capability. This is a single-owner workspace, not multi-tenant SaaS. Channel linking and reauthorization are available in the owner portal. YouTube refresh tokens are stored only in the OS keyring and are never placed in SQLite. Disconnect deletes the local keyring credential without revoking shared Google app-level consent. The existing CLI channel commands remain supported.

## 5. Test before real use

- Confirm GET /.well-known/oauth-protected-resource/mcp and /.well-known/oauth-authorization-server match the public origin; verify S256, registration and supported auth methods.
- Confirm anonymous POST /mcp returns 401 with WWW-Authenticate; wrong Host or Origin returns 403.
- Test allowed and disallowed redirect URIs, wrong owner, expired state, replay, PKCE failure, token refresh and reconnect after restart.
- Test client block/unblock, permanent revocation of all tracked grants, owner-session revocation, per-client capabilities, portal CSRF, approval expiry and job idempotency. Verify comment moderation/deletion, playlist deletion/removal, caption deletion and watermark removal are rejected remotely.
- Connect a test YouTube channel using the separate channel-linking OAuth client in the portal. Verify the selected account is the configured owner, only requested scopes are granted, refresh credentials are written to the OS keyring, default-channel selection works, and disconnect revokes/deletes credentials.
- Verify channel disconnection is refused while unresolved approvals/jobs reference the channel.
- Use a test channel, first read-only. Only then test a private upload.
- Start worker separately: uv run yt-mcp-worker.
- Run k6 discovery smoke test with an authorized test origin: k6 run -e MCP_ORIGIN=https://YOUR_NGROK_DOMAIN tests/performance/remote.js.
- For production perform authenticated load, negative-security, revocation, storage and multi-client tests. Current aggregate limiter is 120 requests/minute per route group, not a distributed per-client limiter.
- Stop the tunnel after testing. Do not use ngrok inspection logs to retain authorization codes, cookies or tokens.

See official https://gofastmcp.com/docs/integrations/google and https://developers.openai.com/plugins/build/auth and https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp. The actual public endpoint and live Google/ChatGPT/Claude OAuth flows are not provisioned or certified by this implementation.
