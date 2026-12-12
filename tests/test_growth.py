import json
from datetime import date

import httpx
import pytest

from yt_mcp.growth import compare_cohort, require_policy, safe_report, timing_context, window


def test_policy_fails_closed(tmp_path, monkeypatch):
    monkeypatch.delenv("YT_MCP_DERIVED_METRICS_APPROVAL_FILE", raising=False)
    with pytest.raises(ValueError, match="APPROVAL_REQUIRED"):
        require_policy("p", "owned_video_cohort")
    path = tmp_path / "approval.json"
    path.write_text(json.dumps({"project_id": "other", "approval_reference": "test",
                    "owner_attests_approved": True, "approved_capabilities": ["owned_video_cohort"],
                    "review_expires_on": "2099-01-01"}))
    monkeypatch.setenv("YT_MCP_DERIVED_METRICS_APPROVAL_FILE", str(path))
    with pytest.raises(ValueError, match="APPROVAL_REQUIRED"):
        require_policy("p", "owned_video_cohort")
    assert require_policy("other", "owned_video_cohort")["approval_reference"] == "test"


def test_age_matched_outlier_and_missing_data():
    rows = [{"video_id": str(i), "title": str(i), "views": n}
            for i, n in enumerate([9, 10, 11, 12, 100, None])]
    result = compare_cohort(rows)
    assert result["sample_size"] == 5
    assert result["videos"][0]["high_outlier"] is True
    assert compare_cohort(rows[:4])["status"] == "INSUFFICIENT_DATA"


def test_timing_does_not_recommend_sparse_bins():
    rows = [{"published_at": "2026-01-01T12:00:00+00:00", "views": 100}]
    assert timing_context(rows)["recommendation"] is None


def test_report_unavailable_not_zero():
    transport = httpx.MockTransport(lambda _: httpx.Response(403))
    with httpx.Client(transport=transport) as client:
        result = safe_report(client, "t", date(2025, 1, 1), date(2025, 1, 2), "overview")
    assert result["status"] == "NOT_AUTHORIZED"
    assert result["rows"] == []
    assert window(date(2025, 1, 3), date(2025, 1, 4)) == (date(2025, 1, 1), date(2025, 1, 2))
