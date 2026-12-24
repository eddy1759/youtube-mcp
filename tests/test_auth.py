"""Token refresh failures: a network blip must not look like lost permission."""
from datetime import UTC, datetime, timedelta

import pytest
from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials

from yt_mcp import auth
from yt_mcp.approvals import Approvals
from yt_mcp.channels import Channels
from yt_mcp.db.store import Store
from yt_mcp.mutations import approved_handler, channel_binding
from yt_mcp.worker import Worker


@pytest.mark.parametrize("error,expected", [
    (TransportError("offline"), ("pending", "TOKEN_REFRESH_UNAVAILABLE")),
    (RefreshError("busy", retryable=True), ("pending", "TOKEN_REFRESH_UNAVAILABLE")),
    (RefreshError("invalid_grant"), ("failed", "CHANNEL_REAUTHORIZATION_REQUIRED")),
])
def test_only_a_refused_grant_fails_an_approved_job(tmp_path, monkeypatch, error, expected):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    channel = Channels(store).add(alias="a", youtube_id="UC1", title="A",
                                  uploads_playlist_id="UU1", project_id="p")
    expired = Credentials(token="old", refresh_token="r", token_uri="https://oauth2.googleapis.com/token",
                          client_id="c", client_secret="s", scopes=[auth.SCOPE, auth.MANAGE_SCOPE],
                          expiry=datetime.now(UTC) - timedelta(hours=1)).to_json()

    class Vault:
        def get_password(self, *args):
            return expired

    def refresh(*args):
        raise error

    monkeypatch.setattr(auth, "os_keyring", Vault)
    monkeypatch.setattr(Credentials, "refresh", refresh)
    approvals = Approvals(store)
    approvals.approve(approvals.prepare("video_write", "k", channel_binding(channel))["approval_id"])
    Worker(store, {"video_write": approved_handler(store, None)}).run_once()
    job = store.list_jobs()[0]
    assert (job["status"], job["error_code"]) == expected
