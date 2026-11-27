"""`lb close` and `lb prune` — take sessions off the dashboard."""

from lumbergh.agent_cli.main import _COMMAND_HELP, _emit, _err, _request
from lumbergh.agent_cli.toon import render_collection


def run_close(names: list[str]) -> int:
    if not names:
        return _err("name at least one session to close", _COMMAND_HELP["close"], 2)

    closed: list[dict] = []
    failed = False
    for name in names:
        resp = _request("DELETE", f"/api/agent/sessions/{name}")
        if resp.status_code >= 400:
            failed = True
            detail = resp.json().get("detail", {})
            error = detail.get("error") if isinstance(detail, dict) else str(detail)
            _emit(f"error: {error or f'could not close {name}'}")
            continue
        closed.append(resp.json())

    if closed:
        rows = [
            {
                "session": c["session"],
                "tmux": "killed" if c["killed"] else "already gone",
            }
            for c in closed
        ]
        _emit(render_collection("closed", rows, ["session", "tmux"]))
    for c in closed:
        if c.get("worktree"):
            _emit(
                f"worktree kept: {c['worktree']} — "
                f"`lb worktree reap {c['worktree']}` removes it once its work is landed"
            )
    if failed:
        _emit("help: run `lb prune` to list dashboard records whose tmux is gone")
    return 1 if failed else 0


def run_prune(flags: dict) -> int:
    dry_run = "--yes" not in flags
    resp = _request("POST", "/api/agent/sessions/prune", json={"dry_run": dry_run})
    if resp.status_code >= 400:
        return _err("prune failed", _COMMAND_HELP["prune"], 1)

    rows = resp.json()["sessions"]
    if not rows:
        _emit("prune: no dashboard records without a live tmux session")
        return 0
    label = "would_remove" if dry_run else "removed"
    _emit(render_collection(label, rows, ["session", "workdir"]))
    if dry_run:
        _emit(
            "dry run: nothing removed. These are the dashboard's Inactive Sessions, which can "
            "be restarted. Run `lb prune --yes` to remove them all, or "
            "`lb close <name> …` to remove only some"
        )
    return 0
