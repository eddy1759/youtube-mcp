"""Owned-channel growth evidence and explicitly policy-gated comparative metrics."""
import json
import os
import statistics
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from yt_mcp.analytics import report
from yt_mcp.community import identifier
from yt_mcp.reporting import report_rows, request
from yt_mcp.youtube import YouTubeAPIError

PT = ZoneInfo("America/Los_Angeles")


def safe_report(client, token, start, end, preset, video_id=None, maximum=50):
    try:
        return report(client, token, start, end, preset, video_id, maximum)
    except YouTubeAPIError as exc:
        code = str(exc)
        status = ("NOT_AUTHORIZED" if code in ("ANALYTICS_HTTP_401", "ANALYTICS_HTTP_403")
                  else "UNSUPPORTED_OR_INVALID" if code == "ANALYTICS_HTTP_400"
                  else "TEMPORARILY_UNAVAILABLE")
        return {"preset": preset, "status": status, "error_code": code, "rows": [],
                "start_date": start.isoformat(), "end_date": end.isoformat()}


def window(start, end):
    if start > end or end > datetime.now(PT).date() - timedelta(days=1):
        raise ValueError("Use a completed date range in Pacific time")
    days = (end - start).days + 1
    if days > 90:
        raise ValueError("Growth windows are limited to 90 days")
    return start - timedelta(days=days), start - timedelta(days=1)


def growth_context(api, read_token, analytics_token, channel, start, end, video_id=None):
    previous_start, previous_end = window(start, end)
    if video_id:
        subject = api.owned_video(read_token, channel, video_id)
        presets = ("overview", "engagement", "daily", "traffic_sources", "search_terms", "retention",
                   "subscription")
    else:
        subject = api.read("channels.list", read_token, {
            "part": "snippet,statistics,contentDetails", "id": channel["youtube_id"],
        }).get("items", [])
        presets = ("overview", "engagement", "daily", "top_videos", "traffic_sources", "search_terms",
                   "geography", "devices", "subscription")
    current = {p: safe_report(api.client, analytics_token, start, end, p, video_id,
                              200 if p in ("retention", "daily") else 50) for p in presets}
    prior = {p: safe_report(api.client, analytics_token, previous_start, previous_end, p, video_id, 200)
             for p in ("overview", "daily")}
    return {"channel": channel["alias"], "video_id": video_id, "subject": subject,
            "current": current, "comparison": prior, "source": "YouTube APIs",
            "derived_metrics_enabled": False,
            "limitations": [
                "Missing or inaccessible reports are not zero; recent data may be incomplete.",
                "Impressions and CTR require compatible official Reporting API reports.",
                "Audience activity by hour is not provided by these Analytics API reports.",
                "No causal claim, score, projected earnings or invented search volume.",
            ],
            "host_task": (
                "Describe observable evidence and editorial hypotheses for topic choice, "
                "retention, search discovery, audience fit and packaging. Cite the actual reports. "
                "Do not calculate custom derived API metrics without policy approval. "
                "Propose specific actions and distinguish evidence from hypotheses."
            )}


class PolicyRevoked(ValueError):
    """The approval file was read and explicitly no longer covers this use."""


def require_policy(project_id, capability):
    # This is an owner-controlled configuration, not a grant of permission by this application.
    value = os.environ.get("YT_MCP_DERIVED_METRICS_APPROVAL_FILE", "")
    path = Path(value)
    if not value or not path.is_absolute():
        raise ValueError("DERIVED_METRICS_POLICY_APPROVAL_REQUIRED")
    config = json.loads(path.read_text(encoding="utf-8"))
    if config.get("project_id") != project_id:
        raise ValueError("DERIVED_METRICS_POLICY_APPROVAL_REQUIRED")
    if (not config.get("approval_reference")
            or config.get("owner_attests_approved") is not True
            or capability not in config.get("approved_capabilities", [])):
        raise PolicyRevoked("DERIVED_METRICS_POLICY_APPROVAL_REQUIRED")
    expiry = date.fromisoformat(config["review_expires_on"])
    if expiry < datetime.now(UTC).date():
        raise PolicyRevoked("DERIVED_METRICS_POLICY_REVIEW_EXPIRED")
    return {"approval_reference": config["approval_reference"],
            "review_expires_on": expiry.isoformat()}


def views_from(report_result):
    if report_result.get("status") != "AVAILABLE" or len(report_result.get("rows", [])) != 1:
        return None
    names = [c["name"] for c in report_result.get("columns", [])]
    if "views" not in names:
        return None
    value = report_result["rows"][0][names.index("views")]
    return value if type(value) in (int, float) and value >= 0 else None


