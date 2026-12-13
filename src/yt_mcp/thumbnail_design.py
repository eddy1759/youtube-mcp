"""Bounded typography and contrast for host-authored thumbnail concepts."""
import re
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from yt_mcp.media_writes import thumbnail_info

COLOR = re.compile(r"#[0-9a-fA-F]{6}")


def lines_for(draw, text, font, width):
    lines = []
    for paragraph in text.splitlines():
        line = ""
        for word in paragraph.split():
            candidate = f"{line} {word}".strip()
            if draw.textlength(candidate, font=font) <= width:
                line = candidate
            else:
                if not line:
                    return None
                lines.append(line)
                line = word
                if draw.textlength(line, font=font) > width:
                    return None
        if line:
            lines.append(line)
    return lines if 1 <= len(lines) <= 3 else None


def design_thumbnail(assets, asset_id, headline, side, foreground, accent):
    if side not in ("left", "right") or not COLOR.fullmatch(foreground) or not COLOR.fullmatch(accent):
        raise ValueError("Invalid layout or colors")
    if not 1 <= len(headline.strip()) <= 70 or any(ord(c) < 32 and c != "\n" for c in headline):
        raise ValueError("Headline must contain 1–70 printable characters")
    row = assets.get(asset_id)
    if row["size_bytes"] > 30 * 1024**2:
        raise ValueError("Source exceeds processing limit")
    with Image.open(assets.path(asset_id)) as source:
        if source.format not in ("JPEG", "PNG") or source.width * source.height > 40_000_000:
            raise ValueError("Unsupported source")
        image = ImageOps.fit(ImageOps.exif_transpose(source).convert("RGB"), (1280, 720))
    overlay = Image.new("RGBA", image.size)
    draw = ImageDraw.Draw(overlay)
    for x in range(720):
        alpha = round(210 * (1 - x / 720))
        actual = x if side == "left" else 1279 - x
        draw.line((actual, 0, actual, 719), fill=(0, 0, 0, alpha))
    image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(image)
    for size in range(112, 39, -4):
        font = ImageFont.load_default(size=size)
        lines = lines_for(draw, headline, font, 565)
        if lines:
            text = "\n".join(lines)
            box = draw.multiline_textbbox((0, 0), text, font=font, spacing=12, stroke_width=2)
            if box[3] - box[1] <= 470:
                break
    else:
        raise ValueError("Headline does not fit; shorten the text")
    x = 64 if side == "left" else 650
    y = (720 - (box[3]-box[1])) // 2 - box[1]
    draw.rounded_rectangle((x, y+box[1]-24, x+94, y+box[1]-12), radius=5, fill=accent)
    draw.multiline_text((x, y), text, font=font, fill=foreground, spacing=12,
                        stroke_width=2, stroke_fill="#101010")
    with tempfile.TemporaryDirectory(dir=assets.root) as tmp:
        path = Path(tmp) / "thumbnail.jpg"
        image.save(path, quality=90, optimize=True)
        info = thumbnail_info(path.read_bytes())
        result = assets.register(path)
    return {"asset_id": result["id"], **info, "headline": headline,
            "layout": side, "requires_editorial_review": True}
