import pytest

from yt_mcp.experiments import plan_experiment


def test_balanced_reproducible_offline_design():
    first = plan_experiment("title", "A", ["B", "C", "D"], 4, 123)
    assert first == plan_experiment("title", "A", ["B", "C", "D"], 4, 123)
    assert first["live_rotation_enabled"] is False
    assert [a["day"] for a in first["assignments"]] == list(range(1, 17))
    for i in range(4):
        assert {a["variant"] for a in first["assignments"][i*4:(i+1)*4]} == set(range(4))


def test_invalid_variants():
    with pytest.raises(ValueError):
        plan_experiment("title", "A", ["A"])