def cohort_evidence(api, read_token, analytics_token, channel, video_ids, format_label, timezone):
    if not 5 <= len(video_ids) <= 20 or len(set(video_ids)) != len(video_ids):
        raise ValueError("Choose 5–20 distinct owned videos of the same format")
    if format_label not in ("long_form", "shorts"):
        raise ValueError("Specify a consistent manually verified video format")
    zone = ZoneInfo(timezone)
    rows = []
    for video_id in video_ids:
        video = api.owned_video(read_token, channel, video_id)
        if video["status"].get("privacyStatus") != "public":
            raise ValueError("Cohort must contain public owned videos only")
        published = datetime.fromisoformat(video["snippet"]["publishedAt"])
        start = published.astimezone(PT).date() + timedelta(days=1)
        end = start + timedelta(days=6)
        # Avoid partial current days and provide a conservative reporting-lag buffer.
        if end > datetime.now(PT).date() - timedelta(days=4):
            raise ValueError("Every cohort member needs seven complete post-publish days and reporting lag")
        result = safe_report(api.client, analytics_token, start, end, "first_window", video_id)
        rows.append({"video_id": video_id, "title": video["snippet"]["title"],
                     "published_at": published.astimezone(zone).isoformat(),
                     "first_window": result, "views": views_from(result)})
    return rows


def compare_cohort(rows):
    valid = [r for r in rows if r["views"] is not None]
    if len(valid) < 5:
        return {"status": "INSUFFICIENT_DATA", "sample_size": len(valid)}
    values = [r["views"] for r in valid]
    median = statistics.median(values)
    mad = statistics.median(abs(v - median) for v in values)
    if median <= 0:
        return {"status": "INSUFFICIENT_BASELINE", "sample_size": len(valid)}
    results = []
    for row in valid:
        value = row["views"]
        z = 0.67448975 * (value-median) / mad if mad > 0 else None
        results.append({"video_id": row["video_id"], "title": row["title"], "views": value,
                        "relative_to_cohort_median": round(value/median, 3),
                        "robust_z": round(z, 3) if z is not None else None,
                        "high_outlier": z > 3.5 if z is not None else None})
    return {"status": "AVAILABLE", "sample_size": len(valid), "cohort_median": median,
            "median_absolute_deviation": mad,
            "videos": sorted(results, key=lambda r: r["views"], reverse=True)}


def timing_context(rows):
    groups = {}
    for row in rows:
        if row["views"] is None:
            continue
        published = datetime.fromisoformat(row["published_at"])
        # Coarse six-hour local time bins; no audience-online hour inference.
        key = (published.weekday(), published.hour // 6 * 6)
        groups.setdefault(key, []).append(row["views"])
    bins = [{"weekday": day, "local_hour_start": hour, "sample_size": len(values),
             "median_first_week_views": statistics.median(values)}
            for (day, hour), values in groups.items() if len(values) >= 3]
    bins.sort(key=lambda b: b["median_first_week_views"], reverse=True)
    return {"status": "AVAILABLE" if len(bins) >= 2 else "INSUFFICIENT_DATA",
            "bins": bins, "recommendation": bins[0] if len(bins) >= 2 else None,
            "limitations": "Observational historical association, not audience-online times or causal evidence."}


def derived_growth(api, read_token, analytics_token, channel, video_ids, format_label, timezone):
    policy = require_policy(channel["project_id"], "owned_video_cohort")
    rows = cohort_evidence(api, read_token, analytics_token, channel, video_ids, format_label, timezone)
    return {"source": "Local derived analysis of authorized YouTube Analytics data",
            "disclaimer": "Custom metrics are not official YouTube metrics or approved by Google as values.",
            "policy_attestation": policy, "format_label": format_label, "timezone": timezone,
            "method": "Compare seven complete Pacific-time days following publication.",
            "outliers": compare_cohort(rows), "publish_time": timing_context(rows),
            "evidence": rows, "limitations": [
                "Manually matched format cohort; topic, duration and distribution can confound comparison.",
                "No competitor revenue, causal prediction, or guarantee of future performance.",
            ]}


def reach_evidence(client, token, channel, job_id, report_id, video_id=None, limit=100, offset=0):
    job = request(client, token, "GET", f"/jobs/{identifier(job_id)}")
    if job.get("reportTypeId") != "channel_reach_basic_a1":
        raise ValueError("Select a channel_reach_basic_a1 reporting job")
    data = report_rows(client, token, job_id, report_id, limit, offset)
    columns = data["columns"]
    required = ("date", "channel_id", "video_id", "video_thumbnail_impressions",
                "video_thumbnail_impressions_ctr")
    if not columns and not data["rows"]:
        return {**data, "source": "YouTube Reporting API channel_reach_basic_a1"}
    if not set(required) <= set(columns):
        raise ValueError("Unexpected reach report schema")
    indices = [columns.index(name) for name in required]
    output = []
    for row in data["rows"]:
        if len(row) != len(columns):
            raise ValueError("Malformed reach report row")
        selected = [row[i] for i in indices]
        if selected[1] != channel["youtube_id"] or (video_id and selected[2] != video_id):
            continue
        output.append(selected)
    return {**data, "columns": list(required), "rows": output,
            "status": "AVAILABLE" if output else "NOT_COLLECTED_ON_PAGE",
            "source": "YouTube Reporting API channel_reach_basic_a1",
            "note": "Official CSV values, no aggregation; continue pagination even on an empty page."}
