import pytest

from yt_mcp.reframe import crop_position


def test_focus_moves_toward_subject_and_clamps():
    x, y = crop_position([(0.85, 0.4), (0.9, 0.5)], 16/9)
    assert x == pytest.approx(1)
    assert y == 0.5
    assert crop_position([], 16/9) == (0.5, 0.5)
    assert crop_position([(0.1, 0.5)], 16/9)[0] == 0
