"""Tests for what each domain says about itself, and the one transition it owns.

Mostly render_status and readiness. `CommentsSummary.move_to_resolved` is the
exception: it is the only place a domain changes its own counts, and the tally
it maintains is what `pr status` reports, so the arithmetic is pinned here
rather than only through the pass that calls it.
"""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from conftest import readiness_state
import pr.domains
import pr.state
from pr.ci_failures import RunState
from pr.comments_state import ThreadState
from core.proc import CmdResult

# When the run being described happened. Any non-empty stamp means "written",
# which is the only thing render_status and readiness read it for.
_REBASE_RUN = "2026-06-20T00:00:00Z"


# ── The protocol ──────────────────────────────────────────────────────────


def test_a_domain_that_declares_nothing_says_nothing():
    """The default is silence, so a domain opts in to both by overriding."""
    d = pr.domains.Domain(updated_at="t")
    assert d.render_status() == []
    assert d.readiness(readiness_state()) == pr.domains.Readiness()


@pytest.mark.parametrize("name,cls", sorted(pr.state._domains().items()))
def test_every_domain_is_handed_the_state_it_is_judging(name, cls):
    """The fold passes the state, so a rule may read a fact no domain owns.

    Whether a PR exists is `identity.pr_number` on the envelope, and a domain
    that needs it would otherwise have to persist its own copy at write time —
    a duplicate of the envelope's field that goes stale as soon as a PR opens
    after the last write. Asserted over the whole registry rather than one
    class: a domain added later must take the argument too, or the fold cannot
    call it.
    """
    seen = {}

    class _Probe(cls):
        def readiness(self, state):
            seen["pr_number"] = state.identity.pr_number
            return pr.domains.Readiness()

    state = readiness_state(pr_number=4321)
    setattr(state, name, _Probe())
    pr.state.merge_readiness(state)
    assert seen == {"pr_number": 4321}


@pytest.mark.parametrize("name,cls", sorted(pr.state._domains().items()))
def test_an_unwritten_domain_blocks_nothing(name, cls):
    """A state nobody has written yet reports "not checked", never a blocker.

    Every domain in the registry answers both questions, and an unstamped one
    answers them the same way: it cannot have measured anything wrong, so the
    only thing it may contribute is an unchecked entry.
    """
    answer = cls().readiness(readiness_state())
    assert answer.blockers == ()
    cls().render_status()


# ── Readiness.render ──────────────────────────────────────────────────


def test_readiness_render_ready():
    assert pr.domains.Readiness().render() == "**Merge readiness**: ready"


def test_readiness_render_blockers_are_the_wrong_we_looked_at():
    line = pr.domains.Readiness(
        blockers=("CI failing", "2 must-fix finding(s)"),
    ).render()
    assert line == "**Merge readiness**: blocked — CI failing; 2 must-fix finding(s)"


def test_readiness_render_names_unchecked_last_as_one_clause():
    """"we did not look" is a different claim from "we looked and it is wrong"."""
    line = pr.domains.Readiness(
        blockers=("CI failing",),
        unchecked=("review", "comments"),
    ).render()
    assert line == (
        "**Merge readiness**: blocked — CI failing; not checked: review, comments"
    )


def test_readiness_render_unchecked_only():
    line = pr.domains.Readiness(unchecked=("CI", "review")).render()
    assert line == "**Merge readiness**: blocked — not checked: CI, review"


# ── CIDomain ──────────────────────────────────────────────────────────────


def test_ci_render_not_checked():
    assert pr.domains.CIDomain().render_status() == ["**CI**: not checked yet"]


def test_ci_render_success():
    lines = pr.domains.CIDomain(
        conclusion="success", failure_count=0, updated_at="t",
    ).render_status()
    assert "green" in lines[0]
    assert "success" in lines[0]


