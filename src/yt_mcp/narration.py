"""Optional offline Piper narration using an explicitly installed local model."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from yt_mcp.assets import digest
from yt_mcp.production import audio_duration


def voice_config():
    value = os.environ.get("YT_MCP_PIPER_MODEL", "")
    model = Path(value)
    if not value or not model.is_absolute() or model.suffix.lower() != ".onnx":
        raise ValueError("Set YT_MCP_PIPER_MODEL to an absolute local ONNX voice path")
    model = model.resolve(strict=True)
    config = Path(str(model) + ".json")
    if not model.is_file() or not config.is_file():
        raise ValueError("Install the voice model and its matching JSON config first")
    return model, config


def voice_binding():
    model, config = voice_config()
    return {"model_sha256": digest(model)[1], "config_sha256": digest(config)[1]}


def narration_payload(text, rights_confirmed):
    if not rights_confirmed:
        raise ValueError("Confirm your right to use the selected voice model")
    if not 1 <= len(text.strip()) <= 15000 or "\x00" in text:
        raise ValueError("Narration must contain 1–15000 characters")
    return {"text": text, **voice_binding(), "rights_confirmed": True}


def render_narration(assets, p, lost):
    model, config = voice_config()
    if {"model_sha256": digest(model)[1], "config_sha256": digest(config)[1]} != {
        "model_sha256": p["model_sha256"], "config_sha256": p["config_sha256"],
    }:
        raise ValueError("VOICE_MODEL_CHANGED")
    if lost.is_set():
        raise RuntimeError("LEASE_LOST")
    with tempfile.TemporaryDirectory(dir=assets.root) as tmp:
        root = Path(tmp)
        source = root / "narration.txt"
        source.write_text(p["text"], encoding="utf-8")
        output = root / "narration.wav"
        # Fixed module, trusted owner-configured model, and generated text file.
        # No shell or arbitrary argument strings; no automatic model download.
        with subprocess.Popen(
            [sys.executable, "-m", "piper_tts", "-m", str(model), "-f", str(output),
             "--input-file", str(source)],
            cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ) as process:
            deadline = time.monotonic() + 1800
            while process.poll() is None:
                if lost.wait(0.5) or time.monotonic() >= deadline:
                    process.kill()
                    process.wait()
                    raise RuntimeError("NARRATION_CANCELLED_OR_TIMEOUT")
            if process.returncode or lost.is_set() or not output.is_file():
                raise RuntimeError("NARRATION_FAILED")
        duration = audio_duration(output)
        result = assets.register(output)
    return {"asset_id": result["id"], "duration_seconds": duration,
            "engine": "Piper", "requires_voice_review": True}


def narration_handler(assets):
    def execute(claim, lost):
        return render_narration(assets, claim.payload, lost)
    return execute
