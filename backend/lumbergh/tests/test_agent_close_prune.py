import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import lumbergh.routers.agent as agent
from lumbergh.routers import sessions


@pytest.fixture
def fleet(monkeypatch):
    """Two live sessions and three dashboard records, one of them dead."""
    state = {
        "live": {"alive": {}, "untracked": {}},
        "stored": {
            "alive": {"workdir": "/a", "type": "direct"},
            "gone": {"workdir": "/g", "type": "direct"},
            "gone-wt": {"workdir": "/repo-worktrees/x", "type": "worktree"},
        },
        "deleted": [],
    }

    def delete(name, cleanup_worktree=False):
        assert cleanup_worktree is False
        state["deleted"].append(name)
        state["live"].pop(name, None)
        state["stored"].pop(name, None)

    monkeypatch.setattr(sessions, "get_live_sessions", lambda: dict(state["live"]))
    monkeypatch.setattr(sessions, "get_stored_sessions", lambda: dict(state["stored"]))
    monkeypatch.setattr(sessions, "delete_session", delete)
    app = FastAPI()
    app.include_router(agent.router)
    return TestClient(app), state


def test_close_kills_a_live_session_and_drops_its_record(fleet):
    client, state = fleet

    r = client.delete("/api/agent/sessions/alive")

    assert r.status_code == 200
    assert r.json()["killed"] is True
    assert state["deleted"] == ["alive"]


def test_close_drops_a_dead_record(fleet):
    client, state = fleet

    r = client.delete("/api/agent/sessions/gone")

    assert r.json()["killed"] is False
    assert state["deleted"] == ["gone"]


def test_close_closes_a_tmux_session_the_dashboard_never_recorded(fleet):
    client, state = fleet

    r = client.delete("/api/agent/sessions/untracked")

    assert r.json()["killed"] is True
    assert state["deleted"] == ["untracked"]


def test_close_leaves_a_worktree_on_disk_and_says_where(fleet):
    client, _ = fleet

    r = client.delete("/api/agent/sessions/gone-wt")

    assert r.json()["worktree"] == "/repo-worktrees/x"


def test_close_of_an_unknown_name_is_a_404_listing_what_exists(fleet):
    client, state = fleet

    r = client.delete("/api/agent/sessions/nope")

    assert r.status_code == 404
    assert "gone" in r.json()["detail"]["sessions"]
    assert state["deleted"] == []


def test_prune_dry_run_lists_dead_records_and_removes_nothing(fleet):
    client, state = fleet

    r = client.post("/api/agent/sessions/prune", json={"dry_run": True}).json()

    assert [s["session"] for s in r["sessions"]] == ["gone", "gone-wt"]
    assert r["dry_run"] is True
    assert state["deleted"] == []


def test_prune_removes_only_records_whose_tmux_is_dead(fleet):
    client, state = fleet

    r = client.post("/api/agent/sessions/prune", json={"dry_run": False}).json()

    assert r["dry_run"] is False
    assert state["deleted"] == ["gone", "gone-wt"]
    assert "alive" in state["stored"]


def test_prune_defaults_to_a_dry_run(fleet):
    client, state = fleet

    client.post("/api/agent/sessions/prune", json={})

    assert state["deleted"] == []
