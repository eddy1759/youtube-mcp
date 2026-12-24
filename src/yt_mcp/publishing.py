"""Worker-owned private upload handler and persistent checkpoints."""
import json
import logging
import mimetypes
import time
from contextlib import contextmanager
from datetime import UTC, datetime

import httpx
from filelock import FileLock, Timeout

from yt_mcp.assets import Assets
from yt_mcp.auth import UPLOAD_SCOPE, TokenRefreshUnavailable, access_token, os_keyring
from yt_mcp.channels import Channels
from yt_mcp.db.store import Claim, Store
from yt_mcp.quota import QuotaExceeded, QuotaManager, quota_window
from yt_mcp.upload import (
    ReconciliationRequired,
    UploadQuota,
    UploadRetry,
    start_session,
    transfer,
)
from yt_mcp.youtube import YouTubeAPIError

SESSION_SERVICE = "youtube-mcp.upload-session"
logger = logging.getLogger(__name__)


class DeferredJob(RuntimeError):
    def __init__(self, code: str, wake_at: float):
        super().__init__(code)
        self.code = code
        self.wake_at = wake_at


@contextmanager
def deferring():
    """Retry a job later when the quota runs out or Google cannot refresh the token yet."""
    try:
        yield
    except TokenRefreshUnavailable as exc:
        raise DeferredJob(str(exc), time.time() + 60) from None
    except QuotaExceeded as exc:
        raise DeferredJob("QUOTA_EXCEEDED", exc.reset_at.timestamp()) from None
    except YouTubeAPIError as exc:
        if str(exc) != "QUOTA_EXCEEDED":
            raise
        _, reset = quota_window(datetime.now(UTC))
        raise DeferredJob("QUOTA_EXCEEDED", reset.timestamp()) from None


def upload_handler(store: Store, assets: Assets):
    def execute(claim: Claim, lost) -> dict:
        # OS lock protects against overlapping provider requests from a stale worker.
        locks = store.path.parent / "locks"
        locks.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            with FileLock(str(locks / f"upload-{claim.id}.lock"), timeout=0):
                if lost.is_set():
                    raise DeferredJob("LEASE_LOST", time.time() + 60)
                return execute_locked(claim, lost)
        except Timeout:
            raise DeferredJob("UPLOAD_LOCKED", time.time() + 60) from None

    def execute_locked(claim: Claim, lost) -> dict:
        payload = claim.payload
        selected = Channels(store).resolve(payload["channel_alias"])
        if selected["id"] != payload["channel_id"] or selected["youtube_id"] != payload["youtube_id"]:
            raise ReconciliationRequired("CHANNEL_CHANGED")
        asset = assets.get(payload["asset_id"])
        if asset["sha256"] != payload["sha256"] or asset["size_bytes"] != payload["size_bytes"]:
            raise ReconciliationRequired("ASSET_CHANGED")
        if payload["metadata"]["status"]["privacyStatus"] != "private":
            raise ReconciliationRequired("PRIVATE_UPLOAD_REQUIRED")
        path = assets.path(asset["id"])
        backend = os_keyring()
        quota = QuotaManager(store, selected["project_id"])
        with deferring():
            token = access_token(store, selected, UPLOAD_SCOPE)
        with store.connection() as conn:
            row = conn.execute("SELECT * FROM upload_checkpoints WHERE job_id=?",
                               (claim.id,)).fetchone()
            approval = conn.execute(
                "SELECT payload_json FROM approvals WHERE job_id=? AND status='approved'",
                (claim.id,),
            ).fetchone()
        if not approval or json.loads(approval["payload_json"]) != payload:
            raise ReconciliationRequired("APPROVAL_REQUIRED")
        if row and row["state"] == "complete":
            return {"video_id": row["video_id"], "privacy": "private"}
        uri = backend.get_password(SESSION_SERVICE, claim.id)
        if row and not uri:
            raise ReconciliationRequired("UPLOAD_SESSION_UNKNOWN")

        def checkpoint(offset: int, state: str = "active", video_id: str | None = None):
            with store.transaction() as conn:
                now = time.time()
                valid = conn.execute(
                    "SELECT 1 FROM jobs WHERE id=? AND owner=? AND fence=?"
                    " AND status='running' AND lease_until>?",
                    (claim.id, claim.owner, claim.fence, now),
                ).fetchone()
                if not valid or lost.is_set():
                    raise UploadRetry("LEASE_LOST")
                conn.execute(
                    "INSERT INTO upload_checkpoints VALUES (?,?,?,?,?)"
                    " ON CONFLICT(job_id) DO UPDATE SET state=excluded.state,"
                    " confirmed_bytes=excluded.confirmed_bytes,video_id=excluded.video_id,"
                    " updated_at=excluded.updated_at",
                    (claim.id, state, offset, video_id, now),
                )

        def clear_rejected():
            with store.transaction() as conn:
                conn.execute("DELETE FROM upload_checkpoints WHERE job_id=? AND state='initiating'",
                             (claim.id,))

        with httpx.Client() as client:
            if not uri:
                try:
                    day = quota.reserve("videos.insert")
                except QuotaExceeded as exc:
                    raise DeferredJob("QUOTA_EXCEEDED", exc.reset_at.timestamp()) from None
                checkpoint(0, "initiating")
                try:
                    uri = start_session(client, token, asset["size_bytes"],
                                        mimetypes.guess_type(path)[0] or "application/octet-stream",
                                        payload["metadata"])
                    backend.set_password(SESSION_SERVICE, claim.id, uri)
                    checkpoint(0)
                except UploadQuota:
                    quota.block("uploads", pt_date=day)
                    clear_rejected()
                    _, reset = quota_window(datetime.now(UTC))
                    raise DeferredJob("QUOTA_EXCEEDED", reset.timestamp()) from None
                except YouTubeAPIError:
                    clear_rejected()
                    raise
                except UploadRetry:
                    raise ReconciliationRequired("UPLOAD_INIT_OUTCOME_UNKNOWN") from None
            try:
                video_id = transfer(client, token, uri, path, asset["size_bytes"],
                                    checkpoint, lost.is_set)
                checkpoint(asset["size_bytes"], "complete", video_id)
            except UploadQuota:
                day, reset = quota_window(datetime.now(UTC))
                quota.block("uploads", pt_date=day)
                raise DeferredJob("QUOTA_EXCEEDED", reset.timestamp()) from None
            except UploadRetry:
                raise DeferredJob("UPLOAD_RETRYABLE", time.time() + 60) from None
        # URI cleanup is best effort after the durable completion checkpoint.
        try:
            backend.delete_password(SESSION_SERVICE, claim.id)
        except Exception:  # noqa: BLE001 - no credential contents in logs
            logger.warning("Upload session cleanup failed for job %s", claim.id)
        return {"video_id": video_id, "privacy": "private"}

    return execute
