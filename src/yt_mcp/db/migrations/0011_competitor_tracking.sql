CREATE TABLE competitor_watch (
    owner_id TEXT NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    target_id TEXT NOT NULL,
    retention_days INTEGER NOT NULL CHECK(retention_days BETWEEN 1 AND 365),
    created_at REAL NOT NULL,
    PRIMARY KEY(owner_id,target_id)
);
CREATE TABLE competitor_snapshots (
    owner_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    day TEXT NOT NULL,
    collected_at REAL NOT NULL,
    subscriber_count INTEGER,
    view_count INTEGER,
    video_count INTEGER,
    PRIMARY KEY(owner_id,target_id,day),
    FOREIGN KEY(owner_id,target_id) REFERENCES competitor_watch(owner_id,target_id) ON DELETE CASCADE
);
