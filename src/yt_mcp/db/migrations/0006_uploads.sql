CREATE TABLE upload_checkpoints (
    job_id TEXT PRIMARY KEY REFERENCES jobs(id),
    state TEXT NOT NULL CHECK(state IN ('initiating','active','complete')),
    confirmed_bytes INTEGER NOT NULL DEFAULT 0,
    video_id TEXT,
    updated_at REAL NOT NULL
);
CREATE TABLE job_wakeups (
    job_id TEXT PRIMARY KEY REFERENCES jobs(id),
    wake_at REAL NOT NULL
);
