"""Official bulk reporting API. Return bounded data; no long-term API data cache."""
import csv
import io
from urllib.parse import urlsplit

import httpx

from yt_mcp.community import identifier
from yt_mcp.mutations import ensure_live
from yt_mcp.upload import ReconciliationRequired
from yt_mcp.youtube import YouTubeAPIError

BASE = "https://youtubereporting.googleapis.com/v1"
MAX_REPORT = 20 * 1024**2


def request(client, token, method: str, path: str, *, params=None, body=None) -> dict:
    try:
        response = client.request(method, BASE + path, params=params, json=body,
                                  headers={"Authorization": f"Bearer {token}"},
                                  timeout=30, follow_redirects=False)
    except httpx.HTTPError:
        if method != "GET":
            raise ReconciliationRequired("REPORT_WRITE_OUTCOME_UNKNOWN") from None
        raise YouTubeAPIError("REPORT_NETWORK_ERROR") from None
    if not response.is_success:
        if method != "GET" and (response.status_code in (408, 429)
                                or response.status_code >= 500):
            raise ReconciliationRequired("REPORT_WRITE_OUTCOME_UNKNOWN")
        raise YouTubeAPIError(f"REPORT_HTTP_{response.status_code}")
    return response.json() if response.content else {"status": "completed"}


def list_reporting(client, token, kind: str, job_id: str | None = None,
                   page_token: str | None = None, page_size: int = 50) -> dict:
    if not 1 <= page_size <= 100:
        raise ValueError("Invalid page size")
    if kind == "types":
        path = "/reportTypes"
    elif kind == "jobs":
        path = "/jobs"
    elif kind == "reports" and job_id:
        path = f"/jobs/{identifier(job_id)}/reports"
    else:
        raise ValueError("Invalid reporting request")
    params = {"pageSize": page_size, **({"pageToken": page_token} if page_token else {})}
    result = request(client, token, "GET", path, params=params)
    # Download URLs are fetched on demand, never accepted as user input.
    for item in result.get("reports", []):
        item.pop("downloadUrl", None)
    return result


def execute_reporting(api, token, channel, p, lost):
    if p["action"] == "create":
        ensure_live(lost)
        result = request(api.client, token, "POST", "/jobs", body={
            "reportTypeId": identifier(p["report_type_id"]), "name": p["name"],
        })
    elif p["action"] == "delete":
        job = identifier(p["job_id"])
        current = request(api.client, token, "GET", f"/jobs/{job}")
        if current.get("name") != p["name"] or current.get("reportTypeId") != p["report_type_id"]:
            raise ReconciliationRequired("REPORT_JOB_CHANGED")
        ensure_live(lost)
        result = request(api.client, token, "DELETE", f"/jobs/{job}")
    else:
        raise ValueError("Unsupported reporting operation")
    return {"status": "completed", "provider_response": result}


def download_url(value: str) -> str:
    parts = urlsplit(value)
    if (parts.scheme != "https" or parts.hostname not in {
        "youtubereporting.googleapis.com", "www.googleapis.com"
    } or parts.port not in (None, 443) or parts.username or parts.password
            or parts.fragment):
        raise ValueError("Unsupported report download URL")
    return value


def report_rows(client, token, job_id: str, report_id: str, limit: int = 100,
                offset: int = 0) -> dict:
    if not 1 <= limit <= 500 or not 0 <= offset <= 1_000_000:
        raise ValueError("Invalid report pagination")
    metadata = request(client, token, "GET",
                       f"/jobs/{identifier(job_id)}/reports/{identifier(report_id)}")
    url = download_url(metadata["downloadUrl"])
    try:
        with client.stream("GET", url, headers={"Authorization": f"Bearer {token}"},
                           timeout=60, follow_redirects=False) as response:
            if not response.is_success:
                raise YouTubeAPIError(f"REPORT_DOWNLOAD_HTTP_{response.status_code}")
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > MAX_REPORT:
                    raise ValueError("Report exceeds bounded interactive download limit")
    except httpx.HTTPError:
        raise YouTubeAPIError("REPORT_DOWNLOAD_NETWORK_ERROR") from None
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig")))
    columns = next(reader, [])
    rows = []
    more = False
    for i, row in enumerate(reader):
        if i < offset:
            continue
        if len(rows) == limit:
            more = True
            break
        rows.append(row)
    return {"report_id": report_id, "columns": columns, "rows": rows,
            "start_time": metadata.get("startTime"), "end_time": metadata.get("endTime"),
            "next_offset": offset + len(rows) if more else None,
            "status": "AVAILABLE" if rows else "NOT_COLLECTED"}
