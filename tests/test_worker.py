from yt_mcp.db.store import Store
from yt_mcp.worker import Worker, diagnostics


def test_worker_handles_only_registered_kinds(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    unsupported = store.enqueue("upload", "a", {})
    job = store.enqueue("diagnostics", "b", {})
    worker = Worker(store, {"diagnostics": diagnostics})
    assert worker.run_once()
    assert not worker.run_once()
    assert store.get(job)["status"] == "completed"
    assert store.get(unsupported)["status"] == "pending"


def test_worker_records_sanitized_error(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    job = store.enqueue("diagnostics", "a", {})

    def fail(claim, cancelled):
        raise RuntimeError("secret provider body")

    assert Worker(store, {"diagnostics": fail}).run_once()
    assert store.get(job)["error_code"] == "HANDLER_FAILED"
