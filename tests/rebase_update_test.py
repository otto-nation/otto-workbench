"""Tests for rebase.update — the mechanical update-branch chooser."""

import sys
from pathlib import Path
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from core.errors import OperatorError  # noqa: E402
from core.proc import CmdResult  # noqa: E402
import git.client  # noqa: E402
from rebase.pr_snapshot import LookupStatus, PRSnapshot  # noqa: E402
from rebase.update import Action, Strategy, UpdateFacts, choose, gather  # noqa: E402


def _facts(*, snapshot, merges=False, default="main", remote_sha="abc"):
    return UpdateFacts(
        snapshot=snapshot,
        default_branch=default,
        merge_commits_from_trunk=merges,
        remote_sha=remote_sha,
    )


def _open(**kwargs):
    fields = dict(state="OPEN", number=7, url="https://gh/7",
                  lookup=LookupStatus.FOUND)
    fields.update(kwargs)
    return PRSnapshot(**fields)


class TestUnknownNeverMeansNoPr:
    def test_unknown_holds(self):
        plan = choose(_facts(snapshot=PRSnapshot(lookup=LookupStatus.UNKNOWN)))
        assert plan.action is Action.HOLD
        assert plan.hold_reason == "unknown_pr"

    def test_no_pr_rebases(self):
        plan = choose(_facts(snapshot=PRSnapshot(lookup=LookupStatus.NO_PR)))
        assert plan.action is Action.REBASE


class TestLandedPrsHold:
    def test_merged_holds(self):
        plan = choose(_facts(snapshot=_open(state="MERGED")))
        assert plan.action is Action.HOLD
        assert plan.hold_reason == "pr_merged"

    def test_closed_holds(self):
        plan = choose(_facts(snapshot=_open(state="CLOSED")))
        assert plan.action is Action.HOLD
        assert plan.hold_reason == "pr_closed"


class TestReadyPrMerges:
    def test_ready_open_pr_merges_even_with_empty_reviews(self):
        plan = choose(_facts(snapshot=_open(is_draft=False)))
        assert plan.action is Action.MERGE

    def test_draft_with_no_reviewers_rebases(self):
        plan = choose(_facts(snapshot=_open(is_draft=True)))
        assert plan.action is Action.REBASE

    def test_draft_with_reviews_merges(self):
        plan = choose(_facts(snapshot=_open(is_draft=True, has_reviews=True)))
        assert plan.action is Action.MERGE


class TestOverrides:
    def test_explicit_rebase_on_a_ready_pr_rebases(self):
        plan = choose(_facts(snapshot=_open()), Strategy.REBASE)
        assert plan.action is Action.REBASE

    def test_explicit_rebase_with_trunk_merges_holds(self):
        plan = choose(_facts(snapshot=_open(), merges=True), Strategy.REBASE)
        assert plan.action is Action.HOLD
        assert plan.hold_reason == "rebase_with_merges"

    def test_explicit_merge_merges(self):
        plan = choose(_facts(snapshot=PRSnapshot(lookup=LookupStatus.NO_PR)),
                      Strategy.MERGE)
        assert plan.action is Action.MERGE

    def test_trunk_merges_under_auto_merge(self):
        plan = choose(_facts(snapshot=PRSnapshot(lookup=LookupStatus.NO_PR),
                             merges=True))
        assert plan.action is Action.MERGE


class TestStackedVsRelease:
    def test_non_default_base_without_review_rebases(self):
        plan = choose(_facts(snapshot=_open(is_draft=True, base_ref="parent")))
        assert plan.action is Action.REBASE

    def test_non_default_base_with_review_holds(self):
        plan = choose(_facts(snapshot=_open(is_draft=False, base_ref="release/2")))
        assert plan.action is Action.HOLD
        assert plan.hold_reason == "ambiguous_base"


class TestGatherFetch:
    def test_a_failed_fetch_is_not_swallowed(self):
        ctx = mock.Mock(branch="feat", pr_number=0)
        failed = CmdResult(returncode=128, stderr="could not read")
        with mock.patch.object(git.client, "run", return_value=failed):
            with pytest.raises(OperatorError, match="git fetch origin failed: could not read"):
                gather("/wt", ctx, fetch=True)

    def test_plan_skips_fetch(self):
        ctx = mock.Mock(branch="feat", pr_number=0)
        with mock.patch.object(git.client, "run") as run, \
             mock.patch("rebase.pr_snapshot.fetch",
                        return_value=PRSnapshot(lookup=LookupStatus.NO_PR)), \
             mock.patch("git.topology.default_branch", return_value="main"), \
             mock.patch("pr.context.base_branch", return_value="main"), \
             mock.patch.object(git.client, "lines", return_value=[]), \
             mock.patch.object(git.client, "out", return_value=""):
            facts = gather("/wt", ctx, fetch=False)
        run.assert_not_called()
        assert facts.default_branch == "main"