def test_ci_render_failure_with_kinds():
    lines = pr.domains.CIDomain(
        conclusion="failure", failure_count=3,
        failure_kinds={"test": 2, "lint": 1}, updated_at="t",
    ).render_status()
    assert "red" in lines[0]
    assert "3 failure(s)" in lines[0]
    assert any("lint: 1" in l for l in lines)
    assert any("test: 2" in l for l in lines)


def test_ci_render_with_run_number():
    lines = pr.domains.CIDomain(
        conclusion="failure", failure_count=1, last_run_number=42, updated_at="t",
    ).render_status()
    assert any("run #42" in l for l in lines)


def test_ci_readiness_unchecked():
    assert pr.domains.CIDomain().readiness(readiness_state()).unchecked == ("CI",)


def test_ci_readiness_failing():
    ci = pr.domains.CIDomain(conclusion="failure", updated_at="t")
    assert ci.readiness(readiness_state()).blockers == ("CI failing",)


def test_ci_readiness_green():
    ci = pr.domains.CIDomain(conclusion="success", updated_at="t")
    assert ci.readiness(readiness_state()) == pr.domains.Readiness()


def test_ci_readiness_treats_a_non_success_conclusion_as_failing():
    """Cancelled and timed_out are not success, and neither may merge."""
    ci = pr.domains.CIDomain(conclusion="cancelled", updated_at="t")
    assert ci.readiness(readiness_state()).blockers == ("CI failing",)


# ── ReviewSummary ─────────────────────────────────────────────────────────


def test_review_render_not_run():
    assert pr.domains.ReviewSummary().render_status() == ["**Review**: not run yet"]


def test_review_render_error():
    lines = pr.domains.ReviewSummary(
        review_type="full", verdict=pr.domains.ReviewVerdict.APPROVE.value,
        status=pr.domains.ReviewStatus.ERROR.value, updated_at="t",
    ).render_status()
    assert "[ERROR]" in lines[0]


def test_review_render_completed():
    lines = pr.domains.ReviewSummary(
        review_type="full", verdict=pr.domains.ReviewVerdict.APPROVE.value,
        status=pr.domains.ReviewStatus.COMPLETED.value, updated_at="t",
    ).render_status()
    assert "[ERROR]" not in lines[0]


def test_review_render_empty_status():
    lines = pr.domains.ReviewSummary(
        review_type="full", verdict=pr.domains.ReviewVerdict.APPROVE.value, updated_at="t",
    ).render_status()
    assert "[ERROR]" not in lines[0]


def test_review_render_an_old_disapprove_value_as_stored():
    line = pr.domains.ReviewSummary(
        review_type="full", verdict="disapprove",
        status=pr.domains.ReviewStatus.ERROR.value, updated_at="t",
    ).render_status()[0]
    assert ": disapprove" in line
    assert "[ERROR]" in line
    assert "[DISAPPROVED]" not in line


def test_review_render_with_findings():
    lines = pr.domains.ReviewSummary(
        review_type="pr", finding_counts={"M": 2, "S": 1},
        verdict=pr.domains.ReviewVerdict.CHANGES_REQUESTED.value, updated_at="t",
    ).render_status()
    assert any("findings:" in l for l in lines)
    assert any("M: 2" in l for l in lines)


def test_review_render_with_cost():
    lines = pr.domains.ReviewSummary(
        review_type="pr", cost_usd=1.23, updated_at="t",
    ).render_status()
    assert any("$1.23" in l for l in lines)


def test_review_render_partial_with_failure_detail():
    lines = pr.domains.ReviewSummary(
        review_type="pr", verdict=pr.domains.ReviewVerdict.CHANGES_REQUESTED.value,
        status=pr.domains.ReviewStatus.PARTIAL.value,
        failure_detail="2/8 groups failed: quota exhausted (429), agent hit max turns (5)",
        finding_counts={"M": 3, "S": 2}, cost_usd=4.50, updated_at="t",
    ).render_status()
    assert any("PARTIAL" in line for line in lines)
    assert any("2/8 groups failed" in line for line in lines)
    assert any("recover" in line for line in lines)


