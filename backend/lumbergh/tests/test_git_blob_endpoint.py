import subprocess

import pytest
from fastapi.testclient import TestClient

from lumbergh.routers import sessions


@pytest.fixture
def client(mock_git_repo, monkeypatch):
    from lumbergh.main import app

    monkeypatch.setattr(sessions, "get_session_workdir", lambda _name: mock_git_repo)
    return TestClient(app)


def _commit_then_delete(repo, name: str, data: bytes) -> None:
    (repo / name).write_bytes(data)
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", f"add {name}"], cwd=repo, check=True)
    subprocess.run(["git", "rm", "-q", name], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-qm", f"drop {name}"], cwd=repo, check=True)


def test_serves_a_file_that_only_exists_in_history(client, mock_git_repo):
    _commit_then_delete(mock_git_repo, "theme.ogg", b"OggS\x00\x02sound")

    response = client.get("/api/sessions/s/git/blob", params={"ref": "HEAD~1", "path": "theme.ogg"})

    assert response.status_code == 200
    assert response.content == b"OggS\x00\x02sound"
    assert response.headers["content-type"] == "audio/ogg"


def test_missing_file_is_a_404(client):
    response = client.get("/api/sessions/s/git/blob", params={"ref": "HEAD", "path": "nope.png"})

    assert response.status_code == 404


def test_serves_byte_ranges_so_players_can_seek(client, mock_git_repo, monkeypatch, tmp_path):
    monkeypatch.setattr("lumbergh.git_utils.BLOB_CACHE_DIR", tmp_path / "blobs")
    _commit_then_delete(mock_git_repo, "theme.ogg", b"OggS\x00\x02sound")

    response = client.get(
        "/api/sessions/s/git/blob",
        params={"ref": "HEAD~1", "path": "theme.ogg"},
        headers={"Range": "bytes=0-3"},
    )

    assert response.status_code == 206
    assert response.content == b"OggS"
    assert response.headers["content-range"] == "bytes 0-3/11"
