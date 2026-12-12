"""Raw public search evidence. No competitor revenue or derived scores."""
from datetime import datetime

from yt_mcp.youtube import YouTubeData


def search_topics(api: YouTubeData, token: str, query: str, max_results: int,
                  published_after: datetime | None = None, page_token: str | None = None) -> dict:
    if not 1 <= len(query.strip()) <= 200 or not 1 <= max_results <= 50:
        raise ValueError("Invalid research query")
    params = {"part": "snippet", "type": "video", "q": query, "maxResults": max_results,
              "order": "relevance"}
    if published_after:
        if published_after.utcoffset() is None:
            raise ValueError("published_after must include a timezone")
        params["publishedAfter"] = published_after.isoformat()
    if page_token:
        params["pageToken"] = page_token
    page = api.read("search.list", token, params)
    ids = list(dict.fromkeys(
        item["id"]["videoId"] for item in page.get("items", [])
        if item.get("id", {}).get("videoId")
    ))
    videos = []
    if ids:
        details = api.read("videos.list", token, {
            "part": "snippet,statistics,contentDetails", "id": ",".join(ids),
        })
        by_id = {v["id"]: v for v in details.get("items", [])}
        videos = [by_id[i] for i in ids if i in by_id]
    return {"query": query, "videos": videos, "next_page_token": page.get("nextPageToken"),
            "limitations": ["Ranked search sample, not a census",
                            "Private competitor revenue and retention are unavailable",
                            "Derived performance metrics are disabled"]}