def test_review_render_error_with_failure_detail():
    lines = pr.domains.ReviewSummary(
        review_type="pr", status=pr.domains.ReviewStatus.ERROR.value,
        failure_detail="all groups failed: quota exhausted (429)",
        cost_usd=2.10, updated_at="t",
    ).render_status()
    assert any("ERROR" in line for line in lines)
    assert any("all groups failed" in line for line in lines)
    assert any("recover" in line for line in lines)


def test_review_render_partial_without_recovery_omits_the_hint():
    """A degraded run whose failures would repeat is not offered a recovery.

    The dashboard reads the same verdict the review document does, so the two
    cannot disagree about whether `--recover` is worth running.
    """
    lines = pr.domains.ReviewSummary(
        review_type="pr", status=pr.domains.ReviewStatus.PARTIAL.value,
        failure_detail="1/8 groups failed: agent error: Prompt is too long",
        recoverable=False, cost_usd=4.50, updated_at="t",
    ).render_status()
    assert any("PARTIAL" in line for line in lines)
    assert not any("recover" in line for line in lines)


def test_review_render_partial_keeps_the_hint_when_recovery_is_unknown():
    """State written before the field existed keeps the hint it always had."""
    lines = pr.domains.ReviewSummary(
        review_type="pr", status=pr.domains.ReviewStatus.PARTIAL.value,
        failure_detail="2/8 groups failed: quota exhausted (429)",
        cost_usd=4.50, updated_at="t",
    ).render_status()
    assert any("recover" in line for line in lines)


def test_review_render_complete_no_recover_hint():
    lines = pr.domains.ReviewSummary(
        review_type="pr", verdict=pr.domains.ReviewVerdict.APPROVE.value,
        status=pr.domains.ReviewStatus.COMPLETED.value,
        finding_counts={}, cost_usd=3.00, updated_at="t",
    ).render_status()
    assert not any("recover" in line for line in lines)
    assert not any("PARTIAL" in line or "ERROR" in line for line in lines)


def test_review_readiness_unchecked():
    assert pr.domains.ReviewSummary().readiness(readiness_state()).unchecked == ("review",)


def test_review_readiness_must_fix_findings():
    rev = pr.domains.ReviewSummary(finding_counts={"M": 2, "S": 1}, updated_at="t")
    assert rev.readiness(readiness_state()).blockers == ("must-fix findings",)


def test_review_readiness_ignores_non_blocking_findings():
    rev = pr.domains.ReviewSummary(finding_counts={"S": 3, "N": 1}, updated_at="t")
    assert rev.readiness(readiness_state()) == pr.domains.Readiness()


@pytest.mark.parametrize("status", [
    pr.domains.ReviewStatus.PARTIAL.value, pr.domains.ReviewStatus.ERROR.value,
])
def test_review_readiness_incomplete_run(status):
    """A run that did not finish has not cleared the PR, whatever it found."""
    rev = pr.domains.ReviewSummary(status=status, updated_at="t")
    assert rev.readiness(readiness_state()).blockers == ("review incomplete",)


def test_review_readiness_reports_findings_and_incompleteness_together():
    rev = pr.domains.ReviewSummary(
        finding_counts={"M": 1}, status=pr.domains.ReviewStatus.PARTIAL.value,
        updated_at="t",
    )
    assert rev.readiness(readiness_state()).blockers == ("must-fix findings", "review incomplete")


# ── CommentsSummary ───────────────────────────────────────────────────────


def test_comments_render_not_checked():
    assert pr.domains.CommentsSummary().render_status() == ["**Comments**: not checked yet"]


def test_comments_render_with_threads():
    lines = pr.domains.CommentsSummary(
        total_threads=5, by_state={"new": 2, "resolved": 3}, updated_at="t",
    ).render_status()
    assert "5 thread(s)" in lines[0]
    assert any("new: 2" in l for l in lines)
    assert any("resolved: 3" in l for l in lines)


