CREATE TABLE approvals (
    id TEXT PRIMARY KEY,
    job_kind TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','approved')),
    expires_at REAL NOT NULL,
    created_at REAL NOT NULL,
    approved_at REAL,
    job_id TEXT REFERENCES jobs(id),
    UNIQUE(job_kind,idempotency_key)
);
