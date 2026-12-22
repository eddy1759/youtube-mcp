import threading
from datetime import UTC, datetime, timedelta

import pytest

from yt_mcp.approvals import Approvals
from yt_mcp.auth import MANAGE_SCOPE
from yt_mcp.channels import Channels
from yt_mcp.db.store import Store
from yt_mcp.publish_steps import Steps
from yt_mcp.publish_workflow import (
    execute_plan,
    final_status,
    require_processed,
    workflow_handler,
)
from yt_mcp.publishing import DeferredJob
from yt_mcp.upload import ReconciliationRequired


def test_processing_and_schedule_verification():
    with pytest.raises(DeferredJob):
        require_processed({"status": {"uploadStatus": "uploaded"}})
    with pytest.raises(ReconciliationRequired):
        require_processed({"processingDetails": {"processingStatus": "failed"}})
    when = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    video = {"id": "video", "status": {"privacyStatus": "private", "publishAt": when}}
    assert final_status(video, {"final_privacy": "private", "publish_at": when})["status"] == "scheduled"
    with pytest.raises(ReconciliationRequired):
        final_status(video, {"final_privacy": "public", "publish_at": None})


def test_expired_workflow_only_reclaims_safe_boundary(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    first = store.enqueue("publish_workflow", "a", {})
    second = store.enqueue("publish_workflow", "b", {})
    store.claim("w", ("publish_workflow",))
    store.claim("w", ("publish_workflow",))
    with store.transaction() as conn:
        conn.execute("INSERT INTO publish_steps VALUES (?, 'caption:0','in_flight',NULL,0)", (second,))
        conn.execute("UPDATE jobs SET lease_until=0")
    store.recover_expired()
    assert store.get(first)["status"] == "pending"
    assert store.get(second)["status"] == "reconciliation_required"


def test_caption_wait_never_replays_or_publishes_early(tmp_path, monkeypatch):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    job = store.enqueue("publish_workflow", "a", {})
    claim = store.claim("w", ("publish_workflow",))
    assert claim.id == job
    lost = threading.Event()
    steps = Steps(store, claim, lost)
    calls = []
    state = {"privacyStatus": "private", "uploadStatus": "processed"}
    snippet = {"channelId": "UC1", "title": "Test", "description": "", "tags": [],
               "categoryId": "27"}
    caption_state = "syncing"

    class API:
        def read(self, endpoint, token, params):
            if endpoint == "captions.list":
                return {"items": [{"id": "c1", "snippet": {"status": caption_state}}]}
            return {"items": [{"id": "v", "snippet": snippet, "status": dict(state),
                               "processingDetails": {"processingStatus": "succeeded"}}]}

    def media(api, token, channel, payload, lost):
        calls.append(payload["action"])
        return {"provider_response": {"id": "c1"}}

    def playlist(*args):
        calls.append("playlist")
        return {}

    def write(api, token, endpoint, params, body, **kwargs):
        calls.append("visibility")
        state["privacyStatus"] = body["status"]["privacyStatus"]
        return {"id": "v"}

    monkeypatch.setattr("yt_mcp.publish_workflow.execute_media_write", lambda _: media)
    monkeypatch.setattr("yt_mcp.publish_workflow.execute_playlist", playlist)
    monkeypatch.setattr("yt_mcp.publish_workflow.write", write)
    p = {"thumbnail": {"asset_id": "a"}, "captions": [{"asset_id": "b"}],
         "playlists": ["PL1"], "final_privacy": "public", "publish_at": None,
         "metadata": {"snippet": {k: v for k, v in snippet.items() if k != "channelId"},
                      "status": {"selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}}
    with pytest.raises(DeferredJob, match="CAPTIONS_PROCESSING"):
        execute_plan(API(), "t", {"youtube_id": "UC1"}, p, "v", steps, lost, None)
    assert calls == ["thumbnail", "caption_insert"]
    caption_state = "serving"
    result = execute_plan(API(), "t", {"youtube_id": "UC1"}, p, "v", steps, lost, None)
    assert calls == ["thumbnail", "caption_insert", "playlist", "visibility"]
    assert result["privacy"] == "public"
    execute_plan(API(), "t", {"youtube_id": "UC1"}, p, "v", steps, lost, None)
    assert calls == ["thumbnail", "caption_insert", "playlist", "visibility"]


@pytest.mark.parametrize("privacy,needs_manage", [("private", False), ("public", True)])
def test_upload_only_account_can_publish_privately(tmp_path, monkeypatch, privacy, needs_manage):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    channel = Channels(store).add(alias="a", youtube_id="UC1", title="A",
                                  uploads_playlist_id="UU1", project_id="p")
    approvals = Approvals(store)
    approvals.approve(approvals.prepare("publish_workflow", "k", {
        "channel_id": channel["id"], "channel_alias": "a", "youtube_id": "UC1", "thumbnail": None,
        "captions": [], "playlists": [], "publish_at": None, "final_privacy": privacy,
    })["approval_id"])

    def upload_only(store, channel, scope=None):
        if scope == MANAGE_SCOPE:
            raise RuntimeError("CHANNEL_REAUTHORIZATION_REQUIRED")
        return "token"

    monkeypatch.setattr("yt_mcp.publish_workflow.access_token", upload_only)
    monkeypatch.setattr("yt_mcp.publish_workflow.YouTubeData.discover_channel",
                        lambda *args: {"youtube_id": "UC1"})
    monkeypatch.setattr("yt_mcp.publish_workflow.upload_handler",
                        lambda *args: lambda claim, lost: {"video_id": "v"})
    monkeypatch.setattr("yt_mcp.publish_workflow.execute_plan", lambda *args: {"video_id": args[4]})
    run = workflow_handler(store, None)
    claim = store.claim("w", ("publish_workflow",))
    if needs_manage:
        with pytest.raises(RuntimeError, match="REAUTHORIZATION"):
            run(claim, threading.Event())
    else:
        assert run(claim, threading.Event()) == {"video_id": "v"}
