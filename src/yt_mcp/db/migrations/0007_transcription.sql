CREATE TABLE transcription_cleanup (
    job_id TEXT PRIMARY KEY REFERENCES jobs(id),
    remote_file_name TEXT NOT NULL
);
