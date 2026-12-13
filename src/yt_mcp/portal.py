"""Owner browser login, operation review and local client blocking; separate from MCP OAuth."""
import base64
import hashlib
import hmac
import json
import time
from html import escape
from urllib.parse import parse_qs, urlencode

import httpx
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, RedirectResponse, Response

from yt_mcp.approvals import Approvals
from yt_mcp.channels import Channels
from yt_mcp.portal_ui import CSS, LOGO, form, hidden, page
from yt_mcp.remote_permissions import DEFAULT

SESSION = "__Host-yt-mcp-session"
LOGIN = "__Host-yt-mcp-login"


def html(title, body, status=200):
    return HTMLResponse(page(title, body), status_code=status, headers={
        "Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'; "
        "style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
        "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
    })


def cookie(response, key, value, age):
    response.set_cookie(key, value, max_age=age, secure=True, httponly=True,
                        samesite="lax", path="/")


def verify_google(config, origin, code, login, owner):
    with httpx.Client(timeout=20, trust_env=False, follow_redirects=False) as client:
        response = client.post("https://oauth2.googleapis.com/token", data={
            "client_id": config["client_id"], "client_secret": config["client_secret"],
            "code": code, "code_verifier": login["verifier"], "grant_type": "authorization_code",
            "redirect_uri": origin + "/portal/callback",
        })
        if not response.is_success:
            raise ValueError("Google login failed")
        token = response.json().get("id_token")
        if not isinstance(token, str):
            raise TypeError("Missing Google identity token")
    claims = id_token.verify_oauth2_token(token, GoogleRequest(), config["client_id"])
    if (claims.get("sub") != owner or claims.get("nonce") != login["nonce"]
            or claims.get("email_verified") is not True):
        raise ValueError("Account not authorized")


