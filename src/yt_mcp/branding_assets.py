"""Validated, owner-approved channel banner and watermark media operations."""
import io
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

from yt_mcp.media_writes import checked_asset, related
from yt_mcp.mutations import ensure_live, write_request
from yt_mcp.youtube import BASE

UPLOAD = "https://youtube.googleapis.com/upload/youtube/v3"
LIMITS = {"banner": 6 * 1024**2, "watermark": 1024**2, "profile": 4 * 1024**2}


def image_info(data: bytes, kind: str) -> dict:
    if kind not in LIMITS or len(data) > LIMITS[kind]:
        raise ValueError("Invalid branding type or file exceeds size limit")
    with Image.open(io.BytesIO(data)) as image:
        width, height = image.size
        if image.format not in ("PNG", "JPEG") or width * height > 40_000_000:
            raise ValueError("Use a bounded PNG or JPEG")
        if kind == "banner" and (width * 9 != height * 16 or width < 2048 or height < 1152):
            raise ValueError("Banner must be 16:9 and at least 2048x1152")
        if kind == "watermark" and (width != height or not 150 <= width <= 1920):
            raise ValueError("Watermark must be square, 150–1920 pixels")
        if kind == "profile" and width != height:
            raise ValueError("Use a square profile image")
        mime = "image/png" if image.format == "PNG" else "image/jpeg"
        image.verify()
    return {"kind": kind, "width": width, "height": height, "mime": mime, "bytes": len(data)}


def compose_branding(assets, asset_id: str, kind: str) -> dict:
    sizes = {"banner": (2560, 1440), "watermark": (150, 150), "profile": (800, 800)}
    if kind not in sizes:
        raise ValueError("Unsupported branding type")
    asset = assets.get(asset_id)
    if asset["size_bytes"] > 30 * 1024**2:
        raise ValueError("Source exceeds processing limit")
    with Image.open(assets.path(asset_id)) as source:
        if source.format not in ("PNG", "JPEG") or source.width * source.height > 40_000_000:
            raise ValueError("Unsupported source image")
        source = ImageOps.exif_transpose(source)
        size = sizes[kind]
        image = (ImageOps.contain(source.convert("RGBA"), size) if kind == "watermark"
                 else ImageOps.fit(source.convert("RGB"), size))
        if kind == "watermark":
            canvas = Image.new("RGBA", size)
            canvas.alpha_composite(image, ((size[0]-image.width)//2, (size[1]-image.height)//2))
            image = canvas
        with tempfile.TemporaryDirectory(dir=assets.root) as tmp:
            path = Path(tmp) / ("branding.png" if kind == "watermark" else "branding.jpg")
            if kind == "watermark":
                image.save(path, optimize=True)
            else:
                image.save(path, quality=90, optimize=True)
            info = image_info(path.read_bytes(), kind)
            result = assets.register(path)
    return {"asset_id": result["id"], **info,
            "studio_only": kind == "profile",
            **({"safe_area_pixels": [1546, 423], "note": "Keep important content centered"}
               if kind == "banner" else {})}


def watermark_timing(mode: str, offset_ms: int, duration_ms: int | None) -> dict:
    if mode not in ("offsetFromStart", "offsetFromEnd") or not 0 <= offset_ms <= 86_400_000:
        raise ValueError("Invalid watermark timing")
    if mode == "offsetFromEnd" and offset_ms < 1000:
        raise ValueError("End offset must be at least one second")
    if duration_ms is not None and not 1000 <= duration_ms <= 86_400_000:
        raise ValueError("Invalid watermark duration")
    if mode == "offsetFromEnd" and duration_ms is not None and duration_ms > offset_ms:
        raise ValueError("Duration exceeds offset from end")
    result = {"type": mode, "offsetMs": str(offset_ms)}
    if duration_ms is not None:
        result["durationMs"] = str(duration_ms)
    return result


def execute_branding_asset(assets):
    def execute(api, token, channel, p, lost):
        action = p["action"]
        params = {"channelId": channel["youtube_id"]}
        if action == "watermark_unset":
            ensure_live(lost)
            write_request(api, token, "watermarks.unset", "POST", f"{BASE}/watermarks/unset", params)
            return {"status": "completed", "action": action}
        kind = "banner" if action == "banner_set" else "watermark"
        if action not in ("banner_set", "watermark_set"):
            raise ValueError("Unsupported branding action")
        asset, data = checked_asset(assets, p["asset_id"], LIMITS[kind])
        if asset["sha256"] != p["sha256"]:
            raise ValueError("ASSET_CHANGED")
        info = image_info(data, kind)
        ensure_live(lost)
        if kind == "banner":
            # Current REST method sets the banner directly. Do not call channels.update
            # with brandingSettings.image (current API rejects or ignores it).
            response = write_request(api, token, "channelBanners.insert", "POST",
                                     f"{UPLOAD}/channelBanners/insert",
                                     {**params, "uploadType": "media"},
                                     content=data, headers={"Content-Type": info["mime"]})
        else:
            mime, body = related({"timing": p["timing"]}, data, info["mime"])
            response = write_request(api, token, "watermarks.set", "POST",
                                     f"{UPLOAD}/watermarks/set",
                                     {**params, "uploadType": "multipart"}, content=body,
                                     headers={"Content-Type": mime})
        return {"status": "completed", "action": action, "provider_response": response}
    return execute
