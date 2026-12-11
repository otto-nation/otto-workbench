"""Tests for `plans sync`: which documents it asks GitHub about, what it writes, and how it exits.

GitHub is replaced at `gh.branch_prs.lookup_branch` — the decision table has its own suite
(`plans_verdict_test`) and the endpoint and failure classes theirs (`gh_branch_prs_test`) — so what is
asserted here is the work around them: eligibility, one call per branch, the write path and its
backup, the re-read after the call, and the exit codes.
"""

import sys
from pathlib import Path

import pytest
from workspace_support import git, make_container, reset_workspace

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.plans  # noqa: E402
import cli.plans_sync  # noqa: E402
import core.workspace_docs  # noqa: E402
import workspace.sync  # noqa: E402
import workspace.update  # noqa: E402
from gh.branch_prs import LookupStatus, PullLookup, PullState, PullSummary  # noqa: E402

BRANCH = "isaac/feat/x"
ORIGIN = "git@github.com:acme/widget.git"


@pytest.fixture(scope="module")
def _container(tmp_path_factory) -> Path:
    return make_container(tmp_path_factory.mktemp("ws"))


@pytest.fixture
def container(_container: Path, tmp_path, monkeypatch) -> Path:
    git("config", "remote.origin.url", ORIGIN, cwd=_container)
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    return reset_workspace(_container)


def doc(container: Path, kind: str, name: str, status: str, branch: str = BRANCH, pr: str | None = None,
        created: str = "2026-12-08", body: str = "# Title\n\nBody.\n", folder: str = "") -> Path:
    fields = [f"status: {status}", f"branch: {branch}", f"created: {created}"] + ([f"pr: {pr}"] if pr else [])
    path = container / "workspace" / kind / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\n" + "\n".join(fields) + "\n---\n\n" + body)
    return path


def merged(number: int, on: str = "2026-12-09", base: str = "main") -> PullSummary:
    return PullSummary(number, PullState.MERGED, BRANCH, base, "2026-12-01T10:00:00Z", f"{on}T12:00:00Z")


def opened(number: int) -> PullSummary:
    return PullSummary(number, PullState.OPEN, BRANCH, "main", "2026-12-01T10:00:00Z", None)


class Github:
    """A stand-in for `lookup_branch`: answers by branch and records every branch asked about."""

    def __init__(self) -> None:
        self.answers: dict[str, PullLookup] = {}
        self.asked: list[tuple[str, str]] = []
        self.during: dict[str, object] = {}

    def __call__(self, slug: str, branch: str) -> PullLookup:
        self.asked.append((slug, branch))
        hook = self.during.get(branch)
        if callable(hook):
            hook()
        return self.answers.get(branch, PullLookup(LookupStatus.ANSWER))

    def answer(self, branch: str, *pulls: PullSummary, truncated: bool = False) -> None:
        self.answers[branch] = PullLookup(LookupStatus.ANSWER, tuple(pulls), truncated=truncated)

    def fail(self, branch: str, status: LookupStatus, detail: str = "boom") -> None:
        self.answers[branch] = PullLookup(status, detail=detail)


@pytest.fixture
def github(monkeypatch) -> Github:
    fake = Github()
    monkeypatch.setattr("gh.branch_prs.lookup_branch", fake)
    return fake


def run(container: Path, *args: str) -> int:
    return cli.plans_sync.main(["--repo-dir", str(container / "main"), *args])


def backups(tmp_path: Path) -> list[Path]:
    return sorted((tmp_path / "state" / "workspace-backup").glob("proj-*/*/*/*.md"))


# ── Dry run and apply ────────────────────────────────────────────────────────

def test_a_dry_run_writes_nothing_and_creates_no_backup_directory(container, github, tmp_path, capsys):
    plan = doc(container, "plans", "p.md", "in-progress", pr="7")
    before = plan.read_text()
    github.answer(BRANCH, merged(7))

    code = run(container)

    assert code == 0
    assert plan.read_text() == before
    assert not (tmp_path / "state").exists()
    assert "would update" in capsys.readouterr().out