def test_comments_render_names_top_level_feedback_still_owed():
    lines = pr.domains.CommentsSummary(
        owed_review_bodies=1, owed_issue_comments=2, updated_at="t",
    ).render_status()
    assert lines == ["**Comments**: 0 thread(s)",
                     "  1 unanswered review body, 2 unanswered PR comments"]


def test_comments_render_with_blocking_reviewers():
    lines = pr.domains.CommentsSummary(
        total_threads=1, blocking_reviewers=["alice", "bob"], updated_at="t",
    ).render_status()
    assert any("blocking: alice, bob" in l for l in lines)


def test_comments_readiness_unchecked():
    assert pr.domains.CommentsSummary().readiness(readiness_state()).unchecked == ("comments",)


def test_comments_readiness_blocking_reviewers():
    c = pr.domains.CommentsSummary(blocking_reviewers=["alice"], updated_at="t")
    assert c.readiness(readiness_state()).blockers == ("blocking reviewers",)


def test_comments_readiness_clean():
    c = pr.domains.CommentsSummary(total_threads=3, updated_at="t")
    assert c.readiness(readiness_state()) == pr.domains.Readiness()


# ── CommentsSummary.move_to_resolved ──────────────────────────────────────


def _tallied(**by_state):
    return pr.domains.CommentsSummary(by_state=dict(by_state), updated_at="before")


def test_a_resolved_thread_leaves_the_bucket_it_arrived_in():
    c = _tallied(new=2, resolved=1)
    c.move_to_resolved([ThreadState.NEW], updated_at="after")
    assert c.by_state == {"new": 1, "resolved": 2}


def test_threads_from_several_buckets_all_land_in_one():
    c = _tallied(new=1, contested=1, addressed=1)
    c.move_to_resolved(
        [ThreadState.NEW, ThreadState.CONTESTED, ThreadState.ADDRESSED],
        updated_at="after",
    )
    assert c.by_state == {"new": 0, "contested": 0, "addressed": 0, "resolved": 3}


def test_a_prior_of_resolved_is_not_counted_twice():
    """The caller can name a thread that was already resolved when it arrived.

    Such a thread carries its post-resolve state and its pre-resolve
    `is_resolved`, so the resolve pass sees it as unresolved and reports it.
    Counting it would credit one resolution twice.
    """
    c = _tallied(resolved=1)
    c.move_to_resolved([ThreadState.RESOLVED], updated_at="after")
    assert c.by_state == {"resolved": 1}
    assert c.updated_at == "before"


def test_the_stamp_is_applied_only_when_something_moved():
    c = _tallied(new=1)
    c.move_to_resolved([], updated_at="after")
    assert c.updated_at == "before"
    c.move_to_resolved([ThreadState.NEW], updated_at="after")
    assert c.updated_at == "after"


def test_a_bucket_with_nothing_left_warns_rather_than_going_negative():
    c = _tallied(new=0)
    with patch("core.log.warn") as warn:
        c.move_to_resolved([ThreadState.NEW], updated_at="after")
    assert c.by_state == {"new": 0, "resolved": 1}
    assert "no new left to move" in warn.call_args[0][0]


def test_a_bucket_the_snapshot_never_had_warns_too():
    c = _tallied()
    with patch("core.log.warn") as warn:
        c.move_to_resolved([ThreadState.NEW], updated_at="after")
    assert c.by_state == {"resolved": 1}
    assert warn.called


def test_the_move_reads_back_through_render_status():
    c = pr.domains.CommentsSummary(
        total_threads=2, by_state={"new": 2}, updated_at="before",
    )
    c.move_to_resolved([ThreadState.NEW, ThreadState.NEW], updated_at="after")
    lines = c.render_status()
    assert any("new: 0" in l for l in lines)
    assert any("resolved: 2" in l for l in lines)


