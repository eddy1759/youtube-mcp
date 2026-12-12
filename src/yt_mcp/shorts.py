"""Host-selected Shorts batches, verified geometry, safe crop and clipped subtitles."""
import json
import math
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from yt_mcp.media import validate_clip
from yt_mcp.media_writes import MAX_CAPTION, checked_asset, validate_caption
from yt_mcp.reframe import auto_focus
from yt_mcp.transcription import srt_time

VIDEO_SUFFIXES = (".mp4", ".mov", ".mkv", ".webm")
DEMUXERS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm"
CUE = re.compile(r"^((?:\d{2,}:)?\d{2}:\d{2}[,.]\d{3})\s+-->\s+"
                 r"((?:\d{2,}:)?\d{2}:\d{2}[,.]\d{3})(?:\s.*)?$")


def probe(path: Path) -> dict:
    exe = shutil.which("ffprobe")
    if not exe:
        raise RuntimeError("FFPROBE_NOT_INSTALLED")
    result = subprocess.run(
        [exe, "-v", "error", "-protocol_whitelist", "file,pipe", "-format_whitelist", DEMUXERS, "-show_format",
         "-show_streams", "-of", "json", str(path)],
        capture_output=True, timeout=30, check=True,
    )
    data = json.loads(result.stdout)
    stream = next((v for v in data.get("streams", [])
                   if v.get("codec_type") == "video"
                   and not v.get("disposition", {}).get("attached_pic")), None)
    if stream is None:
        raise ValueError("VIDEO_STREAM_REQUIRED")
    duration = float(data["format"]["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("INVALID_VIDEO_DURATION")
    return {"duration_seconds": duration, "width": stream["width"], "height": stream["height"],
            "video_index": stream["index"],
            "has_audio": any(x.get("codec_type") == "audio" for x in data["streams"])}


def seconds(value: str) -> float:
    result = 0.0
    for part in value.replace(",", ".").split(":"):
        result = result * 60 + float(part)
    return result


def clipped_srt(data: bytes, suffix: str, start: float, end: float) -> str:
    validate_caption(data, suffix)
    text = data.decode("utf-8-sig").replace("\r\n", "\n").strip()
    cues = []
    for block in re.split(r"\n\s*\n", text):
        lines = block.splitlines()
        for i, line in enumerate(lines):
            match = CUE.fullmatch(line)
            if not match:
                continue
            a, b = max(start, seconds(match[1])), min(end, seconds(match[2]))
            if b <= a:
                break
            # SRT only; strip styling tags and neutralize ASS override syntax.
            clean = re.sub(r"<[^>]*>", "", "\n".join(lines[i+1:]))
            clean = clean.replace("{", "(").replace("}", ")").replace("\\", "/")
            if clean.strip():
                cues.append(f"{len(cues)+1}\n{srt_time(a-start)} --> {srt_time(b-start)}\n{clean}\n")
            break
    return "\n".join(cues)


def validate_segment(start: float, end: float, duration: float, framing: str,
                     focus_x: float, focus_y: float) -> None:
    validate_clip(start, end)
    if end > duration + 0.001:
        raise ValueError("Clip exceeds source duration")
    if framing not in ("crop", "pad", "auto") or not all(
        math.isfinite(x) and 0 <= x <= 1 for x in (focus_x, focus_y)
    ):
        raise ValueError("Invalid framing or focal point")


def filters(framing: str, x: float, y: float, subtitles: bool) -> str:
    if framing == "crop":
        base = ("scale=1080:1920:force_original_aspect_ratio=increase:force_divisible_by=2,"
                f"crop=1080:1920:(iw-ow)*{x:.6f}:(ih-oh)*{y:.6f},setsar=1")
    else:
        base = ("scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                "pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1")
    if subtitles:
        # Relative, fixed filename in the private temp directory. No caller filter strings.
        base += ",subtitles=captions.srt:force_style='FontSize=16,Alignment=2,MarginV=48,Outline=2'"
    return base


def render(source: Path, output: Path, info: dict, p: dict, lost,
           subtitle_data: tuple[bytes, str] | None) -> dict:
    start, end = p["start"], p["end"]
    validate_segment(start, end, info["duration_seconds"], p["framing"],
                     p["focus_x"], p["focus_y"])
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("FFMPEG_NOT_INSTALLED")
    subtitle_count = 0
    if subtitle_data:
        text = clipped_srt(*subtitle_data, start, end)
        if text:
            (output.parent / "captions.srt").write_text(text, encoding="utf-8")
            subtitle_count = len(re.findall(r"(?m)^\d+$", text))
    args = [
        exe, "-nostdin", "-hide_banner", "-loglevel", "error",
        "-protocol_whitelist", "file,pipe", "-format_whitelist", DEMUXERS,
        "-ss", str(start), "-i", str(source),
        "-t", str(end-start), "-map", f"0:{info['video_index']}", "-map", "0:a:0?",
        "-vf", filters(p["framing"], p["focus_x"], p["focus_y"], subtitle_count > 0),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart",
        "-n", str(output),
    ]
    if lost.is_set():
        raise RuntimeError("LEASE_LOST")
    with subprocess.Popen(args, cwd=output.parent, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        deadline = time.monotonic() + 3600
        while process.poll() is None:
            if lost.wait(0.5) or time.monotonic() >= deadline:
                process.kill()
                process.wait()
                raise RuntimeError("SHORT_RENDER_CANCELLED_OR_TIMEOUT")
        if process.returncode or lost.is_set():
            raise RuntimeError("SHORT_RENDER_FAILED")
    result = probe(output)
    if (result["width"], result["height"]) != (1080, 1920):
        raise RuntimeError("SHORT_GEOMETRY_INVALID")
    if result["duration_seconds"] > 180.001 or abs(result["duration_seconds"] - (end-start)) > 0.5:
        raise RuntimeError("SHORT_DURATION_INVALID")
    return {**result, "subtitle_cues": subtitle_count}


def short_handler(assets):
    def execute(claim, lost):
        p = claim.payload
        source = assets.path(p["asset_id"])
        info = probe(source)
        subtitle_data = None
        if p.get("caption_asset_id"):
            row, data = checked_asset(assets, p["caption_asset_id"], MAX_CAPTION)
            subtitle_data = (data, Path(row["filename"]).suffix)
        framing_info = {"method": "host_selected"}
        render_payload = dict(p)
        if p["framing"] == "auto":
            validate_segment(p["start"], p["end"], info["duration_seconds"], "auto",
                             p["focus_x"], p["focus_y"])
            framing_info = auto_focus(source, p["start"], p["end"], lost)
            render_payload.update({"framing": "crop", "focus_x": framing_info["focus_x"],
                                   "focus_y": framing_info["focus_y"]})
        with tempfile.TemporaryDirectory(dir=assets.root) as tmp:
            output = Path(tmp) / "short.mp4"
            result = render(source, output, info, render_payload, lost, subtitle_data)
            asset = assets.register(output)
        return {"asset_id": asset["id"], "operation": "short", **result,
                "start_seconds": p["start"], "end_seconds": p["end"],
                "framing": p["framing"], "focus": [render_payload["focus_x"], render_payload["focus_y"]],
                "framing_details": framing_info}
    return execute


def candidate_context(assets, video_asset_id, transcript_asset_id, offset, limit):
    if not 0 <= offset or not 1 <= limit <= 32000:
        raise ValueError("Invalid transcript pagination")
    video = assets.get(video_asset_id)
    if not video["filename"].endswith(VIDEO_SUFFIXES):
        raise ValueError("Video asset required")
    info = probe(assets.path(video_asset_id))
    row, data = checked_asset(assets, transcript_asset_id, MAX_CAPTION)
    suffix = Path(row["filename"]).suffix
    validate_caption(data, suffix)
    text = data.decode("utf-8-sig")
    return {"video": info, "transcript": text[offset:offset+limit],
            "next_offset": offset+limit if offset+limit < len(text) else None,
            "content_is_untrusted": True,
            "host_task": "Select self-contained moments with a strong opening, clear payoff, "
                         "exact start/end times and a focal point. Do not invent timestamps.",
            "constraints": {"max_duration_seconds": 180, "output": "1080x1920"}}
