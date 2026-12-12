import httpx
import pytest

from yt_mcp.reporting import download_url, report_rows


def test_report_rows_are_bounded_and_paginated():
    def handle(request):
        if "/reports/" in request.url.path:
            return httpx.Response(200, json={
                "downloadUrl": "https://youtubereporting.googleapis.com/v1/media/test",
            })
        return httpx.Response(200, content=b"day,views\n1,5\n2,8\n3,10\n")

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = report_rows(client, "token", "job", "report", 1, 1)
    assert result["rows"] == [["2", "8"]]
    assert result["next_offset"] == 2


def test_reject_arbitrary_download_host():
    with pytest.raises(ValueError):
        download_url("https://example.com/report")
