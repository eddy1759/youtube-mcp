"""Explainable editorial checks for draft metadata, not search ranking predictions."""
from yt_mcp.keywords import contains_phrase, phrase
from yt_mcp.metadata import preview_metadata


def draft_audit(title, description, tags, keyword):
    keyword = phrase(keyword)
    result = preview_metadata(title, description, tags)
    checks = [
        {"name": "valid_metadata", "passed": result["valid"], "weight": 25,
         "recommendation": "Resolve metadata validation errors."},
        {"name": "keyword_in_title", "passed": contains_phrase(title, keyword), "weight": 25,
         "recommendation": "Include the primary phrase naturally if it accurately describes the video."},
        {"name": "clear_title_length", "passed": 25 <= len(title.strip()) <= 70, "weight": 15,
         "recommendation": "Consider a concise, readable title; length is an editorial preference."},
        {"name": "keyword_in_opening_description", "passed": contains_phrase(description[:250], keyword),
         "weight": 15, "recommendation": "Explain the topic clearly in the opening description."},
        {"name": "substantive_description", "passed": len(description.strip()) >= 100, "weight": 10,
         "recommendation": "Add useful original context and sources where relevant."},
        {"name": "relevant_tag_phrase", "passed": any(contains_phrase(t, keyword) for t in tags),
         "weight": 10, "recommendation": "Use relevant tags sparingly; tags have limited discovery impact."},
    ]
    return {"score": sum(c["weight"] for c in checks if c["passed"]),
            "checks": checks, "validation": result, "primary_keyword": keyword,
            "improvements": [c["recommendation"] for c in checks if not c["passed"]],
            "method": "Local editorial checklist, maximum 100. No ranking or CTR prediction.",
            "host_task": "Propose truthful alternatives based on the actual video. Avoid keyword stuffing, unsupported claims and clickbait."}


def title_variants(titles, keyword):
    keyword = phrase(keyword)
    if not 1 <= len(titles) <= 20 or len(set(titles)) != len(titles):
        raise ValueError("Provide 1–20 distinct draft titles")
    rows = []
    for title in titles:
        validation = preview_metadata(title, "", [])
        match = contains_phrase(title, keyword)
        length = 25 <= len(title.strip()) <= 70
        score = (60 * int(match) + 40 * int(length)) if validation["valid"] else 0
        rows.append({"title": title, "score": score, "valid": validation["valid"],
                     "keyword_present": match, "preferred_length": length})
    return {"variants": sorted(rows, key=lambda r: r["score"], reverse=True),
            "method": "Draft title checklist: relevance phrase presence 60, preferred length 40; invalid titles score zero.",
            "note": "Not predicted CTR or SEO ranking. Host must review accuracy, clarity, curiosity and audience intent."}
