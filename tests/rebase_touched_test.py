"""Tests for rebase.touched: later commits vs recorded one-sided/stale files."""

import sys
from pathlib import Path

from conftest import commit_all, git_out, init_repo

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import rebase.touched  # noqa: E402


def test_touches_requires_every_file(tmp_path, monkeypatch):
    repo = init_repo(tmp_path)
    (repo / "a.py").write_text("a\n")
    (repo / "b.py").write_text("b\n")
    commit_all(repo, "base")
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2099-01-01T00:00:00+00:00")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2099-01-01T00:00:00+00:00")
    (repo / "a.py").write_text("a2\n")
    commit_all(repo, "touch a")
    wt = str(repo)
    head = git_out(repo, "rev-parse", "HEAD").strip()
    assert rebase.touched.touches(wt, ["a.py"], head, since="2028-01-01")
    assert not rebase.touched.touches(wt, ["a.py", "b.py"], head, since="2028-01-01")


def test_remaining_drops_only_files_a_later_commit_changed(tmp_path, monkeypatch):
    repo = init_repo(tmp_path)
    (repo / "kept.py").write_text("k\n")
    (repo / "fixed.py").write_text("f\n")
    commit_all(repo, "base")
    head0 = git_out(repo, "rev-parse", "HEAD").strip()
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2099-01-01T00:00:00+00:00")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2099-01-01T00:00:00+00:00")
    (repo / "fixed.py").write_text("fixed\n")
    commit_all(repo, "fix")
    head = git_out(repo, "rev-parse", "HEAD").strip()
    wt = str(repo)
    files = ["kept.py", "fixed.py"]
    recorded = "2028-01-01T00:00:00+00:00"
    assert rebase.touched.remaining(wt, files, head0, created_at=recorded) == files
    assert rebase.touched.remaining(wt, files, head, created_at=recorded) == ["kept.py"]
    assert rebase.touched.stale_resolved(wt, files, head, created_at=recorded) is False
    assert rebase.touched.stale_resolved(
        wt, ["fixed.py"], head, created_at=recorded,
    ) is True


def test_later_changed_since_excludes_the_created_at_second(tmp_path, monkeypatch):
    repo = init_repo(tmp_path)
    created_at = "2099-01-01T00:00:00+00:00"
    monkeypatch.setenv("GIT_AUTHOR_DATE", created_at)
    monkeypatch.setenv("GIT_COMMITTER_DATE", created_at)
    (repo / "kept.py").write_text("k0\n")
    (repo / "fixed.py").write_text("f0\n")
    commit_all(repo, "same-second rebase")
    monkeypatch.setenv("GIT_AUTHOR_DATE", "2099-01-01T00:00:01+00:00")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2099-01-01T00:00:01+00:00")
    (repo / "fixed.py").write_text("fixed\n")
    commit_all(repo, "fix one")
    head = git_out(repo, "rev-parse", "HEAD").strip()
    wt = str(repo)
    files = ["kept.py", "fixed.py"]
    assert rebase.touched.remaining(
        wt, files, head, created_at=created_at,
    ) == ["kept.py"]


def test_stale_resolved_via_rebase_head_range(tmp_path):
    repo = init_repo(tmp_path)
    (repo / "a.pb.go").write_text("old\n")
    commit_all(repo, "base")
    rebase_head = git_out(repo, "rev-parse", "HEAD").strip()
    (repo / "other.txt").write_text("x\n")
    commit_all(repo, "unrelated")
    unrelated = git_out(repo, "rev-parse", "HEAD").strip()
    (repo / "a.pb.go").write_text("new\n")
    commit_all(repo, "regen")
    after = git_out(repo, "rev-parse", "HEAD").strip()
    wt = str(repo)
    files = ["a.pb.go"]
    assert rebase.touched.stale_resolved(
        wt, files, unrelated, rebase_head=rebase_head,
    ) is False
    assert rebase.touched.stale_resolved(
        wt, files, after, rebase_head=rebase_head,
    ) is True
    assert rebase.touched.stale_resolved(
        wt, files, rebase_head, rebase_head=rebase_head,
    ) is False
