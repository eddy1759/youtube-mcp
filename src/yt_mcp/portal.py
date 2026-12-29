"""Owner browser login, channel administration, client revocation and operation review."""
import base64
import hashlib
import hmac
import json
import logging
import time
from html import escape
from urllib.parse import parse_qs, urlencode

import httpx
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from yt_mcp import portal_screens as screens
from yt_mcp.approvals import Approvals
from yt_mcp.channel_oauth import (
    CHANNEL_SCOPE_OPTIONS,
    authorization_url,
    channel_status,
    complete_channel_link,
    disconnect_channel,
)
from yt_mcp.channels import ALIAS, Channels
from yt_mcp.portal_ui import CSS, LOGO, form, hidden, page, pill, stat_card
from yt_mcp.publish_controls import control_workflow
from yt_mcp.remote_permissions import DEFAULT

SESSION = "__Host-yt-mcp-session"
LOCAL_SESSION = "yt-mcp-local-session"
LOGIN = "__Host-yt-mcp-login"
CHANNEL_LOGIN = "__Host-yt-mcp-channel-login"
logger = logging.getLogger(__name__)
RETURN_TO = {"job": "/portal/jobs", "media": "/portal/media", "key": "/portal/keys"}
UNCERTAIN = ("YouTube may already have accepted the last change. Check the video in YouTube Studio "
             "before trying again.")
REASONS = {
    "ASSET_IN_USE": "A queued job or pending approval still needs this file.",
    "CLEANUP_LIST_CHANGED": "The list of unused files changed. Review it again before deleting.",
    "WRONG_PASSPHRASE": "Wrong passphrase. Nothing was changed.",
    "TOO_MANY_ATTEMPTS": "Too many wrong passphrases. Wait a minute, then try again.",
    "INVALID_API_KEY": "That does not look like an API key. Nothing was saved.",
    "AMBIGUOUS_WRITE_REQUIRES_MANUAL_RECONCILIATION": UNCERTAIN,
    "AMBIGUOUS_UPLOAD_REQUIRES_MANUAL_RECONCILIATION": UNCERTAIN,
}


def cookie(response, key, value, age, secure=True):
    response.set_cookie(key, value, max_age=age, secure=secure, httponly=True,
                        samesite="lax", path="/")


def clear_cookie(response, key, secure=True):
    response.delete_cookie(key, path="/", secure=secure, httponly=True, samesite="lax")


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
    if (not hmac.compare_digest(str(claims.get("sub", "")), owner)
            or not hmac.compare_digest(str(claims.get("nonce", "")), login["nonce"])
            or claims.get("email_verified") is not True):
        raise ValueError("Account not authorized")


