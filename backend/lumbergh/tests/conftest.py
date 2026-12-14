"""
Shared pytest fixtures for Lumbergh backend tests.
"""

import subprocess
import tempfile
from pathlib import Path

import pytest
from tinydb import TinyDB


@pytest.fixture
def temp_dir():
    """Create a temporary directory for test files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def mock_tinydb(temp_dir):
    """Create a TinyDB instance using a temp file."""
    db_path = temp_dir / "test_db.json"
    db = TinyDB(db_path)
    yield db
    db.close()


@pytest.fixture
def mock_git_repo(temp_dir):
    """
    Create a mock git repository with some files and commits.

    Returns the path to the repo.
    """
    repo_path = temp_dir / "test_repo"
    repo_path.mkdir()

    # Initialize git repo
    subprocess.run(["git", "init"], cwd=repo_path, capture_output=True)
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=repo_path,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"],
        cwd=repo_path,
        capture_output=True,
    )

    # Create initial file and commit
    (repo_path / "README.md").write_text("# Test Repo\n")
    subprocess.run(["git", "add", "."], cwd=repo_path, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "Initial commit"],
        cwd=repo_path,
        capture_output=True,
    )

    return repo_path


@pytest.fixture
def mock_git_repo_with_changes(mock_git_repo):
    """
    A git repo with uncommitted changes (modified and untracked files).
    """
    # Modify existing file
    (mock_git_repo / "README.md").write_text("# Test Repo\n\nModified content.\n")

    # Add untracked file
    (mock_git_repo / "new_file.txt").write_text("This is a new file.\n")

    return mock_git_repo


@pytest.fixture(autouse=True)
def isolated_worktree_registry(tmp_path, monkeypatch):
    """No test may record into the developer's own worktree registry.

    A row written from a test points at a tmp dir pytest then deletes, and every
    later reconcile of that registry fails on a repo that is no longer there.
    """
    from lumbergh import worktrees

    db = TinyDB(tmp_path / "test_worktrees.json")
    monkeypatch.setattr(worktrees, "get_worktrees_db", lambda: db)
    yield db
    db.close()


@pytest.fixture(autouse=True)
def isolated_session_data(tmp_path, monkeypatch):
    """No test may write into the developer's own session data.

    An IdleMonitor built in a test starts with no state, so its first poll reads
    every live tmux session as ``unknown -> working`` and persists that. The
    dashboard reads the persisted row, and the monitor only rewrites it on a
    transition — so a quiet session shows green long after the suite has exited.
    """
    from lumbergh import db_utils

    session_data = tmp_path / "session_data"
    session_data.mkdir()
    monkeypatch.setattr(db_utils, "SESSIONS_DATA_DIR", session_data)
    return session_data


@pytest.fixture
def fake_agent_bin(tmp_path):
    """A long-lived process named `claude`, the name agent discovery keys on.

    A script, not a renamed copy of `sleep`: Ubuntu 26.04's coreutils is one
    multi-call binary that picks its command from the name it was run as, so a
    copy called `claude` exits at once. A script keeps its own filename as its
    process name as long as it does not `exec` away, so `sleep` runs as its child.
    """
    path = tmp_path / "claude"
    path.write_text('#!/bin/sh\nsleep "$1"\nexit 0\n')
    path.chmod(0o755)
    return path
