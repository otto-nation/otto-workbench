"""ConflictOrientation.MERGE against a real temp-repo merge conflict."""

import sys
from pathlib import Path

from conftest import commit_all, git_in, git_out, init_repo

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import git.client  # noqa: E402
import rebase.conflicts  # noqa: E402
import rebase.replay_audit  # noqa: E402
from rebase.types import ConflictOrientation, DeleteSide  # noqa: E402


def _write(repo: Path, name: str, body: str) -> None:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)


def _paused_merge(tmp_path, *, feat: str, main: str, base: str = "base\n",
                  name: str = "file.txt") -> Path:
    """On feat, merging main, paused with a content conflict in *name*."""
    repo = init_repo(tmp_path / "repo")
    _write(repo, name, base)
    commit_all(repo, "base")
    git_in(repo, "checkout", "-b", "feat")
    _write(repo, name, feat)
    commit_all(repo, "feat")
    git_in(repo, "checkout", "main")
    _write(repo, name, main)
    commit_all(repo, "main2")
    git_in(repo, "checkout", "feat")
    r = git.client.run("merge", "--no-edit", "main", cwd=str(repo))
    assert not r.ok
    return repo


def _paused_merge_delete(tmp_path, *, feature_deletes: bool) -> Path:
    """On feat, merging main, paused on a modify/delete of file.txt."""
    repo = init_repo(tmp_path / "repo")
    _write(repo, "file.txt", "base\n")
    commit_all(repo, "base")
    git_in(repo, "checkout", "-b", "feat")
    if feature_deletes:
        git_in(repo, "rm", "file.txt")
    else:
        _write(repo, "file.txt", "feature\n")
    commit_all(repo, "feat")
    git_in(repo, "checkout", "main")
    if feature_deletes:
        _write(repo, "file.txt", "main\n")
    else:
        git_in(repo, "rm", "file.txt")
    commit_all(repo, "main2")
    git_in(repo, "checkout", "feat")
    r = git.client.run("merge", "--no-edit", "main", cwd=str(repo))
    assert not r.ok
    return repo


class TestStageTextsMerge:
    def test_target_is_incoming_base_and_replayed_is_feature(self, tmp_path):
        repo = _paused_merge(tmp_path, feat="feature\n", main="main\n")
        stages = rebase.conflicts.stage_texts(
            "file.txt", str(repo), orientation=ConflictOrientation.MERGE,
        )
        assert stages.base == "base\n"
        assert stages.target == "main\n"
        assert stages.replayed == "feature\n"


class TestGetCommitDiffMerge:
    def test_three_dot_diff_is_the_feature_branch_intent(self, tmp_path):
        repo = _paused_merge(tmp_path, feat="feature\n", main="main\n")
        diff = rebase.conflicts.get_commit_diff(
            "file.txt", str(repo), orientation=ConflictOrientation.MERGE,
        )
        assert diff is not None
        assert "+feature" in diff
        assert "-base" in diff


class TestDetectDeleteConflictMerge:
    def test_incoming_base_deleted_is_ours_deleted(self, tmp_path):
        repo = _paused_merge_delete(tmp_path, feature_deletes=False)
        side = rebase.conflicts.detect_delete_conflict(
            "file.txt", str(repo), orientation=ConflictOrientation.MERGE,
        )
        assert side is DeleteSide.OURS_DELETED

    def test_feature_deleted_is_theirs_deleted(self, tmp_path):
        repo = _paused_merge_delete(tmp_path, feature_deletes=True)
        side = rebase.conflicts.detect_delete_conflict(
            "file.txt", str(repo), orientation=ConflictOrientation.MERGE,
        )
        assert side is DeleteSide.THEIRS_DELETED


class TestAcceptFeatureAndStageMerge:
    def test_stages_the_feature_side(self, tmp_path):
        repo = _paused_merge(tmp_path, feat="feature\n", main="main\n")
        ok = rebase.conflicts.accept_feature_and_stage(
            "file.txt", str(repo), orientation=ConflictOrientation.MERGE,
        )
        assert ok is True
        assert (repo / "file.txt").read_text() == "feature\n"
        staged = git_out(repo, "show", ":file.txt")
        assert staged == "feature\n"

    def test_audit_paths_uses_merge_head_as_target(self, tmp_path):
        repo = _paused_merge(tmp_path, feat="feature\n", main="main\n")
        assert rebase.conflicts.accept_feature_and_stage(
            "file.txt", str(repo), orientation=ConflictOrientation.MERGE,
        )
        merge_base = git.client.out("merge-base", "HEAD", "MERGE_HEAD", cwd=str(repo))
        files = rebase.replay_audit.audit_paths(
            str(repo), ["file.txt"], base=merge_base, target="MERGE_HEAD",
            replayed="HEAD", resolved="",
        )
        assert len(files) == 1
        assert files[0].path == "file.txt"