def attach_portal(mcp, store, portal, origin, owner, config, channel_config, capabilities, auth_provider=None,
                  library=None, unlock=None):
    """Remote mode signs in with Google. Local mode passes unlock, which checks the owner passphrase."""
    local = unlock is not None
    mode_label = "Local" if local else "Remote"
    session_key = LOCAL_SESSION if local else SESSION
    failures = []

    def html(title, body, status=200):
        # Browsers send "Origin: null" from a no-referrer page, which our own origin check refuses.
        # They also apply form-action to the redirect that takes a channel form to Google.
        return HTMLResponse(page(title, body, mode=mode_label), status_code=status, headers={
            "Cache-Control": "no-store", "Content-Security-Policy": "default-src 'none'; "
            "style-src 'self'; img-src 'self'; form-action 'self' https://accounts.google.com; frame-ancestors 'none'; base-uri 'none'",
            "Referrer-Policy": "same-origin", "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
        })

    def remote_route(path, methods):
        return (lambda handler: handler) if local else mcp.custom_route(path, methods=methods)

    async def require_passphrase(value):
        now = time.monotonic()
        failures[:] = [moment for moment in failures if now - moment < 60]
        if len(failures) >= 5:
            raise ValueError("TOO_MANY_ATTEMPTS")
        failures.append(now)
        if not await run_in_threadpool(unlock, value):
            raise ValueError("WRONG_PASSPHRASE")
        failures.clear()

    def session(request):
        return portal.get(request.cookies.get(session_key), owner)

    def signin(message="", status=200):
        if local:
            alert = f'<div class="banner banner-danger" role="alert">{escape(message)}</div>' if message else ""
            return html("Sign in", '<section class="panel narrow"><div class="eyebrow">Local Workspace</div>'
                        '<h1>Unlock your workspace.</h1>'
                        + alert
                        + '<form method="post" action="/portal/login"><label>Owner passphrase'
                        '<input type="password" name="passphrase" required autocomplete="current-password"></label>'
                        '<button type="submit">Unlock</button></form><p class="small">These pages only open on '
                        'this computer. You stay signed in for 30 minutes.</p></section>', status)
        return html("Sign in", '<section class="panel narrow"><div class="eyebrow">Owner access</div>'
                    '<h1>Connect your workspace.</h1><p>Sign in with the designated Google owner account '
                    'to manage channels, connected AI clients and requested operations.</p>'
                    '<a class="button" href="/portal/login">Continue with Google</a>'
                    '<p class="small">Your Google password is never collected here. YouTube access tokens '
                    'stay in the local operating-system credential vault.</p></section>')

    async def read_form(request, allowed_fields, multi_fields=()):
        if request.headers.get("origin") != origin:
            raise PermissionError("Same-origin request required")
        if request.headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
            raise ValueError("Invalid form content type")
        data = await request.body()
        if len(data) > 16384:
            raise ValueError("Form too large")
        fields = parse_qs(data.decode(), max_num_fields=32, strict_parsing=True)
        if set(fields) - set(allowed_fields):
            raise ValueError("Unexpected form field")
        if any(len(values) != 1 for key, values in fields.items() if key not in multi_fields):
            raise ValueError("Duplicate form field")
        return fields

    async def read_owner_form(request, current, allowed_fields, multi_fields=()):
        if not current:
            raise PermissionError("Owner session required")
        fields = await read_form(request, allowed_fields, multi_fields)
        if not hmac.compare_digest(fields.get("csrf", [""])[0], current["csrf"]):
            raise PermissionError("Invalid CSRF token")
        return fields

    @mcp.custom_route("/healthz", methods=["GET"])
    async def healthz(request):
        return JSONResponse(
            {"status": "ok", "mode": "local" if local else "remote"},
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    if local:
        @mcp.custom_route("/", methods=["GET"])
        async def local_home(request):
            return RedirectResponse("/portal", 303)

        @mcp.custom_route("/portal/docs", methods=["GET"])
        async def local_docs(request):
            return html("Setup", '<section class="panel"><div class="eyebrow">Local Operations</div>'
                        '<h1>Working on this computer</h1>'
                        '<p>Keep the worker running so uploads, renders and approved changes happen:</p>'
                        '<pre>uv run yt-mcp-worker</pre>'
                        '<p>Run environment diagnostics anytime with <code>uv run yt-mcp doctor</code>. '
                        'When your AI client prepares a write, review it under Workspace and approve it with '
                        'your passphrase.</p></section>')

        @mcp.custom_route("/portal/login", methods=["POST"])
        async def local_login(request):
            try:
                fields = await read_form(request, {"passphrase"})
                await require_passphrase(fields.get("passphrase", [""])[0])
            except (ValueError, PermissionError) as exc:
                return signin(REASONS.get(str(exc), "Could not sign in. Try again."), 403)
            portal.logout(request.cookies.get(session_key, ""))
            response = RedirectResponse("/portal", 303, headers={"Cache-Control": "no-store"})
            cookie(response, session_key, portal.session(owner), 1800, secure=False)
            return response

    @remote_route("/", methods=["GET"])
    async def home(request):
        return html("Connect", '<section class="hero"><div class="eyebrow">Creator workspace · MCP</div>'
                    '<h1>Research. Create. Publish.</h1><p>Connect an AI client to your local-first '
                    'YouTube research, media production and publishing workspace.</p>'
                    '<a class="button" href="/portal">Open workspace</a></section>'
                    '<section class="panel"><h2>Remote endpoint</h2>'
                    f'<p><code>{escape(origin)}/mcp</code></p><div class="grid">'
                    '<div class="card"><h3>Research</h3><p>Discover niches, keywords, competitors and high-view Shorts.</p></div>'
                    '<div class="card"><h3>Studio</h3><p>Render Shorts batches, storyboards, narration and thumbnails.</p></div>'
                    '<div class="card"><h3>Control</h3><p>Immutable owner-reviewed publishing payloads and scoped access.</p>'
                    '</div></div></section>')

    @mcp.custom_route("/portal/style.css", methods=["GET"])
    async def stylesheet(request):
        return Response(CSS, media_type="text/css", headers={"X-Content-Type-Options": "nosniff"})

    @mcp.custom_route("/portal/logo.svg", methods=["GET"])
    async def logo(request):
        return Response(LOGO, media_type="image/svg+xml", headers={"X-Content-Type-Options": "nosniff"})

    @remote_route("/portal/docs", methods=["GET"])
    async def docs(request):
        return html("Setup", '<section class="panel"><div class="eyebrow">Remote Setup</div>'
                    '<h1>Connect an AI client</h1>'
                    f'<p>Use <code>{escape(origin)}/mcp</code> as the remote server URL.</p>'
                    '<p>Complete the client consent screen and Google login. The owner portal is a separate '
                    'browser session. Use Workspace to connect YouTube channels, manage AI client access and '
                    'review exact publishing operations.</p>'
                    '<a href="https://github.com/eddy1759/youtube-mcp">Repository and setup guide</a></section>')

    @mcp.custom_route("/portal/privacy", methods=["GET"])
    async def privacy(request):
        return html("Privacy", '<section class="panel"><h1>Privacy</h1><p>This self-hosted workspace '
                    'uses Google identity for login and separately authorized YouTube API access. '
                    'Browser login stores hashed, short-lived sessions; MCP tokens are managed by the '
                    'OAuth provider. YouTube refresh tokens are stored in the local OS credential vault. '
                    'Requested operations and access-control events are recorded locally. Optional external '
                    'keyword or transcription services require operator setup.</p>'
                    '<p>This is an operator-facing privacy notice, not a public-service compliance certification.</p></section>')

    @mcp.custom_route("/portal/terms", methods=["GET"])
    async def terms(request):
        return html("Terms", '<section class="panel"><h1>Workspace terms</h1><p>Use only channels and media '
                    'you are authorized to access. Review publishing operations before approval. Follow '
                    'YouTube policies and applicable content rights. Research estimates are not official '
                    'guarantees. This self-hosted development preview is not a public service.</p></section>')

    @remote_route("/portal/login", methods=["GET"])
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

    @remote_route("/portal/callback", methods=["GET"])
    async def callback(request):
        try:
            code = request.query_params.get("code", "")
            state = request.query_params.get("state", "")
            if not code or len(code) > 4096 or not state:
                raise ValueError("Missing login parameters")
            transaction = portal.consume(state, request.cookies.get(LOGIN, ""))
            await run_in_threadpool(verify_google, config, origin, code, transaction, owner)
        except (ValueError, TypeError, httpx.HTTPError, GoogleAuthError, RuntimeError, KeyError):
            response = html("Access denied", '<section class="panel narrow"><h1>Connection not authorized.</h1>'
                            '<p>Use the designated owner account and start a fresh sign-in.</p>'
                            '<a class="button" href="/portal">Try again</a></section>', 403)
            clear_cookie(response, LOGIN)
            return response
        portal.logout(request.cookies.get(session_key, ""))
        response = RedirectResponse("/portal", 303, headers={"Cache-Control": "no-store"})
        cookie(response, SESSION, portal.session(owner), 1800)
        clear_cookie(response, LOGIN)
        return response

    @remote_route("/portal/channels/connect", methods=["POST"])
    async def channel_connect(request):
        current = session(request)
        try:
            fields = await read_owner_form(request, current, {"csrf", "alias", "scope"}, {"scope"})
            alias = fields.get("alias", [""])[0].strip()
            if not ALIAS.fullmatch(alias):
                raise ValueError("Use a lowercase channel alias containing letters, numbers, dashes or underscores")
            requested_keys = fields.get("scope", [])
            if len(requested_keys) != len(set(requested_keys)) or set(requested_keys) - CHANNEL_SCOPE_OPTIONS.keys():
                raise ValueError("Invalid permission selection")
            if any(c["alias"] == alias for c in Channels(store).list()):
                raise ValueError("That channel alias is already in use")
            scopes = [CHANNEL_SCOPE_OPTIONS[key][0] for key in requested_keys]
            state, browser, verifier, nonce = portal.begin(
                "channel", {"alias": alias, "scopes": scopes}
            )
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            target = authorization_url(channel_config, origin, state, nonce, challenge, scopes)
            response = RedirectResponse(target, 303, headers={"Cache-Control": "no-store",
                                                               "Referrer-Policy": "no-referrer"})
            cookie(response, CHANNEL_LOGIN, browser, 300)
            return response
        except PermissionError:
            return html("Sign in required", '<section class="panel"><h1>Owner sign-in required.</h1><a href="/portal">Sign in</a></section>', 403)
        except (ValueError, KeyError, UnicodeError):
            return html("Channel not connected", '<section class="panel"><h1>Could not start channel connection.</h1>'
                        '<p>Check the alias and requested permissions, then try again.</p>'
                        '<a href="/portal">Back to workspace</a></section>', 400)

    @remote_route("/portal/channels/reauthorize", methods=["POST"])
    async def channel_reauthorize(request):
        current = session(request)
        try:
            fields = await read_owner_form(request, current, {"csrf", "alias", "scope"}, {"scope"})
            alias = fields.get("alias", [""])[0]
            Channels(store).resolve(alias)
            selected = set(fields.get("scope", []))
            if selected - CHANNEL_SCOPE_OPTIONS.keys():
                raise ValueError("Invalid permission selection")
            scopes = sorted(CHANNEL_SCOPE_OPTIONS[key][0] for key in selected)
            state, browser, verifier, nonce = portal.begin(
                "channel", {"alias": alias, "scopes": scopes, "mode": "reauthorize"}
            )
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
            target = authorization_url(channel_config, origin, state, nonce, challenge, scopes)
            response = RedirectResponse(target, 303, headers={"Cache-Control": "no-store",
                                                               "Referrer-Policy": "no-referrer"})
            cookie(response, CHANNEL_LOGIN, browser, 300)
            return response
        except PermissionError:
            return html("Sign in required", '<section class="panel"><h1>Owner sign-in required.</h1><a href="/portal">Sign in</a></section>', 403)
        except (ValueError, KeyError, UnicodeError):
            return html("Reauthorization not started", '<section class="panel"><h1>Could not start channel reauthorization.</h1>'
                        '<a href="/portal">Back to workspace</a></section>', 400)

    @remote_route("/portal/channel/callback", methods=["GET"])
    async def channel_callback(request):
        try:
            code = request.query_params.get("code", "")
            state = request.query_params.get("state", "")
            if not code or len(code) > 4096 or not state:
                raise ValueError("Missing channel authorization parameters")
            transaction = portal.consume(
                state, request.cookies.get(CHANNEL_LOGIN, ""), purpose="channel"
            )
            await run_in_threadpool(
                complete_channel_link, store, portal, channel_config, origin, owner, code, transaction
            )
            response = RedirectResponse("/portal", 303, headers={"Cache-Control": "no-store"})
            clear_cookie(response, CHANNEL_LOGIN)
            return response
        except Exception:  # noqa: BLE001 - never render provider error details or tokens
            response = html("Channel not connected", '<section class="panel"><h1>Channel connection failed.</h1>'
                            '<p>Start a new connection and verify the selected Google account and permissions.</p>'
                            '<a href="/portal">Back to workspace</a></section>', 400)
            clear_cookie(response, CHANNEL_LOGIN)
            return response

    def reauthorize_form(channel, status, csrf):
        granted = set(status["scopes"])
        inputs = "".join(
            '<label class="row"><span>' + escape(label) + '</span><input type="checkbox" name="scope" value="'
            + escape(key) + '"' + (" checked" if scope in granted else "") + '></label>'
            for key, (scope, label) in CHANNEL_SCOPE_OPTIONS.items()
        )
        return ('<details><summary>Manage scopes &amp; refresh authorization</summary>'
                '<form method="post" action="/portal/channels/reauthorize">' + hidden("csrf", csrf)
                + hidden("alias", channel["alias"]) + inputs
                + '<button class="secondary" type="submit">Refresh channel authorization</button></form></details>')

    def grant_form(client, csrf):
        granted = set(json.loads(client["capabilities_json"])) if client["capabilities_json"] is not None else DEFAULT
        inputs = "".join(
            f'<label class="row"><span>{escape(capability)}</span><input type="checkbox" '
            f'name="capability" value="{escape(capability)}"'
            + (" checked" if capability in granted else "") + '></label>'
            for capability in sorted(capabilities)
        )
        return ('<details><summary>Configure capability grants</summary>'
                '<form method="post" action="/portal/grants">' + hidden("csrf", csrf)
                + hidden("target", client["client_id"]) + inputs
                + '<label>Type GRANTS to confirm<input name="confirm" required autocomplete="off"></label>'
                '<button class="secondary" type="submit">Update access</button></form></details>')

    @mcp.custom_route("/portal", methods=["GET"])
    async def dashboard(request):
        current = session(request)
        if not current:
            return signin()
        csrf = current["csrf"]

        channel_rows = []
        # The credential vault and its lock can block for seconds, so keep them off the event loop.
        connected = await run_in_threadpool(
            lambda: [(channel, channel_status(store, channel)) for channel in Channels(store).list()])
        for channel, status in connected:
            scope_text = ", ".join(scope.rsplit("/", 1)[-1] for scope in status["scopes"]) or "No scopes detected"
            default = pill("Default channel", "ok") if channel["is_default"] else form(
                "/portal/channel-default", csrf, channel["alias"], "Make default", "DEFAULT"
            )
            channel_rows.append(
                '<div class="card"><div class="row"><div><h2>' + escape(channel["title"]) + '</h2>'
                '<p><code>' + escape(channel["alias"]) + '</code> · ' + escape(channel["youtube_id"]) + '</p>'
                '<p class="small">Credential status: ' + escape(status["status"]) + '</p>'
                '<p class="small">Permissions: ' + escape(scope_text) + '</p></div>' + default + '</div>'
                + ("" if local else reauthorize_form(channel, status, csrf))
                + '<details><summary>Disconnect channel</summary>'
                + form("/portal/channel-disconnect", csrf, channel["alias"], "Disconnect channel", "DISCONNECT")
                + '</details></div>'
            )
        scope_inputs = "".join(
            '<label class="row"><span>' + escape(label) + '</span><input type="checkbox" name="scope" value="'
            + escape(key) + '"></label>' for key, (_, label) in CHANNEL_SCOPE_OPTIONS.items()
        )
        channel_connect_form = (
            '<details><summary>Connect a new YouTube channel</summary>'
            '<form method="post" action="/portal/channels/connect">' + hidden("csrf", csrf)
            + '<label>Channel alias<input name="alias" required maxlength="64" pattern="[a-z0-9][a-z0-9_\\-]{0,63}"></label>'
            + '<p class="small">Read-only access is always included. Select additional permissions only when needed.</p>'
            + scope_inputs + '<button type="submit">Connect YouTube channel</button></form></details>'
        )

        if local:
            channel_connect_form = ('<p class="small">To connect a channel or change its permissions, run '
                                    '<code>uv run yt-mcp auth --help</code> in a terminal.</p>')

        client_cards = []
        for client in portal.clients():
            client_id = client["client_id"]
            name = client["client_name"] or "Unidentified MCP client"
            revoked = client["revoked_at"] is not None
            blocked = bool(client["blocked"])
            state = "Permanently revoked" if revoked else "Temporarily blocked" if blocked else "Active"
            state_tone = "danger" if revoked else "warn" if blocked else "ok"
            controls = ""
            if revoked:
                controls = (form("/portal/revoke", csrf, client_id, "Retry grant cleanup", "RETRY")
                            if client["active_grants"] else
                            '<p class="small">All tracked grants ended. Revocation tombstone retained to prevent stale tokens from being accepted.</p>')
            elif blocked:
                controls = form("/portal/unblock", csrf, client_id, "Restore temporary access", "UNBLOCK")
                controls += '<details><summary>Permanent revocation</summary>'
                controls += form("/portal/revoke", csrf, client_id, "Permanently revoke", "REVOKE")
                controls += '</details>'
            else:
                controls = grant_form(client, csrf)
                controls += '<details><summary>Block or revoke client</summary>'
                controls += form("/portal/block", csrf, client_id, "Temporarily block", "BLOCK")
                controls += form("/portal/revoke", csrf, client_id, "Permanently revoke", "REVOKE")
                controls += '</details>'
            client_cards.append(
                '<div class="card"><div class="row"><h2>' + escape(name) + '</h2>'
                + pill(state, state_tone) + '</div><code>' + escape(client_id) + '</code>'
                + '<p class="small">Active grants: ' + str(client["active_grants"]) + ' · Last seen: '
                + time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(client["last_seen"])) + '</p>'
                + controls + '</div>'
            )

        with store.connection() as conn:
            rows = conn.execute(
                "SELECT id,job_kind,expires_at FROM approvals WHERE status='pending' "
                "AND expires_at>? ORDER BY created_at DESC LIMIT 50", (time.time(),)
            ).fetchall()
            active_jobs = conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE status IN ('pending', 'running')"
            ).fetchone()[0]
        approvals = "".join(
            f'<div class="row"><div><strong>{escape(row["job_kind"])}</strong>'
            f'<div class="small">Expires {screens.when(row["expires_at"])}</div></div>'
            f'<a class="pill pill-warn" href="/portal/approval/{escape(row["id"])}">Review request</a></div>'
            for row in rows
        )
        permission_pills = (
            '<div class="pill-list">'
            + "".join(pill(escape(capability), "info") for capability in sorted(capabilities))
            + "</div>"
        ) if capabilities else ""
        active_sessions = portal.active_sessions(owner)
        events = portal.audit_events(25)
        audit_rows = "".join(
            '<div class="row"><div><strong>' + escape(event["event"]) + '</strong> · <code>'
            + escape(event["target"][:120]) + '</code></div><span class="small">'
            + time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(event["occurred_at"])) + '</span></div>'
            for event in events
        )
        overview_stats = (
            '<div class="stats-grid">'
            + stat_card("Channels", len(connected))
            + stat_card("Pending Approvals", len(rows))
            + stat_card("Active Jobs", active_jobs)
            + stat_card("Owner Sessions", len(active_sessions))
            + "</div>"
        )
        return html("Workspace", '<div class="hero"><div class="eyebrow">Authenticated owner</div>'
                    '<h1>Your creator workspace.</h1><p>'
                    + ("Review approvals and manage your channels." if local else
                       "Manage connected channels, AI client privileges and approvals.") + '</p>'
                    + permission_pills + '</div>'
                    + overview_stats
                    + '<section class="panel"><h2>Connected YouTube channels</h2>'
                    + ("".join(channel_rows) or '<p>No channels connected yet.</p>') + channel_connect_form
                    + '</section><section class="panel"><h2>Pending approvals</h2>'
                    + (approvals or '<p>No pending requests.</p>') + '</section>'
                    + ("" if local else '<section class="panel"><h2>AI client access</h2><p>Permanent revocation ends downstream FastMCP grants, '
                    'removes dynamic client registration and requires the client to authorize again. It deliberately '
                    'does not revoke the shared Google app grant, which could disrupt other AI clients using the same OAuth application. '
                    'Temporary blocking can be reversed.</p>' + ("".join(client_cards) or '<p>No registered clients yet.</p>')
                    + '</section>') + '<section class="panel"><h2>Browser sessions</h2><p>'
                    + str(len(active_sessions)) + ' active owner sessions. Sessions expire after 30 minutes.</p>'
                    + '<details><summary>Revoke all browser sessions</summary>'
                    + '<form method="post" action="/portal/sessions/revoke">' + hidden("csrf", csrf)
                    + '<label>Type REVOKE to sign out every browser session<input name="confirm" required></label>'
                    + '<button class="danger" type="submit">Revoke all browser sessions</button></form></details></section>'
                    + '<section class="panel"><h2>Security activity</h2>'
                    + (audit_rows or '<p>No administrative activity recorded.</p>') + '</section>'
                    + '<form method="post" action="/portal/logout">' + hidden("csrf", csrf)
                    + '<button class="secondary" type="submit">Sign out this browser</button></form>')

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
        if not active:
            controls = "<p>No longer pending.</p>"
        elif local:
            # Asked again here, so nothing driving a signed-in browser can approve for the owner.
            controls = ('<form method="post" action="/portal/approve">' + hidden("csrf", current["csrf"])
                        + hidden("target", result["approval_id"]) + '<label>Owner passphrase<input type="password" '
                        'name="confirm" required autocomplete="off"></label>'
                        '<button type="submit">Approve exact operation</button></form>')
        else:
            controls = form("/portal/approve", current["csrf"], result["approval_id"],
                            "Approve exact operation", "APPROVE")
        return html("Review operation", '<section class="panel"><div class="eyebrow">Owner approval</div>'
                    f'<h1>{escape(result["kind"])}</h1><p>Review the exact immutable payload. '
                    'This may change your YouTube channel.</p><pre>' + payload + '</pre>' + controls
                    + '<a href="/portal">Back to workspace</a></section>')

    def number(request, name, default, limit):
        value = int(request.query_params.get(name, default))
        if not 1 <= value <= limit:
            raise ValueError("Out of range")
        return value

    def add_screen(path, title, render):
        async def show(request):
            current = session(request)
            if not current:
                return signin()
            try:
                return html(title, await run_in_threadpool(render, request, current["csrf"]))
            except ValueError:
                return html("Not found", '<section class="panel"><h1>Page not found.</h1>'
                            '<a href="/portal">Back to workspace</a></section>', 404)
        mcp.custom_route(path, methods=["GET"])(show)

    add_screen("/portal/jobs", "Jobs", lambda request, csrf: screens.jobs(
        store, request.query_params.get("status", ""), number(request, "page", 1, 10_000)))
    add_screen("/portal/jobs/{job_id}", "Job", lambda request, csrf: screens.job(
        store, request.path_params["job_id"], csrf))
    add_screen("/portal/media", "Media", lambda request, csrf: screens.media(
        library, number(request, "days", 30, 3650), number(request, "page", 1, 10_000), csrf))
    add_screen("/portal/keys", "Keys", lambda request, csrf: screens.keys(csrf))

    def prune(target):
        days = int(target.split(":")[0])
        rows, leftovers, token = screens.cleanup_plan(library, days)
        if not hmac.compare_digest(token.encode(), target.encode()):
            raise ValueError("CLEANUP_LIST_CHANGED")
        library.prune(rows, leftovers)

    async def action(request, operation):
        current = session(request)
        back = RETURN_TO.get(operation.split("_")[0], "/portal")
        try:
            multi = {"capability"} if operation == "grants" else set()
            allowed = {"csrf"}
            if operation not in ("logout", "sessions"):
                allowed.update({"target", "confirm"})
            elif operation == "sessions":
                allowed.add("confirm")
            if operation == "grants":
                allowed.add("capability")
            if operation == "key_set":
                allowed = {"csrf", "target", "value"}
            fields = await read_owner_form(request, current, allowed, multi)
            if operation == "logout":
                portal.logout(request.cookies.get(session_key, ""))
                response = RedirectResponse("/portal", 303, headers={"Cache-Control": "no-store"})
                clear_cookie(response, session_key, secure=not local)
                return response
            if operation == "sessions":
                if fields.get("confirm", [""])[0] != "REVOKE":
                    raise ValueError("Confirmation required")
                portal.revoke_sessions(owner)
                response = RedirectResponse("/portal", 303, headers={"Cache-Control": "no-store"})
                clear_cookie(response, session_key, secure=not local)
                return response
            target = fields["target"][0]
            if operation == "approve":
                if local:
                    await require_passphrase(fields.get("confirm", [""])[0])
                elif fields.get("confirm", [""])[0] != "APPROVE":
                    raise ValueError("Confirmation required")
                Approvals(store).approve(target, actor="browser_owner")
            elif operation == "grants":
                if fields.get("confirm", [""])[0] != "GRANTS":
                    raise ValueError("Confirmation required")
                portal.set_grants(target, frozenset(fields.get("capability", [])), capabilities)
            elif operation == "block":
                if fields.get("confirm", [""])[0] != "BLOCK":
                    raise ValueError("Confirmation required")
                portal.block(target)
            elif operation == "unblock":
                if fields.get("confirm", [""])[0] != "UNBLOCK":
                    raise ValueError("Confirmation required")
                portal.unblock(target)
            elif operation == "revoke":
                if fields.get("confirm", [""])[0] not in ("REVOKE", "RETRY"):
                    raise ValueError("Confirmation required")
                if auth_provider is None:
                    raise ValueError("OAuth revocation is unavailable")
                result = await auth_provider.revoke_registered_client(target)
                if (result["registration_cleanup_failed"] or result["local_grant_cleanup_failures"]):
                    return html("Client revoked with warnings", '<section class="panel"><h1>Client access revoked locally.</h1>'
                                '<p>Local authorization is denied. Some local token-store cleanup did not complete. '
                                'Review the server logs before reconnecting this client.</p>'
                                '<a href="/portal">Back to workspace</a></section>')
            elif operation == "channel_default":
                if fields.get("confirm", [""])[0] != "DEFAULT":
                    raise ValueError("Confirmation required")
                Channels(store).set_default(target)
                portal.audit_event("channel_default_changed", target)
            elif operation == "channel_disconnect":
                if fields.get("confirm", [""])[0] != "DISCONNECT":
                    raise ValueError("Confirmation required")
                result = await run_in_threadpool(disconnect_channel, store, target)
                portal.audit_event("channel_disconnected", target)
                if not result["credential_removed"] or result["google_revoked"] is False:
                    warning = ("The channel is detached locally. "
                               + ("The OS keyring did not confirm credential deletion. " if not result["credential_removed"] else "")
                               + ("Google did not confirm provider-token revocation; review the Google account's third-party access." if result["google_revoked"] is False else ""))
                    return html("Channel detached with a warning", '<section class="panel"><h1>Channel detached.</h1><p>'
                                + escape(warning) + '</p><a href="/portal">Back to workspace</a></section>')
            elif operation.startswith("job_"):
                verb = operation.removeprefix("job_")
                if fields.get("confirm", [""])[0] != verb.upper():
                    raise ValueError("Confirmation required")
                control_workflow(store, target, verb)
                portal.audit_event("publishing_" + verb, target)
                back = "/portal/jobs/" + target
            elif operation == "media_remove":
                if fields.get("confirm", [""])[0] != "REMOVE":
                    raise ValueError("Confirmation required")
                await run_in_threadpool(library.remove, target)
                portal.audit_event("media_removed", target)
            elif operation == "media_prune":
                if fields.get("confirm", [""])[0] != "PRUNE":
                    raise ValueError("Confirmation required")
                await run_in_threadpool(prune, target)
                portal.audit_event("media_cleaned_up", target.split(":")[0] + " days")
            elif operation == "key_set":
                await run_in_threadpool(screens.change_key, target, fields.get("value", [""])[0])
                portal.audit_event("key_saved", target)
            elif operation == "key_remove":
                if fields.get("confirm", [""])[0] != "REMOVE":
                    raise ValueError("Confirmation required")
                await run_in_threadpool(screens.change_key, target, None)
                portal.audit_event("key_removed", target)
            else:
                raise ValueError("Unsupported owner action")
        except PermissionError:
            return html("Forbidden", '<section class="panel"><h1>Owner authorization required.</h1><a href="/portal">Sign in</a></section>', 403)
        except (ValueError, KeyError, UnicodeError) as exc:
            reason = REASONS.get(str(exc), "The request may have expired, the item may no longer be available, "
                                 "or confirmation failed.")
            return html("Not completed", '<section class="panel"><h1>Action not completed.</h1><p>' + reason
                        + '</p><a href="' + back + '">Go back</a></section>', 400)
        except Exception:
            logger.exception("Owner portal action failed")
            return html("Action needs attention", '<section class="panel"><h1>Action needs attention.</h1>'
                        '<p>Local controls remain in effect where applicable. Check the server logs for the '
                        'redacted operational failure and review the workspace state.</p>'
                        '<a href="/portal">Return to workspace</a></section>', 500)
        return RedirectResponse(back, 303, headers={"Cache-Control": "no-store"})

    for route, operation in (
        ("/portal/approve", "approve"), ("/portal/block", "block"),
        ("/portal/unblock", "unblock"), ("/portal/revoke", "revoke"),
        ("/portal/grants", "grants"),
        ("/portal/channel-default", "channel_default"),
        ("/portal/channel-disconnect", "channel_disconnect"),
        ("/portal/sessions/revoke", "sessions"), ("/portal/logout", "logout"),
        ("/portal/jobs/pause", "job_pause"), ("/portal/jobs/resume", "job_resume"),
        ("/portal/jobs/cancel", "job_cancel"), ("/portal/jobs/retry", "job_retry"),
        ("/portal/media/remove", "media_remove"), ("/portal/media/prune", "media_prune"),
        ("/portal/keys/set", "key_set"), ("/portal/keys/remove", "key_remove"),
    ):
        if local and operation in ("block", "unblock", "revoke", "grants"):
            continue

        async def handler(request, op=operation):
            return await action(request, op)
        mcp.custom_route(route, methods=["POST"])(handler)
