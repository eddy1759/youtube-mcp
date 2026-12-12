from types import SimpleNamespace

import pytest

from yt_mcp.transcription import extract_words, to_srt


def test_timestamped_caption():
    word = SimpleNamespace(type="word_info", start_offset="0.100s",
                           end_offset="0.500s", text="Hello")
    content = SimpleNamespace(annotations=[word])
    response = SimpleNamespace(steps=[SimpleNamespace(content=[content])])
    assert to_srt(extract_words(response)) == "1\n00:00:00,100 --> 00:00:00,500\nHello\n"
    word.end_offset = "0.050s"
    with pytest.raises(ValueError, match="Non-monotonic"):
        extract_words(response)
