"""Bounded image/caption uploads using registered assets and owner approval."""
import hashlib
import io
import json
import re
import secrets
import tempfile
from pathlib import Path
from urllib.parse import quote

import httpx
from PIL import Image, ImageOps

from yt_mcp.community import identifier
from yt_mcp.mutations import ensure_live, write, write_request
from yt_mcp.upload import ReconciliationRequired
from yt_mcp.youtube import BASE, YouTubeAPIError, quota_exceeded

UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
MAX_CAPTION = 20 * 1024**2
MAX_THUMB = 2 * 1024**2
STAMP = re.compile(
    r"^(?:(\d{2,}):)?([0-5]\d):([0-5]\d)[,.](\d{3})\s+-->\s+"
    r"(?:(\d{2,}):)?([0-5]\d):([0-5]\d)[,.](\d{3})(?:\s.*)?$"
)


def validate_caption(data: bytes, suffix: str) -> dict:
    if len(data) > MAX_CAPTION or suffix not in (".srt", ".vtt"):
        raise ValueError("Unsupported caption file or size")
    text = data.decode("utf-8-sig")
    if not text.strip():
        raise ValueError("Empty caption file")
    if suffix == ".vtt" and not text.startswith("WEBVTT"):
        raise ValueError("Missing WEBVTT header")
    count, previous = 0, -1
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        lines = block.splitlines()
        timing = [i for i, line in enumerate(lines) if "-->" in line]
        if not timing:
            if suffix == ".vtt" and lines[0].startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
                continue
            raise ValueError("Caption cue is missing timing")
        if len(timing) != 1:
            raise ValueError("Invalid caption cue")
        i = timing[0]
        match = STAMP.fullmatch(lines[i])
        if not match or not any(line.strip() for line in lines[i+1:]):
            raise ValueError("Invalid caption timestamp or text")
        values = [int(n or 0) for n in match.groups()]
        def ms(parts):
            h, m, s, millis = parts
            return ((h * 60 + m) * 60 + s) * 1000 + millis
        start, end = ms(values[:4]), ms(values[4:])
        if start < previous or end <= start:
            raise ValueError("Invalid caption order or duration")
        previous = start
        count += 1
    if not count:
        raise ValueError("No timed caption cues")
    return {"valid": True, "cues": count}


def thumbnail_info(data: bytes) -> dict:
    if len(data) > MAX_THUMB:
        raise ValueError("Thumbnail exceeds 2 MiB")
    with Image.open(io.BytesIO(data)) as image:
        if image.format not in ("JPEG", "PNG") or image.width * image.height > 40_000_000:
            raise ValueError("Unsupported thumbnail format or dimensions")
        if image.width < 640:
            raise ValueError("Thumbnail width must be at least 640 pixels")
        result = {"width": image.width, "height": image.height,
                  "mime": "image/jpeg" if image.format == "JPEG" else "image/png"}
        image.verify()
    return result


def related(metadata: dict, data: bytes, mime: str) -> tuple[str, bytes]:
    boundary = "yt_mcp_" + secrets.token_hex(24)
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
            + json.dumps(metadata).encode() + b"\r\n"
            + f"--{boundary}\r\nContent-Type: {mime}\r\n\r\n".encode()
            + data + f"\r\n--{boundary}--\r\n".encode())
    return f'multipart/related; boundary="{boundary}"', body


def track(api, token, channel, video_id: str, caption_id: str) -> dict:
    api.owned_video(token, channel, video_id)
    result = api.read("captions.list", token, {
        "part": "snippet", "videoId": video_id, "id": identifier(caption_id),
    })
    rows = [item for item in result.get("items", [])
            if item["id"] == caption_id and item["snippet"].get("videoId") == video_id]
    if len(rows) != 1:
        raise ValueError("CAPTION_NOT_OWNED")
    return rows[0]


def checked_asset(assets, asset_id: str, max_size: int) -> tuple[dict, bytes]:
    asset = assets.get(asset_id)
    if asset["size_bytes"] > max_size:
        raise ValueError("Asset exceeds upload limit")
    path = assets.path(asset["id"])
    with path.open("rb") as stream:
        data = stream.read(max_size + 1)
    if len(data) != asset["size_bytes"] or hashlib.sha256(data).hexdigest() != asset["sha256"]:
        raise ValueError("ASSET_CHANGED")
    return asset, data


