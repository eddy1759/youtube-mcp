"""Only the owner-operated CLI may authorize an operation."""
import json
import time
import uuid

from yt_mcp.db.store import IdempotencyConflict, Store


class Approvals:
    def __init__(self, store: Store):
        self.store = store

    def prepare(self, kind: str, key: str, payload: dict) -> dict:
        if not 1 <= len(key) <= 128:
            raise ValueError("Invalid idempotency key")
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        now = time.time()
        with self.store.transaction() as conn:
            old = conn.execute(
                "SELECT * FROM approvals WHERE job_kind=? AND idempotency_key=?", (kind, key)
            ).fetchone()
            if old:
                if old["payload_json"] != encoded:
                    raise IdempotencyConflict("Approval parameters changed")
                if old["status"] == "pending" and old["expires_at"] <= now:
                    conn.execute("UPDATE approvals SET expires_at=? WHERE id=?", (now + 3600, old["id"]))
                    old = {**dict(old), "expires_at": now + 3600}
                return self._view(old)
            approval_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO approvals(id,job_kind,idempotency_key,payload_json,status,"
                "expires_at,created_at) VALUES (?,?,?,?,'pending',?,?)",
                (approval_id, kind, key, encoded, now + 3600, now),
            )
            row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
            return self._view(row)

    @staticmethod
    def _view(row) -> dict:
        return {"approval_id": row["id"], "kind": row["job_kind"], "status": row["status"],
                "expires_at": row["expires_at"], "payload": json.loads(row["payload_json"]),
                "job_id": row["job_id"]}

    def inspect(self, approval_id: str) -> dict:
        with self.store.connection() as conn:
            row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
            if not row:
                raise ValueError("APPROVAL_NOT_FOUND")
            return self._view(row)

    def approve(self, approval_id: str, *, actor: str = "local_cli") -> str:
        """Create the exact approved job in the same transaction; no mutable parameters."""
        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
            if not row:
                raise ValueError("APPROVAL_NOT_FOUND")
            if row["status"] == "approved":
                return row["job_id"]
            now = time.time()
            if row["expires_at"] <= now:
                raise ValueError("APPROVAL_EXPIRED")
            job_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO jobs(id,kind,idempotency_key,payload_json,status,created_at,updated_at)"
                " VALUES (?,?,?,?,'pending',?,?)",
                (job_id, row["job_kind"], row["idempotency_key"], row["payload_json"], now, now),
            )
            conn.execute(
                "UPDATE approvals SET status='approved',approved_at=?,job_id=? WHERE id=?",
                (now, job_id, approval_id),
            )
            conn.execute("INSERT INTO portal_audit(event,target,occurred_at) VALUES (?,?,?)",
                         ("approval:" + actor, approval_id, now))
            return job_id
