CREATE TABLE channels (
    id TEXT PRIMARY KEY,
    youtube_id TEXT NOT NULL UNIQUE,
    alias TEXT NOT NULL COLLATE NOCASE UNIQUE,
    title TEXT NOT NULL,
    uploads_playlist_id TEXT NOT NULL,
    project_id TEXT NOT NULL,
    is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    created_at REAL NOT NULL
);
CREATE UNIQUE INDEX channels_one_default ON channels(is_default) WHERE is_default=1;
