"""MCP entrypoint. HTTP deliberately remains disabled until authorization is ready."""
import argparse
import logging
import sys
from collections.abc import Sequence

from fastmcp import FastMCP

from yt_mcp import __version__


def create_server() -> FastMCP:
    mcp = FastMCP("YouTube MCP")

    @mcp.tool(
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }
    )
    def yt_health() -> dict[str, str]:
        """Return the local MCP version and process health without exposing secrets."""
        return {"status": "ok", "version": __version__, "mode": "local"}

    return mcp


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="YouTube MCP server")
    parser.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args(argv)
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    if args.transport != "stdio":
        parser.error("HTTP is disabled until Phase 5 OAuth and remote permissions are implemented")
    create_server().run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
