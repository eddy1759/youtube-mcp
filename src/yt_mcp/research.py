"""Bounded, attributed public evidence for host-led editorial research."""
import re
from datetime import UTC, datetime

from yt_mcp.youtube import YouTubeData

ORDERS = {"relevance", "date", "viewCount"}
DURATIONS = {"any", "short", "medium", "long"}
LIMITATIONS = [
    "YouTube search is a ranked sample, not a census or keyword search-volume estimate.",
    "Short duration filters are not a reliable Shorts classification.",
    "Private competitor retention, impressions, CTR, revenue and RPM are unavailable.",
    "Do not calculate derived API metrics without applicable YouTube approval.",
]


def filters(region: str | None, language: str | None) -> dict:
    if region and not re.fullmatch(r"[A-Z]{2}", region):
        raise ValueError("Region must be a two-letter uppercase country code")
    if language and not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})?", language):
        raise ValueError("Invalid relevance language")
    return {**({"regionCode": region} if region else {}),
            **({"relevanceLanguage": language} if language else {})}


def time_filter(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.utcoffset() is None:
        raise ValueError("Research dates must include timezone")
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def hydrate(api, token, items, kind, parts):
    ids = list(dict.fromkeys(item["id"][kind + "Id"] for item in items
                            if item.get("id", {}).get(kind + "Id")))
    if not ids:
        return []
    response = api.read(kind + "s.list", token, {"part": parts, "id": ",".join(ids)})
    found = {item["id"]: item for item in response.get("items", [])}
    return [found[i] for i in ids if i in found]


def search_topics(api: YouTubeData, token: str, query: str, max_results: int,
                  published_after: datetime | None = None, page_token: str | None = None,
                  *, order: str = "relevance", region: str | None = None,
                  language: str | None = None, duration: str = "any",
                  published_before: datetime | None = None,
                  channel_id: str | None = None) -> dict:
    if not 1 <= len(query.strip()) <= 200 or not 1 <= max_results <= 50:
        raise ValueError("Invalid research query")
    if order not in ORDERS or duration not in DURATIONS:
        raise ValueError("Invalid search order or duration")
    after, before = time_filter(published_after), time_filter(published_before)
    if after and before and published_after >= published_before:
        raise ValueError("Invalid publication window")
    if channel_id and not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel_id):
        raise ValueError("Invalid channel ID")
    params = {"part": "snippet", "type": "video", "q": query, "maxResults": max_results,
              "order": order, **filters(region, language)}
    for key, value in (("publishedAfter", after), ("publishedBefore", before),
                       ("pageToken", page_token), ("channelId", channel_id)):
        if value:
            params[key] = value
    if duration != "any":
        params["videoDuration"] = duration
    page = api.read("search.list", token, params)
    videos = hydrate(api, token, page.get("items", []), "video",
                     "snippet,statistics,contentDetails")
    return {"query": query, "videos": videos, "next_page_token": page.get("nextPageToken"),
            "source": "YouTube Data API", "filters": params, "limitations": LIMITATIONS}


def niche_evidence(api, token, queries: list[str], *, max_results: int = 15,
                   region: str | None = None, language: str | None = None,
                   published_after: datetime | None = None,
                   orders: list[str] | None = None) -> dict:
    if not 1 <= len(queries) <= 5 or not 1 <= max_results <= 25:
        raise ValueError("Use 1–5 queries and at most 25 results each")
    if len({q.strip().casefold() for q in queries}) != len(queries):
        raise ValueError("Duplicate research queries")
    orders = ["viewCount", "date"] if orders is None else orders
    if not 1 <= len(orders) <= 3 or len(set(orders)) != len(orders) or set(orders) - ORDERS:
        raise ValueError("Choose distinct supported search orders")
    if any(not 1 <= len(q.strip()) <= 200 for q in queries):
        raise ValueError("Invalid research query")
    filters(region, language)
    time_filter(published_after)
    samples = []
    for query in queries:
        for order in orders:
            samples.append(search_topics(api, token, query, max_results, published_after,
                                         order=order, region=region, language=language))
    return {"samples": samples, "source": "YouTube Data API",
            "sampling_orders": orders, "search_calls": len(samples),
            "limitations": LIMITATIONS,
            "host_task": "Identify recurring editorial themes and underserved questions qualitatively; "
                         "separate hypotheses from observed evidence. Do not invent search volume or RPM."}


def search_channels(api, token, query: str, max_results: int = 15,
                    page_token: str | None = None) -> dict:
    if not 1 <= len(query.strip()) <= 200 or not 1 <= max_results <= 50:
        raise ValueError("Invalid channel search")
    params = {"part": "snippet", "type": "channel", "q": query, "maxResults": max_results}
    if page_token:
        params["pageToken"] = page_token
    page = api.read("search.list", token, params)
    channels = hydrate(api, token, page.get("items", []), "channel",
                       "snippet,statistics,contentDetails")
    return {"channels": channels, "source": "YouTube Data API",
            "next_page_token": page.get("nextPageToken"), "limitations": LIMITATIONS}


def competitor_videos(api, token, channel_id: str, max_results: int = 25,
                      page_token: str | None = None) -> dict:
    if not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", channel_id) or not 1 <= max_results <= 50:
        raise ValueError("Invalid channel or page size")
    result = api.read("channels.list", token, {
        "part": "snippet,statistics,contentDetails", "id": channel_id,
    })
    items = result.get("items", [])
    if len(items) != 1 or items[0]["id"] != channel_id:
        raise ValueError("CHANNEL_NOT_FOUND")
    profile = items[0]
    params = {"part": "contentDetails", "maxResults": max_results,
              "playlistId": profile["contentDetails"]["relatedPlaylists"]["uploads"]}
    if page_token:
        params["pageToken"] = page_token
    page = api.read("playlistItems.list", token, params)
    entries = [{"id": {"videoId": row["contentDetails"]["videoId"]}}
               for row in page.get("items", []) if row.get("contentDetails", {}).get("videoId")]
    videos = hydrate(api, token, entries, "video", "snippet,statistics,contentDetails,status")
    return {"channel": profile, "videos": [v for v in videos
            if v.get("snippet", {}).get("channelId") == channel_id
            and v.get("status", {}).get("privacyStatus") == "public"],
            "next_page_token": page.get("nextPageToken"), "source": "YouTube Data API",
            "limitations": LIMITATIONS}


def popular_videos(api, token, region: str, category_id: str | None = None,
                   max_results: int = 25, page_token: str | None = None) -> dict:
    if not region or not 1 <= max_results <= 50:
        raise ValueError("Invalid chart parameters")
    params = {"part": "snippet,statistics,contentDetails", "chart": "mostPopular",
              "maxResults": max_results, **filters(region, None)}
    if category_id:
        if not re.fullmatch(r"[0-9]{1,4}", category_id):
            raise ValueError("Invalid category")
        params["videoCategoryId"] = category_id
    if page_token:
        params["pageToken"] = page_token
    result = api.read("videos.list", token, params)
    return {"videos": result.get("items", []), "next_page_token": result.get("nextPageToken"),
            "source": "YouTube Data API mostPopular chart (music, movies and gaming only)", "limitations": LIMITATIONS}
