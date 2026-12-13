import httpx

from yt_mcp.growth import reach_evidence


def test_reach_filters_channel_and_keeps_official_values():
    def handle(request):
        if request.url.path.endswith("/jobs/j"):
            return httpx.Response(200, json={"reportTypeId": "channel_reach_basic_a1"})
        if "/reports/" in request.url.path:
            return httpx.Response(200, json={
                "downloadUrl": "https://youtubereporting.googleapis.com/v1/media/test",
            })
        return httpx.Response(200, content=(
            b"date,channel_id,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr\n"
            b"20260101,UC1,v1,120,0.05\n20260101,UC2,v2,300,0.12\n"
        ))

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = reach_evidence(client, "t", {"youtube_id": "UC1"}, "j", "r")
    assert result["rows"] == [["20260101", "UC1", "v1", "120", "0.05"]]
    assert result["status"] == "AVAILABLE"
