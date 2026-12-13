"""Host-directed documentary assembly using registered, rights-cleared media."""
import json
import math
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageOps

from yt_mcp.media_writes import MAX_CAPTION, checked_asset, validate_caption
from yt_mcp.shorts import VIDEO_SUFFIXES, clipped_srt, probe

SIZES = {"landscape": (1920, 1080), "portrait": (1080, 1920)}
AUDIO = (".wav", ".mp3", ".m4a")
IMAGES = (".jpg", ".jpeg", ".png")
AUDIO_DEMUXERS = "wav,mp3,mov,mp4,m4a,3gp,3g2,mj2"
VIDEO_DEMUXERS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm"


def bounded_number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("Numeric value required")
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError("Numeric value outside limits")
    return float(value)


def bind(assets, asset_id, suffixes):
    row = assets.get(asset_id)
    if not row["filename"].endswith(suffixes):
        raise ValueError("Wrong asset type")
    return {"asset_id": row["id"], "sha256": row["sha256"]}


def resolve(assets, reference):
    row = assets.get(reference["asset_id"])
    if row["sha256"] != reference["sha256"]:
        raise ValueError("ASSET_CHANGED")
    return assets.path(row["id"])


def audio_duration(path):
    exe = shutil.which("ffprobe")
    if not exe:
        raise RuntimeError("FFPROBE_NOT_INSTALLED")
    result = subprocess.run(
        [exe, "-v", "error", "-protocol_whitelist", "file,pipe",
         "-format_whitelist", AUDIO_DEMUXERS, "-show_streams", "-show_format",
         "-of", "json", str(path)],
        capture_output=True, timeout=30, check=True,
    )
    data = json.loads(result.stdout)
    if not any(x.get("codec_type") == "audio" for x in data["streams"]):
        raise ValueError("AUDIO_STREAM_REQUIRED")
    return bounded_number(float(data["format"]["duration"]), 0.01, 7200)


def prepare_production(assets, title, scenes, aspect, music_asset_id, music_volume,
                       caption_asset_id, rights_confirmed):
    if not rights_confirmed:
        raise ValueError("Confirm you have rights to all media and narration")
    if not title.strip() or len(title) > 200 or aspect not in SIZES or not 1 <= len(scenes) <= 60:
        raise ValueError("Invalid production title, format or scene count")
    normalized = []
    total = 0.0
    for scene in scenes:
        allowed = {"visual_asset_id", "duration", "start", "narration_asset_id", "motion",
                   "fit", "source_note"}
        if set(scene) - allowed or not {"visual_asset_id", "duration", "source_note"} <= scene.keys():
            raise ValueError("Scene requires visual_asset_id, duration and source_note")
        if not isinstance(scene["source_note"], str) or not scene["source_note"].strip():
            raise ValueError("Record each visual's source or generation provenance")
        if len(scene["source_note"]) > 500:
            raise ValueError("Source note too long")
        duration = bounded_number(scene["duration"], 1, 600)
        # Use whole output frames to avoid accumulating timeline rounding errors.
        duration = round(duration * 30) / 30
        start = bounded_number(scene.get("start", 0), 0, 86400)
        visual = bind(assets, scene["visual_asset_id"], VIDEO_SUFFIXES + IMAGES)
        row = assets.get(visual["asset_id"])
        image = row["filename"].endswith(IMAGES)
        motion, fit = scene.get("motion", "still"), scene.get("fit", "crop")
        if motion not in ("still", "zoom_in") or fit not in ("crop", "pad"):
            raise ValueError("Invalid motion or fit")
        if image and start or not image and motion != "still":
            raise ValueError("Image start must be zero; video motion must be still")
        narration = (bind(assets, scene["narration_asset_id"], AUDIO)
                     if scene.get("narration_asset_id") else None)
        normalized.append({"visual": visual, "image": image, "duration": duration,
                           "start": start, "narration": narration, "motion": motion,
                           "fit": fit, "source_note": scene["source_note"]})
        total += duration
    if total > 3600 or (aspect == "portrait" and total > 180):
        raise ValueError("Production exceeds format duration cap")
    caption = None
    if caption_asset_id:
        row, data = checked_asset(assets, caption_asset_id, MAX_CAPTION)
        validate_caption(data, Path(row["filename"]).suffix)
        caption = {"asset_id": row["id"], "sha256": row["sha256"]}
    return {"title": title, "scenes": normalized, "aspect": aspect,
            "duration_seconds": total,
            "music": bind(assets, music_asset_id, AUDIO) if music_asset_id else None,
            "music_volume": bounded_number(music_volume, 0, 0.5),
            "caption": caption, "rights_confirmed": True}


