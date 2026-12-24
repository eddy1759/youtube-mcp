"""Official analytics reports, without fabricated values or derived metrics."""
from datetime import date, datetime

import httpx

from yt_mcp.quota import PACIFIC
from yt_mcp.youtube import YouTubeAPIError

BASE = "https://youtubeanalytics.googleapis.com/v2/reports"
PRESETS = {
    "revenue_daily": ("views,estimatedRevenue,estimatedAdRevenue,cpm,monetizedPlaybacks", "day", "day"),
    "engagement": ("engagedViews,views,averageViewPercentage,likes,comments,shares", "", ""),
    "first_window": ("views,estimatedMinutesWatched,averageViewDuration", "", ""),
    "overview": ("views,estimatedMinutesWatched,averageViewDuration,subscribersGained,subscribersLost", "", ""),
    "daily": ("views,estimatedMinutesWatched,subscribersGained,subscribersLost", "day", "day"),
    "top_videos": ("views,estimatedMinutesWatched,averageViewDuration", "video", "-views"),
    "traffic_sources": ("views,estimatedMinutesWatched", "insightTrafficSourceType", "-views"),
    "search_terms": ("views,estimatedMinutesWatched", "insightTrafficSourceDetail", "-views"),
    "geography": ("views,estimatedMinutesWatched", "country", "-views"),
    "devices": ("views,estimatedMinutesWatched", "deviceType", "-views"),
    "demographics": ("viewerPercentage", "ageGroup,gender", ""),
    "subscription": ("views,estimatedMinutesWatched", "subscribedStatus", ""),
    "retention": ("audienceWatchRatio,relativeRetentionPerformance", "elapsedVideoTimeRatio",
                  "elapsedVideoTimeRatio"),
}


def report(client: httpx.Client, token: str, start: date, end: date, preset: str,
           video_id: str | None = None, max_results: int = 50, start_index: int = 1) -> dict:
    if start > end or end > datetime.now(PACIFIC).date():
        raise ValueError("Invalid analytics date range")
    if preset not in PRESETS or not 1 <= max_results <= 200 or start_index < 1:
        raise ValueError("Invalid analytics query")
    if preset == "search_terms":
        max_results = min(max_results, 25)  # The API rejects larger traffic-source detail pages.
    metrics, dimensions, sort = PRESETS[preset]
    if preset == "retention" and not video_id:
        raise ValueError("Retention requires a video ID")
    if video_id and (len(video_id) != 11 or not all(
        c.isascii() and (c.isalnum() or c in "_-") for c in video_id
    )):
        raise ValueError("Invalid video ID")
    params = {"ids": "channel==MINE", "startDate": start.isoformat(),
              "endDate": end.isoformat(), "metrics": metrics,
              "maxResults": str(max_results), "startIndex": str(start_index)}
    if dimensions:
        params["dimensions"] = dimensions
    if sort:
        params["sort"] = sort
    filters = []
    if video_id:
        filters.append(f"video=={video_id}")
    if preset == "search_terms":
        filters.append("insightTrafficSourceType==YT_SEARCH")
    if filters:
        params["filters"] = ";".join(filters)
    try:
        response = client.get(BASE, params=params, headers={"Authorization": f"Bearer {token}"},
                              timeout=30, follow_redirects=False)
    except httpx.HTTPError:
        raise YouTubeAPIError("ANALYTICS_NETWORK_ERROR") from None
    if not response.is_success:
        raise YouTubeAPIError(f"ANALYTICS_HTTP_{response.status_code}")
    result = response.json()
    rows = result.get("rows", [])
    return {"status": "AVAILABLE" if rows else "NOT_COLLECTED",
            "source": "YouTube Analytics API", "preset": preset,
            "start_date": start.isoformat(), "end_date": end.isoformat(),
            "columns": result.get("columnHeaders", []), "rows": rows,
            "next_start_index": start_index + len(rows) if len(rows) == max_results else None}
