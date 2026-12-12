"""Offline variant preparation only. Never rotates live YouTube metadata."""
import random
import secrets

from yt_mcp.metadata import preview_metadata


def plan_experiment(kind: str, control: str, alternatives: list[str],
                    blocks: int = 4, seed: int | None = None) -> dict:
    if kind not in ("title", "description", "thumbnail"):
        raise ValueError("Unsupported experiment type")
    variants = [control, *alternatives]
    if not 1 <= len(alternatives) <= 3 or len(set(variants)) != len(variants):
        raise ValueError("Provide one to three distinct alternatives")
    if not 2 <= blocks <= 14 or any(not v.strip() for v in variants):
        raise ValueError("Invalid experiment plan")
    if kind == "title" and any(not preview_metadata(v, "", [])["valid"] for v in variants):
        raise ValueError("Invalid title variant")
    if kind == "description" and any(
        not preview_metadata("Title", v, [])["valid"] for v in variants
    ):
        raise ValueError("Invalid description variant")
    seed = seed if seed is not None else secrets.randbits(63)
    # Non-cryptographic PRNG intentionally used for a reproducible experimental design.
    rng = random.Random(seed)  # noqa: S311
    assignments = []
    for block in range(blocks):
        order = list(range(len(variants)))
        rng.shuffle(order)
        first_day = len(assignments) + 1
        assignments.extend({"day": first_day + i, "variant": index,
                            "block": block + 1} for i, index in enumerate(order))
    return {
        "status": "DRAFT_ONLY", "kind": kind, "seed": seed, "variants": variants,
        "assignments": assignments, "live_rotation_enabled": False,
        "limitations": ["Not a concurrent randomized YouTube Studio experiment",
                        "No winner or derived score is calculated",
                        "Live rotation requires policy approval and release validation"],
    }
