"""User-operated authentication commands; never exposed as MCP tools."""
import argparse
import json
from pathlib import Path

from yt_mcp.auth import connect_channel
from yt_mcp.channels import Channels
from yt_mcp.config import Settings
from yt_mcp.db.store import Store


def main() -> None:
    parser = argparse.ArgumentParser(description="YouTube MCP administration")
    groups = parser.add_subparsers(dest="group", required=True)
    auth = groups.add_parser("auth")
    actions = auth.add_subparsers(dest="action", required=True)
    add = actions.add_parser("add")
    add.add_argument("--alias", required=True)
    add.add_argument("--client-secrets", type=Path, required=True)
    actions.add_parser("list")
    default = actions.add_parser("default")
    default.add_argument("alias")
    args = parser.parse_args()
    settings = Settings.from_env()
    settings.prepare()
    store = Store(settings.database_path)
    store.initialize()
    registry = Channels(store)
    if args.action == "add":
        result = connect_channel(store, args.alias, args.client_secrets)
    elif args.action == "default":
        registry.set_default(args.alias)
        result = registry.resolve(args.alias)
    else:
        result = registry.list()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
