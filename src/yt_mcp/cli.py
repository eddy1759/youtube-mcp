"""User-operated authentication commands; never exposed as MCP tools."""
import argparse
import hashlib
import hmac
import json
import os
import sys
from getpass import getpass
from pathlib import Path

from yt_mcp.approvals import Approvals
from yt_mcp.assets import Assets
from yt_mcp.auth import connect_channel, os_keyring
from yt_mcp.channels import Channels
from yt_mcp.config import Settings
from yt_mcp.db.store import Store
from yt_mcp.downloads import import_url
from yt_mcp.keywords import SERVICE
from yt_mcp.publish_controls import control_workflow
from yt_mcp.publish_steps import workflow_progress
from yt_mcp.remote_identity import identify_owner
from yt_mcp.tracking import list_watch, unwatch, watch
from yt_mcp.transcription import KEY_SERVICE


def passphrase_hash(value, salt):
    return hashlib.scrypt(value.encode(), salt=salt, n=2**14, r=8, p=1)


def saved_passphrase(store):
    with store.connection() as conn:
        return conn.execute("SELECT salt,hash FROM owner_passphrase").fetchone()


def passphrase_matches(store, value):
    row = saved_passphrase(store)
    return row is not None and hmac.compare_digest(passphrase_hash(value, row["salt"]), row["hash"])


def check_passphrase(parser, store):
    if saved_passphrase(store) and not passphrase_matches(store, getpass("Owner passphrase: ")):
        parser.exit(1, "Wrong passphrase\n")


def confirm(parser, store, word, prompt):
    # A program can fake a terminal, but cannot answer the optional owner passphrase.
    # shortcut: code running as this OS user can still edit the database; use a separate account.
    if not sys.stdin.isatty():
        parser.exit(1, "Owner confirmation requires an interactive terminal\n")
    if input(prompt) != word:
        parser.exit(1, "Not confirmed\n")
    check_passphrase(parser, store)


