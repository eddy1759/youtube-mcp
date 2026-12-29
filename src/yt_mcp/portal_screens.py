"""Owner screens for jobs, media files and provider keys. Every value is escaped here."""
import hashlib
import json
import time
from html import escape

from keyring.errors import KeyringError

from yt_mcp.auth import os_keyring
from yt_mcp.channels import Channels
from yt_mcp.keywords import SERVICE as KEYWORD_SERVICE
from yt_mcp.portal_ui import form, hidden, pill, stat_card
from yt_mcp.publish_steps import workflow_progress
from yt_mcp.quota import QuotaManager
from yt_mcp.transcription import KEY_SERVICE as GEMINI_SERVICE

PAGE = 25
KEYS = {"gemini": ("Gemini", GEMINI_SERVICE, "Transcribes media you have approved for transcription."),
        "keyword": ("Keyword Tool", KEYWORD_SERVICE, "Adds paid search volume data to keyword research.")}
STATUSES = ("pending", "running", "completed", "failed", "reconciliation_required")
CONTROLS = {"pending": ("pause", "cancel"), "paused": ("resume", "cancel"),
            "failed": ("retry",), "reconciliation_required": ("retry",)}
TONES = {
    "completed": "ok",
    "done": "ok",
    "saved": "ok",
    "active": "ok",
    "connected": "ok",
    "running": "info",
    "in_flight": "info",
    "pending": "warn",
    "paused": "warn",
    "reconciliation_required": "warn",
    "failed": "danger",
    "blocked": "danger",
    "revoked": "danger",
    "cancelled": "neutral",
}


def tone_for(value):
    return TONES.get(str(value).lower(), "neutral")


def when(value):
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(value))


def words(value):
    value = "needs checking" if value == "reconciliation_required" else value
    return escape(value.replace("_", " ").capitalize())


def size(value):
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024


def heading(title, text):
    return f'<div class="hero"><div class="eyebrow">Operations</div><h1>{escape(title)}</h1><p>{escape(text)}</p></div>'


def pager(path, number, more):
    links = ""
    if number > 1:
        links += f'<a class="pill pill-neutral" href="{path}page={number - 1}">Newer</a>'
    if more:
        links += f'<a class="pill pill-neutral" href="{path}page={number + 1}">Older</a>'
    return f'<nav class="pager" aria-label="Pages">{links}</nav>' if links else ""


def quota_panel(store):
    cards = ""
    for project in sorted({channel["project_id"] for channel in Channels(store).list()}):
        snapshot = QuotaManager(store, project).snapshot()
        for bucket, row in snapshot["buckets"].items():
            state = "Used up for today" if row["blocked"] else f'{row["remaining"]:,} left'
            badge = pill("Blocked", "danger") if row["blocked"] else pill(state, "ok")
            cards += (
                f'<div class="card"><div class="row"><h3>{words(bucket)}</h3>{badge}</div>'
                f'<p>{row["reserved"]:,} of {row["limit"]:,} used</p>'
                f'<progress max="{max(row["limit"], 1)}" '
                f'value="{row["limit"] if row["blocked"] else row["reserved"]}" '
                f'aria-label="{words(bucket)} quota used"></progress>'
                f'<p class="small">Project: <code>{escape(project)}</code></p></div>'
            )
    if not cards:
        return ""
    return (
        '<section class="panel"><h2>YouTube quota today</h2>'
        "<p>Estimated by this server. Uploads wait for the reset at midnight Pacific time when it runs out.</p>"
        f'<div class="grid">{cards}</div></section>'
    )