# ── TriageSummary ─────────────────────────────────────────────────────────


def test_triage_render_not_run():
    assert pr.domains.TriageSummary().render_status() == ["**Triage**: not run yet"]


def test_triage_render_with_data():
    result = pr.domains.TriageSummary(
        total=5, actionable=2, valid=1, questions=1, updated_at="2024-01-01T00:00:00Z",
    ).render_status()
    assert len(result) == 1
    assert "5 threads" in result[0]
    assert "2 actionable" in result[0]
    assert "1 valid" in result[0]
    assert "1 questions" in result[0]


# ── RebaseSummary ─────────────────────────────────────────────────────────


def test_rebase_render_not_run():
    assert pr.domains.RebaseSummary().render_status() == ["**Rebase**: not run yet"]


def test_rebase_render_completed_with_conflicts():
    result = pr.domains.RebaseSummary(
        status="completed", target_base="origin/main", commits_replayed=3,
        conflicts_resolved=2, files_resolved=["a.py", "b.py"],
        force_pushed=True, updated_at=_REBASE_RUN,
    ).render_status()
    assert len(result) >= 1
    assert "2 file(s)" in result[0]
    assert "3 commit(s)" in result[0]
    assert "force-pushed" in result[0]


def test_rebase_render_clean():
    result = pr.domains.RebaseSummary(
        status="completed", target_base="origin/main", commits_replayed=5,
        conflicts_resolved=0, files_resolved=[],
        force_pushed=True, updated_at=_REBASE_RUN,
    ).render_status()
    assert len(result) >= 1
    assert "clean" in result[0].lower()


def test_rebase_render_not_pushed():
    result = pr.domains.RebaseSummary(
        status="completed", target_base="origin/main", commits_replayed=3,
        conflicts_resolved=1, files_resolved=["a.py"],
        force_pushed=False, updated_at=_REBASE_RUN,
    ).render_status()
    assert "force-pushed" not in result[0]


# passes-at-base: the resolved-count wording this change was careful to keep
def test_rebase_render_counts_every_conflict_as_resolved_here():
    """There is no second class of conflict to report.

    rerere is held off for the whole rebase, so a run resolves every conflict it
    meets and none is carried in from a recorded resolution.
    """
    result = pr.domains.RebaseSummary(
        status="completed", target_base="origin/main", commits_replayed=3,
        conflicts_resolved=1, files_resolved=["a.py"],
        force_pushed=True, updated_at=_REBASE_RUN,
    ).render_status()
    assert "resolved 1 file(s)" in result[0]
    assert "recorded resolution" not in result[0]


# passes-at-base: the clean-rebase wording never carried a replay clause
def test_rebase_render_says_nothing_about_replays_on_a_clean_run():
    """The clean-rebase wording, which never had a replay clause to drop."""
    result = pr.domains.RebaseSummary(
        status="completed", target_base="origin/main", commits_replayed=5,
        conflicts_resolved=0, files_resolved=[],
        force_pushed=True, updated_at=_REBASE_RUN,
    ).render_status()
    assert "clean rebase" in result[0]
    assert "recorded resolution" not in result[0]


def test_rebase_render_conflicts():
    result = pr.domains.RebaseSummary(
        status="conflicts", updated_at=_REBASE_RUN,
    ).render_status()
    assert len(result) == 1
    assert "conflicts" in result[0].lower()
    assert "pr update --fix" in result[0]


def test_rebase_render_stale_files():
    result = pr.domains.RebaseSummary(
        status="completed", target_base="origin/main", commits_replayed=3,
        conflicts_resolved=1, files_resolved=["pnpm-lock.yaml"],
        files_stale=["pnpm-lock.yaml"],
        force_pushed=True, updated_at=_REBASE_RUN,
    ).render_status()
    assert len(result) == 2
    assert "not regenerated" in result[1]
    assert "pnpm-lock.yaml" in result[1]


