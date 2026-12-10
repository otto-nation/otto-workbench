"""Tests for `workspace.origin.repo_target`: which origins are GitHub, decided without the network."""

import sys
from pathlib import Path

import pytest
from workspace_support import git as run_git

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import git.remote_url  # noqa: E402
import workspace.origin  # noqa: E402


def target(tmp_path: Path, url: str | None) -> workspace.origin.RepoTarget:
    run_git("init", "-q", cwd=tmp_path)
    if url is not None:
        run_git("config", "remote.origin.url", url, cwd=tmp_path)
    return workspace.origin.repo_target(tmp_path)


@pytest.fixture
def aliases(monkeypatch) -> dict[str, str]:
    """What `ssh -G` says each alias connects to; an alias not listed resolves to nothing."""
    table: dict[str, str] = {}
    monkeypatch.setattr(git.remote_url, "ssh_hostname", lambda alias: table.get(alias, ""))
    return table


@pytest.mark.parametrize("url", [
    "git@github.com:acme/widget.git",
    "git@github.com:acme/widget",
    "https://github.com/acme/widget.git",
    "https://github.com/acme/widget/",
    "ssh://git@ssh.github.com:443/acme/widget.git",
])
def test_a_github_origin_names_owner_and_repo(tmp_path, aliases, url):
    got = target(tmp_path, url)
    assert (got.ok, got.slug) == (True, "acme/widget")


@pytest.mark.parametrize("alias", ["work-gh", "work-443"])
def test_an_ssh_alias_that_resolves_to_a_github_host_is_accepted(tmp_path, aliases, alias):
    aliases.update({"work-gh": "github.com", "work-443": "ssh.github.com"})
    assert target(tmp_path, f"{alias}:acme/widget.git").slug == "acme/widget"


def test_an_ssh_alias_to_gitlab_is_skipped_and_never_read_as_github(tmp_path, aliases):
    aliases["gitbox"] = "gitlab.com"
    got = target(tmp_path, "gitbox:acme/widget.git")
    assert not got.ok and "not on github.com" in got.reason


@pytest.mark.parametrize("url", [
    "git@gitlab.com:acme/widget.git",
    "https://gitlab.com/acme/widget.git",
    "https://github.example.com/acme/widget.git",
])
def test_another_host_is_skipped(tmp_path, aliases, url):
    got = target(tmp_path, url)
    assert not got.ok and "not on github.com" in got.reason


@pytest.mark.parametrize("url", ["/some/where/widget.git", "file:///some/where/widget.git"])
def test_a_local_path_origin_is_skipped(tmp_path, aliases, url):
    got = target(tmp_path, url)
    assert not got.ok and "local path" in got.reason


def test_no_origin_is_skipped(tmp_path, aliases):
    got = target(tmp_path, None)
    assert not got.ok and got.reason == "no origin remote"


@pytest.mark.parametrize("url", ["https://github.com/widget.git", "https://github.com/a/b/c.git"])
def test_a_path_that_is_not_owner_and_repo_is_skipped(tmp_path, aliases, url):
    got = target(tmp_path, url)
    assert not got.ok and "owner/repo" in got.reason