def test_apply_ships_a_merged_document_and_the_backup_holds_the_original_bytes(container, github, tmp_path):
    plan = doc(container, "plans", "p.md", "in-progress", pr="7")
    original = plan.read_bytes()
    github.answer(BRANCH, merged(7))

    code = run(container, "--apply")

    assert code == 0
    assert plan.read_text().startswith("---\nstatus: shipped\nbranch: isaac/feat/x\ncreated: 2026-12-08\npr: 7\n---\n")
    (saved,) = backups(tmp_path)
    assert saved.read_bytes() == original
    assert saved.parent.name == "plans" and saved.name == plan.name


def test_one_open_pr_and_no_recorded_pr_sets_in_progress_and_the_number(container, github):
    plan = doc(container, "plans", "p.md", "draft")
    github.answer(BRANCH, opened(11))

    run(container, "--apply")

    assert plan.read_text().startswith("---\nstatus: in-progress\nbranch: isaac/feat/x\ncreated: 2026-12-08\npr: 11\n---\n")


def test_a_second_run_finds_the_file_already_at_the_target_and_changes_nothing(container, github, tmp_path):
    plan = doc(container, "plans", "p.md", "in-progress", pr="7")
    github.answer(BRANCH, merged(7))
    run(container, "--apply")
    shipped = plan.read_text()

    assert run(container, "--apply") == 0

    assert plan.read_text() == shipped
    assert len(backups(tmp_path)) == 1


# ── What is asked, and how often ─────────────────────────────────────────────

@pytest.mark.parametrize("status, branch, folder", [
    ("shipped", BRANCH, ""),
    ("parked", BRANCH, ""),
    ("superseded", BRANCH, ""),
    ("draft", BRANCH, "archive"),
    ("draft", "not-created", ""),
    ("draft", "n/a", ""),
])
def test_a_document_that_is_not_eligible_makes_no_call(container, github, status, branch, folder):
    pr = "5" if status == "shipped" else None
    doc(container, "plans", "p.md", status, branch=branch, pr=pr, folder=folder)

    run(container, "--apply")

    assert github.asked == []


def test_a_document_with_invalid_frontmatter_makes_no_call(container, github):
    path = container / "workspace" / "plans" / "bad.md"
    path.write_text("---\nstatus: shipped\nbranch: isaac/feat/x\ncreated: 2026-12-08\n---\n\n# T\n")

    run(container, "--apply")

    assert github.asked == []


def test_a_plan_and_its_spec_on_one_branch_cost_one_call_and_each_is_decided_alone(container, github):
    plan = doc(container, "plans", "p.md", "in-progress", pr="7")
    spec = doc(container, "specs", "p.md", "parked", pr=None)
    spec_two = doc(container, "specs", "q.md", "draft")
    github.answer(BRANCH, merged(7))

    run(container, "--apply")

    assert github.asked == [("acme/widget", BRANCH)]
    assert "status: shipped" in plan.read_text()
    assert "status: parked" in spec.read_text()
    # No `pr` recorded and one merged PR after the document's date: it ships, with the number.
    assert "status: shipped" in spec_two.read_text() and "pr: 7" in spec_two.read_text()


@pytest.mark.parametrize("pulls", [
    [opened(8), merged(7)],
    [merged(7, base="isaac/feat/parent")],
])
def test_an_ambiguous_answer_leaves_the_file_untouched_and_exits_zero(container, github, capsys, pulls):
    plan = doc(container, "plans", "p.md", "in-progress", pr="7")
    before = plan.read_text()
    github.answer(BRANCH, *pulls)

    code = run(container, "--apply", "--quiet")

    assert code == 0
    assert plan.read_text() == before
    assert "ambiguous" in capsys.readouterr().err


def test_two_open_pull_requests_and_no_recorded_pr_is_ambiguous_and_untouched(container, github, capsys):
    plan = doc(container, "plans", "p.md", "draft")
    before = plan.read_text()
    github.answer(BRANCH, opened(1), opened(2))

    assert run(container, "--apply", "--quiet") == 0

    assert plan.read_text() == before
    assert "ambiguous" in capsys.readouterr().err


# ── Exit codes ───────────────────────────────────────────────────────────────

