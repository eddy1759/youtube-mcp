"""Durable boundaries for non-repeatable provider writes."""
import json
import time

from yt_mcp.publishing import DeferredJob
from yt_mcp.quota import QuotaExceeded
from yt_mcp.upload import ReconciliationRequired
from yt_mcp.youtube import YouTubeAPIError


class Steps:
    def __init__(self, store, claim, lost):
        self.store, self.claim, self.lost = store, claim, lost

    def verify(self, conn):
        row = conn.execute(
            "SELECT 1 FROM jobs WHERE id=? AND owner=? AND fence=? AND status='running'"
            " AND lease_until>?", (self.claim.id, self.claim.owner, self.claim.fence, time.time()),
        ).fetchone()
        if not row or self.lost.is_set():
            raise ReconciliationRequired("LEASE_LOST")

    def get(self, name):
        with self.store.connection() as conn:
            row = conn.execute("SELECT * FROM publish_steps WHERE job_id=? AND step=?",
                               (self.claim.id, name)).fetchone()
            if not row:
                return None
            if row["state"] != "completed":
                raise ReconciliationRequired("PUBLISH_STEP_OUTCOME_UNKNOWN")
            return json.loads(row["result_json"])

    def reset_rejected(self, name):
        with self.store.transaction() as conn:
            self.verify(conn)
            conn.execute("DELETE FROM publish_steps WHERE job_id=? AND step=?",
                         (self.claim.id, name))

    def run(self, name, action):
        with self.store.transaction() as conn:
            self.verify(conn)
            row = conn.execute("SELECT * FROM publish_steps WHERE job_id=? AND step=?",
                               (self.claim.id, name)).fetchone()
            if row:
                if row["state"] != "completed":
                    raise ReconciliationRequired("PUBLISH_STEP_OUTCOME_UNKNOWN")
                return json.loads(row["result_json"])
            conn.execute("INSERT INTO publish_steps VALUES (?,?,'in_flight',NULL,?)",
                         (self.claim.id, name, time.time()))
        try:
            result = action()
        except (QuotaExceeded, DeferredJob):
            # Only use with one-write actions that defer before a write or explicit rejection.
            self.reset_rejected(name)
            raise
        except YouTubeAPIError as exc:
            if str(exc) == "QUOTA_EXCEEDED":
                self.reset_rejected(name)
            raise
        with self.store.transaction() as conn:
            self.verify(conn)
            conn.execute("UPDATE publish_steps SET state='completed',result_json=?,updated_at=?"
                         " WHERE job_id=? AND step=?",
                         (json.dumps(result), time.time(), self.claim.id, name))
        return result


def workflow_progress(store, job_id):
    with store.connection() as conn:
        job = conn.execute("SELECT id,status,error_code FROM jobs WHERE id=? AND kind='publish_workflow'",
                           (job_id,)).fetchone()
        if not job:
            raise ValueError("PUBLISH_WORKFLOW_NOT_FOUND")
        control = conn.execute("SELECT state FROM publish_controls WHERE job_id=?", (job_id,)).fetchone()
        upload = conn.execute("SELECT state,confirmed_bytes,video_id FROM upload_checkpoints"
                              " WHERE job_id=?", (job_id,)).fetchone()
        steps = conn.execute("SELECT step,state FROM publish_steps WHERE job_id=? ORDER BY updated_at",
                             (job_id,)).fetchall()
    return {**dict(job), "status": control["state"] if control else job["status"], "upload": dict(upload) if upload else None,
            "steps": [dict(row) for row in steps]}
