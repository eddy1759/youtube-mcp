import json

import httpx
import pytest

from yt_mcp.keywords import competition_score, keyword_data, opportunity_score


def test_provider_estimates_and_history():
    def handle(request):
        assert request.url.path == "/v2/search/volume/youtube"
        assert json.loads(request.content)["keyword"] == ["ai servers"]
        return httpx.Response(200, json={"results": {"ai servers": {"string": "ai servers",
            "volume": 1200, "m1": 100, "m1_year": 2026, "m1_month": 9, "cmp": 0.9}}})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = keyword_data(client, "test", ["ai servers"])
    assert result["keywords"][0]["estimated_monthly_searches"] == 1200
    assert result["keywords"][0]["monthly_history"][0]["month"] == "2026-09"
    assert "competition" not in result["keywords"][0]


def test_missing_provider_and_sample():
    with httpx.Client() as client:
        assert keyword_data(client, None, ["ai"])["status"] == "PROVIDER_NOT_CONFIGURED"
    assert competition_score("ai", []) is None
    assert opportunity_score(None, 10) is None
    sample = [{"snippet": {"title": "AI servers" if i < 3 else "Other"}} for i in range(10)]
    assert competition_score("ai servers", sample) == 30
    assert opportunity_score(1000, 30) == pytest.approx(42, abs=0.1)


def test_suggestions_and_provider_errors_do_not_expose_key():
    def handle(request):
        body = json.loads(request.content)
        assert body["keyword"] == "gpu"
        assert body["type"] == "questions"
        assert request.url.path.endswith("/suggestions/youtube")
        return httpx.Response(403, json={"error": "secret-test-key"})

    with (httpx.Client(transport=httpx.MockTransport(handle)) as client,
          pytest.raises(ValueError, match="KEYWORD_PROVIDER_HTTP_403") as err):
        keyword_data(client, "secret-test-key", ["gpu"], kind="questions")
    assert "secret-test-key" not in str(err.value)
