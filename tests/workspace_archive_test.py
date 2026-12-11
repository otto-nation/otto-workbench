"""Tests for archive/ in workspaces: listing, plans archive (ai/lib/workspace/archive.py, ai/lib/cli/)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from workspace_support import GIT_ENV, make_container, reset_workspace

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
PLANS = REPO_ROOT / "ai" / "bin" / "plans"
ARCHIVE_CMD = [str(PLANS), "archive"]
LIST_CMD = [str(PLANS), "list"]

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import workspace.archive  # noqa: E402
import workspace.listing  # noqa: E402
from workspace.archive import Outcome  # noqa: E402


def block(status: str, *extra: str, branch: str = "n/a") -> str:
    has_created = any(line.lstrip().startswith("created:") for line in extra)
    created = () if has_created else ("created: 2026-01-01",)
    return "\n".join(["---", f"status: {status}", f"branch: {branch}", *created, *extra, "---", "", "# T", ""])


@pytest.fixture(scope="module")
def _container(tmp_path_factory) -> Path:
    return make_container(tmp_path_factory.mktemp("ws"))


@pytest.fixture
def container(_container: Path) -> Path:
    reset_workspace(_container)
    for kind in ("plans", "specs"):
        (_container / "workspace" / kind / "archive").mkdir()
    return _container


def put(container: Path, kind: str, name: str, text: str, archived: bool = False) -> Path:
    home = container / "workspace" / kind
    path = (home / "archive" if archived else home) / name
    path.write_text(text)
    return path


def run(container: Path, *args: str, binary: list[str] = ARCHIVE_CMD) -> subprocess.CompletedProcess:
    # Archiving named files takes no repository: the paths say where they are.
    scope = [] if binary is ARCHIVE_CMD and "--finished" not in args else ["--repo-dir", str(container / "main")]
    return subprocess.run([*binary, *scope, *args],
                          capture_output=True, text=True, env=GIT_ENV)


# ─── listing ─────────────────────────────────────────────────────────────────

def test_the_listing_leaves_archived_documents_out_unless_asked(container):
    put(container, "plans", "live.md", block("draft"))
    put(container, "plans", "done.md", block("parked"), archived=True)
    default = workspace.listing.list_container(container)
    everything = workspace.listing.list_container(container, include_archived=True)
    assert [(d.name, d.archived) for d in default.docs] == [("live.md", False)]
    assert [(d.name, d.archived) for d in everything.docs] == [("live.md", False), ("done.md", True)]


def test_an_archived_document_lists_with_its_own_path_and_status(container):
    path = put(container, "specs", "old.md", block("shipped", "pr: 7", branch="isaac/x"), archived=True)
    (doc,) = workspace.listing.list_container(container, include_archived=True).docs
    assert (doc.path, doc.meta.status.value, doc.meta.pr, doc.to_json()["archived"]) == (str(path), "shipped", "7", True)


def test_a_plan_finds_a_spec_that_was_archived(container):
    put(container, "specs", "x.md", block("shipped", "pr: 7", branch="isaac/x"), archived=True)
    put(container, "plans", "x.md", block("draft", "spec: x.md"))
    (plan,) = workspace.listing.list_container(container).docs
    assert plan.spec_exists is True


def test_an_archived_plan_still_counts_as_linking_its_live_spec(container):
    put(container, "specs", "x.md", block("draft"))
    put(container, "plans", "x.md", block("shipped", "spec: x.md", "pr: 7", branch="isaac/x"), archived=True)
    (spec,) = workspace.listing.list_container(container).docs
    assert spec.linked_plans == ("x.md",)


def test_a_live_and_an_archived_document_of_one_name_are_two_documents(container):
    put(container, "plans", "same.md", block("draft"))
    put(container, "plans", "same.md", block("parked"), archived=True)
    docs = workspace.listing.list_container(container, include_archived=True).docs
    assert [(d.archived, d.meta.status.value) for d in docs] == [(False, "draft"), (True, "parked")]


def test_a_name_shared_by_a_live_and_an_archived_plan_links_its_spec_once(container):
    put(container, "specs", "x.md", block("draft"))
    put(container, "plans", "same.md", block("draft", "spec: x.md"))
    put(container, "plans", "same.md", block("shipped", "spec: x.md", "pr: 7", branch="isaac/x"), archived=True)
    docs = workspace.listing.list_container(container).docs
    (spec,) = [d for d in docs if d.name == "x.md"]
    assert spec.linked_plans == ("same.md",)


def test_an_unreadable_archive_is_one_error_and_the_live_documents_still_list(container):
    if os.geteuid() == 0:
        pytest.skip("root reads any dir")
    put(container, "plans", "live.md", block("draft"))
    archive = container / "workspace" / "plans" / "archive"
    archive.chmod(0)
    try:
        found = workspace.listing.list_container(container, include_archived=True)
    finally:
        archive.chmod(0o755)
    assert ([d.name for d in found.docs], [Path(e.path).name for e in found.errors]) == (["live.md"], ["archive"])


def test_a_move_that_cannot_remove_the_original_leaves_one_copy(container, monkeypatch):
    path = put(container, "plans", "a.md", block("parked"))
    real = Path.unlink

    def refuse_original(self, missing_ok=False):
        if self == path:
            raise PermissionError("denied")
        real(self, missing_ok=missing_ok)
    monkeypatch.setattr(Path, "unlink", refuse_original)
    (result,) = workspace.archive.archive_paths([path], apply=True)
    assert result.outcome is Outcome.REFUSED
    assert (path.exists(), (container / "workspace" / "plans" / "archive" / "a.md").exists()) == (True, False)


def test_plans_list_archived_flag_adds_them_to_the_json(container):
    put(container, "plans", "live.md", block("draft"))
    put(container, "plans", "done.md", block("parked"), archived=True)
    plain = json.loads(run(container, "--json", binary=LIST_CMD).stdout)
    both = json.loads(run(container, "--archived", "--json", binary=LIST_CMD).stdout)
    assert [d["name"] for d in plain["docs"]] == ["live.md"]
    assert [(d["name"], d["archived"]) for d in both["docs"]] == [("live.md", False), ("done.md", True)]


# ─── archive_paths ───────────────────────────────────────────────────────────

def test_a_shipped_document_moves_into_archive_with_bytes_and_mtime_intact(container):
    path = put(container, "plans", "a.md", block("shipped", "pr: 3", branch="isaac/a"))
    os.utime(path, (1_700_000_000, 1_700_000_000))
    before = path.read_bytes()
    (result,) = workspace.archive.archive_paths([path], apply=True)
    moved = container / "workspace" / "plans" / "archive" / "a.md"
    assert (result.outcome, result.path) == (Outcome.MOVED, str(moved))
    assert not path.exists()
    assert (moved.read_bytes(), int(moved.stat().st_mtime)) == (before, 1_700_000_000)


def test_a_dry_run_moves_nothing(container):
    path = put(container, "specs", "a.md", block("superseded"))
    (result,) = workspace.archive.archive_paths([path], apply=False)
    assert result.outcome is Outcome.WOULD_MOVE
    assert path.exists()


def test_archive_directory_is_made_when_it_is_missing(container):
    (container / "workspace" / "plans" / "archive").rmdir()
    path = put(container, "plans", "a.md", block("parked"))
    workspace.archive.archive_paths([path], apply=True)
    assert (container / "workspace" / "plans" / "archive" / "a.md").is_file()


@pytest.mark.parametrize("status, extra, branch", [
    ("draft", (), "n/a"),
    ("approved", (), "n/a"),
    ("in-progress", ("pr: 9",), "isaac/live"),
])
def test_live_work_is_refused_and_stays_where_it_is(container, status, extra, branch):
    path = put(container, "plans", "a.md", block(status, *extra, branch=branch))
    (result,) = workspace.archive.archive_paths([path], apply=True)
    assert result.outcome is Outcome.REFUSED
    assert f"status is {status}" in result.reason
    assert path.exists()


def test_a_document_with_invalid_frontmatter_is_refused(container):
    path = put(container, "plans", "a.md", "# no block\n")
    (result,) = workspace.archive.archive_paths([path], apply=True)
    assert result.outcome is Outcome.REFUSED
    assert "frontmatter" in result.reason
    assert path.exists()


def test_a_file_outside_plans_and_specs_is_refused(container):
    other = container / "workspace" / "notes.md"
    other.write_text(block("parked"))
    (result,) = workspace.archive.archive_paths([other], apply=True)
    assert result.outcome is Outcome.REFUSED
    assert other.exists()


def test_an_archived_document_is_reported_as_already_there(container):
    path = put(container, "plans", "a.md", block("parked"), archived=True)
    (result,) = workspace.archive.archive_paths([path], apply=True)
    assert result.outcome is Outcome.ALREADY
    assert path.exists()


def test_a_name_already_in_archive_is_never_replaced(container):
    keep = put(container, "plans", "a.md", "kept\n", archived=True)
    path = put(container, "plans", "a.md", block("parked"))
    (result,) = workspace.archive.archive_paths([path], apply=True)
    assert result.outcome is Outcome.REFUSED
    assert (keep.read_text(), path.exists()) == ("kept\n", True)


def test_one_refusal_does_not_stop_the_rest(container):
    bad = put(container, "plans", "a.md", block("draft"))
    good = put(container, "plans", "b.md", block("shipped", "pr: 3", branch="isaac/b"))
    results = workspace.archive.archive_paths([bad, good], apply=True)
    assert [r.outcome for r in results] == [Outcome.REFUSED, Outcome.MOVED]


def test_documents_quoting_the_old_path_are_named(container):
    spec = put(container, "specs", "x.md", block("shipped", "pr: 3", branch="isaac/x"))
    put(container, "plans", "x.md", block("draft") + "Spec: `workspace/specs/x.md`\n")
    put(container, "plans", "y.md", block("draft") + "unrelated\n")
    (result,) = workspace.archive.archive_paths([spec], apply=False)
    assert result.stale_refs == ("plans/x.md",)


def test_a_document_archived_in_the_same_call_is_not_named_as_quoting(container):
    spec = put(container, "specs", "x.md", block("shipped", "pr: 3", branch="isaac/x"))
    plan = put(container, "plans", "x.md", block("shipped", "pr: 3", branch="isaac/x") + "Spec: specs/x.md\n")
    (spec_result, plan_result) = workspace.archive.archive_paths([spec, plan], apply=False)
    assert (spec_result.stale_refs, plan_result.stale_refs) == ((), ())


def test_a_document_leaving_one_workspace_does_not_hide_a_stale_quote_in_another(tmp_path):
    for repo in ("a", "b"):
        (tmp_path / repo / "workspace" / "plans").mkdir(parents=True)
        (tmp_path / repo / "workspace" / "specs").mkdir()
    moved = tmp_path / "a" / "workspace" / "plans" / "x.md"
    moved.write_text(block("parked"))
    (tmp_path / "a" / "workspace" / "plans" / "z.md").write_text(block("draft") + "see plans/x.md\n")
    (tmp_path / "b" / "workspace" / "plans" / "z.md").write_text(block("parked"))
    results = workspace.archive.archive_paths([moved, tmp_path / "b" / "workspace" / "plans" / "z.md"], apply=False)
    assert results[0].stale_refs == ("plans/z.md",)


def test_finished_is_every_live_shipped_or_superseded_document(container):
    put(container, "plans", "a.md", block("shipped", "pr: 3", branch="isaac/a"))
    put(container, "plans", "b.md", block("superseded"))
    put(container, "plans", "c.md", block("parked"))
    put(container, "specs", "d.md", block("draft"))
    put(container, "plans", "e.md", block("shipped", "pr: 4", branch="isaac/e"), archived=True)
    assert [p.name for p in workspace.archive.finished(container)] == ["a.md", "b.md"]


# ─── the command ─────────────────────────────────────────────────────────────

def test_the_command_is_a_dry_run_until_apply(container):
    path = put(container, "plans", "a.md", block("shipped", "pr: 3", branch="isaac/a"))
    dry = run(container, "--finished")
    assert (dry.returncode, path.exists()) == (0, True)
    assert "would move" in dry.stdout
    done = run(container, "--finished", "--apply")
    assert (done.returncode, path.exists()) == (0, False)
    assert (container / "workspace" / "plans" / "archive" / "a.md").is_file()


def test_the_command_exits_1_when_a_file_is_refused_and_still_moves_the_rest(container):
    bad = put(container, "plans", "a.md", block("draft"))
    good = put(container, "plans", "b.md", block("parked"))
    done = run(container, "--apply", str(bad), str(good))
    assert done.returncode == 1
    assert "status is draft" in done.stderr
    assert (bad.exists(), good.exists()) == (True, False)


def test_the_command_says_which_documents_quote_a_moved_one(container):
    spec = put(container, "specs", "x.md", block("parked"))
    put(container, "plans", "x.md", block("draft") + "see specs/x.md\n")
    done = run(container, "--apply", str(spec))
    assert done.returncode == 0
    assert "plans/x.md still quotes the old path of x.md" in done.stderr


@pytest.mark.parametrize("args", [(), ("--finished", "somefile.md"), ("--repo-dir", "x", "somefile.md")])
def test_the_command_wants_files_or_finished_and_nothing_else(container, args):
    done = subprocess.run([*ARCHIVE_CMD, *args], capture_output=True, text=True, env=GIT_ENV)
    assert done.returncode == 2


def test_the_same_path_twice_is_moved_once_and_then_already_archived(container):
    path = put(container, "plans", "a.md", block("shipped", "pr: 3", branch="isaac/a"))
    first, second = workspace.archive.archive_paths([path, path], apply=True)
    assert (first.outcome, second.outcome) == (Outcome.MOVED, Outcome.ALREADY)


def test_a_symlinked_input_moves_the_real_document(container, tmp_path):
    path = put(container, "plans", "a.md", block("shipped", "pr: 3", branch="isaac/a"))
    link = tmp_path / "link.md"
    link.symlink_to(path)
    (result,) = workspace.archive.archive_paths([link], apply=True)
    assert result.outcome is Outcome.MOVED
    assert (container / "workspace" / "plans" / "archive" / "a.md").exists()


def test_only_a_whole_path_counts_as_quoting_a_document(container):
    spec = put(container, "specs", "x.md", block("shipped", "pr: 3"))
    put(container, "plans", "p.md", block("active") + "see myspecs/x.md and specs/x.md.bak\n")
    (result,) = workspace.archive.archive_paths([spec], apply=False)
    assert result.stale_refs == ()
    put(container, "plans", "q.md", block("active") + "see specs/x.md.\n")
    (result,) = workspace.archive.archive_paths([spec], apply=False)
    assert result.stale_refs == ("plans/q.md",)


def test_a_destination_that_appears_before_the_move_is_not_replaced(container, monkeypatch):
    path = put(container, "plans", "a.md", block("shipped", "pr: 3", branch="isaac/a"))
    dest = container / "workspace" / "plans" / "archive" / "a.md"
    real = workspace.archive._quoting

    def racing(*args):
        dest.write_text("other")
        return real(*args)

    monkeypatch.setattr(workspace.archive, "_quoting", racing)
    (result,) = workspace.archive.archive_paths([path], apply=True)
    assert result.outcome is Outcome.REFUSED
    assert dest.read_text() == "other" and path.exists()
