"""Local FFmpeg processing with typed operations and staged inputs only."""
import math
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from yt_mcp.assets import Assets
from yt_mcp.db.store import Claim


def validate_clip(start: float, end: float) -> None:
    if not math.isfinite(start) or not math.isfinite(end) or start < 0:
        raise ValueError("Invalid clip timestamps")
    if not 1 <= end - start <= 180:
        raise ValueError("Clip must be between 1 and 180 seconds")


def command(source: Path, output: Path, kind: str, start: float, end: float | None) -> list[str]:
    if not math.isfinite(start) or start < 0:
        raise ValueError("Invalid timestamp")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("FFMPEG_NOT_INSTALLED")
    args = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
            "-protocol_whitelist", "file,pipe", "-ss", str(start), "-i", str(source)]
    if kind == "short":
        if end is None:
            raise ValueError("End timestamp required")
        validate_clip(start, end)
        args += ["-t", str(end - start), "-map", "0:v:0", "-map", "0:a:0?",
                 "-vf", "scale=1080:1920:force_original_aspect_ratio=decrease,"
                        "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                 "-movflags", "+faststart"]
    elif kind == "frame":
        args += ["-map", "0:v:0", "-frames:v", "1"]
    elif kind == "audio":
        args += ["-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"]
    else:
        raise ValueError("Unsupported media operation")
    return [*args, "-n", str(output)]


def media_handler(assets: Assets):
    def execute(claim: Claim, lost) -> dict:
        p = claim.payload
        source = assets.path(p["asset_id"])
        kind = p["operation"]
        suffix = {"short": ".mp4", "frame": ".png", "audio": ".wav"}[kind]
        with tempfile.TemporaryDirectory(dir=assets.root) as tmp:
            output = Path(tmp) / ("output" + suffix)
            args = command(source, output, kind, p["start"], p.get("end"))
            if lost.is_set():
                raise RuntimeError("LEASE_LOST")
            # No arbitrary shell, filter expressions, remote inputs or output paths.
            with subprocess.Popen(  # noqa: S603 - fixed executable and validated arguments
                args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ) as process:
                deadline = time.monotonic() + 3600
                while process.poll() is None:
                    if lost.wait(0.5) or time.monotonic() >= deadline:
                        process.kill()
                        process.wait()
                        raise RuntimeError("MEDIA_CANCELLED_OR_TIMEOUT")
                if process.returncode or lost.is_set() or not output.is_file():
                    raise RuntimeError("MEDIA_PROCESSING_FAILED")
            result = assets.register(output)
        return {"asset_id": result["id"], "operation": kind}

    return execute
