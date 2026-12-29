"""Secret-free environment and runtime diagnostics for YouTube MCP operators."""
from __future__ import annotations

import importlib.util
import os
import shutil
import sys
from pathlib import Path

from keyring.errors import KeyringError

from yt_mcp.auth import os_keyring
from yt_mcp.channels import Channels


def _probe_binary(name: str) -> dict[str, object]:
    location = shutil.which(name)
    return {"name": name, "available": bool(location), "path": location}


def _probe_data_dir(path: Path) -> dict[str, object]:
    writable = os.access(path, os.W_OK | os.X_OK) if path.exists() else False
    return {"path": str(path), "exists": path.exists(), "writable": writable}


def _probe_database(store) -> dict[str, object]:
    try:
        with store.connection() as conn:
            journal = conn.execute("PRAGMA journal_mode").fetchone()
            mode = str(journal[0]).lower() if journal else "unknown"
            tables = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
            ).fetchone()[0]
        return {"ok": True, "journal_mode": mode, "tables": int(tables)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": type(exc).__name__}


def _probe_keyring() -> dict[str, object]:
    try:
        backend = os_keyring()
        return {"available": True, "backend": type(backend).__name__}
    except (RuntimeError, KeyringError) as exc:
        return {"available": False, "error": type(exc).__name__}


def _probe_passphrase(store) -> bool:
    try:
        with store.connection() as conn:
            row = conn.execute("SELECT 1 FROM owner_passphrase LIMIT 1").fetchone()
        return row is not None
    except Exception:  # noqa: BLE001
        return False


def _probe_extras() -> dict[str, bool]:
    return {
        "shorts_auto": importlib.util.find_spec("cv2") is not None,
        "narration": importlib.util.find_spec("piper") is not None,
        "transcription": importlib.util.find_spec("google.genai") is not None,
    }


def run_doctor(settings, store, *, check_binaries: tuple[str, ...] = ("ffmpeg", "ffprobe")) -> dict[str, object]:
    """Collect structured, secret-free runtime diagnostics."""
    python_ok = sys.version_info >= (3, 12)
    data_dir = _probe_data_dir(settings.data_dir)
    database = _probe_database(store)
    binaries = [_probe_binary(name) for name in check_binaries]
    keyring_status = _probe_keyring()
    channels = Channels(store).list()
    default_alias = next((c["alias"] for c in channels if c.get("is_default")), None)
    remote_enabled = os.environ.get("YT_MCP_ENABLE_REMOTE") == "1"

    core_ok = (
        python_ok
        and bool(data_dir["writable"])
        and bool(database["ok"])
        and all(bool(item["available"]) for item in binaries)
    )

    return {
        "ok": core_ok,
        "python": {
            "version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "ok": python_ok,
        },
        "data_dir": data_dir,
        "database": database,
        "binaries": binaries,
        "keyring": keyring_status,
        "channels": {
            "connected": len(channels),
            "default_alias": default_alias,
        },
        "passphrase_configured": _probe_passphrase(store),
        "extras": _probe_extras(),
        "remote_enabled": remote_enabled,
    }


def format_doctor_report(report: dict[str, object]) -> str:
    """Format doctor diagnostics into readable terminal output without exposing secrets."""
    py = report["python"]
    data_dir = report["data_dir"]
    db = report["database"]
    keyring_info = report["keyring"]
    channels = report["channels"]
    extras = report["extras"]

    lines = [
        f"YouTube MCP Doctor — {'READY' if report['ok'] else 'ISSUES DETECTED'}",
        f"  [{'OK' if py['ok'] else 'FAIL'}] Python {py['version']} (>=3.12 required)",
        f"  [{'OK' if data_dir['writable'] else 'FAIL'}] Data directory: {data_dir['path']}",
        (
            f"  [{'OK' if db['ok'] else 'FAIL'}] SQLite WAL: {db.get('journal_mode', 'error')} "
            f"({db.get('tables', 0)} tables)"
        ),
    ]
    for binary in report["binaries"]:
        state = "OK" if binary["available"] else "MISSING"
        detail = binary["path"] or "not found on PATH"
        lines.append(f"  [{state}] {binary['name']}: {detail}")

    vault_state = "OK" if keyring_info["available"] else "WARN"
    vault_detail = keyring_info.get("backend") or keyring_info.get("error", "unavailable")
    lines.append(f"  [{vault_state}] Credential vault: {vault_detail}")
    lines.append(
        f"  [INFO] Channels: {channels['connected']} connected"
        + (f" (default: {channels['default_alias']})" if channels["default_alias"] else "")
    )
    lines.append(
        f"  [INFO] Owner passphrase: {'configured' if report['passphrase_configured'] else 'not set'}"
    )
    enabled_extras = [name for name, installed in extras.items() if installed]
    lines.append(
        f"  [INFO] Optional extras: {', '.join(enabled_extras) if enabled_extras else 'none'}"
    )
    lines.append(
        f"  [INFO] Remote HTTP mode: {'enabled' if report['remote_enabled'] else 'disabled'}"
    )
    return "\n".join(lines)
