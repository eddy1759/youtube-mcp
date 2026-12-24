"""Owner-only controls at durable boundaries. Never replay an uncertain write."""
import time


def control_workflow(store, job_id, action):
    with store.transaction() as conn:
        job = conn.execute("SELECT * FROM jobs WHERE id=? AND kind='publish_workflow'",
                           (job_id,)).fetchone()
        if not job:
            raise ValueError("PUBLISH_WORKFLOW_NOT_FOUND")
        control = conn.execute("SELECT state FROM publish_controls WHERE job_id=?",
                               (job_id,)).fetchone()
        state = control["state"] if control else None
        if state == "cancelled":
            if action == "cancel":
                return {"job_id": job_id, "status": "cancelled"}
            raise ValueError("WORKFLOW_CANCELLED")
        if action in ("pause", "cancel"):
            if job["status"] != "pending":
                raise ValueError("Controls require a pending safe boundary; inspect active or failed job")
            target = "paused" if action == "pause" else "cancelled"
            conn.execute("INSERT INTO publish_controls VALUES (?,?,?) ON CONFLICT(job_id)"
                         " DO UPDATE SET state=excluded.state,updated_at=excluded.updated_at",
                         (job_id, target, time.time()))
            if action == "cancel":
                conn.execute("UPDATE jobs SET status='failed',error_code='WORKFLOW_CANCELLED',"
                             "updated_at=? WHERE id=?", (time.time(), job_id))
            return {"job_id": job_id, "status": target}
        if action == "resume":
            if job["status"] != "pending" or state != "paused":
                raise ValueError("WORKFLOW_NOT_PAUSED")
            conn.execute("DELETE FROM publish_controls WHERE job_id=?", (job_id,))
            return {"job_id": job_id, "status": "pending"}
        if action != "retry" or job["status"] not in ("failed", "reconciliation_required"):
            raise ValueError("WORKFLOW_NOT_RETRYABLE")
        if conn.execute("SELECT 1 FROM publish_steps WHERE job_id=? AND state='in_flight'",
                        (job_id,)).fetchone():
            raise ValueError("AMBIGUOUS_WRITE_REQUIRES_MANUAL_RECONCILIATION")
        if conn.execute("SELECT 1 FROM upload_checkpoints WHERE job_id=? AND state='initiating'",
                        (job_id,)).fetchone():
            raise ValueError("AMBIGUOUS_UPLOAD_REQUIRES_MANUAL_RECONCILIATION")
        conn.execute("UPDATE jobs SET status='pending',owner=NULL,lease_until=NULL,attempts=0,"
                     "fence=fence+1,error_code=NULL,updated_at=? WHERE id=?", (time.time(), job_id))
        conn.execute("DELETE FROM job_wakeups WHERE job_id=?", (job_id,))
        return {"job_id": job_id, "status": "pending"}
