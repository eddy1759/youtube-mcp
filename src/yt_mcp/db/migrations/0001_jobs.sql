CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'pending', 'running', 'completed', 'failed', 'reconciliation_required'
    )),
    owner TEXT,
    fence INTEGER NOT NULL DEFAULT 0,
    lease_until REAL,
    attempts INTEGER NOT NULL DEFAULT 0,
    result_json TEXT,
    error_code TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(kind, idempotency_key)
);
CREATE INDEX jobs_pending_idx ON jobs(status, created_at);
CREATE INDEX jobs_lease_idx ON jobs(status, lease_until);
