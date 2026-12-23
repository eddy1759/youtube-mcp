from pathlib import Path

import pytest

from yt_mcp.media import command, validate_clip


def test_frame_command_is_local_and_never_overwrites(monkeypatch):
    monkeypatch.setattr("yt_mcp.media.shutil.which", lambda name: "/usr/bin/ffmpeg")
    args = command(Path("input.mp4"), Path("output.png"), "frame", 10)
    assert args[0] == "/usr/bin/ffmpeg"
    assert "file,pipe" in args
    assert args[-2:] == ["-n", "output.png"]


@pytest.mark.parametrize("start,end", [(0, 181), (3, 2), (-1, 2), (float("nan"), 2)])
def test_invalid_clip(start, end):
    with pytest.raises(ValueError):
        validate_clip(start, end)
