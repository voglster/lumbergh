"""Two things an outside dispatcher (loom) hands a session when it starts one.

``meta`` is an opaque dict stored on the session and echoed back by ``GET /api/sessions``,
so the dispatcher can match a session to its own thread without guessing from the branch.
``append_system_prompt`` is extra system instructions the agent starts with, and starts
with again whenever the session is reset or resumed.
"""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tinydb import TinyDB

from lumbergh import providers, session_instructions
from lumbergh.agent_cli import spawn as spawn_cli
from lumbergh.main import app
from lumbergh.routers import bill
from lumbergh.routers import sessions as sessions_router

FLAG = "--append-system-prompt-file"


class TestLaunchCommand:
    def test_every_claude_invocation_gets_the_instructions(self):
        command = providers.get_launch_command(
            "claude-code", system_prompt_file=Path("/cfg/a b.md")
        )

        assert command == (f"claude --continue {FLAG} '/cfg/a b.md' || claude {FLAG} '/cfg/a b.md'")

    def test_a_fresh_launch_gets_them_too(self):
        command = providers.get_launch_command(
            "claude-code", fresh=True, system_prompt_file=Path("/cfg/p.md")
        )

        assert command == f"claude {FLAG} /cfg/p.md"

    def test_an_agent_that_cannot_take_them_is_refused(self):
        with pytest.raises(providers.InstructionsUnsupportedError):
            providers.get_launch_command("aider", system_prompt_file=Path("/cfg/p.md"))

    def test_no_instructions_leaves_the_command_alone(self):
        assert providers.get_launch_command("claude-code") == "claude --continue || claude"


@pytest.fixture(autouse=True)
def instructions_dir(tmp_path, monkeypatch):
    path = tmp_path / "instructions"
    monkeypatch.setattr(session_instructions, "INSTRUCTIONS_DIR", path)
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    table = TinyDB(tmp_path / "sessions.json").table("sessions")
    monkeypatch.setattr(sessions_router, "sessions_table", table)
    monkeypatch.setattr(sessions_router, "get_live_sessions", dict)
    launches: list[tuple[str, str]] = []
    monkeypatch.setattr(
        sessions_router,
        "create_tmux_session",
        lambda name, _wd, launch_command: launches.append((name, launch_command)),
    )
    from lumbergh.routers import settings as settings_router

    monkeypatch.setattr(settings_router, "get_settings", dict)
    workdir = tmp_path / "proj"
    workdir.mkdir()
    return TestClient(app), table, launches, workdir


class TestCreateSession:
    def test_meta_is_stored_and_listed(self, client, monkeypatch):
        http, table, _launches, workdir = client
        monkeypatch.setattr(sessions_router, "get_session_status", lambda _n: {})

        r = http.post(
            "/api/sessions",
            json={"name": "t1", "workdir": str(workdir), "meta": {"loom_thread": 42}},
        )

        assert r.status_code == 200
        assert r.json()["meta"] == {"loom_thread": 42}
        (row,) = sessions_router.session_rows(live={}, stored={d["name"]: d for d in table.all()})
        assert row["meta"] == {"loom_thread": 42}

    def test_a_session_without_meta_lists_none(self, client, monkeypatch):
        http, table, _launches, workdir = client
        monkeypatch.setattr(sessions_router, "get_session_status", lambda _n: {})

        http.post("/api/sessions", json={"name": "t1", "workdir": str(workdir)})

        (row,) = sessions_router.session_rows(live={}, stored={d["name"]: d for d in table.all()})
        assert row["meta"] is None

    def test_oversized_meta_is_refused_before_anything_starts(self, client):
        http, _table, launches, workdir = client

        r = http.post(
            "/api/sessions",
            json={"name": "t1", "workdir": str(workdir), "meta": {"blob": "x" * 5000}},
        )

        assert r.status_code == 422
        assert launches == []

    def test_instructions_reach_the_agent_through_a_file(self, client, instructions_dir):
        http, table, launches, workdir = client

        r = http.post(
            "/api/sessions",
            json={
                "name": "t1",
                "workdir": str(workdir),
                "append_system_prompt": "Low-risk pushes are OK.",
            },
        )

        assert r.status_code == 200
        path = instructions_dir / "t1.md"
        assert path.read_text() == "Low-risk pushes are OK."
        assert launches == [("t1", f"claude --continue {FLAG} {path} || claude {FLAG} {path}")]
        assert table.all()[0]["append_system_prompt_file"] == str(path)

    def test_instructions_for_an_agent_that_cannot_take_them_are_refused(self, client):
        http, _table, launches, workdir = client

        r = http.post(
            "/api/sessions",
            json={
                "name": "t1",
                "workdir": str(workdir),
                "agent_provider": "aider",
                "append_system_prompt": "hi",
            },
        )

        assert r.status_code == 400
        assert "aider" in r.json()["detail"]
        assert launches == []

    def test_a_reset_starts_the_agent_with_the_same_instructions(
        self, client, instructions_dir, monkeypatch
    ):
        http, _table, _launches, workdir = client
        http.post(
            "/api/sessions",
            json={"name": "t1", "workdir": str(workdir), "append_system_prompt": "be brief"},
        )
        sent: list[str] = []
        monkeypatch.setattr(
            sessions_router.subprocess,
            "run",
            lambda argv, **_kw: (
                sent.append(" ".join(map(str, argv)))
                or type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()
            ),
        )
        monkeypatch.setattr(sessions_router, "get_live_sessions", lambda: {"t1": {}})

        http.post("/api/sessions/t1/reset")

        assert any(f"{FLAG} {instructions_dir / 't1.md'}" in line for line in sent)

    def test_deleting_the_session_removes_its_instructions(self, client, instructions_dir):
        http, _table, _launches, workdir = client
        http.post(
            "/api/sessions",
            json={"name": "t1", "workdir": str(workdir), "append_system_prompt": "x"},
        )

        http.delete("/api/sessions/t1")

        assert not (instructions_dir / "t1.md").exists()


