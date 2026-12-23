CREATE TABLE owner_passphrase (
    id INTEGER PRIMARY KEY CHECK(id=1),
    salt BLOB NOT NULL,
    hash BLOB NOT NULL
);
