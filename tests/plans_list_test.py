"""Tests for plans list (ai/lib/workspace/listing.py + ai/lib/cli/plans_list.py)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
BIN = REPO_ROOT / "ai" / "bin" / "plans"

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import workspace.listing  # noqa: E402

GIT_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com",
}


def git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, check=True, capture_output=True)


def block(status: str, branch: str, *extra: str) -> str:
    has_created = any(line.lstrip().startswith("created:") for line in extra)
    created = () if has_created else ("created: 2026-01-02",)
    return "\n".join(["---", f"status: {status}", f"branch: {branch}", *created, *extra, "---", ""])


@pytest.fixture(scope="module")
def _container(tmp_path_factory) -> Path:
    """A bare-repo container with a `main` worktree and a `feat` worktree, as wt-init makes.

    Built once: three git subprocesses with the user's hooks and config cost seconds each.
    """
    tmp_path = tmp_path_factory.mktemp("ws")
    seed = tmp_path / "seed"
    seed.mkdir()
    git("init", "-q", "--initial-branch=main", cwd=seed)
    (seed / "f").write_text("x")
    git("add", "-A", cwd=seed)
    git("commit", "-qm", "init", cwd=seed)
    git("branch", "feat", cwd=seed)
    root = (tmp_path / "proj").resolve()
    root.mkdir()
    git("clone", "-q", "--bare", str(seed), str(root / ".git"), cwd=tmp_path)
    git("worktree", "add", "-q", str(root / "main"), "main", cwd=root)
    git("worktree", "add", "-q", str(root / "feat-wt"), "feat", cwd=root)
    # A detached worktree whose directory name is what `n/a` becomes under git's
    # branch-to-directory fallback: only the sentinel check keeps it from matching.
    git("worktree", "add", "-q", "--detach", str(root / "n-a"), "main", cwd=root)
    return root


@pytest.fixture
def container(_container: Path) -> Path:
    """The shared container with an empty workspace, so each test writes its own documents."""
    workspace = _container / "workspace"
    shutil.rmtree(workspace, ignore_errors=True)
    (workspace / "plans").mkdir(parents=True)
    (workspace / "specs").mkdir()
    return _container


def put(container: Path, rel: str, text: str) -> Path:
    path = container / "workspace" / rel
    path.write_text(text)
    return path


def listed(container: Path) -> dict[tuple[str, str], dict]:
    result = workspace.listing.list_repos([container / "main"])
    assert not result.errors
    return {(d.kind.name.lower(), d.name): d.to_json() for d in result.docs}


def test_a_valid_plan_lists_its_frontmatter_and_derived_fields(container):
    put(container, "plans/thing.md",
        block("in-progress", "feat", "spec: thing.md", "pr: 7")
        + "\n# The Thing\n\n- [x] a\n- [ ] b\n")
    put(container, "specs/thing.md", block("approved", "feat") + "\n# Design\n")

    docs = {(d.kind.name.lower(), d.name): d.to_json() for d in workspace.listing.list_repos([container / "main"]).docs}
    plan = docs[("plan", "thing.md")]

    assert (plan["repo"], plan["kind"], plan["status"], plan["branch"], plan["pr"]) == (
        "proj", "plan", "in-progress", "feat", "7")
    assert (plan["date"], plan["created"], plan["title"], plan["tasks"]) == (
        "2026-01-02", "2026-01-02", "The Thing", {"done": 1, "total": 2})
    assert plan["worktree"] == str(container / "feat-wt")
    assert plan["spec"] == "thing.md" and plan["spec_exists"] is True
    assert plan["problems"] == [] and isinstance(plan["mtime"], int)
    assert plan["prototypes"] == []


def test_a_documents_prototype_topics_are_listed(container):
    put(container, "plans/m.md", block("draft", "n/a", "prototypes: loan-screen, card-flow") + "\n# M\n")
    put(container, "plans/bad.md", "---\nstatus: nope\n---\n")

    docs = {d.name: d.to_json() for d in workspace.listing.list_repos([container / "main"]).docs}

    assert docs["m.md"]["prototypes"] == ["loan-screen", "card-flow"]
    assert docs["bad.md"]["prototypes"] == []


def test_listed_keeps_a_plan_and_spec_that_share_a_slug(container):
    put(container, "plans/thing.md", block("draft", "n/a") + "\n# Plan\n")
    put(container, "specs/thing.md", block("approved", "n/a") + "\n# Spec\n")

    docs = listed(container)

    assert docs[("plan", "thing.md")]["kind"] == "plan"
    assert docs[("spec", "thing.md")]["kind"] == "spec"


def test_a_multi_branch_plan_resolves_its_worktree_from_whichever_branch_is_checked_out(container):
    put(container, "plans/multi.md",
        block("in-progress", "other-branch, feat", "pr: 7, 8") + "\n# Multi\n")

    plan = listed(container)[("plan", "multi.md")]

    assert plan["branch"] == "other-branch, feat"
    assert plan["pr"] == "7, 8"
    assert plan["worktree"] == str(container / "feat-wt")


def test_a_spec_lists_the_plans_that_name_it(container):
    put(container, "specs/s.md", block("approved", "n/a") + "\n# S\n")
    put(container, "plans/b.md", block("draft", "n/a", "spec: s.md") + "\n# B\n")
    put(container, "plans/a.md", block("draft", "n/a", "spec: s.md") + "\n# A\n")
    put(container, "plans/c.md", block("draft", "n/a") + "\n# C\n")

    spec = listed(container)[("spec", "s.md")]

    assert spec["linked_plans"] == ["a.md", "b.md"]
    assert spec["spec_exists"] is None


def test_a_plan_naming_a_missing_spec_says_so(container):
    put(container, "plans/a.md", block("draft", "n/a", "spec: gone.md") + "\n# A\n")

    assert listed(container)[("plan", "a.md")]["spec_exists"] is False


@pytest.mark.parametrize("branch", ["not-created", "n/a", "no-such-branch"])
def test_a_branch_without_a_worktree_has_none(container, branch):
    put(container, "plans/a.md", block("draft", branch) + "\n# A\n")

    assert listed(container)[("plan", "a.md")]["worktree"] is None


def test_a_document_with_bad_frontmatter_is_listed_with_its_problems(container):
    put(container, "plans/bad.md", "# No block\n")
    put(container, "plans/worse.md", block("nope", "feat") + "\n# Worse\n")

    docs = listed(container)

    assert docs[("plan", "bad.md")]["status"] is None
    assert [p["field"] for p in docs[("plan", "bad.md")]["problems"]] == ["frontmatter"]
    assert docs[("plan", "bad.md")]["title"] == "No block"
    assert [p["field"] for p in docs[("plan", "worse.md")]["problems"]] == ["status"]
    assert docs[("plan", "worse.md")]["branch"] is None


def test_only_plans_and_specs_directly_in_the_workspace_are_read(container):
    (container / "workspace" / "archive" / "plans").mkdir(parents=True)
    put(container, "archive/plans/old.md", "# old\n")
    put(container, "plans/notes.txt", "x")
    (container / "workspace" / "plans" / "sub").mkdir()
    put(container, "plans/sub/x.md", "# x\n")
    put(container, "plans/a.md", block("draft", "n/a") + "\n# A\n")

    assert list(listed(container)) == [("plan", "a.md")]


def test_documents_are_ordered_by_kind_then_name(container):
    put(container, "specs/z.md", block("draft", "n/a"))
    put(container, "plans/b.md", block("draft", "n/a"))
    put(container, "plans/a.md", block("draft", "n/a"))

    docs = workspace.listing.list_repos([container / "main"]).docs

    assert [(d.kind.value, d.name) for d in docs] == [
        ("plans", "a.md"), ("plans", "b.md"), ("specs", "z.md")]


def test_an_unreadable_file_is_an_error_and_the_rest_still_list(container):
    if os.geteuid() == 0:
        pytest.skip("root reads any file")
    put(container, "plans/a.md", block("draft", "n/a") + "\n# A\n")
    locked = put(container, "plans/locked.md", block("draft", "n/a"))
    locked.chmod(0)

    try:
        result = workspace.listing.list_repos([container / "main"])
    finally:
        locked.chmod(0o644)

    assert [d.name for d in result.docs] == ["a.md"]
    assert [Path(e.path).name for e in result.errors] == ["locked.md"]


def test_worktrees_of_one_repo_and_ordinary_clones_collapse_or_drop(container, tmp_path):
    clone = tmp_path / "plain"
    clone.mkdir()
    git("init", "-q", cwd=clone)
    put(container, "plans/a.md", block("draft", "n/a") + "\n# A\n")

    result = workspace.listing.list_repos([container / "main", container / "feat-wt", clone])

    assert [d.name for d in result.docs] == ["a.md"]


def test_cli_prints_json_for_a_repo_dir(container):
    put(container, "plans/a.md", block("draft", "n/a") + "\n# A\n")

    done = subprocess.run(
        [str(BIN), "list", "--repo-dir", str(container / "main"), "--json"],
        capture_output=True, text=True, check=False, env=GIT_ENV,
    )

    assert done.returncode == 0, done.stderr
    payload = json.loads(done.stdout)
    assert payload["schema"] == 1 and payload["errors"] == []
    assert [d["name"] for d in payload["docs"]] == ["a.md"]


def test_cli_prints_a_line_per_document_without_json(container):
    put(container, "plans/a.md", block("approved", "n/a"))
    put(container, "specs/b.md", "# bad\n")

    done = subprocess.run(
        [str(BIN), "list", "--repo-dir", str(container / "main")],
        capture_output=True, text=True, check=False, env=GIT_ENV,
    )

    assert done.returncode == 0
    assert done.stdout.splitlines() == [
        "proj  plan  approved     a.md",
        "proj  spec  INVALID      b.md",
    ]


def test_cli_refuses_both_scopes_at_once():
    done = subprocess.run([str(BIN), "list", "--all", "--repo-dir", "."], capture_output=True, text=True, check=False)

    assert done.returncode == 2


def test_bare_container_and_its_workspace_dir_resolve_with_a_cold_cache(container):
    import git_layout
    put(container, "plans/a.md", block("draft", "n/a") + "\n# A\n")
    for start in (container, container / "workspace"):
        git_layout._CONTAINERS.clear()
        result = workspace.listing.list_repos([start])
        assert [d.name for d in result.docs] == ["a.md"]


def test_cli_rejects_a_missing_repo_dir(tmp_path):
    proc = subprocess.run([sys.executable, str(BIN), "list", "--repo-dir", str(tmp_path / "nope")],
                          capture_output=True, text=True)
    assert proc.returncode != 0


def test_an_unreadable_plans_dir_is_an_error(container):
    if os.geteuid() == 0:
        pytest.skip("root reads any dir")
    plans = container / "workspace" / "plans"
    plans.chmod(0)
    try:
        result = workspace.listing.list_repos([container / "main"])
    finally:
        plans.chmod(0o755)
    assert [Path(e.path).name for e in result.errors] == ["plans"]


def test_no_worktree_listing_without_a_real_branch(container, monkeypatch):
    put(container, "plans/a.md", block("draft", "n/a") + "\n# A\n")
    def boom(_):
        raise AssertionError("worktrees queried")
    monkeypatch.setattr(workspace.listing.git.topology, "worktrees_by_branch", boom)
    assert len(workspace.listing.list_repos([container / "main"]).docs) == 1
