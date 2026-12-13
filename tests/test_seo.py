from yt_mcp.seo import draft_audit, title_variants


def test_seo_scores_are_explainable():
    result = draft_audit("AI infrastructure: how data centers work",
                         "AI infrastructure " + "Useful context. " * 10,
                         ["AI infrastructure"], "AI infrastructure")
    assert result["score"] == 100
    assert sum(c["weight"] for c in result["checks"]) == 100
    variants = title_variants(["AI infrastructure explained simply", "Something else"],
                              "AI infrastructure")
    assert variants["variants"][0]["score"] == 100
