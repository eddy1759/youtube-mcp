from pathlib import Path

import pytest

from yt_mcp.media import command, validate_clip


def test_short_command_has_fixed_dimensions(monkeypatch):
    monkeypatch.setattr("yt_mcp.media.shutil.which", lambda name: "/usr/bin/ffmpeg")
    args = command(Path("input.mp4"), Path("output.mp4"), "short", 10, 45)
    assert args[0] == "/usr/bin/ffmpeg"
    assert "file,pipe" in args
    assert "scale=1080:1920" in args[args.index("-vf") + 1]
    assert args[-2:] == ["-n", "output.mp4"]


@pytest.mark.parametrize("start,end", [(0, 181), (3, 2), (-1, 2), (float("nan"), 2)])
def test_invalid_clip(start, end):
    with pytest.raises(ValueError):
        validate_clip(start, end)
