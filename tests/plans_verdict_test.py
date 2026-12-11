"""Tests for `workspace.verdict.decide`: every row of the decision table, pure, with no GitHub or disk."""

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from core.workspace_docs import DocMeta, Status  # noqa: E402
from gh.branch_prs import PullState, PullSummary  # noqa: E402
from workspace.update import Edit  # noqa: E402
from workspace.verdict import Verdict, decide  # noqa: E402

BRANCH = "isaac/feat/x"
DAY = "2026-12-08"
NOON = "T12:00:00Z"


def opened(number: int, base: str = "main") -> PullSummary:
    return PullSummary(number, PullState.OPEN, BRANCH, base, "2026-12-01T10:00:00Z", None)


def merged(number: int, on: str = "2026-12-09", base: str = "main") -> PullSummary:
    return PullSummary(number, PullState.MERGED, BRANCH, base, "2026-12-01T10:00:00Z", on + NOON)


def closed(number: int) -> PullSummary:
    return PullSummary(number, PullState.CLOSED, BRANCH, "main", "2026-12-01T10:00:00Z", None)


def meta(status: Status = Status.DRAFT, pr: str | None = None, created: str = DAY,
         branch: str = BRANCH) -> DocMeta:
    return DocMeta(status=status, branch=branch, created=created, pr=pr)


def ruling(pulls, *, status=Status.DRAFT, pr=None, date=DAY, truncated=False):
    return decide(meta(status, pr), date, tuple(pulls), truncated, "main")


# ── A recorded pr ────────────────────────────────────────────────────────────

def test_the_recorded_pr_merged_into_the_default_branch_ships_the_document_and_keeps_its_pr():
    got = ruling([merged(7)], status=Status.IN_PROGRESS, pr="7")
    assert (got.verdict, got.edit) == (Verdict.SHIPPED, Edit(status=Status.SHIPPED))


def test_a_recorded_pr_merged_while_another_pr_on_the_branch_is_open_is_ambiguous():
    got = ruling([merged(7), opened(8)], pr="7")
    assert (got.verdict, got.edit) == (Verdict.AMBIGUOUS, None)


def test_a_recorded_pr_merged_into_a_stacked_parent_is_not_shipped_work():
    got = ruling([merged(7, base="isaac/feat/parent")], pr="7")
    assert (got.verdict, got.edit) == (Verdict.AMBIGUOUS, None)
    assert "isaac/feat/parent" in got.reason


@pytest.mark.parametrize("status, edit", [
    (Status.DRAFT, Edit(status=Status.IN_PROGRESS)),
    (Status.APPROVED, Edit(status=Status.IN_PROGRESS)),
    (Status.IN_PROGRESS, None),
])
def test_the_recorded_pr_open_makes_the_document_in_progress_only_when_it_was_not(status, edit):
    got = ruling([opened(7)], status=status, pr="7")
    assert (got.verdict, got.edit) == (Verdict.IN_PROGRESS, edit)


def test_the_recorded_pr_closed_unmerged_is_reported_and_never_parked():
    got = ruling([closed(7)], pr="7")
    assert (got.verdict, got.edit) == (Verdict.CLOSED_UNMERGED, None)


def test_a_recorded_pr_that_is_not_on_the_branch_is_a_conflict_unless_the_page_was_full():
    assert ruling([merged(9)], pr="7").verdict is Verdict.CONFLICT
    assert ruling([], pr="7").verdict is Verdict.CONFLICT
    assert ruling([merged(9)], pr="7", truncated=True).verdict is Verdict.AMBIGUOUS


def test_multiple_recorded_prs_ship_once_all_merged_and_stay_in_progress_while_any_is_open():
    got_open = ruling([merged(7), opened(8)], status=Status.APPROVED, pr="7, 8")
    assert (got_open.verdict, got_open.edit) == (Verdict.IN_PROGRESS, Edit(status=Status.IN_PROGRESS))
    got_shipped = ruling([merged(7), merged(8)], status=Status.IN_PROGRESS, pr="7, 8")
    assert (got_shipped.verdict, got_shipped.edit) == (Verdict.SHIPPED, Edit(status=Status.SHIPPED))


# ── No pr recorded ───────────────────────────────────────────────────────────

def test_no_pr_on_the_branch_and_only_closed_ones_write_nothing():
    assert ruling([]).verdict is Verdict.NO_PR
    got = ruling([closed(1), closed(2)])
    assert (got.verdict, got.edit) == (Verdict.CLOSED_UNMERGED, None)


