# Remote MCP (experimental, read-only)

Keep stdio as the default. The HTTP entrypoint refuses to run unless remote access is explicitly enabled and all required OAuth settings exist. Remote mode exposes only the owner-subject-allowlisted read tools; asset access, transcript retrieval, media generation, approvals and publishing are intentionally blocked.

1. Create a separate Google **Web application** OAuth client. Your downloaded desktop client JSON is used for YouTube authorization, not this remote login.
2. Create a stable named HTTPS tunnel hostname. Configure its origin service as http://127.0.0.1:8000 (forward the entire service, including OAuth discovery and callback routes).
3. Register the HTTPS origin and the exact https://YOUR_HOST/auth/callback redirect in the Web OAuth client.
4. Obtain and independently verify the immutable Google OIDC subject ID for the intended owner account. Do not use an email or an unverified token claim.
5. Set YT_MCP_ENABLE_REMOTE=1, YT_MCP_REMOTE_BASE_URL=https://YOUR_HOST, YT_MCP_REMOTE_OWNER_SUB to that subject, and YT_MCP_REMOTE_CLIENT_SECRETS to the absolute path of the separate Web OAuth JSON.
6. Run uv run yt-mcp-server --transport streamable-http --port 8000.
7. Test OAuth on localhost/tunnel in a controlled environment and confirm non-owner requests and blocked tools are denied before using a real channel.

Endpoint: https://YOUR_HOST/mcp

FastMCP Google OAuth proxy handles authorization discovery and client token issuance. Google YouTube tokens remain in the OS keyring. Remote OAuth token storage uses the provider's defaults; reauthentication after restart may be necessary. No tunnel has been provisioned, and live host interoperability has not been verified. Do not expose the endpoint until negative authorization, origin/host validation, rate-limit and callback tests have been completed.

References:
- https://gofastmcp.com/docs/integrations/google
- https://gofastmcp.com/docs/servers/authorization
