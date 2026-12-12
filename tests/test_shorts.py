import shutil
import subprocess
import threading

import pytest

from yt_mcp.reframe import auto_focus
from yt_mcp.shorts import clipped_srt, filters, probe, render, validate_segment


def test_captions_are_clipped_and_rebased():
    data = (b"1\n00:00:02,000 --> 00:00:05,000\nHello\n\n"
            b"2\n00:00:06,000 --> 00:00:10,000\nWorld\n")
    result = clipped_srt(data, ".srt", 4, 8)
    assert "00:00:00,000 --> 00:00:01,000" in result
    assert "00:00:02,000 --> 00:00:04,000" in result
    assert "Hello" in result and "World" in result


def test_crop_and_bounds():
    assert "crop=1080:1920" in filters("crop", 0.2, 0.5, True)
    assert "subtitles=captions.srt" in filters("crop", 0.2, 0.5, True)
    with pytest.raises(ValueError):
        validate_segment(0, 10, 5, "crop", 0.5, 0.5)


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"),
                    reason="FFmpeg not installed")
def test_real_ffmpeg_short(tmp_path):
    source = tmp_path / "source.mp4"
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                    "color=c=blue:s=320x180:r=10:d=2", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(source)], check=True, timeout=30)
    result = render(source, tmp_path / "short.mp4", probe(source),
                    {"start": 0, "end": 1, "framing": "crop",
                     "focus_x": 0.5, "focus_y": 0.5}, threading.Event(),
                    (b"1\n00:00:00,000 --> 00:00:00,800\nCaption\n", ".srt"))
    assert (result["width"], result["height"]) == (1080, 1920)
    assert result["subtitle_cues"] == 1


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="FFmpeg not installed")
def test_real_face_free_clip_reports_center_fallback(tmp_path):
    pytest.importorskip("cv2")
    source = tmp_path / "source.mp4"
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                    "color=c=blue:s=320x180:r=10:d=2", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(source)], check=True, timeout=30)
    focus = auto_focus(source, 0, 1, threading.Event())
    assert focus["method"] == "center_fallback"
    assert focus["samples_with_faces"] == 0
