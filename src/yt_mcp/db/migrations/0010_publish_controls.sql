CREATE TABLE publish_controls (
    job_id TEXT PRIMARY KEY REFERENCES jobs(id),
    state TEXT NOT NULL CHECK(state IN ('paused','cancelled')),
    updated_at REAL NOT NULL
);
