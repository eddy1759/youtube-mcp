"""Private-only resumable uploads. Never replay an ambiguous session initialization."""
import re
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from yt_mcp.youtube import YouTubeAPIError

CHUNK = 16 * 1024 * 1024
INIT = "https://www.googleapis.com/upload/youtube/v3/videos"
RANGE = re.compile(r"bytes=0-(\d+)")


class ReconciliationRequired(RuntimeError):
    pass


class UploadRetry(RuntimeError):
    pass


class UploadQuota(RuntimeError):
    pass


def validate_session(uri: str) -> str:
    parts = urlsplit(uri)
    if (parts.scheme != "https" or parts.hostname not in {
        "www.googleapis.com", "youtube.googleapis.com", "www.youtube.com"
    } or parts.username or parts.password or parts.port not in (None, 443)
        or not parts.path.startswith("/upload/") or parts.fragment):
        raise ReconciliationRequired("INVALID_UPLOAD_SESSION")
    return uri


def confirmed_offset(response: httpx.Response, total: int) -> int:
    value = response.headers.get("Range")
    match = RANGE.fullmatch(value) if value else None
    if value and not match:
        raise ReconciliationRequired("INVALID_PROVIDER_RANGE")
    offset = int(match.group(1)) + 1 if match else 0
    if offset < 0 or offset >= total:
        raise ReconciliationRequired("INVALID_PROVIDER_OFFSET")
    return offset


def send(client: httpx.Client, method: str, url: str, token: str, **kwargs) -> httpx.Response:
    try:
        return client.request(method, url, headers={
            "Authorization": f"Bearer {token}", **kwargs.pop("headers", {}),
        }, follow_redirects=False, timeout=90, **kwargs)
    except httpx.HTTPError:
        raise UploadRetry("NETWORK_ERROR") from None


def check_error(response: httpx.Response) -> None:
    if response.status_code in (404, 410):
        raise ReconciliationRequired("UPLOAD_SESSION_EXPIRED")
    if response.status_code == 403:
        try:
            reasons = {x.get("reason") for x in response.json()["error"]["errors"]}
        except (ValueError, KeyError, TypeError, AttributeError):
            reasons = set()
        if "quotaExceeded" in reasons:
            raise UploadQuota("QUOTA_EXCEEDED")
    if response.status_code in (401, 408, 429) or response.status_code >= 500:
        raise UploadRetry("UPLOAD_RETRYABLE")
    raise ReconciliationRequired(f"UPLOAD_HTTP_{response.status_code}")


def start_session(client: httpx.Client, token: str, total: int, mime: str, metadata: dict) -> str:
    response = send(client, "POST", INIT, token,
                    params={"uploadType": "resumable", "part": "snippet,status",
                            "notifySubscribers": "false"},
                    headers={"X-Upload-Content-Length": str(total),
                             "X-Upload-Content-Type": mime}, json=metadata)
    if not response.is_success:
        try:
            check_error(response)
        except (ReconciliationRequired, UploadRetry):
            if response.status_code == 408 or response.status_code >= 500:
                raise
            # An explicit rejection created no session, so a corrected retry is safe.
            raise YouTubeAPIError(f"UPLOAD_HTTP_{response.status_code}") from None
    location = response.headers.get("Location")
    if not location:
        raise ReconciliationRequired("MISSING_SESSION_URI")
    return validate_session(location)


def transfer(client: httpx.Client, token: str, uri: str, path: Path, total: int,
             checkpoint: Callable[[int], None], cancelled: Callable[[], bool]) -> str:
    uri = validate_session(uri)

    def outcome(response: httpx.Response) -> tuple[int, str | None]:
        if response.status_code == 308:
            return confirmed_offset(response, total), None
        if response.is_success:
            try:
                video_id = response.json()["id"]
            except (ValueError, KeyError, TypeError):
                raise ReconciliationRequired("MISSING_VIDEO_ID") from None
            if not isinstance(video_id, str) or not video_id:
                raise ReconciliationRequired("MISSING_VIDEO_ID")
            return total, video_id
        check_error(response)
        raise AssertionError("Unreachable")

    if cancelled():
        raise UploadRetry("LEASE_LOST")
    status = send(client, "PUT", uri, token,
                  headers={"Content-Length": "0", "Content-Range": f"bytes */{total}"},
                  content=b"")
    offset, video_id = outcome(status)
    if video_id:
        return video_id
    checkpoint(offset)
    with path.open("rb") as source:
        while offset < total:
            if cancelled():
                raise UploadRetry("LEASE_LOST")
            source.seek(offset)
            data = source.read(min(CHUNK, total - offset))
            if not data:
                raise ReconciliationRequired("SOURCE_CHANGED")
            end = offset + len(data) - 1
            response = send(client, "PUT", uri, token, content=data, headers={
                "Content-Length": str(len(data)),
                "Content-Range": f"bytes {offset}-{end}/{total}",
                "Content-Type": "application/octet-stream",
            })
            next_offset, video_id = outcome(response)
            if video_id:
                if end + 1 != total:
                    raise ReconciliationRequired("PREMATURE_UPLOAD_COMPLETION")
                return video_id
            if not offset < next_offset <= end + 1:
                raise UploadRetry("UPLOAD_NO_PROGRESS")
            offset = next_offset
            checkpoint(offset)
    raise ReconciliationRequired("UPLOAD_COMPLETION_UNKNOWN")
