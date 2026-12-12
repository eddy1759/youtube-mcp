CREATE TABLE metadata_templates (
    channel_id TEXT NOT NULL REFERENCES channels(id),
    name TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version > 0),
    footer TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    PRIMARY KEY(channel_id,name,version)
);