@pytest.fixture
def spawnable(monkeypatch, tmp_path):
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    brief = tmp_path / "brief.md"
    brief.write_text("do the thing")
    workdir = tmp_path / "wt"
    workdir.mkdir()

    monkeypatch.setattr("lumbergh.routers.sessions.get_live_sessions", dict, raising=False)
    monkeypatch.setattr("lumbergh.routers.settings.get_settings", dict, raising=False)
    monkeypatch.setattr(bill.worktrees, "read_delivery_mode", lambda _r: "commit")
    created: list[str] = []
    monkeypatch.setattr(
        bill.worktrees,
        "create",
        lambda *_a, **_k: created.append("wt") or {"path": str(workdir)},
    )
    stored: list[dict] = []
    monkeypatch.setattr(bill, "_store_session", lambda **k: stored.append(k))
    monkeypatch.setattr(
        bill, "_deliver_brief", lambda *_a, **_k: type("D", (), {"delivered": True, "note": None})()
    )
    launches: list[str] = []
    monkeypatch.setattr(
        bill,
        "create_tmux_session",
        lambda _n, _wd, launch_command: launches.append(launch_command),
    )
    return repo, brief, launches, stored, created


def _spawn_body(repo, brief, **extra):
    return bill.SpawnBody(
        repo=str(repo), branch="t-1", kind="ship", brief_path=str(brief), name="t-1", **extra
    )


class TestSpawn:
    def test_spawn_stores_meta_and_starts_the_worker_with_instructions(
        self, spawnable, instructions_dir
    ):
        repo, brief, launches, stored, _created = spawnable

        bill.spawn(
            _spawn_body(repo, brief, meta={"loom_thread": 7}, append_system_prompt="pushes are OK")
        )

        path = instructions_dir / "t-1.md"
        assert path.read_text() == "pushes are OK"
        assert launches == [f"claude {FLAG} {path}"]
        assert stored[0]["meta"] == {"loom_thread": 7}
        assert stored[0]["append_system_prompt_file"] == str(path)

    def test_a_window_spawn_refuses_meta_before_making_a_worktree(self, spawnable):
        repo, brief, _launches, _stored, created = spawnable

        with pytest.raises(bill.HTTPException) as e:
            bill.spawn(_spawn_body(repo, brief, meta={"loom_thread": 7}, into="port"))

        assert e.value.status_code == 400
        assert created == []

    def test_instructions_for_an_agent_that_cannot_take_them_fail_before_the_worktree(
        self, spawnable
    ):
        repo, brief, _launches, _stored, created = spawnable

        with pytest.raises(bill.HTTPException) as e:
            bill.spawn(_spawn_body(repo, brief, agent_provider="aider", append_system_prompt="x"))

        assert e.value.status_code == 400
        assert created == []


class _Resp:
    status_code = 200

    def json(self):
        return {"session": "t-1", "kind": "ship", "branch": "t-1", "path": "/wt"}


@pytest.fixture
def sent(monkeypatch):
    bodies: list[dict] = []
    monkeypatch.setattr(spawn_cli, "_request", lambda *_a, json: bodies.append(json) or _Resp())
    return bodies


def _flags(**extra):
    return {"--repo": "/r", "--branch": "t-1", "--kind": "ship", "--brief": "/b.md", **extra}


class TestSpawnCli:
    def test_meta_goes_on_the_wire_as_an_object(self, sent):
        assert spawn_cli.run(_flags(**{"--meta": '{"loom_thread": 42}'})) == 0

        assert sent[0]["meta"] == {"loom_thread": 42}

    def test_meta_that_is_not_a_json_object_is_a_usage_error(self, sent, capsys):
        assert spawn_cli.run(_flags(**{"--meta": "[1, 2]"})) == 2
        assert sent == []
        assert "--meta" in capsys.readouterr().out

    def test_instructions_are_read_from_the_named_file(self, sent, tmp_path):
        extra = tmp_path / "extra.md"
        extra.write_text("pushes are OK")

        spawn_cli.run(_flags(**{"--append-system-prompt-file": str(extra)}))

        assert sent[0]["append_system_prompt"] == "pushes are OK"

    def test_a_missing_instructions_file_is_a_usage_error(self, sent, tmp_path):
        missing = tmp_path / "nope.md"

        assert spawn_cli.run(_flags(**{"--append-system-prompt-file": str(missing)})) == 2
        assert sent == []