def attach_portal(mcp, store, portal, origin, owner, config, capabilities):
    def session(request):
        return portal.get(request.cookies.get(SESSION), owner)

    def signin():
        return html("Sign in", '<section class="panel narrow"><div class="eyebrow">Owner access</div>'
                    '<h1>Connect your workspace.</h1><p>Sign in with the designated Google owner account '
                    'to manage connections and review requested actions.</p>'
                    '<a class="button" href="/portal/login">Continue with Google</a>'
                    '<p class="small">Your Google password is never collected here. '
                    'YouTube access tokens stay in the local credential vault.</p></section>')

    @mcp.custom_route("/", methods=["GET"])
    async def home(request):
        return html("Connect", '<section class="hero"><div class="eyebrow">Creator workspace · MCP</div>'
                    '<h1>Research. Create. Publish.</h1><p>Connect an AI client to your local-first '
                    'YouTube research and production workspace.</p><a class="button" href="/portal">'
                    'Open workspace</a></section><section class="panel"><h2>Remote endpoint</h2>'
                    f'<p><code>{escape(origin)}/mcp</code></p><div class="grid">'
                    '<div class="card"><h2>Research</h2><p>Discover niches, keywords and channels.</p></div>'
                    '<div class="card"><h2>Studio</h2><p>Prepare media and publishing plans.</p></div>'
                    '<div class="card"><h2>Control</h2><p>Owner-reviewed operations and access controls.</p>'
                    '</div></div></section>')

    @mcp.custom_route("/portal/style.css", methods=["GET"])
    async def stylesheet(request):
        return Response(CSS, media_type="text/css", headers={"X-Content-Type-Options": "nosniff"})

    @mcp.custom_route("/portal/logo.svg", methods=["GET"])
    async def logo(request):
        return Response(LOGO, media_type="image/svg+xml", headers={"X-Content-Type-Options": "nosniff"})

    @mcp.custom_route("/portal/docs", methods=["GET"])
    async def docs(request):
        return html("Setup", '<section class="panel"><h1>Connect an AI client</h1>'
                    f'<p>Use <code>{escape(origin)}/mcp</code> as the remote server URL.</p>'
                    '<p>Complete the client consent screen and Google login. The owner portal is a separate '
                    'browser session. Enabled tools depend on the server operator configuration. '
                    'Review publishing approvals here; local channel authorization remains a CLI operation.</p>'
                    '<a href="https://github.com/eddy1759/youtube-mcp">Repository and setup guide</a></section>')

    @mcp.custom_route("/portal/privacy", methods=["GET"])
    async def privacy(request):
        return html("Privacy", '<section class="panel"><h1>Privacy</h1><p>This self-hosted workspace '
                    'uses Google identity for login and separately authorized YouTube API access. '
                    'Browser login stores short-lived hashed sessions; MCP tokens are managed by the OAuth '
                    'provider. Requested operations and access-control events are recorded locally. '
                    'Optional external keyword or transcription services require operator setup. '
                    'Disconnect clients or contact the workspace owner to request removal of local data.</p>'
                    '<p>This is an operator-facing privacy notice, not a public-service compliance certification.</p></section>')

    @mcp.custom_route("/portal/terms", methods=["GET"])
    async def terms(request):
        return html("Terms", '<section class="panel"><h1>Workspace terms</h1><p>Use only channels and media '
                    'you are authorized to access. Review publishing operations before approval. '
                    'Follow YouTube policies and applicable content rights. Research estimates are not '
                    'official guarantees. This self-hosted development preview is not a public service.</p></section>')

    @mcp.custom_route("/portal/login", methods=["GET"])
    async def login(request):
        state, browser, verifier, nonce = portal.begin()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        params = urlencode({"client_id": config["client_id"], "redirect_uri": origin + "/portal/callback",
                            "response_type": "code", "scope": "openid email", "state": state,
                            "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256",
                            "prompt": "select_account"})
        response = RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + params, 303,
                                    headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        cookie(response, LOGIN, browser, 300)
        return response

    @mcp.custom_route("/portal/callback", methods=["GET"])
    async def callback(request):
        try:
            code = request.query_params.get("code", "")
            state = request.query_params.get("state", "")
            if not code or len(code) > 4096 or not state:
                raise ValueError("Missing login parameters")
            transaction = portal.consume(state, request.cookies.get(LOGIN, ""))
            await run_in_threadpool(verify_google, config, origin, code, transaction, owner)
        except (ValueError, TypeError, httpx.HTTPError, GoogleAuthError, RuntimeError, KeyError):
            return html("Access denied", '<section class="panel narrow"><h1>Connection not authorized.</h1>'
                        '<p>Use the designated owner account and start a fresh sign-in.</p>'
                        '<a class="button" href="/portal">Try again</a></section>', 403)
        portal.logout(request.cookies.get(SESSION, ""))
        response = RedirectResponse("/portal", 303, headers={"Cache-Control": "no-store"})
        cookie(response, SESSION, portal.session(owner), 1800)
        cookie(response, LOGIN, "", 0)
        return response

    def grant_form(client, csrf):
        granted = set(json.loads(client["capabilities_json"])) if client["capabilities_json"] is not None else DEFAULT
        inputs = "".join(
            f'<label class="row"><span>{escape(capability)}</span><input type="checkbox" '
            f'name="capability" value="{escape(capability)}"'
            + (" checked" if capability in granted else "") + '></label>'
            for capability in sorted(capabilities)
        )
        return ('<form method="post" action="/portal/grants">' + hidden("csrf", csrf)
                + hidden("target", client["client_id"]) + inputs
                + '<label>Type GRANTS to confirm<input name="confirm" required autocomplete="off"></label>'
                '<button class="secondary">Update access</button></form>')

    @mcp.custom_route("/portal", methods=["GET"])
    async def dashboard(request):
        current = session(request)
        if not current:
            return signin()
        csrf = current["csrf"]
        channel_rows = "".join('<div class="row"><span>' + escape(c["title"]) + '</span><code>'
                               + escape(c["alias"]) + '</code></div>' for c in Channels(store).list())
        client_rows = "".join('<div class="card"><code>' + escape(c["client_id"]) + '</code><p>'
                              + ("Blocked" if c["blocked"] else "Observed MCP client") + '</p>'
                              + ("" if c["blocked"] else grant_form(c, csrf))
                              + ("" if c["blocked"] else form("/portal/block", csrf, c["client_id"],
                                                               "Block client", "BLOCK"))
                              + '</div>' for c in portal.clients())
        with store.connection() as conn:
            rows = conn.execute("SELECT id,job_kind,expires_at FROM approvals WHERE status='pending'"
                                " AND expires_at>? ORDER BY created_at DESC LIMIT 50", (time.time(),)).fetchall()
        approvals = "".join(f'<div class="row"><span>{escape(r["job_kind"])}</span>'
                            f'<a href="/portal/approval/{escape(r["id"])}">Review request</a></div>' for r in rows)
        permissions = "".join(f'<span class="pill">{escape(p)}</span> ' for p in sorted(capabilities))
        return html("Workspace", '<div class="hero"><div class="eyebrow">Authenticated owner</div>'
                    '<h1>Your creator workspace.</h1><p>Review access and pending operations.</p>'
                    + permissions + '</div><section class="panel"><h2>Connected YouTube channels</h2>'
                    + (channel_rows or '<p>No channels connected. Use the local CLI.</p>')
                    + '</section><section class="panel"><h2>Pending approvals</h2>'
                    + (approvals or '<p>No pending requests.</p>') + '</section>'
                    '<section class="panel"><h2>Observed AI clients</h2><p>Blocking denies subsequent MCP '
                    'tool access for this client ID. It does not revoke Google YouTube credentials.</p>'
                    + (client_rows or '<p>No authenticated client calls yet.</p>') + '</section>'
                    '<form method="post" action="/portal/logout">' + hidden("csrf", csrf)
                    + '<button class="secondary">Sign out</button></form>')

    @mcp.custom_route("/portal/approval/{approval_id}", methods=["GET"])
    async def review(request):
        current = session(request)
        if not current:
            return signin()
        try:
            result = Approvals(store).inspect(request.path_params["approval_id"])
        except ValueError:
            return html("Not found", "<p>Approval not found.</p>", 404)
        payload = escape(json.dumps(result["payload"], ensure_ascii=False, indent=2))
        active = result["status"] == "pending" and result["expires_at"] > time.time()
        controls = form("/portal/approve", current["csrf"], result["approval_id"],
                        "Approve exact operation", "APPROVE") if active else "<p>No longer pending.</p>"
        return html("Review operation", '<section class="panel"><div class="eyebrow">Owner approval</div>'
                    f'<h1>{escape(result["kind"])}</h1><p>Review the exact immutable payload. '
                    'This may change your YouTube channel.</p><pre>' + payload + '</pre>' + controls
                    + '<a href="/portal">Back to workspace</a></section>')

    async def action(request, operation):
        current = session(request)
        if not current or request.headers.get("origin") != origin:
            return html("Denied", "<p>Owner session and same-origin request required.</p>", 403)
        if request.headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
            return html("Denied", "<p>Invalid form.</p>", 400)
        data = await request.body()
        if len(data) > 8192:
            return html("Denied", "<p>Form too large.</p>", 413)
        try:
            fields = parse_qs(data.decode(), max_num_fields=32, strict_parsing=True)
            if any(len(v) != 1 for k, v in fields.items() if k != "capability"):
                raise ValueError("Duplicate field")
            if not hmac.compare_digest(fields.get("csrf", [""])[0], current["csrf"]):
                raise ValueError("Invalid CSRF")
            if operation == "logout":
                portal.logout(request.cookies[SESSION])
                response = RedirectResponse("/portal", 303)
                cookie(response, SESSION, "", 0)
                return response
            target = fields["target"][0]
            if fields.get("confirm", [""])[0] != operation.upper():
                raise ValueError("Confirmation required")
            if operation == "approve":
                Approvals(store).approve(target, actor="browser_owner")
            elif operation == "grants":
                portal.set_grants(target, frozenset(fields.get("capability", [])), capabilities)
            else:
                portal.block(target)
        except (ValueError, KeyError, UnicodeError):
            return html("Not completed", "<p>Request expired or invalid. Review it again.</p>", 400)
        return RedirectResponse("/portal", 303, headers={"Cache-Control": "no-store"})

    @mcp.custom_route("/portal/approve", methods=["POST"])
    async def approve(request):
        return await action(request, "approve")

    @mcp.custom_route("/portal/block", methods=["POST"])
    async def block(request):
        return await action(request, "block")

    @mcp.custom_route("/portal/grants", methods=["POST"])
    async def grants(request):
        return await action(request, "grants")

    @mcp.custom_route("/portal/logout", methods=["POST"])
    async def logout(request):
        return await action(request, "logout")
