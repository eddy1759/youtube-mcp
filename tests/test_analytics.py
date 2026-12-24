from datetime import UTC, date, datetime

import httpx
import pytest

from yt_mcp.analytics import report


def test_missing_data_is_not_zero():
    def handle(request):
        assert request.url.params["ids"] == "channel==MINE"
        assert request.url.params["maxResults"] == "25"
        assert request.url.params["filters"] == "insightTrafficSourceType==YT_SEARCH"
        return httpx.Response(200, json={"columnHeaders": []})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = report(client, "token", date(2025, 1, 1), date(2025, 1, 2), "search_terms")
        assert result["status"] == "NOT_COLLECTED"
        assert result["rows"] == []
    with (
        httpx.Client(transport=httpx.MockTransport(handle)) as client,
        pytest.raises(ValueError, match="Retention"),
    ):
        report(client, "token", date(2025, 1, 1), date(2025, 1, 2), "retention")


def test_future_dates_follow_pacific_time(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 1, 2, 3, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr("yt_mcp.analytics.datetime", Clock, raising=False)
    with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={}))) as client:
        report(client, "t", date(2026, 1, 1), date(2026, 1, 1), "overview")
        with pytest.raises(ValueError, match="date range"):
            report(client, "t", date(2026, 1, 1), date(2026, 1, 2), "overview")
