CREATE TABLE publish_steps (
    job_id TEXT NOT NULL REFERENCES jobs(id),
    step TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('in_flight','completed')),
    result_json TEXT,
    updated_at REAL NOT NULL,
    PRIMARY KEY(job_id,step)
);
