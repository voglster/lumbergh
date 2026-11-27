import subprocess
import uuid

import pytest
from fastapi.testclient import TestClient

from lumbergh.routers import sessions


@pytest.fixture
def graph_of(monkeypatch):
    from lumbergh.main import app

    client = TestClient(app)

    def fetch(workdir):
        monkeypatch.setattr(sessions, "get_session_workdir", lambda _name: workdir)
        return client.get(f"/api/sessions/graph-{uuid.uuid4().hex[:8]}/git/graph")

    return fetch


def test_a_folder_outside_git_is_reported_not_crashed(graph_of, tmp_path):
    response = graph_of(tmp_path)

    assert response.status_code == 200
    assert response.json()["notARepo"] is True
    assert response.json()["commits"] == []


def test_a_repo_with_no_commits_yet_is_an_empty_graph(graph_of, tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)

    response = graph_of(tmp_path)

    assert response.status_code == 200
    assert response.json()["commits"] == []
    assert response.json()["notARepo"] is False


def test_a_bare_repo_still_draws_its_history(graph_of, mock_git_repo, tmp_path):
    bare = tmp_path / "bare.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(mock_git_repo), str(bare)], check=True)

    response = graph_of(bare)

    assert response.status_code == 200
    assert len(response.json()["commits"]) >= 1


def test_an_unchanged_empty_graph_answers_unchanged(graph_of, tmp_path):
    first = graph_of(tmp_path).json()
    from lumbergh.main import app

    again = TestClient(app).get("/api/sessions/x/git/graph", params={"since": first["version"]})

    assert again.json() == {"version": first["version"], "unchanged": True}
