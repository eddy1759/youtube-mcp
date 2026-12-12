import httpx
import pytest

from yt_mcp.upload import CHUNK, ReconciliationRequired, transfer, validate_session

URI = "https://www.googleapis.com/upload/youtube/v3/videos?upload_id=test"


def test_resume_from_confirmed_provider_offset(tmp_path):
    path = tmp_path / "test.mp4"
    path.write_bytes(b"a" * (CHUNK + 5))
    seen = []
    offsets = []

    def handler(request):
        seen.append(request.headers["Content-Range"])
        if len(seen) == 1:
            return httpx.Response(308, headers={"Range": f"bytes=0-{CHUNK-1}"})
        assert request.content == b"a" * 5
        return httpx.Response(200, json={"id": "video"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert transfer(client, "token", URI, path, CHUNK + 5, offsets.append,
                        lambda: False) == "video"
    assert offsets == [CHUNK]
    assert seen == [f"bytes */{CHUNK+5}", f"bytes {CHUNK}-{CHUNK+4}/{CHUNK+5}"]


def test_expired_session_never_restarts(tmp_path):
    path = tmp_path / "test.mp4"
    path.write_bytes(b"abc")
    with (
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(404))) as client,
        pytest.raises(ReconciliationRequired, match="EXPIRED"),
    ):
        transfer(client, "token", URI, path, 3, lambda n: None, lambda: False)


def test_session_host_validation():
    with pytest.raises(ReconciliationRequired):
        validate_session("https://evil.example/upload/test")