def execute_media_write(assets):
    def execute(api, token, channel, p, lost):
        video_id = p["video_id"]
        api.owned_video(token, channel, video_id)
        action = p["action"]
        if action in ("caption_replace", "caption_delete"):
            item = track(api, token, channel, video_id, p["caption_id"])
            if not p["etag"] or item.get("etag") != p["etag"]:
                raise ReconciliationRequired("CAPTION_CHANGED_SINCE_APPROVAL")
            if action == "caption_delete":
                ensure_live(lost)
                result = write(api, token, "captions.delete", {"id": p["caption_id"]})
                return {"status": "completed", "provider_response": result}
            if item["snippet"].get("trackKind") == "ASR":
                raise ValueError("Automatic tracks cannot be replaced")
        limit = MAX_THUMB if action == "thumbnail" else MAX_CAPTION
        asset, data = checked_asset(assets, p["asset_id"], limit)
        if asset["sha256"] != p["sha256"]:
            raise ValueError("ASSET_CHANGED")
        if action == "thumbnail":
            info = thumbnail_info(data)
            ensure_live(lost)
            result = write_request(api, token, "thumbnails.set", "POST",
                                   f"{UPLOAD}/thumbnails/set",
                                   {"videoId": video_id, "uploadType": "media"},
                                   content=data, headers={"Content-Type": info["mime"]})
        elif action in ("caption_insert", "caption_replace"):
            validate_caption(data, Path(asset["filename"]).suffix)
            if action == "caption_insert":
                metadata = {"snippet": {"videoId": video_id, "language": p["language"],
                                        "name": p["name"], "isDraft": p["draft"]}}
                endpoint, method, part = "captions.insert", "POST", "snippet"
            else:
                metadata = {"id": p["caption_id"], "snippet": {"isDraft": p["draft"]}}
                endpoint, method, part = "captions.update", "PUT", "snippet"
            mime, body = related(metadata, data, "application/octet-stream")
            ensure_live(lost)
            result = write_request(api, token, endpoint, method, f"{UPLOAD}/captions",
                                   {"part": part, "uploadType": "multipart"}, content=body,
                                   headers={"Content-Type": mime})
        else:
            raise ValueError("Unsupported media write")
        return {"status": "completed", "provider_response": result}
    return execute


def download_caption(api, token, channel, assets, video_id: str, caption_id: str) -> dict:
    track(api, token, channel, video_id, caption_id)
    day = api.quota.reserve("captions.download")
    url = f"{BASE}/captions/{quote(caption_id, safe='')}"
    try:
        with api.client.stream("GET", url, params={"tfmt": "srt"},
                               headers={"Authorization": f"Bearer {token}"},
                               timeout=30, follow_redirects=False) as response:
            if not response.is_success:
                response.read()
                if quota_exceeded(response):
                    api.quota.block("general", pt_date=day)
                    raise YouTubeAPIError("QUOTA_EXCEEDED")
                raise YouTubeAPIError(f"CAPTION_DOWNLOAD_HTTP_{response.status_code}")
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > MAX_CAPTION:
                    raise ValueError("Caption exceeds size limit")
    except httpx.HTTPError:
        raise YouTubeAPIError("CAPTION_DOWNLOAD_NETWORK_ERROR") from None
    validate_caption(bytes(data), ".srt")
    with tempfile.TemporaryDirectory(dir=assets.root) as tmp:
        path = Path(tmp) / "caption.srt"
        path.write_bytes(data)
        return assets.register(path)


def compose_thumbnail(assets, asset_id: str, *, fit: str = "crop") -> dict:
    """Deterministic 1280x720 image composition from an owner-approved image."""
    if fit not in ("crop", "pad"):
        raise ValueError("Unsupported thumbnail fit")
    asset = assets.get(asset_id)
    if asset["size_bytes"] > 30 * 1024**2:
        raise ValueError("Image exceeds processing limit")
    with Image.open(assets.path(asset_id)) as source:
        if source.format not in ("JPEG", "PNG") or source.width * source.height > 40_000_000:
            raise ValueError("Unsupported source image")
        source = ImageOps.exif_transpose(source).convert("RGB")
        image = (ImageOps.fit(source, (1280, 720)) if fit == "crop"
                 else ImageOps.pad(source, (1280, 720), color="black"))
        with tempfile.TemporaryDirectory(dir=assets.root) as tmp:
            path = Path(tmp) / "thumbnail.jpg"
            image.save(path, format="JPEG", quality=90, optimize=True)
            thumbnail_info(path.read_bytes())
            return assets.register(path)
