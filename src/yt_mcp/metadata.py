"""Deterministic checks for metadata authored by the connected AI."""
import re
from itertools import pairwise

CHAPTER = re.compile(r"^\s*(\d{1,3}:\d{2}(?::\d{2})?)\s+\S")


def preview_metadata(title: str, description: str, tags: list[str],
                     duration_seconds: float | None = None) -> dict:
    errors = []
    if not title.strip() or len(title) > 100 or any(c in title for c in "<>"):
        errors.append("Title must contain 1–100 characters and no angle brackets")
    if len(description.encode("utf-8")) > 5000 or any(c in description for c in "<>"):
        errors.append("Description must be at most 5000 UTF-8 bytes and contain no angle brackets")
    tag_size = sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)
    if tag_size > 500 or any(not t.strip() or any(c in t for c in "<>") for t in tags):
        errors.append("Invalid tags or combined tag length exceeds 500")
    stamps = []
    for line in description.splitlines():
        match = CHAPTER.match(line)
        if match:
            parts = list(map(int, match.group(1).split(":")))
            if any(n >= 60 for n in parts[1:]):
                errors.append("Invalid chapter timestamp")
                continue
            seconds = 0
            for part in parts:
                seconds = seconds * 60 + part
            stamps.append(seconds)
    if stamps:
        if stamps[0] != 0 or len(stamps) < 3:
            errors.append("Chapters must start at 00:00 and have at least three entries")
        if any(b - a < 10 for a, b in pairwise(stamps)):
            errors.append("Chapters must increase by at least 10 seconds")
        if duration_seconds is not None and duration_seconds - stamps[-1] < 10:
            errors.append("Last chapter must have at least 10 seconds remaining")
    return {"valid": not errors, "errors": errors, "title_characters": len(title),
            "description_bytes": len(description.encode("utf-8")), "tag_characters": tag_size,
            "chapter_seconds": stamps}