def test_rebase_render_no_stale_line_when_clean():
    r = pr.domains.RebaseSummary(
        status="completed", target_base="origin/main", commits_replayed=1,
        conflicts_resolved=0, files_resolved=[],
        force_pushed=True, updated_at=_REBASE_RUN,
    )
    assert len(r.render_status()) == 1


def test_rebase_render_aborted():
    result = pr.domains.RebaseSummary(
        status="aborted", updated_at=_REBASE_RUN,
    ).render_status()
    assert result == ["**Rebase**: aborted, tree clean"]


def test_rebase_render_already_landed():
    """A refusal is not a completed rebase — the dashboard has to say which."""
    result = pr.domains.RebaseSummary(
        status=pr.domains.RebaseStatus.ALREADY_LANDED.value,
        updated_at=_REBASE_RUN,
    ).render_status()
    assert len(result) == 1
    assert "already landed" in result[0]
    assert "pr update --force-landed" in result[0]


def test_rebase_render_unrelated_history():
    r = pr.domains.RebaseSummary(
        status=pr.domains.RebaseStatus.UNRELATED_HISTORY.value,
        updated_at=_REBASE_RUN,
    )
    assert "shares no history" in r.render_status()[0]


def test_rebase_render_conflicts_over_budget():
    r = pr.domains.RebaseSummary(
        status=pr.domains.RebaseStatus.CONFLICTS_OVER_BUDGET.value,
        updated_at=_REBASE_RUN,
    )
    assert "too many conflicts" in r.render_status()[0]


def test_rebase_summary_legacy_state_defaults_strategy_to_rebase():
    from core.serde import from_dict
    summary = from_dict(pr.domains.RebaseSummary, {
        "status": "completed", "updated_at": _REBASE_RUN,
    })
    assert summary.strategy == "rebase"
    assert "clean rebase" in summary.render_status()[0]


def test_merge_summary_renders_pushed():
    result = pr.domains.RebaseSummary(
        status="completed", target_base="origin/main", strategy="merge",
        force_pushed=True, updated_at=_REBASE_RUN,
    ).render_status()
    assert result[0] == "**Update (merge)**: merged origin/main, pushed"
    assert "clean rebase" not in result[0]


def test_merge_summary_renders_not_pushed():
    result = pr.domains.RebaseSummary(
        status="completed", target_base="origin/main", strategy="merge",
        force_pushed=False, updated_at=_REBASE_RUN,
    ).render_status()
    assert result[0] == "**Update (merge)**: merged origin/main (not pushed)"


def test_merge_summary_renders_conflicts_paused():
    result = pr.domains.RebaseSummary(
        status="conflicts", strategy="merge", updated_at=_REBASE_RUN,
    ).render_status()
    assert result == ["**Update (merge)**: merge conflicts — paused"]


def test_merge_summary_renders_aborted():
    result = pr.domains.RebaseSummary(
        status="aborted", strategy="merge", updated_at=_REBASE_RUN,
    ).render_status()
    assert result == ["**Update (merge)**: aborted, tree clean"]


def test_merge_summary_renders_stale_and_one_sided():
    result = pr.domains.RebaseSummary(
        status="completed", target_base="origin/main", strategy="merge",
        files_stale=["pnpm-lock.yaml"], files_one_sided=["a.py"],
        force_pushed=False, updated_at=_REBASE_RUN,
    ).render_status()
    assert result[0] == "**Update (merge)**: merged origin/main (not pushed)"
    assert "not regenerated" in result[1]
    assert "pnpm-lock.yaml" in result[1]
    assert "resolved to one side: a.py" in result[2]
    assert "review before pushing" in result[2]


def test_merge_summary_suppresses_review_hint_once_pushed():
    result = pr.domains.RebaseSummary(
        status="completed", target_base="origin/main", strategy="merge",
        files_one_sided=["a.py"], force_pushed=True, updated_at=_REBASE_RUN,
    ).render_status()
    assert "resolved to one side: a.py" in result[1]
    assert "review before pushing" not in result[1]


