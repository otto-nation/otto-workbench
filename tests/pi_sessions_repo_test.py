"""pi_sessions.repo: a session's repository, whatever worktree it ran in."""

import subprocess

import pi_sessions.repo

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]


def _container(tmp_path):
    """A bare-repo container: `<tmp>/app/.git` bare, with `main` and `feat` worktrees beside it."""
    container = tmp_path / "app"
    container.mkdir()
    seed = tmp_path / "seed"
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(seed)], check=True)
    subprocess.run([*GIT, "-C", str(seed), "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    subprocess.run([*GIT, "clone", "-q", "--bare", str(seed), str(container / ".git")], check=True)
    for name in ("main", "feat"):
        subprocess.run([*GIT, "-C", str(container / ".git"), "worktree", "add", "-q", "-b", f"b-{name}",
                        str(container / name)], check=True)
    return container


def test_every_worktree_of_a_bare_container_answers_the_container(tmp_path):
    container = _container(tmp_path)
    assert pi_sessions.repo.repo_of(str(container / "main")) == str(container)
    assert pi_sessions.repo.repo_of(str(container / "feat")) == str(container)


def test_a_subdirectory_of_a_worktree_answers_the_container(tmp_path):
    container = _container(tmp_path)
    sub = container / "feat" / "deep"
    sub.mkdir()
    assert pi_sessions.repo.repo_of(str(sub)) == str(container)


def test_a_removed_worktree_answers_the_container_through_its_parent(tmp_path):
    container = _container(tmp_path)
    assert pi_sessions.repo.repo_of(str(container / "gone-worktree")) == str(container)


def test_an_ordinary_clone_answers_its_own_directory(tmp_path):
    clone = tmp_path / "clone"
    subprocess.run([*GIT, "init", "-q", str(clone)], check=True)
    assert pi_sessions.repo.repo_of(str(clone)) == str(clone)


def test_a_path_outside_any_repository_is_returned_unchanged(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert pi_sessions.repo.repo_of(str(plain)) == str(plain)


def test_an_empty_path_is_returned_unchanged():
    assert pi_sessions.repo.repo_of("") == ""