def test_multi_branch_sync_ships_only_when_every_branch_merged_and_fails_on_partial_lookup_error(
        container, github, capsys):
    plan = doc(container, "plans", "p.md", "in-progress", branch="feat/a, feat/b", pr="7, 8")
    github.answer("feat/a", PullSummary(7, PullState.MERGED, "feat/a", "main",
                                        "2026-12-01T10:00:00Z", "2026-12-09T12:00:00Z"))
    github.answer("feat/b", PullSummary(8, PullState.MERGED, "feat/b", "main",
                                        "2026-12-01T10:00:00Z", "2026-12-09T12:00:00Z"))

    assert run(container, "--apply") == 0
    assert "status: shipped" in plan.read_text()

    plan = doc(container, "plans", "q.md", "in-progress", branch="feat/c, feat/d")
    github.answer("feat/c", PullSummary(9, PullState.MERGED, "feat/c", "main",
                                        "2026-12-01T10:00:00Z", "2026-12-09T12:00:00Z"))
    github.answer("feat/d")
    before = plan.read_text()
    assert run(container, "--apply") == 0
    assert plan.read_text() == before

    open_plan = doc(container, "plans", "r.md", "in-progress", branch="feat/e, feat/f")
    github.answer("feat/e", PullSummary(10, PullState.MERGED, "feat/e", "main",
                                        "2026-12-01T10:00:00Z", "2026-12-09T12:00:00Z"))
    github.answer("feat/f", PullSummary(11, PullState.OPEN, "feat/f", "main",
                                        "2026-12-01T10:00:00Z", None))
    before_open = open_plan.read_text()
    assert run(container, "--apply") == 0
    assert open_plan.read_text() == before_open

    fail_plan = doc(container, "plans", "s.md", "in-progress", branch="feat/g, feat/h")
    github.answer("feat/g", PullSummary(12, PullState.MERGED, "feat/g", "main",
                                        "2026-12-01T10:00:00Z", "2026-12-09T12:00:00Z"))
    github.fail("feat/h", LookupStatus.BAD_RESPONSE)
    before_fail = fail_plan.read_text()
    code = run(container, "--apply", "--count")
    out = capsys.readouterr()
    assert code == 1
    assert fail_plan.read_text() == before_fail
    assert "docs_failed=1" in out.out


def test_a_recorded_pr_the_branch_does_not_have_is_a_conflict_and_exits_zero(container, github, capsys):
    doc(container, "plans", "p.md", "in-progress", pr="7")
    github.answer(BRANCH, merged(9))

    assert run(container, "--apply", "--count") == 0

    assert "docs_conflicts=1" in capsys.readouterr().out


def test_a_failed_lookup_exits_one_writes_nothing_and_is_never_no_pr(container, github, capsys):
    plan = doc(container, "plans", "p.md", "in-progress", pr="7")
    before = plan.read_text()
    github.fail(BRANCH, LookupStatus.BAD_RESPONSE)

    code = run(container, "--apply", "--count")

    out = capsys.readouterr()
    assert code == 1
    assert plan.read_text() == before
    assert "docs_failed=1" in out.out and "no-pr" not in out.err


def test_a_repo_level_error_ends_that_repository_and_exits_one(container, github):
    doc(container, "plans", "a.md", "draft", branch="isaac/feat/a")
    doc(container, "plans", "b.md", "draft", branch="isaac/feat/b")
    github.fail("isaac/feat/a", LookupStatus.REPO_ERROR)

    assert run(container, "--apply") == 1

    assert [b for _, b in github.asked] == ["isaac/feat/a"]


def test_a_stop_ends_the_run_before_the_second_document_and_exits_75(container, github, capsys):
    first = doc(container, "plans", "a.md", "in-progress", branch="isaac/feat/a", pr="1")
    doc(container, "plans", "b.md", "in-progress", branch="isaac/feat/b", pr="2")
    github.fail("isaac/feat/a", LookupStatus.STOP, "rate limited")
    github.answer("isaac/feat/b", merged(2))

    code = run(container, "--apply", "--count")

    out = capsys.readouterr()
    assert code == 75
    assert [b for _, b in github.asked] == ["isaac/feat/a"]
    assert "status: in-progress" in first.read_text()
    assert "docs_failed=2" in out.out and "stopped early" in out.err


# ── The write path ───────────────────────────────────────────────────────────

