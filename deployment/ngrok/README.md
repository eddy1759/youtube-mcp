# ngrok development tunnel

Use the assigned stable HTTPS development domain. Start the tunnel with:

    ngrok http 8000

Copy the exact HTTPS forwarding origin. Do not rewrite the Host header or add another OAuth gate in front of MCP discovery. Disable ngrok request inspection for this service where supported (check ngrok http --help). Forward the entire origin including /mcp, /.well-known/*, /authorize, /token, /register, /auth/callback and /portal/*.

See docs/REMOTE_SETUP.md. Stop the tunnel when testing is complete. An ngrok account and local agent configuration are operator prerequisites.
