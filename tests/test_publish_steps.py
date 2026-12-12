import threading

import pytest

from yt_mcp.db.store import Store
from yt_mcp.publish_steps import Steps
from yt_mcp.publishing import DeferredJob
from yt_mcp.upload import ReconciliationRequired


def test_checkpoint_and_ambiguous_write(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    store.enqueue("publish_workflow", "k", {})
    claim = store.claim("w", ("publish_workflow",))
    steps = Steps(store, claim, threading.Event())
    assert steps.run("thumbnail", lambda: {"ok": True}) == {"ok": True}
    assert steps.run("thumbnail", lambda: pytest.fail("duplicate")) == {"ok": True}

    def unknown():
        raise ReconciliationRequired("unknown")

    with pytest.raises(ReconciliationRequired):
        steps.run("caption", unknown)
    with pytest.raises(ReconciliationRequired):
        steps.run("caption", lambda: pytest.fail("duplicate"))


def test_explicit_deferral_allows_retry(tmp_path):
    store = Store(tmp_path / "state.sqlite3")
    store.initialize()
    store.enqueue("publish_workflow", "k", {})
    claim = store.claim("w", ("publish_workflow",))
    steps = Steps(store, claim, threading.Event())

    def deferred():
        raise DeferredJob("QUOTA_EXCEEDED", 123)

    with pytest.raises(DeferredJob):
        steps.run("thumbnail", deferred)
    assert steps.run("thumbnail", lambda: {"ok": True}) == {"ok": True}