def test_a_body_edit_saved_during_the_call_survives_the_write(container, github):
    plan = doc(container, "plans", "p.md", "in-progress", pr="7")
    github.answer(BRANCH, merged(7))
    github.during[BRANCH] = lambda: plan.write_text(plan.read_text() + "\nA line added meanwhile.\n")

    run(container, "--apply")

    text = plan.read_text()
    assert "status: shipped" in text and "A line added meanwhile." in text


def test_a_status_changed_to_parked_during_the_call_is_refused_and_exits_one(container, github, capsys):
    plan = doc(container, "plans", "p.md", "in-progress", pr="7")
    github.answer(BRANCH, merged(7))
    github.during[BRANCH] = lambda: plan.write_text(plan.read_text().replace("in-progress", "parked"))

    code = run(container, "--apply")

    assert code == 1
    assert "status: parked" in plan.read_text()
    assert "changed since it was read" in capsys.readouterr().err


@pytest.mark.parametrize("damage", [lambda t: "", lambda t: t.replace("\n---\n", "\n", 1)])
def test_a_file_truncated_or_unclosed_during_the_call_is_refused_without_crashing(container, github, damage):
    plan = doc(container, "plans", "p.md", "in-progress", pr="7")
    github.answer(BRANCH, merged(7))
    damaged: list[str] = []

    def hook():
        plan.write_text(damage(plan.read_text()))
        damaged.append(plan.read_text())

    github.during[BRANCH] = hook

    assert run(container, "--apply") == 1
    assert plan.read_text() == damaged[0]


def test_a_concurrent_invalid_status_edit_is_refused_and_not_clobbered(container, github):
    plan = doc(container, "plans", "p.md", "in-progress", pr="7")
    github.answer(BRANCH, merged(7))
    github.during[BRANCH] = lambda: plan.write_text(plan.read_text().replace("in-progress", "bogus"))

    assert run(container, "--apply") == 1
    assert "status: bogus" in plan.read_text()


def test_a_status_set_to_the_target_during_the_call_is_returned_unchanged(container, github, tmp_path):
    plan = doc(container, "plans", "p.md", "in-progress", pr="7")
    github.answer(BRANCH, merged(7))
    github.during[BRANCH] = lambda: plan.write_text(plan.read_text().replace("in-progress", "shipped"))

    assert run(container, "--apply") == 0

    assert backups(tmp_path) == []


def test_update_doc_without_expected_rewrites_what_is_on_disk_and_makes_no_backup(container, tmp_path):
    plan = doc(container, "plans", "p.md", "draft")

    result = workspace.update.update_doc(
        plan, core.workspace_docs.Kind.PLAN, workspace.update.Edit(status=core.workspace_docs.Status.IN_PROGRESS))

    assert result.outcome is workspace.update.Outcome.UPDATED
    assert "status: in-progress" in plan.read_text()
    assert not (tmp_path / "state").exists()


# ── Repositories ─────────────────────────────────────────────────────────────

def test_a_local_path_origin_is_skipped_without_a_call_and_exits_zero(container, github, capsys):
    git("remote", "set-url", "origin", "/some/where/else.git", cwd=container)
    doc(container, "plans", "p.md", "draft")

    assert run(container, "--apply") == 0

    assert github.asked == []
    assert "skipped" in capsys.readouterr().out


def test_sync_is_one_more_subcommand_of_plans(container, github):
    doc(container, "plans", "p.md", "draft")
    github.answer(BRANCH, opened(3))

    assert cli.plans.main(["sync", "--repo-dir", str(container / "main"), "--count"]) == 0


def test_failed_replace_leaves_no_backup_so_a_retry_can_save_one(container, tmp_path, monkeypatch):
    path = doc(container, "plans", "x.md", "draft")
    backup = tmp_path / "bk"
    kind = core.workspace_docs.Kind.PLAN
    edit = workspace.update.Edit(status=core.workspace_docs.Status.IN_PROGRESS)

    def boom(*_a):
        raise OSError("disk full")

    with monkeypatch.context() as m:
        m.setattr(workspace.update, "replace_text", boom)
        first = workspace.update.update_doc(path, kind, edit, backup=backup)
    second = workspace.update.update_doc(path, kind, edit, backup=backup)

    assert first.outcome is workspace.update.Outcome.REFUSED
    assert second.outcome is workspace.update.Outcome.UPDATED
