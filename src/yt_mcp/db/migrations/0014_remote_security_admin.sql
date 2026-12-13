ALTER TABLE remote_clients ADD COLUMN client_name TEXT;
ALTER TABLE remote_clients ADD COLUMN registered_at REAL;
ALTER TABLE remote_clients ADD COLUMN last_auth_at REAL;
ALTER TABLE remote_clients ADD COLUMN revoked_at REAL;
CREATE TABLE remote_client_grants (
    client_id TEXT NOT NULL REFERENCES remote_clients(client_id) ON DELETE CASCADE,
    grant_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    revoked_at REAL,
    PRIMARY KEY(client_id,grant_id)
);
CREATE INDEX remote_client_grants_client_idx ON remote_client_grants(client_id,revoked_at);
ALTER TABLE portal_login ADD COLUMN purpose TEXT NOT NULL DEFAULT 'owner';
ALTER TABLE portal_login ADD COLUMN metadata_json TEXT;
ALTER TABLE portal_sessions ADD COLUMN created_at REAL NOT NULL DEFAULT 0;
ALTER TABLE portal_sessions ADD COLUMN last_seen REAL NOT NULL DEFAULT 0;
UPDATE portal_sessions SET created_at=expires_at-1800,last_seen=expires_at-1800
WHERE created_at=0 OR last_seen=0;
CREATE INDEX portal_sessions_subject_idx ON portal_sessions(subject,expires_at);
CREATE INDEX portal_audit_recent_idx ON portal_audit(occurred_at DESC,id DESC);
