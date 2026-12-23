"""Independent worker with renewable claims and conservative recovery."""
import argparse
import logging
import re
import signal
import sys
import threading
import time
import uuid
from collections.abc import Callable

from yt_mcp.assets import Assets
from yt_mcp.auth import ANALYTICS_SCOPE
from yt_mcp.branding import execute_branding
from yt_mcp.branding_assets import execute_branding_asset
from yt_mcp.community import execute_comment, execute_playlist
from yt_mcp.config import Settings
from yt_mcp.db.store import RENDER_KINDS, Claim, Store
from yt_mcp.media import media_handler
from yt_mcp.media_writes import execute_media_write
from yt_mcp.mutations import approved_handler
from yt_mcp.narration import narration_handler
from yt_mcp.production import production_handler
from yt_mcp.publish_workflow import workflow_handler
from yt_mcp.publishing import DeferredJob, upload_handler
from yt_mcp.reporting import execute_reporting
from yt_mcp.shorts import short_handler
from yt_mcp.storyboard import storyboard_handler
from yt_mcp.tracking import schedule_daily, tracking_handler
from yt_mcp.transcription import transcription_handler
from yt_mcp.upload import ReconciliationRequired
from yt_mcp.video_writes import execute_video

logger = logging.getLogger(__name__)
Handler = Callable[[Claim, threading.Event], dict]
SAFE_CODE = re.compile(r"[A-Z]+(?:_[A-Z0-9]+)+")


def diagnostics(claim: Claim, cancelled: threading.Event) -> dict:
    """Side-effect-free smoke test for the worker lifecycle."""
    if cancelled.is_set():
        raise RuntimeError("Lease lost")
    return {"status": "ok", "job_id": claim.id}


class Worker:
    def __init__(self, store: Store, handlers: dict[str, Handler], lease_seconds: int = 60):
        if lease_seconds < 3:
            raise ValueError("Lease must be at least three seconds")
        self.store = store
        self.handlers = handlers
        self.lease_seconds = lease_seconds
        self.owner = str(uuid.uuid4())

    def run_once(self) -> bool:
        self.store.recover_expired()
        claim = self.store.claim(self.owner, tuple(self.handlers), self.lease_seconds)
        if claim is None:
            return False

        done = threading.Event()
        lost = threading.Event()

        def renew() -> None:
            while not done.wait(self.lease_seconds / 3):
                try:
                    if self.store.heartbeat(claim, self.lease_seconds):
                        continue
                except Exception:
                    logger.exception("Worker heartbeat failed")
                lost.set()
                return

        heartbeat = threading.Thread(target=renew, daemon=True)
        heartbeat.start()
        try:
            try:
                result = self.handlers[claim.kind](claim, lost)
            except DeferredJob as exc:
                if not lost.is_set():
                    self.store.defer(claim, exc.wake_at, exc.code)
            except ReconciliationRequired as exc:
                if not lost.is_set():
                    self.store.require_reconciliation(claim, str(exc))
            except Exception as exc:  # noqa: BLE001 - isolate worker handler failures
                # Only our own constant codes are surfaced, never provider bodies or payloads.
                # External-effect handlers will need explicit reconciliation states.
                code = str(exc) if SAFE_CODE.fullmatch(str(exc)) else "HANDLER_FAILED"
                logger.error("Job %s failed: %s (%s)", claim.id, code, type(exc).__name__)
                if not lost.is_set():
                    self.store.finish(claim, error_code=code)
            else:
                if not lost.is_set() and not self.store.finish(claim, result=result):
                    logger.warning("Job %s lost its lease before completion", claim.id)
        finally:
            done.set()
            heartbeat.join()
        return True


def main() -> None:
    parser = argparse.ArgumentParser(description="YouTube MCP background worker")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--queue", choices=("all", "render", "network"), default="all",
                        help="run one worker per queue so long renders never delay publishing")
    args = parser.parse_args()
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    settings = Settings.from_env()
    settings.prepare()
    store = Store(settings.database_path)
    store.initialize()
    assets = Assets(store, settings.workspace)
    handlers = {"diagnostics": diagnostics,
                "private_upload": upload_handler(store, assets),
                "publish_workflow": workflow_handler(store, assets),
                "production": production_handler(assets),
                "narration": narration_handler(assets),
                "storyboard_production": storyboard_handler(assets),
                "media": media_handler(assets),
                "transcription": transcription_handler(store, assets),
                "video_write": approved_handler(store, execute_video),
                "playlist_write": approved_handler(store, execute_playlist),
                "comment_write": approved_handler(store, execute_comment),
                "media_write": approved_handler(store, execute_media_write(assets)),
                "reporting_write": approved_handler(store, execute_reporting,
                                                    scope=ANALYTICS_SCOPE),
                "branding_write": approved_handler(store, execute_branding),
                "branding_asset_write": approved_handler(store, execute_branding_asset(assets)),
                "short": short_handler(assets),
                "competitor_snapshot": tracking_handler(store)}
    if args.queue != "all":
        handlers = {kind: handler for kind, handler in handlers.items()
                    if (kind in RENDER_KINDS) == (args.queue == "render")}
    worker = Worker(store, handlers)
    stop = threading.Event()

    def request_stop(signum, frame):
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    next_tracking = 0.0
    while not stop.is_set():
        if time.monotonic() >= next_tracking:
            schedule_daily(store)
            next_tracking = time.monotonic() + 300
        processed = worker.run_once()
        if args.once:
            break
        if not processed:
            stop.wait(2)


if __name__ == "__main__":
    main()