def test_every_refusal_status_renders_as_a_refusal():
    """A refusal status the table forgets renders as a completed rebase.

    `render_status` falls through to the success branch for any status it does
    not name, so a new refusal added to `pr update` without a row here would
    report a clean rebase that never ran.
    """
    non_refusals = {
        pr.domains.RebaseStatus.COMPLETED,
        pr.domains.RebaseStatus.CONFLICTS,
        pr.domains.RebaseStatus.ABORTED,
    }
    refusals = set(pr.domains.RebaseStatus) - non_refusals
    for status in refusals:
        r = pr.domains.RebaseSummary(
            status=status.value, updated_at=_REBASE_RUN,
        )
        assert "refused" in r.render_status()[0], status


# ── PushDomain ────────────────────────────────────────────────────────────


@patch("git.client.run")
def test_push_observed_up_to_date(mock_run):
    mock_run.return_value = CmdResult(0, "0\n")
    assert pr.domains.PushDomain.observed(Path("/repo"), "main", updated_at="t").ahead == 0


@patch("git.client.run")
def test_push_observed_counts_ahead_commits(mock_run):
    """Range direction matters — an inverted range counts the wrong side."""
    mock_run.return_value = CmdResult(0, "3\n")
    push = pr.domains.PushDomain.observed(Path("/repo"), "feat/branch", updated_at="t")
    assert push.ahead == 3
    assert mock_run.call_args.args == (
        "rev-list", "--count", "origin/feat/branch..HEAD",
    )
    assert mock_run.call_args.kwargs["cwd"] == Path("/repo")


@patch("git.client.run")
def test_push_observed_nonzero_returncode_is_unpushed(mock_run):
    """Branch never pushed — git rev-list exits non-zero."""
    mock_run.return_value = CmdResult(128, "", "fatal: unknown revision\n")
    push = pr.domains.PushDomain.observed(Path("/repo"), "untracked", updated_at="t")
    assert push.ahead is None


@patch("git.client.run")
def test_push_observed_non_digit_output_is_unpushed(mock_run):
    mock_run.return_value = CmdResult(0, "not-a-number\n")
    assert pr.domains.PushDomain.observed(Path("/repo"), "main", updated_at="t").ahead is None


@patch("git.client.run")
def test_push_observed_stamps_the_write_it_was_given(mock_run):
    mock_run.return_value = CmdResult(0, "0\n")
    push = pr.domains.PushDomain.observed(Path("/repo"), "main", updated_at="2026-08-01T00:00:00Z")
    assert push.updated_at == "2026-08-01T00:00:00Z"


@pytest.mark.parametrize("ahead,expected", [
    (None, "**Push**: branch not pushed to remote"),
    (0, "**Push**: up to date"),
    (4, "**Push**: 4 commit(s) not pushed"),
])
def test_push_renders_each_state(ahead, expected):
    assert pr.domains.PushDomain(ahead=ahead, updated_at="t").render_status() == [expected]


def test_push_says_nothing_until_it_is_observed():
    """An unobserved push domain is silent, not "never pushed"."""
    assert pr.domains.PushDomain().render_status() == []


def test_push_readiness_up_to_date():
    assert pr.domains.PushDomain(ahead=0, updated_at="t").readiness(readiness_state()) == pr.domains.Readiness()


def test_push_readiness_counts_unpushed_commits():
    push = pr.domains.PushDomain(ahead=2, updated_at="t")
    assert push.readiness(readiness_state()).blockers == ("2 unpushed commit(s)",)


def test_push_readiness_branch_never_pushed():
    push = pr.domains.PushDomain(ahead=None, updated_at="t")
    assert push.readiness(readiness_state()).blockers == ("branch not pushed",)


def test_push_readiness_unobserved_blocks_nothing():
    assert pr.domains.PushDomain().readiness(readiness_state()) == pr.domains.Readiness()


