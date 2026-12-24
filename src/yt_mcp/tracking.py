"""Owner-opted competitor snapshots with explicit history approval and bounded retention."""
import re
import time
from datetime import UTC, datetime

import httpx

from yt_mcp.auth import access_token
from yt_mcp.channels import Channels
from yt_mcp.competitive import public_count
from yt_mcp.growth import PolicyRevoked, require_policy
from yt_mcp.publishing import deferring
from yt_mcp.quota import QuotaManager
from yt_mcp.youtube import YouTubeData


def watch(store, owner, target, days=30):
    require_policy(owner["project_id"], "competitor_history")
    if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", target) or not 1 <= days <= 365:
        raise ValueError("Invalid channel ID or retention")
    if days > 30:
        require_policy(owner["project_id"], "extended_statistics_storage")
    with store.transaction() as conn:
        count = conn.execute("SELECT count(*) FROM competitor_watch WHERE owner_id=?",
                             (owner["id"],)).fetchone()[0]
        existing = conn.execute("SELECT 1 FROM competitor_watch WHERE owner_id=? AND target_id=?",
                                (owner["id"], target)).fetchone()
        if count >= 25 and not existing:
            raise ValueError("Watchlist limited to 25 channels")
        conn.execute("INSERT INTO competitor_watch VALUES (?,?,?,?) ON CONFLICT(owner_id,target_id)"
                     " DO UPDATE SET retention_days=excluded.retention_days",
                     (owner["id"], target, days, time.time()))
    purge(store)
    return {"target_id": target, "retention_days": days}


def unwatch(store, owner, target):
    with store.transaction() as conn:
        conn.execute("DELETE FROM competitor_watch WHERE owner_id=? AND target_id=?",
                     (owner["id"], target))
    return {"status": "removed", "target_id": target}


def purge(store):
    now = time.time()
    with store.transaction() as conn:
        rows = conn.execute("SELECT w.*,c.project_id FROM competitor_watch w"
                            " JOIN channels c ON c.id=w.owner_id").fetchall()
        for row in rows:
            days = row["retention_days"]
            try:
                require_policy(row["project_id"], "competitor_history")
                if days > 30:
                    require_policy(row["project_id"], "extended_statistics_storage")
            except PolicyRevoked:
                # Approval expired or withdrawn: remove snapshots, preserve owner watchlist.
                days = 0
            except (ValueError, OSError, KeyError, TypeError):
                # This process cannot see a usable approval file. Access stays blocked, but history
                # cannot be collected again, so only the normal age limit applies.
                pass
            conn.execute("DELETE FROM competitor_snapshots WHERE owner_id=? AND target_id=?"
                         " AND collected_at<=?", (row["owner_id"], row["target_id"], now-days*86400))


def list_watch(store, owner):
    purge(store)
    with store.connection() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT target_id,retention_days FROM competitor_watch WHERE owner_id=? ORDER BY target_id",
            (owner["id"],))]


def history(store, owner, target):
    purge(store)
    require_policy(owner["project_id"], "competitor_history")
    with store.connection() as conn:
        rows = conn.execute("SELECT day,collected_at,subscriber_count,view_count,video_count"
                            " FROM competitor_snapshots WHERE owner_id=? AND target_id=? ORDER BY day",
                            (owner["id"], target)).fetchall()
    return {"target_id": target, "snapshots": [dict(r) for r in rows],
            "source": "YouTube Data API", "note": "Observed snapshots only, no retroactive backfill. Subscriber counts may be rounded or hidden."}


def collect(store, owner, api, token, target, claim=None, lost=None):
    require_policy(owner["project_id"], "competitor_history")
    with store.connection() as conn:
        watch_row = conn.execute("SELECT * FROM competitor_watch WHERE owner_id=? AND target_id=?",
                                 (owner["id"], target)).fetchone()
        if not watch_row:
            raise ValueError("CHANNEL_NOT_TRACKED")
    if watch_row["retention_days"] > 30:
        require_policy(owner["project_id"], "extended_statistics_storage")
    result = api.read("channels.list", token, {"part": "statistics", "id": target})
    rows = result.get("items", [])
    if len(rows) != 1 or rows[0]["id"] != target:
        raise ValueError("CHANNEL_UNAVAILABLE")
    stats = rows[0]["statistics"]
    now = datetime.now(UTC)
    require_policy(owner["project_id"], "competitor_history")
    with store.transaction() as conn:
        if claim is not None:
            lease = conn.execute("SELECT 1 FROM jobs WHERE id=? AND owner=? AND fence=?"
                                 " AND status='running' AND lease_until>?",
                                 (claim.id, claim.owner, claim.fence, time.time())).fetchone()
            if not lease or lost.is_set():
                raise ValueError("LEASE_LOST")
        # Do not resurrect removed or replaced watchlist entries after network I/O.
        current = conn.execute("SELECT * FROM competitor_watch WHERE owner_id=? AND target_id=?",
                               (owner["id"], target)).fetchone()
        if not current or current["created_at"] != watch_row["created_at"]:
            raise ValueError("WATCHLIST_CHANGED")
        if current["retention_days"] > 30:
            require_policy(owner["project_id"], "extended_statistics_storage")
        conn.execute("INSERT INTO competitor_snapshots VALUES (?,?,?,?,?,?,?)"
                     " ON CONFLICT(owner_id,target_id,day) DO UPDATE SET"
                     " collected_at=excluded.collected_at,subscriber_count=excluded.subscriber_count,"
                     " view_count=excluded.view_count,video_count=excluded.video_count",
                     (owner["id"], target, now.date().isoformat(), now.timestamp(),
                      None if stats.get("hiddenSubscriberCount") else public_count(stats.get("subscriberCount")),
                      public_count(stats.get("viewCount")), public_count(stats.get("videoCount"))))
    return {"status": "collected", "day": now.date().isoformat()}


def schedule_daily(store):
    purge(store)
    today = datetime.now(UTC).date().isoformat()
    with store.connection() as conn:
        rows = conn.execute("SELECT w.*,c.alias,c.project_id FROM competitor_watch w"
                            " JOIN channels c ON c.id=w.owner_id").fetchall()
    for row in rows:
        try:
            require_policy(row["project_id"], "competitor_history")
            if row["retention_days"] > 30:
                require_policy(row["project_id"], "extended_statistics_storage")
        except (ValueError, OSError, KeyError, TypeError):
            continue
        store.enqueue("competitor_snapshot", f"{row['owner_id']}:{row['target_id']}:{today}:{row['created_at']}",
                      {"owner_id": row["owner_id"], "alias": row["alias"], "target_id": row["target_id"],
                       "created_at": row["created_at"], "day": today})


def tracking_handler(store):
    def execute(claim, lost):
        p = claim.payload
        owner = Channels(store).resolve(p["alias"])
        if owner["id"] != p["owner_id"] or lost.is_set():
            raise ValueError("CHANNEL_CHANGED")
        if p["day"] != datetime.now(UTC).date().isoformat():
            return {"status": "expired_daily_job"}
        with store.connection() as conn:
            row = conn.execute("SELECT created_at FROM competitor_watch WHERE owner_id=? AND target_id=?",
                               (owner["id"], p["target_id"])).fetchone()
        if not row or row["created_at"] != p["created_at"]:
            return {"status": "watch_removed"}
        with deferring(), httpx.Client() as client:
            return collect(store, owner, YouTubeData(QuotaManager(store, owner["project_id"]), client),
                           access_token(store, owner), p["target_id"], claim, lost)
    return execute
