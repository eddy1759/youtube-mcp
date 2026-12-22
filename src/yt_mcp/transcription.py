"""Explicitly approved cloud transcription; no general-purpose LLM adapter."""
import logging
import math
import os
import tempfile
from pathlib import Path

from yt_mcp.assets import Assets
from yt_mcp.auth import os_keyring
from yt_mcp.db.store import Claim, Store

KEY_SERVICE = "youtube-mcp.gemini"
DEFAULT_MODEL = "gemini-transcribe-1"
logger = logging.getLogger(__name__)


def timestamp(value: str) -> float:
    if not isinstance(value, str) or not value.endswith("s"):
        raise ValueError("Missing word timestamp")
    seconds = float(value[:-1])
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("Invalid word timestamp")
    return seconds


def extract_words(response) -> list[dict]:
    words = []
    for step in getattr(response, "steps", []) or []:
        for content in getattr(step, "content", []) or []:
            for item in getattr(content, "annotations", []) or []:
                if getattr(item, "type", None) != "word_info":
                    continue
                start, end = timestamp(item.start_offset), timestamp(item.end_offset)
                if end <= start or (words and start < words[-1]["start"]):
                    raise ValueError("Non-monotonic word timestamps")
                words.append({"start": start, "end": end, "text": item.text})
    if not words:
        raise ValueError("No usable word timestamps returned")
    return words


def srt_time(seconds: float) -> str:
    ms = round(seconds * 1000)
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    seconds, ms = divmod(ms, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def to_srt(words: list[dict]) -> str:
    cues = []
    group = []
    for word in words:
        if group and (len(group) >= 8 or word["end"] - group[0]["start"] > 4
                      or word["start"] - group[-1]["end"] > 0.8):
            cues.append(group)
            group = []
        group.append(word)
    if group:
        cues.append(group)
    output = []
    for i, cue in enumerate(cues):
        end = cue[-1]["end"]
        if i + 1 < len(cues):
            end = min(end, cues[i + 1][0]["start"])
        if end <= cue[0]["start"]:
            raise ValueError("Invalid caption boundary")
        text = " ".join(" ".join(w["text"].split()) for w in cue)
        output.append(f"{i+1}\n{srt_time(cue[0]['start'])} --> {srt_time(end)}\n{text}\n")
    return "\n".join(output)


def transcription_handler(store: Store, assets: Assets):
    def execute(claim: Claim, lost) -> dict:
        # A dedicated dependency is only loaded when this optional workload runs.
        from google import genai

        p = claim.payload
        asset = assets.get(p["asset_id"])
        if asset["sha256"] != p["sha256"]:
            raise ValueError("ASSET_CHANGED")
        path = assets.path(asset["id"])
        if lost.is_set():
            raise RuntimeError("LEASE_LOST")
        key = os_keyring().get_password(KEY_SERVICE, "api-key")
        if not key:
            raise RuntimeError("GEMINI_API_KEY_NOT_CONFIGURED")
        model = p["model"]
        client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
        remote = None
        try:
            remote = client.files.upload(file=path)
            with store.transaction() as conn:
                conn.execute("INSERT INTO transcription_cleanup VALUES (?,?)",
                             (claim.id, remote.name))
            if lost.is_set():
                raise RuntimeError("LEASE_LOST")
            response = client.interactions.create(
                model=model,
                input=[{"type": "audio", "uri": remote.uri, "mime_type": remote.mime_type}],
                generation_config={"transcription_config": {
                    "mode": {"type": "verbatim", "timestamp_granularities": ["word"]},
                    **({"language_codes": [p["language"]]} if p.get("language") else {}),
                }},
            )
            if getattr(response, "status", None) != "completed":
                raise RuntimeError("TRANSCRIPTION_NOT_COMPLETED")
            words = extract_words(response)
            if lost.is_set():
                raise RuntimeError("LEASE_LOST")
            with tempfile.TemporaryDirectory(dir=assets.root) as tmp:
                caption = Path(tmp) / "transcript.srt"
                caption.write_text(to_srt(words), encoding="utf-8")
                result = assets.register(caption)
            return {"asset_id": result["id"], "model": model, "word_count": len(words),
                    "requires_timing_review": True}
        finally:
            if remote is not None:
                # If deletion fails, the database retains the remote file name for owner cleanup.
                try:
                    client.files.delete(name=remote.name)
                    with store.transaction() as conn:
                        conn.execute("DELETE FROM transcription_cleanup WHERE job_id=?", (claim.id,))
                except Exception:  # noqa: BLE001 - keep the paid transcript, never log provider bodies
                    logger.warning("Remote audio cleanup failed for job %s", claim.id)
            client.close()

    return execute


def configured_model() -> str:
    return os.environ.get("YT_MCP_TRANSCRIPTION_MODEL", DEFAULT_MODEL)
