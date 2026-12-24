"""Stage owner-selected local files; MCP tools never accept arbitrary input paths."""
import hashlib
import os
import re
import shutil
import stat
import time
import uuid
from pathlib import Path

from yt_mcp.db.store import Store

ALLOWED = {".mp4", ".mov", ".mkv", ".webm", ".wav", ".mp3", ".m4a",
           ".png", ".jpg", ".jpeg", ".srt", ".vtt", ".txt"}
MAX_BYTES = 256 * 1024**3
BLOCK = 1024 * 1024
# A workflow that has not completed or been cancelled can still be retried, so it keeps its files.
ACTIVE_WORK = """SELECT payload_json FROM jobs WHERE status IN ('pending','running')
    OR (kind='publish_workflow' AND status<>'completed' AND id NOT IN
        (SELECT job_id FROM publish_controls WHERE state='cancelled'))
UNION ALL SELECT payload_json FROM approvals WHERE status='pending' AND expires_at>?"""
ASSET_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)


def digest(path: Path) -> tuple[int, str]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while block := stream.read(BLOCK):
            h.update(block)
            size += len(block)
    return size, h.hexdigest()


class Assets:
    def __init__(self, store: Store, workspace: Path):
        self.store = store
        self.root = workspace.resolve() / "assets"
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.root.is_symlink():
            raise ValueError("Asset directory cannot be a symlink")

    def register(self, source: Path) -> dict:
        """Explicit owner CLI operation. Copy source into a private staging directory."""
        source = source.expanduser().resolve(strict=True)
        if source.suffix.lower() not in ALLOWED or not source.is_file():
            raise ValueError("Unsupported asset type")
        asset_id = str(uuid.uuid4())
        target = self.root / (asset_id + source.suffix.lower())
        h = hashlib.sha256()
        size = 0
        try:
            with source.open("rb") as inp, target.open("xb") as out:
                if not stat.S_ISREG(os.fstat(inp.fileno()).st_mode):
                    raise ValueError("Source must be a regular file")
                while block := inp.read(BLOCK):
                    size += len(block)
                    if size > MAX_BYTES:
                        raise ValueError("Asset exceeds size limit")
                    h.update(block)
                    out.write(block)
                out.flush()
                os.fsync(out.fileno())
            if not size:
                raise ValueError("Empty asset")
            with self.store.transaction() as conn:
                conn.execute(
                    "INSERT INTO assets VALUES (?,?,?,?,?)",
                    (asset_id, target.name, size, h.hexdigest(), time.time()),
                )
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return self.get(asset_id)

    def get(self, asset_id: str) -> dict:
        asset_id = str(uuid.UUID(asset_id))
        with self.store.connection() as conn:
            row = conn.execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
        if row is None:
            raise ValueError("ASSET_NOT_FOUND")
        return dict(row)

    def list(self, limit: int = 50, offset: int = 0) -> list[dict]:
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("Invalid pagination")
        with self.store.connection() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT * FROM assets ORDER BY created_at DESC,id LIMIT ? OFFSET ?",
                (limit, offset),
            )]

    def in_use(self) -> set:
        """Every ID mentioned by active work, read once for a whole list."""
        with self.store.connection() as conn:
            return self._in_use(conn)

    @staticmethod
    def _in_use(conn) -> set:
        return {found.lower() for row in conn.execute(ACTIVE_WORK, (time.time(),))
                for found in ASSET_ID.findall(row["payload_json"])}

    def path(self, asset_id: str, *, verify: bool = True) -> Path:
        row = self.get(asset_id)
        filename = row["filename"]
        if Path(filename).name != filename or not filename.startswith(row["id"] + "."):
            raise ValueError("INVALID_ASSET_PATH")
        candidate = self.root / filename
        if candidate.is_symlink() or candidate.resolve().parent != self.root or not candidate.is_file():
            raise ValueError("INVALID_ASSET_PATH")
        if verify and digest(candidate) != (row["size_bytes"], row["sha256"]):
            raise ValueError("ASSET_CHANGED")
        return candidate

    def remove(self, asset_id: str) -> dict:
        """Explicit owner operation. Refuse while queued or approvable work needs the file."""
        row = self.get(asset_id)
        with self.store.transaction() as conn:
            if row["id"] in self._in_use(conn):
                raise ValueError("ASSET_IN_USE")
            conn.execute("DELETE FROM assets WHERE id=?", (row["id"],))
        (self.root / Path(row["filename"]).name).unlink(missing_ok=True)
        return row

    def unused(self, days: int) -> tuple:
        """Assets no active work needs, plus files left behind by crashed renders."""
        if days < 1:
            raise ValueError("Age must be at least 1 day")
        cutoff = time.time() - days * 86400
        with self.store.connection() as conn:
            rows = [dict(row) for row in conn.execute("SELECT * FROM assets")]
            used = self._in_use(conn)
        old = [row for row in rows if row["created_at"] < cutoff and row["id"] not in used]
        known = {row["filename"] for row in rows}
        return old, [path for path in self.root.iterdir()
                     if path.name not in known and path.stat().st_mtime < cutoff]

    def prune(self, rows, leftovers) -> dict:
        removed = 0
        for row in rows:
            try:
                self.remove(row["id"])
                removed += 1
            except ValueError:
                continue  # Removed or put back in use since the owner reviewed the list.
        for path in leftovers:
            shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
        return {"assets_removed": removed, "leftovers_removed": len(leftovers)}
