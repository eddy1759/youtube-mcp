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
