"""Tests for plans set (ai/lib/workspace/update.py + ai/lib/cli/plans_set.py)."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
BIN = REPO_ROOT / "ai" / "bin" / "plans"

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import core.workspace_docs  # noqa: E402
import workspace.update  # noqa: E402
from core.workspace_docs import Status  # noqa: E402
from workspace.update import Edit, Outcome  # noqa: E402

GIT_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com",
}


def git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, check=True, capture_output=True)


@pytest.fixture(scope="module")
def _container(tmp_path_factory) -> Path:
    """A bare-repo container with a `main` worktree, as wt-init makes. Built once: git is slow here."""
    tmp_path = tmp_path_factory.mktemp("ws")
    seed = tmp_path / "seed"
    seed.mkdir()
    git("init", "-q", "--initial-branch=main", cwd=seed)
    (seed / "f").write_text("x")
    git("add", "-A", cwd=seed)
    git("commit", "-qm", "init", cwd=seed)
    root = (tmp_path / "proj").resolve()
    root.mkdir()
    git("clone", "-q", "--bare", str(seed), str(root / ".git"), cwd=tmp_path)
    git("worktree", "add", "-q", str(root / "main"), "main", cwd=root)
    return root


@pytest.fixture
def container(_container: Path) -> Path:
    workspace = _container / "workspace"
    shutil.rmtree(workspace, ignore_errors=True)
    (workspace / "plans").mkdir(parents=True)
    (workspace / "specs").mkdir()
    return _container


def write(container: Path, kind: str, name: str, *lines: str, body: str = "\n# T\n") -> Path:
    path = container / "workspace" / kind / name
    has_created = any(line.lstrip().startswith("created:") for line in lines)
    created = () if has_created else ("created: 2026-01-01",)
    path.write_text("\n".join(["---", *lines, *created, "---"]) + "\n" + body)
    return path


def run_cli(container: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(BIN), "set", "--repo-dir", str(container / "main"), *args],
                          capture_output=True, text=True, env=GIT_ENV)


def test_a_pr_is_added_to_the_plan_and_the_spec_naming_the_branch(container):
    plan = write(container, "plans", "p.md", "status: in-progress", "branch: feat/x", "spec: s.md")
    spec = write(container, "specs", "s.md", "status: approved", "branch: feat/x")
    other = write(container, "plans", "o.md", "status: in-progress", "branch: feat/y")
    before = other.read_text()

    updates = workspace.update.set_fields(container, "feat/x", Edit(pr=7))

    assert sorted((Path(u.path).name, u.outcome) for u in updates) == [
        ("p.md", Outcome.UPDATED), ("s.md", Outcome.UPDATED)]
    assert plan.read_text() == "---\nstatus: in-progress\nbranch: feat/x\nspec: s.md\ncreated: 2026-01-01\npr: 7\n---\n\n# T\n"
    assert spec.read_text() == "---\nstatus: approved\nbranch: feat/x\ncreated: 2026-01-01\npr: 7\n---\n\n# T\n"
    assert other.read_text() == before


def test_a_multi_branch_document_matches_each_branch_and_appends_new_prs(container):
    spec = write(container, "specs", "s.md", "status: approved", "branch: feat/a, feat/b", "pr: 7")

    updates = workspace.update.set_fields(container, "feat/b",
                                          Edit(status=Status.IN_PROGRESS, pr=9, append_pr=True))

    assert len(updates) == 1 and updates[0].outcome is Outcome.UPDATED
    assert "pr: 7, 9\n" in spec.read_text()
    assert "status: in-progress\n" in spec.read_text()


def test_set_fields_honours_append_pr_false_on_multi_branch_document(container):
    spec = write(container, "specs", "s.md", "status: approved", "branch: feat/a, feat/b", "pr: 7")

    workspace.update.set_fields(container, "feat/b", Edit(pr=9, append_pr=False))
    assert "pr: 9\n" in spec.read_text() and "pr: 7, 9\n" not in spec.read_text()

    spec.write_text("---\nstatus: approved\nbranch: feat/a, feat/b\ncreated: 2026-01-01\npr: 7\n---\n\n# T\n")
    workspace.update.set_fields(container, "feat/b", Edit(pr=9, append_pr=True))
    assert "pr: 7, 9\n" in spec.read_text()


def test_status_and_pr_replace_the_lines_in_place_and_nothing_else_moves(container):
    path = write(container, "plans", "p.md", "status: in-progress", "branch: feat/x", "pr: 7",
                 body="\n# T\n\nstatus: not frontmatter\n- [x] done\n")

    workspace.update.set_fields(container, "feat/x", Edit(status=Status.SHIPPED, pr=9))

    assert path.read_text() == ("---\nstatus: shipped\nbranch: feat/x\npr: 9\ncreated: 2026-01-01\n---\n"
                                "\n# T\n\nstatus: not frontmatter\n- [x] done\n")


def test_the_prototypes_line_survives_a_status_and_pr_update(container):
    path = write(container, "plans", "p.md", "status: in-progress", "branch: feat/x", "prototypes: loan-screen")

    workspace.update.set_fields(container, "feat/x", Edit(status=Status.SHIPPED, pr=9))

    assert path.read_text() == (
        "---\nstatus: shipped\nbranch: feat/x\nprototypes: loan-screen\ncreated: 2026-01-01\npr: 9\n---\n\n# T\n")


def test_shipped_without_a_pr_is_refused_and_the_file_is_untouched(container):
    path = write(container, "plans", "p.md", "status: in-progress", "branch: feat/x")
    before = path.read_text()

    (update,) = workspace.update.set_fields(container, "feat/x", Edit(status=Status.SHIPPED))

    assert update.outcome is Outcome.REFUSED
    assert "pr is required once status is shipped" in update.reason
    assert path.read_text() == before


def test_setting_what_is_already_there_is_unchanged_and_rewrites_nothing(container):
    path = write(container, "plans", "p.md", "status: shipped", "branch: feat/x", "pr: 7")
    os.utime(path, (1, 1))

    (update,) = workspace.update.set_fields(container, "feat/x", Edit(status=Status.SHIPPED, pr=7))

    assert update.outcome is Outcome.UNCHANGED
    assert path.stat().st_mtime == 1


@pytest.mark.parametrize("branch", ["not-created", "n/a"])
def test_a_sentinel_branch_is_refused_before_any_document_is_read(container, branch):
    path = write(container, "plans", "p.md", "status: draft", f"branch: {branch}")
    before = path.read_text()

    with pytest.raises(ValueError, match="names no branch"):
        workspace.update.set_fields(container, branch, Edit(status=Status.SHIPPED, pr=7))

    assert path.read_text() == before


def test_an_empty_edit_is_refused(container):
    with pytest.raises(ValueError, match="nothing to set"):
        workspace.update.set_fields(container, "feat/x", Edit())


def test_a_document_with_invalid_frontmatter_is_not_matched(container):
    path = write(container, "plans", "p.md", "status: nonsense", "branch: feat/x")
    before = path.read_text()

    assert workspace.update.set_fields(container, "feat/x", Edit(pr=7)) == []
    assert path.read_text() == before


def test_the_branch_is_matched_whole_not_as_a_prefix(container):
    write(container, "plans", "p.md", "status: in-progress", "branch: feat/x-more")

    assert workspace.update.set_fields(container, "feat/x", Edit(pr=7)) == []


def test_the_file_mode_and_a_leading_byte_order_mark_survive(container):
    path = write(container, "plans", "p.md", "status: in-progress", "branch: feat/x")
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    path.chmod(0o640)

    workspace.update.set_fields(container, "feat/x", Edit(pr=7))

    assert path.read_bytes().startswith(b"\xef\xbb\xbf---\nstatus: in-progress\n")
    assert stat.S_IMODE(path.stat().st_mode) == 0o640
    assert [p.name for p in path.parent.iterdir()] == ["p.md"]


def test_cli_prints_one_line_per_document_and_exits_0(container):
    path = write(container, "plans", "p.md", "status: in-progress", "branch: feat/x")

    result = run_cli(container, "--branch", "feat/x", "--pr", "7")

    assert result.returncode == 0
    assert result.stdout == f"updated  {path}\n"
    assert "pr: 7" in path.read_text()


def test_cli_says_when_no_document_names_the_branch(container):
    result = run_cli(container, "--branch", "feat/none", "--pr", "7")

    assert result.returncode == 0
    assert result.stdout == "plans set: no plan or spec names branch feat/none\n"


def test_cli_exits_1_and_names_the_refused_file(container):
    path = write(container, "plans", "p.md", "status: in-progress", "branch: feat/x")

    result = run_cli(container, "--branch", "feat/x", "--status", "shipped")

    assert result.returncode == 1
    assert result.stdout == f"refused  {path}\n"
    assert "pr is required once status is shipped" in result.stderr


@pytest.mark.parametrize("args", [
    [], ["--pr", "7"], ["--branch", "feat/x"], ["--branch", "not-created", "--pr", "7"],
    ["--branch", "feat/x", "--pr", "0"], ["--branch", "feat/x", "--pr", "x"],
    ["--branch", "feat/x", "--status", "done"],
])
def test_cli_usage_errors_exit_2(container, args):
    assert run_cli(container, *args).returncode == 2


def test_cli_in_an_ordinary_clone_says_so_and_exits_0(tmp_path):
    clone = tmp_path / "clone"
    clone.mkdir()
    git("init", "-q", cwd=clone)

    result = subprocess.run([str(BIN), "set", "--repo-dir", str(clone), "--branch", "feat/x", "--pr", "7"],
                            capture_output=True, text=True, env=GIT_ENV)

    assert result.returncode == 0
    assert result.stdout.endswith("(an ordinary clone); nothing to update\n")


def test_cli_version_exits_0_without_branch(container):
    assert run_cli(container, "--version").returncode == 0


def test_cli_usage_errors_exit_2_in_an_ordinary_clone(tmp_path):
    clone = tmp_path / "clone"
    clone.mkdir()
    git("init", "-q", cwd=clone)

    for args in (["--branch", "not-created", "--pr", "7"], ["--branch", "feat/x"]):
        result = subprocess.run([str(BIN), "set", "--repo-dir", str(clone), *args],
                                capture_output=True, text=True, env=GIT_ENV)
        assert result.returncode == 2


@pytest.mark.parametrize("number", ["\u00b2", "\u0663"])
def test_cli_rejects_a_non_ascii_digit_pr(container, number):
    # U+0663 is an Arabic-Indic three: int() reads it as 3, so only the ASCII guard refuses it.
    assert run_cli(container, "--branch", "feat/x", "--pr", number).returncode == 2


def test_crlf_document_keeps_its_line_endings(container):
    path = write(container, "plans", "p.md", "status: in-progress", "branch: feat/x")
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))

    workspace.update.set_fields(container, "feat/x", Edit(None, 7))

    assert b"\n" not in path.read_bytes().replace(b"\r\n", b"")
    assert b"pr: 7\r\n" in path.read_bytes()


def test_an_unreadable_document_is_refused_not_skipped(container):
    path = write(container, "plans", "p.md", "status: in-progress", "branch: feat/x")
    path.chmod(0)
    try:
        if os.access(path, os.R_OK):
            pytest.skip("permissions not enforced")
        updates = workspace.update.set_fields(container, "feat/x", Edit(None, 7))
    finally:
        path.chmod(0o644)

    assert [(u.path, u.outcome) for u in updates] == [(str(path), Outcome.REFUSED)]
