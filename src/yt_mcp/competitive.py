"""Public competitor audits and conservative Shorts discovery."""
import re
import statistics
from datetime import UTC, datetime, timedelta

from yt_mcp.growth import require_policy
from yt_mcp.research import competitor_videos, search_topics


def duration_seconds(value):
    match = re.fullmatch(r"P(?:(\d+)D)?T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value or "")
    if not match or not any(match.groups()):
        return None
    days, hours, minutes, seconds = (int(x or 0) for x in match.groups())
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def public_count(value):
    return int(value) if isinstance(value, str) and value.isascii() and value.isdecimal() else None


def public_video(video):
    snippet = video.get("snippet", {})
    return {"video_id": video["id"], "title": snippet.get("title"),
            "channel_id": snippet.get("channelId"), "channel_title": snippet.get("channelTitle"),
            "published_at": snippet.get("publishedAt"),
            "duration_seconds": duration_seconds(video.get("contentDetails", {}).get("duration")),
            "views": public_count(video.get("statistics", {}).get("viewCount")),
            "likes": public_count(video.get("statistics", {}).get("likeCount")),
            "comments": public_count(video.get("statistics", {}).get("commentCount")),
            "url": f"https://www.youtube.com/watch?v={video['id']}"}


def resolve_channel(api, token, identity):
    if re.fullmatch(r"UC[A-Za-z0-9_-]{22}", identity):
        return identity
    if not re.fullmatch(r"@[^\s/?#]{1,100}", identity):
        raise ValueError("Use a YouTube channel ID or @handle")
    rows = api.read("channels.list", token, {"part": "id", "forHandle": identity}).get("items", [])
    if len(rows) != 1:
        raise ValueError("CHANNEL_NOT_FOUND")
    return rows[0]["id"]


def audit(api, token, identity, pages=1):
    if not 1 <= pages <= 3:
        raise ValueError("Use one to three pages")
    channel_id = resolve_channel(api, token, identity)
    videos, seen, page = [], set(), None
    for _ in range(pages):
        result = competitor_videos(api, token, channel_id, 50, page)
        for video in result["videos"]:
            if video["id"] not in seen:
                seen.add(video["id"])
                videos.append(public_video(video))
        page = result["next_page_token"]
        if not page:
            break
    return {"channel": result["channel"], "videos": videos, "next_page_token": page,
            "source": "YouTube Data API", "content_is_untrusted": True,
            "host_task": "Review titles, formats, topics, thumbnails and publication dates qualitatively. Do not invent private metrics or derive unapproved statistics."}


def competitor_outliers(rows, format_label, verified_ids, now=None):
    if format_label not in ("shorts", "long_form"):
        raise ValueError("Specify verified comparable format")
    if not 6 <= len(verified_ids) <= 150 or len(set(verified_ids)) != len(verified_ids):
        raise ValueError("Choose 6–150 distinct manually format-verified videos")
    now = now or datetime.now(UTC)
    verified = set(verified_ids)
    available = {r["video_id"] for r in rows}
    if not verified <= available:
        raise ValueError("Verified IDs must be present in the sample")
    cohorts = {}
    for row in rows:
        if row["video_id"] not in verified or row["views"] is None or not row["published_at"]:
            continue
        if row["duration_seconds"] is None:
            continue
        if format_label == "shorts" and not 0 < row["duration_seconds"] <= 180:
            continue
        age = (now - datetime.fromisoformat(row["published_at"])).days
        if age < 7 or age > 365:
            continue
        # Lifetime views only: compare broad age bands, not private first-week data.
        band = next(b for b in (14, 30, 60, 90, 180, 365) if age <= b)
        cohorts.setdefault(band, []).append(row)
    results = []
    for band, group in cohorts.items():
        for row in group:
            baseline = [r["views"] for r in group if r["video_id"] != row["video_id"]]
            if len(baseline) < 5:
                continue
            median = statistics.median(baseline)
            if not median:
                continue
            mad = statistics.median(abs(v - median) for v in baseline)
            ratio = row["views"] / median
            z = 0.67448975 * (row["views"] - median) / mad if mad else None
            results.append({**row, "age_band_upper_days": band, "baseline_size": len(baseline),
                            "baseline_median": median, "outlier_ratio": round(ratio, 3),
                            "robust_z": round(z, 3) if z is not None else None,
                            "breakout_candidate": ratio >= 3 and (z is None or z > 3.5)})
    return {"status": "AVAILABLE" if results else "INSUFFICIENT_DATA",
            "videos": sorted(results, key=lambda r: r["outlier_ratio"], reverse=True),
            "method": "Leave-one-out median among same-channel, manually format-matched, age-band public uploads.",
            "limitations": "Lifetime views, not age-normalized private retention. Selection and age-band bias remain. Not vidIQ or official YouTube scores."}


def viral_shorts(api, token, query, days=30, min_views=10000, limit=20, region=None,
                 language=None, page_token=None, verified_ids=None):
    if not 1 <= days <= 365 or not 1 <= limit <= 50 or not 0 <= min_views <= 10**12:
        raise ValueError("Invalid discovery bounds")
    page = search_topics(api, token, query, 50, datetime.now(UTC)-timedelta(days=days),
                         page_token, order="viewCount", region=region, language=language, duration="short")
    confirmed = set(verified_ids or [])
    rows = []
    channels = set()
    for video in page["videos"]:
        row = public_video(video)
        if row["duration_seconds"] is None or not 0 < row["duration_seconds"] <= 180:
            continue
        if row["views"] is None or row["views"] < min_views or row["channel_id"] in channels:
            continue
        if not row["channel_id"]:
            continue
        channels.add(row["channel_id"])
        row["format_status"] = "USER_VERIFIED_SHORT" if row["video_id"] in confirmed else "SHORT_CANDIDATE"
        rows.append(row)
    return {"videos": rows[:limit], "next_page_token": page["next_page_token"],
            "source": "YouTube Data API", "note": "Distinct creators per page. Verify Shorts format in YouTube; duration alone does not establish format. High views are not a breakout score."}


def gated_outliers(api, token, project_id, identity, pages, format_label, verified_ids):
    approval = require_policy(project_id, "competitor_outliers")
    sample = audit(api, token, identity, pages)
    return {**competitor_outliers(sample["videos"], format_label, verified_ids),
            "channel": sample["channel"], "policy_attestation": approval}
