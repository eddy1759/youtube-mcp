CREATE TABLE quota_usage (
    project_id TEXT NOT NULL,
    pt_date TEXT NOT NULL,
    bucket TEXT NOT NULL CHECK (bucket IN ('general', 'uploads', 'search')),
    used INTEGER NOT NULL DEFAULT 0 CHECK (used >= 0),
    blocked INTEGER NOT NULL DEFAULT 0 CHECK (blocked IN (0, 1)),
    PRIMARY KEY (project_id, pt_date, bucket)
);