def main() -> None:
    parser = argparse.ArgumentParser(description="YouTube MCP administration")
    groups = parser.add_subparsers(dest="group", required=True)
    auth = groups.add_parser("auth")
    actions = auth.add_subparsers(dest="action", required=True)
    for action in ("add", "reconnect"):
        add = actions.add_parser(action)
        add.add_argument("--alias", required=True)
        add.add_argument("--client-secrets", type=Path, required=True)
        add.add_argument("--upload", action="store_true")
        add.add_argument("--analytics", action="store_true")
        add.add_argument("--manage", action="store_true")
        add.add_argument("--monetary", action="store_true")
    actions.add_parser("list")
    default = actions.add_parser("default")
    default.add_argument("alias")
    assets = groups.add_parser("assets")
    asset_actions = assets.add_subparsers(dest="action", required=True)
    register = asset_actions.add_parser("add")
    register.add_argument("path", type=Path)
    asset_actions.add_parser("list")
    asset_actions.add_parser("remove").add_argument("asset_id")
    asset_actions.add_parser("prune").add_argument("--older-than-days", type=int, required=True)
    download = asset_actions.add_parser("import-url")
    download.add_argument("url")
    download.add_argument("--extension", required=True)
    approvals = groups.add_parser("approvals")
    approval_actions = approvals.add_subparsers(dest="action", required=True)
    for action in ("inspect", "approve"):
        command = approval_actions.add_parser(action)
        command.add_argument("approval_id")
    approval_actions.add_parser("set-passphrase")
    transcription = groups.add_parser("transcription")
    trans_actions = transcription.add_subparsers(dest="action", required=True)
    trans_actions.add_parser("set-key")
    trans_actions.add_parser("cleanup-list")
    publishing = groups.add_parser("publishing")
    pub_actions = publishing.add_subparsers(dest="action", required=True)
    for action in ("status", "pause", "resume", "cancel", "retry"):
        command = pub_actions.add_parser(action)
        command.add_argument("job_id")
    keywords = groups.add_parser("keywords")
    keywords.add_argument("action", choices=("set-key", "remove-key"))
    tracking = groups.add_parser("competitors")
    track_actions = tracking.add_subparsers(dest="action", required=True)
    for action in ("watch", "unwatch", "list"):
        command = track_actions.add_parser(action)
        command.add_argument("--channel")
        if action != "list":
            command.add_argument("target_id")
        if action == "watch":
            command.add_argument("--retention-days", type=int, default=30)
    remote = groups.add_parser("remote")
    remote.add_argument("action", choices=("identify-owner",))
    remote.add_argument("--client-secrets", type=Path, required=True)
    ui = groups.add_parser("ui", help="open the owner screens on this computer")
    ui.add_argument("--port", type=int, default=8765)
    ui.add_argument("--no-browser", action="store_true", help="print the local URL without launching a browser")
    doctor = groups.add_parser("doctor", help="check environment, database, media tools and vault readiness")
    doctor.add_argument("--json", action="store_true", dest="as_json", help="print JSON diagnostics")
    args = parser.parse_args()
    settings = Settings.from_env()
    settings.prepare()
    store = Store(settings.database_path)
    store.initialize()
    registry = Channels(store)
    if args.group == "doctor":
        from yt_mcp.doctor import format_doctor_report, run_doctor

        report = run_doctor(settings, store)
        print(json.dumps(report, indent=2) if args.as_json else format_doctor_report(report))
        if not report["ok"]:
            sys.exit(1)
        return
    if args.group == "ui":
        from yt_mcp.local_ui import serve

        if not saved_passphrase(store):
            parser.exit(1, "Choose an owner passphrase first: uv run yt-mcp approvals set-passphrase\n")
        serve(
            store,
            settings.workspace,
            args.port,
            lambda value: passphrase_matches(store, value),
            open_browser=not args.no_browser,
        )
        return
    if args.group == "remote":
        result = identify_owner(args.client_secrets)
    elif args.group == "keywords":
        vault = os_keyring()
        if args.action == "set-key":
            key = getpass("Keyword Tool API key: ").strip()
            if not key:
                parser.error("API key is required")
            vault.set_password(SERVICE, "api-key", key)
        elif vault.get_password(SERVICE, "api-key"):
            vault.delete_password(SERVICE, "api-key")
        result = {"status": "configured" if args.action == "set-key" else "removed"}
    elif args.group == "competitors":
        owner = registry.resolve(args.channel)
        if args.action == "watch":
            result = watch(store, owner, args.target_id, args.retention_days)
        elif args.action == "unwatch":
            result = unwatch(store, owner, args.target_id)
        else:
            result = list_watch(store, owner)
    elif args.group == "publishing":
        result = workflow_progress(store, args.job_id)
        if args.action != "status":
            print(json.dumps(result, indent=2))
            confirm(parser, store, args.action.upper(), f"Type {args.action.upper()} to confirm: ")
            result = control_workflow(store, args.job_id, args.action)
    elif args.group == "transcription":
        if args.action == "set-key":
            key = getpass("Gemini API key: ").strip()
            if not key:
                parser.error("API key is required")
            os_keyring().set_password(KEY_SERVICE, "api-key", key)
            result = {"status": "configured"}
        else:
            with store.connection() as conn:
                result = [dict(row) for row in conn.execute("SELECT * FROM transcription_cleanup")]
    elif args.group == "approvals":
        manager = Approvals(store)
        if args.action == "set-passphrase":
            confirm(parser, store, "SET", "Type SET to choose a new owner passphrase: ")
            value = getpass("New passphrase (at least 8 characters): ")
            if len(value) < 8 or getpass("Repeat it: ") != value:
                parser.exit(1, "Too short or not the same; nothing changed\n")
            salt = os.urandom(16)
            with store.transaction() as conn:
                conn.execute("INSERT OR REPLACE INTO owner_passphrase VALUES (1,?,?)",
                             (salt, passphrase_hash(value, salt)))
            result = {"status": "configured"}
        else:
            result = manager.inspect(args.approval_id)
        if args.action == "approve" and result["status"] == "pending":
            print(json.dumps(result, indent=2))
            confirm(parser, store, "APPROVE", "Type APPROVE to authorize exactly this operation: ")
            result = {"job_id": manager.approve(args.approval_id)}
    elif args.group == "assets":
        library = Assets(store, settings.workspace)
        if args.action == "add":
            result = library.register(args.path)
        elif args.action == "import-url":
            confirm(parser, store, "IMPORT", "Type IMPORT to confirm you have rights to this media: ")
            result = import_url(library, args.url, args.extension)
        elif args.action == "remove":
            print(json.dumps(library.get(args.asset_id), indent=2))
            confirm(parser, store, "REMOVE", "Type REMOVE to permanently delete this file: ")
            result = library.remove(args.asset_id)
        elif args.action == "prune":
            rows, leftovers = library.unused(args.older_than_days)
            print(json.dumps({"assets": rows, "leftovers": [path.name for path in leftovers]}, indent=2))
            confirm(parser, store, "PRUNE", "Type PRUNE to permanently delete everything listed: ")
            result = library.prune(rows, leftovers)
        else:
            result = library.list()
    elif args.action in ("add", "reconnect"):
        result = connect_channel(store, args.alias, args.client_secrets,
                                 upload=args.upload, analytics=args.analytics, manage=args.manage,
                                 monetary=args.monetary,
                                 reconnect=args.action == "reconnect")
    elif args.action == "default":
        registry.set_default(args.alias)
        result = registry.resolve(args.alias)
    else:
        result = registry.list()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
