import pytest

from lumbergh.agent_cli import close as close_cli
from lumbergh.agent_cli.main import main


class _Resp:
    def __init__(self, payload, status=200):
        self._p = payload
        self.status_code = status

    def json(self):
        return self._p


def test_close_needs_a_name(capsys):
    assert close_cli.run_close([]) == 2
    assert "lb close" in capsys.readouterr().out


def test_close_deletes_each_named_session(monkeypatch, capsys):
    calls = []

    def fake_request(method, path, **_kw):
        calls.append((method, path))
        return _Resp({"session": path.rsplit("/", 1)[-1], "killed": True, "worktree": None})

    monkeypatch.setattr(close_cli, "_request", fake_request)

    assert close_cli.run_close(["a", "b"]) == 0
    assert calls == [("DELETE", "/api/agent/sessions/a"), ("DELETE", "/api/agent/sessions/b")]
    out = capsys.readouterr().out
    assert "a" in out
    assert "b" in out


def test_close_reports_an_unknown_name_and_keeps_going(monkeypatch, capsys):
    def fake_request(_method, path, **_kw):
        if path.endswith("/nope"):
            return _Resp({"detail": {"error": 'no session named "nope"', "sessions": ["a"]}}, 404)
        return _Resp({"session": "a", "killed": False, "worktree": None})

    monkeypatch.setattr(close_cli, "_request", fake_request)

    assert close_cli.run_close(["nope", "a"]) == 1
    out = capsys.readouterr().out
    assert 'no session named "nope"' in out
    assert "closed[1]" in out


def test_close_names_a_worktree_it_left_on_disk(monkeypatch, capsys):
    monkeypatch.setattr(
        close_cli,
        "_request",
        lambda *_a, **_k: _Resp({"session": "w", "killed": True, "worktree": "/r-worktrees/w"}),
    )

    close_cli.run_close(["w"])

    assert "lb worktree reap /r-worktrees/w" in capsys.readouterr().out


def test_prune_without_yes_is_a_dry_run(monkeypatch, capsys):
    sent = {}

    def fake_request(_method, _path, **kw):
        sent.update(kw["json"])
        return _Resp({"dry_run": True, "sessions": [{"session": "old", "workdir": "/o"}]})

    monkeypatch.setattr(close_cli, "_request", fake_request)

    assert close_cli.run_prune({}) == 0
    assert sent == {"dry_run": True}
    out = capsys.readouterr().out
    assert "old" in out
    assert "--yes" in out


def test_prune_with_yes_removes(monkeypatch):
    sent = {}

    def fake_request(_method, _path, **kw):
        sent.update(kw["json"])
        return _Resp({"dry_run": False, "sessions": []})

    monkeypatch.setattr(close_cli, "_request", fake_request)

    assert close_cli.run_prune({"--yes": True}) == 0
    assert sent == {"dry_run": False}


def test_close_and_prune_are_wired_into_lb(monkeypatch):
    seen = []
    monkeypatch.setattr(close_cli, "run_close", lambda names: seen.append(names) or 0)
    monkeypatch.setattr(close_cli, "run_prune", lambda flags: seen.append(flags) or 0)

    assert main(["close", "a", "b"]) == 0
    assert main(["prune", "--yes"]) == 0
    assert seen == [["a", "b"], {"--yes": True}]


def test_meta_patches_the_named_session(monkeypatch, capsys):
    calls = []

    def fake_request(method, path, **kw):
        calls.append((method, path, kw["json"]))
        return _Resp({"session": "aio", "meta": {"loom_thread": 42}})

    monkeypatch.setattr(close_cli, "_request", fake_request)

    assert main(["meta", "aio", '{"loom_thread": 42}']) == 0
    assert calls == [
        ("PATCH", "/api/agent/sessions/aio/meta", {"meta": {"loom_thread": 42}, "replace": False})
    ]
    assert '"loom_thread": 42' in capsys.readouterr().out


def test_meta_replace_is_passed_through(monkeypatch):
    calls = []
    monkeypatch.setattr(
        close_cli,
        "_request",
        lambda _m, _p, **kw: calls.append(kw["json"]) or _Resp({"meta": {}}),
    )

    main(["meta", "aio", "{}", "--replace"])

    assert calls[0]["replace"] is True


def test_meta_that_is_not_an_object_is_a_usage_error(monkeypatch):
    monkeypatch.setattr(close_cli, "_request", lambda *_a, **_k: pytest.fail("sent"))

    assert main(["meta", "aio", "42"]) == 2
