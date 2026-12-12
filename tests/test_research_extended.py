from datetime import UTC, datetime

import pytest

from yt_mcp.research import competitor_videos, niche_evidence, search_topics


class API:
    def __init__(self):
        self.calls = []

    def read(self, endpoint, token, params):
        self.calls.append((endpoint, params))
        if endpoint == "search.list":
            return {"items": [{"id": {"videoId": "v"}}], "nextPageToken": "next"}
        if endpoint == "channels.list":
            return {"items": [{"id": "UC" + "a" * 22,
                    "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}
        if endpoint == "playlistItems.list":
            return {"items": [{"contentDetails": {"videoId": "v"}}]}
        return {"items": [{"id": "v", "snippet": {"channelId": "UC" + "a" * 22},
                           "status": {"privacyStatus": "private"}}]}


def test_research_filters_and_bounds():
    api = API()
    result = search_topics(api, "t", "history", 10, datetime(2025, 1, 1, tzinfo=UTC),
                           order="viewCount", region="US", language="en", duration="long")
    assert result["next_page_token"] == "next"
    assert api.calls[0][1]["regionCode"] == "US"
    assert api.calls[0][1]["publishedAfter"].endswith("Z")
    with pytest.raises(ValueError):
        niche_evidence(api, "t", ["same", "Same"])


def test_competitor_private_video_not_returned():
    assert competitor_videos(API(), "t", "UC" + "a" * 22)["videos"] == []


def test_niche_samples_recent_and_high_view_results():
    api = API()
    result = niche_evidence(api, "t", ["history", "archaeology"], max_results=5)
    assert result["search_calls"] == 4
    assert [s["filters"]["order"] for s in result["samples"]] == [
        "viewCount", "date", "viewCount", "date",
    ]
