from datetime import UTC, datetime

from yt_mcp.competitive import competitor_outliers, duration_seconds


def test_duration_and_leave_one_out():
    assert duration_seconds("PT2M59S") == 179
    assert duration_seconds("PT1H") == 3600
    assert duration_seconds("P0D") is None
    rows = [{"video_id": str(i), "views": n, "duration_seconds": 30,
             "published_at": "2026-01-01T00:00:00+00:00"}
            for i, n in enumerate([10, 11, 12, 13, 14, 200])]
    result = competitor_outliers(rows, "shorts", [r["video_id"] for r in rows],
                                 datetime(2026, 1, 11, tzinfo=UTC))
    assert result["videos"][0]["video_id"] == "5"
    assert result["videos"][0]["breakout_candidate"]
    assert result["videos"][0]["baseline_median"] == 12


def test_shorts_candidates_distinct_creators(monkeypatch):
    from yt_mcp.competitive import viral_shorts

    def video(i, channel, duration, views):
        return {"id": i, "snippet": {"channelId": channel}, "contentDetails": {"duration": duration},
                "statistics": {"viewCount": views}}

    monkeypatch.setattr("yt_mcp.competitive.search_topics", lambda *a, **k: {
        "videos": [video("a", "c1", "PT30S", "100000"), video("b", "c1", "PT25S", "90000"),
                   video("c", "c2", "PT3M1S", "80000"), video("d", "c3", "PT1M", "70000")],
        "next_page_token": "next",
    })
    result = viral_shorts(None, "t", "AI", verified_ids=["d"])
    assert [r["video_id"] for r in result["videos"]] == ["a", "d"]
    assert result["videos"][0]["format_status"] == "SHORT_CANDIDATE"
    assert result["videos"][1]["format_status"] == "USER_VERIFIED_SHORT"
