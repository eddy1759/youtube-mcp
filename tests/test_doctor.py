import json
import sys

import pytest
from starlette.testclient import TestClient

from yt_mcp import cli, doctor
from yt_mcp.config import Settings
from yt_mcp.db.store import Store
from yt_mcp.local_ui import build


def test_doctor_reports_ready_without_leaking_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setenv("YT_MCP_REMOTE_SIGNING_KEY", "super-secret-signing-key-value")

    settings = Settings(tmp_path / "data")
    settings.prepare()
    store = Store(settings.database_path)
    store.initialize()

    report = doctor.run_doctor(settings, store)
    assert report["ok"] is True
    assert report["database"]["ok"] is True
    assert report["database"]["journal_mode"] == "wal"
    assert report["data_dir"]["writable"] is True
    assert len(report["binaries"]) == 2

    serialized = json.dumps(report)
    assert "super-secret-signing-key-value" not in serialized
    rendered = doctor.format_doctor_report(report)
    assert "READY" in rendered
    assert "super-secret-signing-key-value" not in rendered


def test_doctor_cli_exits_nonzero_when_ffmpeg_missing(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("YT_MCP_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(doctor.shutil, "which", lambda _name: None)
    monkeypatch.setattr(sys, "argv", ["yt-mcp", "doctor", "--json"])

    with pytest.raises(SystemExit) as exc:
        cli.main()
    assert exc.value.code == 1

    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert all(not b["available"] for b in payload["binaries"])


def test_ui_no_browser_passes_open_browser_false(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    settings = Settings(data_dir)
    settings.prepare()
    store = Store(settings.database_path)
    store.initialize()
    with store.transaction() as conn:
        salt = b"0123456789abcdef"
        conn.execute(
            "INSERT OR REPLACE INTO owner_passphrase VALUES (1,?,?)",
            (salt, cli.passphrase_hash("correct horse", salt)),
        )

    captured = {}

    def fake_serve(s, ws, port, unlock, *, open_browser=True):
        captured["port"] = port
        captured["open_browser"] = open_browser

    monkeypatch.setenv("YT_MCP_DATA_DIR", str(data_dir))
    monkeypatch.setattr("yt_mcp.local_ui.serve", fake_serve)
    monkeypatch.setattr(sys, "argv", ["yt-mcp", "ui", "--port", "9001", "--no-browser"])
    cli.main()
    assert captured == {"port": 9001, "open_browser": False}


def test_healthz_endpoint_reports_local_mode(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    app, origin = build(store, tmp_path / "workspace", 8765, lambda v: v == "secret")
    client = TestClient(app, base_url=origin, headers={"origin": origin})
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "mode": "local"}
    assert resp.headers["cache-control"] == "no-store"