@pytest.mark.parametrize("status", [Status.DRAFT, Status.APPROVED, Status.IN_PROGRESS])
def test_exactly_one_open_pr_and_no_merged_one_records_it_and_sets_in_progress(status):
    got = ruling([opened(5), closed(3)], status=status)
    assert (got.verdict, got.edit) == (Verdict.IN_PROGRESS, Edit(status=Status.IN_PROGRESS, pr=5))


def test_an_open_pr_needs_no_date_so_an_undated_document_still_follows_it():
    assert ruling([opened(5)], date=None).edit == Edit(status=Status.IN_PROGRESS, pr=5)


def test_exactly_one_merged_pr_after_the_document_was_written_ships_it_and_records_the_pr():
    got = ruling([merged(5, on="2026-12-09")])
    assert (got.verdict, got.edit) == (Verdict.SHIPPED, Edit(status=Status.SHIPPED, pr=5))


@pytest.mark.parametrize("merged_on, shipped", [
    ("2026-12-06", False),
    ("2026-12-07", True),
    ("2026-12-08", True),
])
def test_the_freshness_test_is_merged_at_against_the_document_date_minus_one_day(merged_on, shipped):
    got = ruling([merged(5, on=merged_on)], date="2026-12-08")
    assert (got.verdict is Verdict.SHIPPED) is shipped
    assert got.verdict in (Verdict.SHIPPED, Verdict.AMBIGUOUS)


def test_a_long_lived_pr_created_long_before_the_document_ships_on_its_merge_date():
    long_lived = PullSummary(5, PullState.MERGED, BRANCH, "main", "2026-11-13T00:33:08Z", "2026-12-09T19:16:12Z")
    assert ruling([long_lived], date="2026-12-08").verdict is Verdict.SHIPPED


@pytest.mark.parametrize("date", [None, "2026-13-40"])
def test_an_undated_document_with_no_recorded_pr_is_ambiguous_for_a_merged_pr(date):
    got = ruling([merged(5)], date=date)
    assert (got.verdict, got.edit) == (Verdict.AMBIGUOUS, None)
    assert "undated" in got.reason


def test_a_single_merged_pr_into_another_base_is_ambiguous():
    assert ruling([merged(5, base="isaac/feat/parent")]).verdict is Verdict.AMBIGUOUS


@pytest.mark.parametrize("pulls", [
    [opened(1), opened(2)],
    [opened(1), merged(2)],
    [merged(1), merged(2)],
])
def test_two_or_more_open_or_merged_pull_requests_are_ambiguous(pulls):
    got = ruling(pulls)
    assert (got.verdict, got.edit) == (Verdict.AMBIGUOUS, None)


def test_a_full_page_with_no_recorded_pr_is_ambiguous_even_for_one_open_pr():
    assert ruling([opened(1)], truncated=True).verdict is Verdict.AMBIGUOUS


def test_multi_branch_document_does_not_ship_until_every_branch_has_a_merged_pr():
    branches = "feat/a, feat/b"
    a = PullSummary(7, PullState.MERGED, "feat/a", "main", "2026-12-01T10:00:00Z", "2026-12-09" + NOON)
    b = PullSummary(8, PullState.MERGED, "feat/b", "main", "2026-12-01T10:00:00Z", "2026-12-09" + NOON)
    closed_b = PullSummary(8, PullState.CLOSED, "feat/b", "main", "2026-12-01T10:00:00Z", None)
    one_recorded = decide(meta(Status.IN_PROGRESS, pr="7", branch=branches), DAY, (a,), False, "main")
    assert (one_recorded.verdict, one_recorded.edit) == (Verdict.AMBIGUOUS, None)
    closed_second = decide(meta(Status.IN_PROGRESS, pr="7", branch=branches), DAY, (a, closed_b), False, "main")
    assert (closed_second.verdict, closed_second.edit) == (Verdict.AMBIGUOUS, None)
    one_unrecorded = decide(meta(Status.DRAFT, branch=branches), DAY, (a,), False, "main")
    assert (one_unrecorded.verdict, one_unrecorded.edit) == (Verdict.AMBIGUOUS, None)
    both = decide(meta(Status.IN_PROGRESS, pr="7, 8", branch=branches), DAY, (a, b), False, "main")
    assert both.verdict is Verdict.SHIPPED
    both_unrecorded = decide(meta(Status.DRAFT, branch=branches), DAY, (a, b), False, "main")
    assert both_unrecorded.verdict is Verdict.SHIPPED