def jobs(store, status, number):
    if status and status not in STATUSES:
        raise ValueError("Unknown job status")
    with store.connection() as conn:
        counts = dict(conn.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
        rows = conn.execute(
            "SELECT j.id,j.kind,j.status,j.error_code,j.updated_at,c.state FROM jobs j"
            " LEFT JOIN publish_controls c ON c.job_id=j.id WHERE ?='' OR j.status=?"
            " ORDER BY j.created_at DESC,j.id LIMIT ? OFFSET ?",
            (status, status, PAGE + 1, (number - 1) * PAGE)).fetchall()
    summary = (
        '<div class="stats-grid">'
        + stat_card("Pending", counts.get("pending", 0))
        + stat_card("Running", counts.get("running", 0))
        + stat_card("Completed", counts.get("completed", 0))
        + stat_card("Attention", counts.get("failed", 0) + counts.get("reconciliation_required", 0))
        + "</div>"
    )
    filters = "".join(
        f'<a class="pill pill-{tone_for(value) if value else "neutral"}" '
        f'href="/portal/jobs{"?status=" + value if value else ""}"'
        f'{" aria-current=" + chr(34) + "true" + chr(34) if value == status else ""}>'
        f'{words(value or "all")}</a>' for value in ("", *STATUSES))
    listing = "".join(
        f'<div class="row"><div><a href="/portal/jobs/{escape(row["id"])}"><strong>{words(row["kind"])}</strong></a>'
        f'<div class="small">Updated {when(row["updated_at"])}'
        + (f' · <code>{escape(row["error_code"])}</code>' if row["error_code"] else "")
        + f'</div></div>{pill(words(row["state"] or row["status"]), tone_for(row["state"] or row["status"]))}</div>'
        for row in rows[:PAGE])
    return (
        heading("Jobs", "Follow uploads, renders and other background work.")
        + summary
        + quota_panel(store)
        + f'<section class="panel"><h2>Background jobs</h2><nav class="filter-bar" aria-label="Filter jobs">{filters}</nav>'
        + (listing or "<p>No jobs here yet.</p>")
        + pager(f"/portal/jobs?status={status}&amp;", number, len(rows) > PAGE) + "</section>"
    )


def job(store, job_id, csrf):
    with store.connection() as conn:
        row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        raise ValueError("JOB_NOT_FOUND")
    status, details, controls = row["status"], "", ""
    payload = json.loads(row["payload_json"])
    if row["kind"] == "publish_workflow":
        progress = workflow_progress(store, job_id)
        status, upload = progress["status"], progress["upload"]
        if upload:
            details += (
                f'<div class="row"><span>Upload ({size(upload["confirmed_bytes"])} confirmed)</span>'
                f'{pill(words(upload["state"]), tone_for(upload["state"]))}</div>'
            )
        details += "".join(
            f'<div class="row"><span>{words(step["step"])}</span>'
            f'{pill(words(step["state"]), tone_for(step["state"]))}</div>'
            for step in progress["steps"]
        )
        details = "<h2>Progress</h2>" + (details or "<p>Nothing has been sent to YouTube yet.</p>")
        unsure = (upload and upload["state"] == "initiating") or any(
            step["state"] == "in_flight" for step in progress["steps"])
        if unsure and "retry" in CONTROLS.get(status, ()):
            controls = (
                '<div class="banner banner-warn">YouTube may already have accepted the last change, '
                "so retrying could repeat it. Check the video in YouTube Studio first.</div>"
            )
        else:
            controls = "".join(form(f"/portal/jobs/{action}", csrf, job_id, f"{action.capitalize()} publishing",
                                    action.upper()) for action in CONTROLS.get(status, ()))
    error = (
        f'<div class="banner banner-danger" role="status">Error: <code>{escape(row["error_code"])}</code></div>'
        if row["error_code"] else ""
    )
    result = (f'<h2>Result</h2><pre tabindex="0">{escape(pretty(json.loads(row["result_json"])))}</pre>'
              if row["result_json"] else "")
    return (
        f'<section class="panel"><div class="eyebrow">Job</div><h1>{words(row["kind"])}</h1>'
        f'<p>{pill(words(status), tone_for(status))} · Started {when(row["created_at"])} · '
        f'Updated {when(row["updated_at"])} · Attempts: {row["attempts"]}</p>'
        + error + details + controls + result
        + f'<h2>Request</h2><pre tabindex="0">{escape(pretty(payload))}</pre>'
        '<a href="/portal/jobs">Back to jobs</a></section>'
    )


def pretty(value):
    return json.dumps(value, ensure_ascii=False, indent=2)


def cleanup_plan(library, days):
    """The confirmation carries this token, so only files the owner saw listed can be deleted."""
    rows, leftovers = library.unused(days)
    names = sorted([row["filename"] for row in rows] + [path.name for path in leftovers])
    return rows, leftovers, f"{days}:{hashlib.sha256(json.dumps(names).encode()).hexdigest()}"


def media(library, days, number, csrf):
    rows = library.list(PAGE + 1, (number - 1) * PAGE)
    listing, used = "", library.in_use()
    for row in rows[:PAGE]:
        control = (pill("In use", "info") if row["id"] in used else
                   "<details><summary>Remove</summary>"
                   + form("/portal/media/remove", csrf, row["id"], "Delete this file", "REMOVE") + "</details>")
        listing += (f'<div class="row"><div><code>{escape(row["filename"])}</code>'
                    f'<div class="small">{size(row["size_bytes"])} · Added {when(row["created_at"])}</div></div>'
                    f'{control}</div>')
    old, leftovers, token = cleanup_plan(library, days)
    names = "".join(f"<li><code>{escape(name)}</code></li>" for name in
                    [row["filename"] for row in old] + [path.name for path in leftovers])
    cleanup = (f'<p>{len(old)} unused files ({size(sum(row["size_bytes"] for row in old))}) and {len(leftovers)} '
               f'leftovers from interrupted renders.</p><details><summary>Show what will be deleted</summary>'
               f'<ul>{names}</ul></details>'
               + form("/portal/media/prune", csrf, token, "Delete everything listed", "PRUNE")
               if names else "<p>Nothing to clean up.</p>")
    return (heading("Media", "Files this server can render and upload. Deleting one cannot be undone.")
            + '<section class="panel"><h2>Files</h2>' + (listing or "<p>No media files yet.</p>")
            + pager(f"/portal/media?days={days}&amp;", number, len(rows) > PAGE)
            + '<p class="small">To add a file, run <code>uv run yt-mcp assets add PATH</code> on this computer.</p>'
            '</section><section class="panel"><h2>Clean up</h2><form method="get" action="/portal/media">'
            '<label>Find unused files older than this many days'
            f'<input type="number" name="days" min="1" max="3650" value="{days}" required></label>'
            '<button class="secondary" type="submit">Check</button></form>' + cleanup + "</section>")


def keys(csrf):
    cards = ""
    for target, (name, service, purpose) in KEYS.items():
        try:
            saved = bool(os_keyring().get_password(service, "api-key"))
        except (RuntimeError, KeyringError):
            cards += (
                f'<section class="panel"><h2>{name}</h2>'
                '<div class="banner banner-warn" role="status">This computer\'s credential vault '
                "is unavailable, so the key cannot be read or changed here.</div></section>"
            )
            continue
        badge = pill("Saved", "ok") if saved else pill("Not set", "neutral")
        cards += (f'<section class="panel"><div class="row"><h2>{name}</h2>{badge}</div><p>{purpose}</p>'
                  '<form method="post" action="/portal/keys/set">' + hidden("csrf", csrf) + hidden("target", target)
                  + f'<label>{"Replace the" if saved else "New"} {name} API key<input type="password" name="value" '
                  'required maxlength="512" autocomplete="off"></label>'
                  '<button class="secondary" type="submit">Save key</button></form>'
                  + ("<details><summary>Remove key</summary>"
                     + form("/portal/keys/remove", csrf, target, "Remove key", "REMOVE") + "</details>"
                     if saved else "") + "</section>")
    return (heading("Keys", "Optional services. Keys are saved in this computer's credential vault and never "
                    "shown again.") + cards)


def change_key(target, value):
    """Save a key, or remove it when value is None."""
    if target not in KEYS:
        raise ValueError("Unknown key")
    service = KEYS[target][1]
    vault = os_keyring()
    if value is None:
        if vault.get_password(service, "api-key"):
            vault.delete_password(service, "api-key")
        return
    value = value.strip()
    if not value or len(value) > 512 or not value.isascii() or not value.isprintable() or " " in value:
        raise ValueError("INVALID_API_KEY")
    vault.set_password(service, "api-key", value)
