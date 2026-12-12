"""Conservative project-wide Data API budget reservations.

Costs: https://developers.google.com/youtube/data/determine_quota_cost
Only registered endpoints may be called through the quota-aware client.
Reservations count as spent even when the upstream outcome is uncertain.
"""
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from yt_mcp.db.store import Store

PACIFIC = ZoneInfo("America/Los_Angeles")
DEFAULT_LIMITS = {"general": 10_000, "uploads": 100, "search": 100}
COSTS: dict[str, tuple[str, int]] = {
    "videos.insert": ("uploads", 1),
    "search.list": ("search", 1),
    "channels.list": ("general", 1),
    "channels.update": ("general", 50),
    "channelBanners.insert": ("general", 50),
    "watermarks.set": ("general", 50),
    "watermarks.unset": ("general", 50),
    "videos.list": ("general", 1),
    "playlistItems.list": ("general", 1),
    "playlists.list": ("general", 1),
    "commentThreads.list": ("general", 1),
    "comments.list": ("general", 1),
    "captions.list": ("general", 50),
    "captions.insert": ("general", 400),
    "captions.update": ("general", 450),
    "captions.delete": ("general", 50),
    "captions.download": ("general", 200),
    "videos.update": ("general", 50),
    "videos.delete": ("general", 50),
    "thumbnails.set": ("general", 50),
    "playlistItems.insert": ("general", 50),
    "playlists.insert": ("general", 50),
    "playlists.update": ("general", 50),
    "playlists.delete": ("general", 50),
    "playlistItems.update": ("general", 50),
    "playlistItems.delete": ("general", 50),
    "comments.insert": ("general", 50),
    "comments.setModerationStatus": ("general", 50),
    "comments.delete": ("general", 50),
}


class QuotaExceeded(RuntimeError):
    def __init__(self, bucket: str, reset_at: datetime):
        self.bucket = bucket
        self.reset_at = reset_at
        super().__init__(f"{bucket} quota unavailable until {reset_at.isoformat()}")


def quota_window(now: datetime) -> tuple[str, datetime]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Quota timestamp must be timezone-aware")
    day = now.astimezone(PACIFIC).date()
    reset = datetime.combine(day + timedelta(days=1), time.min, tzinfo=PACIFIC)
    return day.isoformat(), reset.astimezone(UTC)


class QuotaManager:
    def __init__(self, store: Store, project_id: str, limits: dict[str, int] | None = None):
        if not project_id:
            raise ValueError("Google project ID is required")
        self.store = store
        self.project_id = project_id
        self.limits = dict(DEFAULT_LIMITS if limits is None else limits)
        if self.limits.keys() != DEFAULT_LIMITS.keys() or any(
            type(n) is not int or n < 0 for n in self.limits.values()
        ):
            raise ValueError("Invalid quota limits")

    def reserve(self, endpoint: str, *, now: datetime | None = None) -> str:
        if endpoint not in COSTS:
            raise ValueError(f"Unregistered Data API endpoint: {endpoint}")
        bucket, cost = COSTS[endpoint]
        with self.store.transaction() as conn:
            day, reset = quota_window(now or datetime.now(UTC))
            row = conn.execute(
                "SELECT used,blocked FROM quota_usage WHERE project_id=? AND pt_date=? AND bucket=?",
                (self.project_id, day, bucket),
            ).fetchone()
            used, blocked = (row["used"], row["blocked"]) if row else (0, 0)
            if blocked or used + cost > self.limits[bucket]:
                raise QuotaExceeded(bucket, reset)
            conn.execute(
                "INSERT INTO quota_usage(project_id,pt_date,bucket,used) VALUES (?,?,?,?) "
                "ON CONFLICT(project_id,pt_date,bucket) DO UPDATE SET used=used+excluded.used",
                (self.project_id, day, bucket, cost),
            )
        return day

    def block(self, bucket: str, *, pt_date: str) -> None:
        """Call on confirmed upstream daily quota exhaustion, not transient rate limits."""
        if bucket not in self.limits:
            raise ValueError("Unknown quota bucket")
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO quota_usage(project_id,pt_date,bucket,used,blocked)"
                " VALUES (?,?,?,0,1) ON CONFLICT(project_id,pt_date,bucket)"
                " DO UPDATE SET blocked=1",
                (self.project_id, pt_date, bucket),
            )

    def snapshot(self, *, now: datetime | None = None) -> dict:
        day, reset = quota_window(now or datetime.now(UTC))
        with self.store.connection() as conn:
            rows = conn.execute(
                "SELECT bucket,used,blocked FROM quota_usage WHERE project_id=? AND pt_date=?",
                (self.project_id, day),
            ).fetchall()
        by_bucket = {row["bucket"]: row for row in rows}
        buckets = {}
        for bucket, limit in self.limits.items():
            row = by_bucket.get(bucket)
            used = row["used"] if row else 0
            blocked = bool(row["blocked"]) if row else False
            buckets[bucket] = {
                "limit": limit, "reserved": used, "blocked": blocked,
                "remaining": 0 if blocked else max(0, limit - used),
            }
        return {"pt_date": day, "reset_at": reset.isoformat(), "buckets": buckets,
                "source": "local_estimate"}
