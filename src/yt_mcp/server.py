"""MCP entrypoint. HTTP deliberately remains disabled until authorization is ready."""
import argparse
import logging
import sys
from collections.abc import Sequence

from fastmcp import FastMCP

from yt_mcp import __version__
from yt_mcp.config import Settings
from yt_mcp.db.store import Store


def create_server(settings: Settings | None = None) -> FastMCP:
    settings = settings or Settings.from_env()
    settings.prepare()
    store = Store(settings.database_path)
    store.initialize()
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

    @mcp.tool(
        annotations={
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }
    )
    def yt_queue_diagnostics(idempotency_key: str) -> dict[str, str]:
        """Enqueue a harmless diagnostic job to verify the independent local worker."""
        if not 1 <= len(idempotency_key) <= 128:
            raise ValueError("Idempotency key must contain 1–128 characters")
        job_id = store.enqueue("diagnostics", idempotency_key, {})
        return {"job_id": job_id, "status": store.get(job_id)["status"]}

    @mcp.tool(
        annotations={
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        }
    )
    def yt_get_job(job_id: str) -> dict:
        """Read the safe status of a persistent job by its ID."""
        job = store.get(job_id)
        if job is None:
            raise ValueError("JOB_NOT_FOUND")
        return job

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
