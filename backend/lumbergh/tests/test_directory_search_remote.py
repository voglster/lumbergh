"""Directory search names each checkout's origin, and can find a repo by it.

Folder names don't follow repo names (gravitate-energy/bb_tools lives in ~/src/work/tools),
so an outside dispatcher looking for a repo's checkout has to ask by remote, not by name.
"""

import subprocess

import pytest
from fastapi.testclient import TestClient

from lumbergh.main import app
from lumbergh.routers import sessions as sessions_router
from lumbergh.routers import settings as settings_router


def _checkout(root, rel, origin=None, *, config_extra=""):
    repo = root / rel
    (repo / ".git").mkdir(parents=True)
    config = "[core]\n\tbare = false\n"
    if origin:
        config += (
            f'[remote "origin"]\n\turl = {origin}\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n'
        )
    (repo / ".git" / "config").write_text(config + config_extra)
    return repo


@pytest.fixture
def src(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_router, "get_settings", lambda: {"repoSearchDir": str(tmp_path)})
    return tmp_path


@pytest.fixture
def client():
    return TestClient(app)


class TestRemoteSlug:
    @pytest.mark.parametrize(
        "url",
        [
            "git@github.com:gravitate-energy/bb_tools.git",
            "git@github.com:gravitate-energy/bb_tools",
            "https://github.com/gravitate-energy/bb_tools.git",
            "https://github.com/Gravitate-Energy/BB_Tools",
            "https://github.com/gravitate-energy/bb_tools/",
            "ssh://git@github.com/gravitate-energy/bb_tools.git",
            "https://user:token@github.com/gravitate-energy/bb_tools.git",
        ],
    )
    def test_every_form_reduces_to_owner_and_repo(self, url):
        assert sessions_router.remote_slug(url) == "gravitate-energy/bb_tools"

    def test_a_remote_with_no_owner_has_no_slug(self):
        assert sessions_router.remote_slug("solo.git") is None


class TestSearch:
    def test_each_entry_names_its_origin(self, src, client):
        _checkout(src, "work/tools", "git@github.com:gravitate-energy/bb_tools.git")
        _checkout(src, "personal/scratchy")

        r = client.get("/api/directories/search").json()

        assert r["directories"] == [
            {"path": str(src / "personal/scratchy"), "name": "scratchy", "remote": None},
            {
                "path": str(src / "work/tools"),
                "name": "tools",
                "remote": "git@github.com:gravitate-energy/bb_tools.git",
            },
        ]

    def test_a_real_git_remote_is_read(self, src, client):
        repo = src / "real"
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(
            ["git", "remote", "add", "origin", "https://github.com/o/real.git"],
            cwd=repo,
            check=True,
        )

        (entry,) = client.get("/api/directories/search").json()["directories"]

        assert entry["remote"] == "https://github.com/o/real.git"

    def test_only_origin_counts(self, src, client):
        _checkout(
            src,
            "fork",
            config_extra='[remote "upstream"]\n\turl = git@github.com:o/r.git\n',
        )

        (entry,) = client.get("/api/directories/search").json()["directories"]

        assert entry["remote"] is None

    def test_a_config_git_cannot_parse_is_no_remote_not_an_error(self, src, client):
        repo = _checkout(src, "broken")
        (repo / ".git" / "config").write_text('[remote "origin"\n\turl = ???\n')

        r = client.get("/api/directories/search")

        assert r.status_code == 200
        assert r.json()["directories"][0]["remote"] is None

    def test_remote_filter_finds_every_checkout_whatever_the_folder_is_called(self, src, client):
        _checkout(src, "work/tools", "git@github.com:gravitate-energy/bb_tools.git")
        _checkout(src, "personal/bb-copy", "https://github.com/Gravitate-Energy/BB_Tools")
        _checkout(src, "work/other", "git@github.com:gravitate-energy/other.git")

        r = client.get("/api/directories/search", params={"remote": "gravitate-energy/bb_tools"})

        assert sorted(d["path"] for d in r.json()["directories"]) == [
            str(src / "personal/bb-copy"),
            str(src / "work/tools"),
        ]

    def test_remote_filter_accepts_a_full_url_too(self, src, client):
        _checkout(src, "work/tools", "git@github.com:gravitate-energy/bb_tools.git")

        r = client.get(
            "/api/directories/search",
            params={"remote": "https://github.com/gravitate-energy/bb_tools.git"},
        )

        assert len(r.json()["directories"]) == 1

    def test_remote_filter_is_not_capped_at_twenty(self, src, client):
        for i in range(25):
            _checkout(src, f"copies/c{i:02}", "git@github.com:o/r.git")

        r = client.get("/api/directories/search", params={"remote": "o/r"})

        assert len(r.json()["directories"]) == 25

    def test_the_name_search_keeps_its_cap(self, src, client):
        for i in range(25):
            _checkout(src, f"copies/c{i:02}", "git@github.com:o/r.git")

        assert len(client.get("/api/directories/search").json()["directories"]) == 20

    def test_a_worktree_is_not_listed(self, src, client):
        _checkout(src, "repo", "git@github.com:o/r.git")
        worktree = src / "repo-worktrees" / "feat"
        worktree.mkdir(parents=True)
        (worktree / ".git").write_text("gitdir: ../../repo/.git/worktrees/feat\n")

        r = client.get("/api/directories/search", params={"remote": "o/r"})

        assert [d["path"] for d in r.json()["directories"]] == [str(src / "repo")]
