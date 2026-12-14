"""`lb spawn` — one call for worktree + worker + brief delivery."""

import json
from pathlib import Path

from lumbergh.agent_cli.main import _COMMAND_HELP, _emit, _err, _request
from lumbergh.agent_cli.toon import render_object
from lumbergh.bill import TASK_KINDS

_HELP = _COMMAND_HELP["spawn"]


def _absolute(path: str) -> str:
    """A path the server can open regardless of its own cwd.

    The caller's relative path is relative to the *caller's* cwd — Bill's home, for
    the invocation ``AGENTS.md`` documents — so it has to be resolved here, before it
    goes on the wire. ``resolve`` is safe on a path that doesn't exist yet; whether
    the brief is really there is the server's call to make and report.
    """
    return str(Path(path).expanduser().resolve())


def _meta(raw: str | None) -> dict | None:
    if raw is None:
        return None
    try:
        meta = json.loads(raw)
    except ValueError:
        meta = None
    if not isinstance(meta, dict):
        raise ValueError("--meta takes a JSON object, e.g. --meta '{\"loom_thread\": 42}'")
    return meta


def _instructions(path: str | None) -> str | None:
    """Read here, not on the server: the file is the caller's, on the caller's disk."""
    if path is None:
        return None
    try:
        return Path(path).expanduser().read_text()
    except OSError as e:
        raise ValueError(f"--append-system-prompt-file: cannot read {path} ({e.strerror})")


def run(flags: dict) -> int:
    missing = [f for f in ("--repo", "--branch", "--kind", "--brief") if not flags.get(f)]
    if missing:
        return _err(f"{', '.join(missing)} required", _HELP, 2)
    if flags["--kind"] not in TASK_KINDS:
        return _err(f"unknown kind `{flags['--kind']}`", "--kind must be ship or scout", 2)

    try:
        meta = _meta(flags.get("--meta"))
        instructions = _instructions(flags.get("--append-system-prompt-file"))
    except ValueError as e:
        return _err(str(e), _HELP, 2)

    body = {
        "repo": flags["--repo"],
        "branch": flags["--branch"],
        "kind": flags["--kind"],
        "brief_path": _absolute(flags["--brief"]),
        "name": flags.get("--name"),
        "create_branch": "--new" in flags,
        "base_branch": flags.get("--base"),
        "agent_provider": flags.get("--agent"),
        "task_intent": flags.get("--intent"),
        "into": flags.get("--into"),
        "run": flags.get("--run"),
        "delivery": flags.get("--delivery"),
        "meta": meta,
        "append_system_prompt": instructions,
    }
    resp = _request("POST", "/api/bill/spawn", json=body)
    if resp.status_code >= 400:
        d = resp.json().get("detail", {})
        return _err(
            f"{d.get('stage', 'spawn')}: {d.get('error', 'spawn failed')}", d.get("help"), 1
        )
    d = resp.json()
    fields = [
        ("session", d["session"]),
        ("kind", d["kind"]),
        ("branch", d["branch"]),
        ("path", d["path"]),
    ]
    # What it branched from, always — a worker started on a stale base is otherwise
    # indistinguishable from a healthy one until its work turns out to be wrong.
    if base := _base_line(d):
        fields.append(("base", base))
    if d.get("base_note"):
        fields.append(("base_note", d["base_note"]))
    _emit(render_object(fields))
    return 0


def _base_line(d: dict) -> str:
    ref, sha = d.get("base_ref"), d.get("base_sha")
    short = sha[:8] if sha else ""
    return " ".join(part for part in (ref, short) if part)