# ── Which commit a verdict is about ─────────────────────────────────────────
#
# `pr fix` decides whether to run a pass from these domains, so a domain has to
# be able to say which commit its answer was measured against. The default is
# "cannot say", which `describes` reads as no rather than as a match.


def test_a_domain_that_records_no_commit_says_so():
    assert pr.domains.Domain(updated_at="t").verdict_sha() == ""


@pytest.mark.parametrize("mine,asked", [
    ("abc123", "def456"),   # a verdict about another commit
    ("", "def456"),         # a verdict that names no commit
    ("abc123", ""),         # a caller that could not resolve HEAD
    ("", ""),               # both unknown — must not read as equal
])
def test_describes_is_false_unless_both_sides_name_the_same_commit(mine, asked):
    assert not pr.domains.ReviewSummary(head_sha=mine, updated_at="t").describes(asked)


def test_describes_is_true_for_the_commit_it_was_measured_on():
    assert pr.domains.ReviewSummary(head_sha="abc123", updated_at="t").describes("abc123")


def test_review_reports_the_commit_it_reviewed():
    assert pr.domains.ReviewSummary(head_sha="abc123").verdict_sha() == "abc123"


def test_describes_is_true_for_a_covered_fix_commit():
    assert pr.domains.ReviewSummary(
        head_sha="0ldc0mmit", reviewed_through="abc123", updated_at="t",
    ).describes("abc123")


def test_review_reports_the_covered_commit_as_its_verdict():
    assert pr.domains.ReviewSummary(
        head_sha="0ldc0mmit", reviewed_through="abc123",
    ).verdict_sha() == "abc123"


def test_ci_reports_the_commit_of_its_latest_run():
    """Read off the run, so it cannot drift from `latest_run_id`."""
    ci = pr.domains.CIDomain(updated_at="t", latest_run_id=7)
    ci.runs[7] = RunState(run_id=7, run_number=1, head_sha="abc123",
                          status="completed", conclusion="success",
                          fetched_at="t", failures={})
    assert ci.verdict_sha() == "abc123"


def test_ci_says_nothing_when_the_run_its_pointer_names_is_gone():
    """A dangling pointer is unknown, not a match.

    `_MAX_RUNS` pruning always keeps the newest run, so `latest_run_id` is not
    normally left dangling — this is the defensive read for a truncated or
    hand-edited state file, where the alternative is a KeyError on a cache.
    """
    ci = pr.domains.CIDomain(updated_at="t", latest_run_id=999)
    assert ci.verdict_sha() == ""
    assert not ci.describes("abc123")


def test_ci_says_nothing_before_any_run_is_stored():
    assert pr.domains.CIDomain(updated_at="t").verdict_sha() == ""


def test_ci_that_could_not_be_fully_read_is_unchecked_not_ready():
    """"Nobody can tell" is a different answer from "nothing failed"."""
    domain = pr.domains.CIDomain(
        updated_at="2026-01-01T00:00:00Z", conclusion="success",
        unread=["the commit's check rollup could not be read"])
    answer = domain.readiness(readiness_state())
    assert answer.unchecked == ("CI",)
    assert answer.blockers == ()


def test_a_real_failure_outranks_an_incomplete_read():
    """A conclusion of "failure" is evidence; an unrelated unread reason must not soften it to merely unchecked."""
    domain = pr.domains.CIDomain(
        updated_at="2026-01-01T00:00:00Z", conclusion="failure",
        unread=["a different run's payload could not be fetched"])
    answer = domain.readiness(readiness_state())
    assert answer.blockers == ("CI failing",)
    assert answer.unchecked == ()


# passes-at-base: back-compat — the green path must survive the unread guard
def test_ci_read_in_full_and_green_is_ready():
    domain = pr.domains.CIDomain(updated_at="2026-01-01T00:00:00Z", conclusion="success")
    assert domain.readiness(readiness_state()) == pr.domains.Readiness()
