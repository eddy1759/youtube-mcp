"""Local channel registry; never persist OAuth credentials here."""
import re
import time
import uuid

from yt_mcp.db.store import Store

ALIAS = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}", re.ASCII)


class Channels:
    def __init__(self, store: Store):
        self.store = store

    def add(self, *, alias: str, youtube_id: str, title: str, uploads_playlist_id: str,
            project_id: str, internal_id: str | None = None) -> dict:
        if not ALIAS.fullmatch(alias):
            raise ValueError("Use a lowercase alias of 1–64 letters, digits, underscores or dashes")
        if not all((youtube_id, title, uploads_playlist_id, project_id)):
            raise ValueError("Incomplete channel identity")
        channel_id = internal_id or str(uuid.uuid4())
        with self.store.transaction() as conn:
            default = int(conn.execute("SELECT 1 FROM channels LIMIT 1").fetchone() is None)
            conn.execute(
                "INSERT INTO channels VALUES (?,?,?,?,?,?,?,?)",
                (channel_id, youtube_id, alias, title, uploads_playlist_id,
                 project_id, default, time.time()),
            )
        return self.resolve(alias)

    def list(self) -> list[dict]:
        with self.store.connection() as conn:
            rows = conn.execute(
                "SELECT id,youtube_id,alias,title,uploads_playlist_id,project_id,is_default"
                " FROM channels ORDER BY alias"
            ).fetchall()
        return [dict(row) for row in rows]

    def resolve(self, alias: str | None = None) -> dict:
        with self.store.connection() as conn:
            if alias is None:
                row = conn.execute("SELECT * FROM channels WHERE is_default=1").fetchone()
            else:
                row = conn.execute("SELECT * FROM channels WHERE alias=?", (alias,)).fetchone()
        if row is None:
            raise ValueError("CHANNEL_NOT_CONNECTED")
        return dict(row)

    def set_default(self, alias: str) -> None:
        with self.store.transaction() as conn:
            row = conn.execute("SELECT id FROM channels WHERE alias=?", (alias,)).fetchone()
            if row is None:
                raise ValueError("CHANNEL_NOT_CONNECTED")
            conn.execute("UPDATE channels SET is_default=0 WHERE is_default=1")
            conn.execute("UPDATE channels SET is_default=1 WHERE id=?", (row["id"],))
