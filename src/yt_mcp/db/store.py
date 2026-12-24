"""Short transactions; no network operations under a SQLite write lock."""
import json
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

RENDER_KINDS = ("media", "short", "production", "narration", "storyboard_production")
# No external writes, so a crashed run can simply start again.
REPLAYABLE_KINDS = (*RENDER_KINDS, "diagnostics", "competitor_snapshot")

# Attempts restart after every clean wait, so this counts crashes in a row, not normal polling.
MAX_PUBLISH_ATTEMPTS = 10


class IdempotencyConflict(ValueError):
    pass


@dataclass(frozen=True)
class Claim:
    id: str
    kind: str
    payload: dict
    owner: str
    fence: int


class Store:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA synchronous = FULL")
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.rollback()
                raise
            else:
                conn.commit()

    def initialize(self) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
        root = files("yt_mcp.db").joinpath("migrations")
        migrations = sorted(
            (f for f in root.iterdir() if f.name.endswith(".sql")),
            key=lambda f: f.name,
        )
        with self.transaction() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(name TEXT PRIMARY KEY, applied_at REAL NOT NULL)"
            )
            for migration in migrations:
                if conn.execute(
                    "SELECT 1 FROM schema_migrations WHERE name = ?", (migration.name,)
                ).fetchone():
                    continue
                # Migrations contain individual SQL statements, not transaction directives.
                buffer = ""
                for line in migration.read_text(encoding="utf-8").splitlines(keepends=True):
                    buffer += line
                    if sqlite3.complete_statement(buffer):
                        conn.execute(buffer)
                        buffer = ""
                if buffer.strip():
                    raise ValueError(f"Incomplete migration: {migration.name}")
                conn.execute(
                    "INSERT INTO schema_migrations VALUES (?, ?)",
                    (migration.name, time.time()),
                )

    def enqueue(self, kind: str, key: str, payload: dict) -> str:
        if not kind or not key:
            raise ValueError("Job kind and idempotency key are required")
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self.transaction() as conn:
            existing = conn.execute(
                "SELECT id, payload_json FROM jobs WHERE kind = ? AND idempotency_key = ?",
                (kind, key),
            ).fetchone()
            if existing:
                if existing["payload_json"] != encoded:
                    raise IdempotencyConflict("Idempotency key reused with different payload")
                return existing["id"]
            job_id, now = str(uuid.uuid4()), time.time()
            conn.execute(
                "INSERT INTO jobs(id,kind,idempotency_key,payload_json,status,created_at,updated_at)"
                " VALUES (?,?,?,?, 'pending',?,?)",
                (job_id, kind, key, encoded, now, now),
            )
            return job_id

    def claim(self, owner: str, kinds: tuple[str, ...], lease_seconds: int = 60) -> Claim | None:
        if not owner or lease_seconds <= 0:
            raise ValueError("Invalid worker lease")
        if not kinds:
            return None
        marks = ",".join("?" for _ in kinds)
        with self.transaction() as conn:
            now = time.time()
            row = conn.execute(
                f"SELECT * FROM jobs WHERE status = 'pending' AND kind IN ({marks})"
                " AND NOT EXISTS (SELECT 1 FROM job_wakeups w WHERE w.job_id=jobs.id AND w.wake_at>?)"
                " AND NOT EXISTS (SELECT 1 FROM publish_controls c WHERE c.job_id=jobs.id)"
                " ORDER BY created_at, id LIMIT 1",
                (*kinds, now),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE jobs SET status='running',owner=?,fence=fence+1,lease_until=?,"
                "attempts=attempts+1,updated_at=? WHERE id=?",
                (owner, now + lease_seconds, now, row["id"]),
            )
            return Claim(row["id"], row["kind"], json.loads(row["payload_json"]),
                         owner, row["fence"] + 1)

    def heartbeat(self, claim: Claim, lease_seconds: int = 60) -> bool:
        if lease_seconds <= 0:
            raise ValueError("Invalid worker lease")
        with self.transaction() as conn:
            now = time.time()
            cursor = conn.execute(
                "UPDATE jobs SET lease_until=?,updated_at=? WHERE id=? AND owner=? AND fence=?"
                " AND status='running' AND lease_until>?",
                (now + lease_seconds, now, claim.id, claim.owner, claim.fence, now),
            )
            return cursor.rowcount == 1

    def finish(self, claim: Claim, *, result: dict | None = None,
               error_code: str | None = None) -> bool:
        status = "failed" if error_code else "completed"
        with self.transaction() as conn:
            now = time.time()
            cursor = conn.execute(
                "UPDATE jobs SET status=?,result_json=?,error_code=?,owner=NULL,"
                "lease_until=NULL,updated_at=? WHERE id=? AND owner=? AND fence=?"
                " AND status='running' AND lease_until>?",
                (status, json.dumps(result) if result is not None else None, error_code,
                 now, claim.id, claim.owner, claim.fence, now),
            )
            return cursor.rowcount == 1

    def recover_expired(self) -> int:
        """Do not replay ambiguous external effects automatically."""
        marks = ",".join("?" for _ in REPLAYABLE_KINDS)
        with self.transaction() as conn:
            now = time.time()
            cursor = conn.execute(
                f"UPDATE jobs SET status=CASE WHEN kind IN ({marks}) AND attempts<3 THEN 'pending' "
                "WHEN kind='private_upload' AND attempts<? AND EXISTS "
                "(SELECT 1 FROM upload_checkpoints u WHERE u.job_id=jobs.id "
                "AND u.state IN ('active','complete')) THEN 'pending' "
                "WHEN kind='publish_workflow' AND attempts<? AND NOT EXISTS "
                "(SELECT 1 FROM publish_steps s WHERE s.job_id=jobs.id AND s.state='in_flight') "
                "AND NOT EXISTS (SELECT 1 FROM upload_checkpoints u WHERE u.job_id=jobs.id "
                "AND u.state='initiating') THEN 'pending' "
                "ELSE 'reconciliation_required' END,owner=NULL,"
                "lease_until=NULL,fence=fence+1,updated_at=?"
                " WHERE status='running' AND lease_until<=?",
                (*REPLAYABLE_KINDS, MAX_PUBLISH_ATTEMPTS, MAX_PUBLISH_ATTEMPTS, now, now),
            )
            return cursor.rowcount

    def get(self, job_id: str) -> dict | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT id,kind,status,attempts,error_code,created_at,updated_at"
                " FROM jobs WHERE id=?", (job_id,),
            ).fetchone()
            return dict(row) if row else None


    def defer(self, claim: Claim, wake_at: float, error_code: str) -> bool:
        with self.transaction() as conn:
            now = time.time()
            cursor = conn.execute(
                "UPDATE jobs SET status='pending',owner=NULL,lease_until=NULL,attempts=0,error_code=?,"
                "updated_at=? WHERE id=? AND owner=? AND fence=? AND status='running' AND lease_until>?",
                (error_code, now, claim.id, claim.owner, claim.fence, now),
            )
            if cursor.rowcount != 1:
                return False
            conn.execute(
                "INSERT INTO job_wakeups VALUES (?,?) ON CONFLICT(job_id)"
                " DO UPDATE SET wake_at=excluded.wake_at", (claim.id, wake_at),
            )
            return True

    def require_reconciliation(self, claim: Claim, error_code: str) -> bool:
        with self.transaction() as conn:
            now = time.time()
            cursor = conn.execute(
                "UPDATE jobs SET status='reconciliation_required',owner=NULL,lease_until=NULL,"
                "error_code=?,updated_at=? WHERE id=? AND owner=? AND fence=?"
                " AND status='running' AND lease_until>?",
                (error_code, now, claim.id, claim.owner, claim.fence, now),
            )
            return cursor.rowcount == 1


    def get_result(self, job_id: str) -> dict | None:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT status,result_json FROM jobs WHERE id=?", (job_id,)
            ).fetchone()
        if row is None:
            raise ValueError("JOB_NOT_FOUND")
        return {"status": row["status"],
                "result": json.loads(row["result_json"]) if row["result_json"] else None}


    def list_jobs(self, limit: int = 50, offset: int = 0) -> list[dict]:
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Invalid pagination")
        with self.connection() as conn:
            rows = conn.execute(
                "SELECT id,kind,status,attempts,error_code,created_at,updated_at"
                " FROM jobs ORDER BY created_at DESC,id LIMIT ? OFFSET ?", (limit, offset)
            )
            return [dict(row) for row in rows]

    def upload_progress(self, job_id: str) -> dict:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT j.id,j.status,j.error_code,j.payload_json,u.confirmed_bytes,u.video_id"
                " FROM jobs j LEFT JOIN upload_checkpoints u ON u.job_id=j.id"
                " WHERE j.id=? AND j.kind IN ('private_upload','publish_workflow')", (job_id,)
            ).fetchone()
            if row is None:
                raise ValueError("UPLOAD_NOT_FOUND")
            return {"job_id": row["id"], "status": row["status"],
                    "error_code": row["error_code"], "confirmed_bytes": row["confirmed_bytes"] or 0,
                    "total_bytes": json.loads(row["payload_json"])["size_bytes"],
                    "video_id": row["video_id"]}


    def enqueue_short_batch(self, key: str, segments: list[dict]) -> dict:
        """Atomically bind the manifest and all children; retries return identical IDs."""
        if not 1 <= len(key) <= 100 or not 1 <= len(segments) <= 10:
            raise ValueError("Invalid batch")
        encoded = json.dumps({"segments": segments}, sort_keys=True, separators=(",", ":"),
                             allow_nan=False)
        with self.transaction() as conn:
            old = conn.execute(
                "SELECT * FROM jobs WHERE kind='short_batch_manifest' AND idempotency_key=?",
                (key,),
            ).fetchone()
            if old:
                if old["payload_json"] != encoded:
                    raise IdempotencyConflict("Batch parameters changed")
                if old["status"] != "completed":
                    raise ValueError("BATCH_RECONCILIATION_REQUIRED")
                result = json.loads(old["result_json"])
                if "job_ids" not in result:
                    raise ValueError("BATCH_RECONCILIATION_REQUIRED")
                return result
            batch_id = str(uuid.uuid4())
            jobs = [str(uuid.uuid4()) for _ in segments]
            result = {"batch_id": batch_id, "job_ids": jobs}
            now = time.time()
            conn.execute(
                "INSERT INTO jobs(id,kind,idempotency_key,payload_json,status,result_json,"
                "created_at,updated_at) VALUES (?,'short_batch_manifest',?,?,'completed',?,?,?)",
                (batch_id, key, encoded, json.dumps(result), now, now),
            )
            for i, (job, payload) in enumerate(zip(jobs, segments, strict=True)):
                conn.execute(
                    "INSERT INTO jobs(id,kind,idempotency_key,payload_json,status,created_at,updated_at)"
                    " VALUES (?,'short',?,?,'pending',?,?)",
                    (job, f"{batch_id}:{i}", json.dumps(payload, sort_keys=True,
                     separators=(",", ":"), allow_nan=False), now, now),
                )
            return result