def run_ffmpeg(args, cwd, lost, timeout=3600):
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("FFMPEG_NOT_INSTALLED")
    if lost.is_set():
        raise RuntimeError("LEASE_LOST")
    with subprocess.Popen(
        [exe, "-nostdin", "-hide_banner", "-loglevel", "error", "-filter_threads", "2",
         "-filter_complex_threads", "2", *args],
        cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as process:
        deadline = time.monotonic() + timeout
        while process.poll() is None:
            if lost.wait(0.25) or time.monotonic() >= deadline:
                process.kill()
                process.wait()
                raise RuntimeError("PRODUCTION_CANCELLED_OR_TIMEOUT")
        if process.returncode or lost.is_set():
            raise RuntimeError("PRODUCTION_RENDER_FAILED")


def image_frame(source, output, size, fit):
    with Image.open(source) as im:
        if im.format not in ("PNG", "JPEG") or im.width * im.height > 40_000_000:
            raise ValueError("Unsupported visual image")
        image = ImageOps.exif_transpose(im).convert("RGB")
        image = (ImageOps.fit(image, size) if fit == "crop"
                 else ImageOps.pad(image, size, color="black"))
        image.save(output, format="PNG")


def render_scene(assets, scene, size, index, root, lost):
    width, height = size
    duration = scene["duration"]
    source = resolve(assets, scene["visual"])
    prefix = ["-protocol_whitelist", "file,pipe"]
    if scene["image"]:
        still = root / f"still-{index}.png"
        image_frame(source, still, size, scene["fit"])
        visual = [*prefix, "-f", "image2", "-i", str(still)]
        frames = round(duration * 30)
        if scene["motion"] == "zoom_in":
            vf = ("zoompan=z='min(zoom+0.0005,1.15)':x='iw/2-iw/zoom/2':"
                  f"y='ih/2-ih/zoom/2':d={frames}:s={width}x{height}:fps=30,setsar=1")
        else:
            vf = f"zoompan=z=1:d={frames}:s={width}x{height}:fps=30,setsar=1"
        stream_index = 0
    else:
        info = probe(source)
        if scene["start"] + duration > info["duration_seconds"] + 0.001:
            raise ValueError("Scene exceeds source video")
        visual = [*prefix, "-format_whitelist", VIDEO_DEMUXERS, "-ss", str(scene["start"]),
                  "-i", str(source)]
        stream_index = info["video_index"]
        if scene["fit"] == "crop":
            vf = (f"scale={width}:{height}:force_original_aspect_ratio=increase:"
                  f"force_divisible_by=2,crop={width}:{height}")
        else:
            vf = (f"scale={width}:{height}:force_original_aspect_ratio=decrease:"
                  f"force_divisible_by=2,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2")
        vf += ",fps=30,setsar=1"
    if scene["narration"]:
        voice = resolve(assets, scene["narration"])
        if audio_duration(voice) > duration + 0.05:
            raise ValueError("Narration longer than scene")
        audio = [*prefix, "-format_whitelist", AUDIO_DEMUXERS, "-i", str(voice)]
    else:
        audio = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    out = root / f"scene-{index:03}.mkv"
    run_ffmpeg([*visual, *audio, "-map", f"0:{stream_index}", "-map", "1:a:0",
                "-vf", vf, "-af", "apad", "-t", str(duration), "-c:v", "libx264",
                "-preset", "fast", "-threads", "2", "-pix_fmt", "yuv420p",
                "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", "-n", str(out)], root, lost)
    return out


def render_production(assets, p, root, lost):
    size = SIZES[p["aspect"]]
    scenes = [render_scene(assets, scene, size, i, root, lost)
              for i, scene in enumerate(p["scenes"])]
    manifest = root / "concat.txt"
    manifest.write_text("".join(f"file '{scene.name}'\n" for scene in scenes), encoding="utf-8")
    args = ["-protocol_whitelist", "file,pipe", "-f", "concat", "-safe", "1", "-i", str(manifest)]
    if p["music"]:
        music = resolve(assets, p["music"])
        audio_duration(music)
        args += ["-protocol_whitelist", "file,pipe", "-format_whitelist", AUDIO_DEMUXERS,
                 "-stream_loop", "-1", "-i", str(music),
                 "-filter_complex", (f"[1:a]volume={p['music_volume']:.4f}[bg];"
                 "[0:a][bg]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[a]"),
                 "-map", "0:v:0", "-map", "[a]"]
    else:
        args += ["-map", "0:v:0", "-map", "0:a:0"]
    captioned = False
    if p["caption"]:
        path = resolve(assets, p["caption"])
        row, data = checked_asset(assets, p["caption"]["asset_id"], MAX_CAPTION)
        if row["sha256"] != p["caption"]["sha256"]:
            raise ValueError("ASSET_CHANGED")
        text = clipped_srt(data, path.suffix, 0, p["duration_seconds"])
        if not text:
            raise ValueError("No captions overlap the timeline")
        (root / "captions.srt").write_text(text, encoding="utf-8")
        args += ["-vf", "subtitles=captions.srt:force_style='FontSize=18,Outline=2,MarginV=24'",
                 "-c:v", "libx264", "-preset", "fast", "-threads", "2", "-pix_fmt", "yuv420p"]
        captioned = True
    else:
        args += ["-c:v", "copy"]
    output = root / "production.mp4"
    run_ffmpeg([*args, "-t", str(p["duration_seconds"]), "-c:a", "aac", "-b:a", "192k",
                "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "-n", str(output)],
               root, lost)
    info = probe(output)
    if (info["width"], info["height"]) != size or not info["has_audio"]:
        raise RuntimeError("PRODUCTION_OUTPUT_INVALID")
    if abs(info["duration_seconds"] - p["duration_seconds"]) > 0.5:
        raise RuntimeError("PRODUCTION_DURATION_INVALID")
    if p["aspect"] == "portrait" and info["duration_seconds"] > 180.001:
        raise RuntimeError("PRODUCTION_DURATION_INVALID")
    return output, {**info, "scenes": len(scenes), "captioned": captioned}


def production_handler(assets):
    def execute(claim, lost):
        with tempfile.TemporaryDirectory(dir=assets.root) as tmp:
            output, info = render_production(assets, claim.payload, Path(tmp), lost)
            if lost.is_set():
                raise RuntimeError("LEASE_LOST")
            registered = assets.register(output)
        return {"asset_id": registered["id"], **info, "requires_editorial_review": True}
    return execute
