"""Optional licensed Keyword Tool API, estimates kept separate from official API data."""
import json
import math
import os
import re
from datetime import UTC, date, datetime

import httpx

from yt_mcp.growth import require_policy
from yt_mcp.research import search_topics

BASE = "https://api.keywordtool.io/v2/search"
SERVICE = "youtube-mcp.keywordtool"


def phrase(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 200 or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid keyword")
    return " ".join(value.split())


def numeric(value):
    return value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None


def normalize(row):
    months = []
    for i in range(1, 49):
        key = f"m{i}"
        value = numeric(row.get(key))
        try:
            month = date(int(row[f"{key}_year"]), int(row[f"{key}_month"]), 1)
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
        if value is not None:
            months.append({"month": month.isoformat()[:7], "estimated_searches": value})
    volume = numeric(row.get("volume"))
    return {"keyword": phrase(row["string"]), "estimated_monthly_searches": volume,
            "monthly_history": sorted(months, key=lambda m: m["month"]),
            "status": "AVAILABLE" if volume is not None else "NOT_COLLECTED"}


def provider_call(client, key, operation, payload, limit):
    if operation not in ("volume", "suggestions"):
        raise ValueError("Unsupported keyword operation")
    try:
        with client.stream("POST", f"{BASE}/{operation}/youtube",
                           json={"apikey": key, "output": "json", **payload},
                           follow_redirects=False, timeout=30) as response:
            if not response.is_success:
                raise ValueError(f"KEYWORD_PROVIDER_HTTP_{response.status_code}")
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > 5 * 1024**2:
                    raise ValueError("KEYWORD_RESPONSE_TOO_LARGE")
        result = json.loads(data)
    except (httpx.HTTPError, UnicodeError):
        raise ValueError("KEYWORD_PROVIDER_UNAVAILABLE") from None
    if not isinstance(result, dict):
        raise TypeError("KEYWORD_PROVIDER_RESPONSE_INVALID")
    rows = result.get("results")
    if not isinstance(rows, (dict, list)):
        raise TypeError("KEYWORD_PROVIDER_RESPONSE_INVALID")
    rows = rows.values() if isinstance(rows, dict) else rows
    return [normalize(row) for row in list(rows)[:limit] if isinstance(row, dict) and row.get("string")]


def keyword_data(client, key, keywords, country="US", language="en", kind="volume", limit=50):
    if not re.fullmatch(r"(?:[A-Z]{2}|GLB)", country) or not re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})?", language):
        raise ValueError("Invalid market or language")
    if not 1 <= len(keywords) <= 50 or not 1 <= limit <= 100:
        raise ValueError("Invalid keyword count or limit")
    terms = list(dict.fromkeys(phrase(k) for k in keywords))
    if kind not in ("volume", "suggestions", "related", "questions", "prepositions"):
        raise ValueError("Unsupported keyword type")
    if kind != "volume" and len(terms) != 1:
        raise ValueError("Provide a single seed for suggestions")
    if not key:
        return {"status": "PROVIDER_NOT_CONFIGURED", "keywords": [],
                "note": "Configure a licensed keyword provider or use official search evidence."}
    payload = {"keyword": terms, "country": country} if kind == "volume" else {
        "keyword": terms[0], "country": country, "language": language, "type": kind, "metrics": True,
    }
    rows = provider_call(client, key, "volume" if kind == "volume" else "suggestions", payload, limit)
    return {"status": "AVAILABLE" if rows else "NOT_COLLECTED", "keywords": rows,
            "country": country, "language": language, "source": "Keyword Tool YouTube estimates",
            "retrieved_at": datetime.now(UTC).isoformat(),
            "note": "Estimated searches, not official YouTube counts; language shapes suggestions, not volume."}


def configured_key():
    if os.environ.get("YT_MCP_ENABLE_KEYWORD_PROVIDER") != "1":
        return None
    from yt_mcp.auth import os_keyring

    return os_keyring().get_password(SERVICE, "api-key")


def tokens(value):
    return re.findall(r"[^\W_]+", value.casefold())


def contains_phrase(text, keyword):
    words = tokens(keyword)
    return bool(words) and f" {' '.join(words)} " in f" {' '.join(tokens(text))} "


def competition_score(keyword, videos):
    titles = [v.get("snippet", {}).get("title") for v in videos]
    titles = [t for t in titles if isinstance(t, str) and t.strip()]
    if not tokens(keyword) or len(titles) < 10:
        return None
    return round(100 * sum(contains_phrase(t, keyword) for t in titles) / len(titles), 1)


def opportunity_score(volume, competition):
    if volume is None or competition is None:
        return None
    demand = min(100, 20 * math.log10(1 + volume))
    return round(demand * (1 - competition / 100), 1)


def analyze_keyword(api, token, project_id, keyword, country, language, volume, scoring):
    keyword = phrase(keyword)
    attestation = require_policy(project_id, "keyword_competition") if scoring else None
    sample = search_topics(api, token, keyword, 30, order="relevance",
                           region=None if country == "GLB" else country, language=language)
    competition = competition_score(keyword, sample["videos"]) if scoring else None
    return {"keyword": keyword, "sample": sample, "estimated_monthly_searches": volume,
            "competition_score": competition, "opportunity_score": opportunity_score(volume, competition),
            "score_status": "AVAILABLE" if competition is not None else
            ("INSUFFICIENT_SAMPLE" if scoring else "POLICY_GATED"),
            "policy_attestation": attestation,
            "method": "Competition = exact normalized phrase share among sampled titles; opportunity = capped log demand multiplied by inverse competition. Not organic ranking difficulty or vidIQ's formula.",
            "disclaimer": "Custom scores are not official YouTube metrics; volume is a separate provider estimate."}
