"""`pr fix`, `pr update` and `pr describe` announce their steps as numbered stages.

Driven through each command's own entry (`cmd_fix`, `run_describe`, the update
runners) because the narration is wired at those call sites: a stage that prints
but is never recorded would not reach `otto-log`.
"""

import json
import sys
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from conftest import make_ctx  # noqa: E402
from pr_cli_support import _cmd_fix  # noqa: E402
import core.workbench_paths  # noqa: E402
import pr.domains  # noqa: E402
import pr.state  # noqa: E402
from core.trail import Trail  # noqa: E402


def _positions(err):
    return [ln.split("] ")[0].split("[")[1] + " " + ln.split("] ")[1]
            for ln in err.splitlines() if ln.endswith("…")]


def _stage_starts():
    root = core.workbench_paths.trail_dir()
    events = [json.loads(ln) for p in sorted(root.glob("*.jsonl"))
              for ln in p.read_text().splitlines() if ln.strip()]
    return {e["span"]: e["data"]["stage"] for e in events
            if e.get("event_type") == "span_start" and "stage" in (e.get("data") or {})}


def _stage_ends():
    """Each stage span's end: did it carry `failed`."""
    root = core.workbench_paths.trail_dir()
    events = [json.loads(ln) for p in sorted(root.glob("*.jsonl"))
              for ln in p.read_text().splitlines() if ln.strip()]
    return {e["span"]: bool(e["data"].get("failed")) for e in events
            if e.get("event_type") == "span_end" and "stage" in (e.get("data") or {})}


def _fix_state(**review):
    state = pr.state.new_state("repo", "branch", pr_number=1, head_sha="a",
                               worktree_root="/wt")
    pr.state.apply(state, pr.domains.ReviewSummary(
        verdict=pr.domains.ReviewVerdict.CHANGES_REQUESTED.value,
        updated_at="t", **review))
    return state


class TestFixStages:
    @patch("core.publishing.call_entry_point", return_value=0)
    @patch("pr.state.load_state")
    def test_each_pass_is_a_numbered_stage(self, mock_load, _call, capsys):
        mock_load.return_value = _fix_state(finding_counts={"M": 1})
        assert _cmd_fix([], make_ctx(head_sha="abc123")) == 0
        assert _positions(capsys.readouterr().err) == [
            "1/3 Review…", "2/3 CI…", "3/3 Describe…"]

    @patch("core.publishing.call_entry_point", return_value=0)
    @patch("pr.state.load_state")
    def test_a_skipped_pass_takes_no_index(self, mock_load, _call, capsys):
        # A clean verdict about this very commit skips the review pass.
        state = pr.state.new_state("repo", "branch", pr_number=1, head_sha="a",
                                   worktree_root="/wt")
        pr.state.apply(state, pr.domains.ReviewSummary(
            finding_counts={}, verdict=pr.domains.ReviewVerdict.APPROVE.value,
            head_sha="abc123", updated_at="t"))
        mock_load.return_value = state
        assert _cmd_fix([], make_ctx(head_sha="abc123")) == 0
        assert _positions(capsys.readouterr().err) == ["1/3 CI…", "2/3 Describe…"]

    @patch("core.publishing.call_entry_point", return_value=0)
    @patch("pr.state.load_state")
    def test_the_stages_are_recorded_in_the_trail(self, mock_load, _call):
        mock_load.return_value = _fix_state(finding_counts={"M": 1})
        trail = Trail.start(script="test", context={})
        _cmd_fix([], make_ctx(head_sha="abc123"), trail=trail)
        trail.finish()
        assert _stage_starts() == {
            "Review": {"index": 1, "total": 3},
            "CI": {"index": 2, "total": 3},
            "Describe": {"index": 3, "total": 3},
        }

    @patch("core.publishing.call_entry_point", side_effect=RuntimeError("boom"))
    @patch("pr.state.load_state")
    def test_a_pass_that_raises_is_the_failed_stage(self, mock_load, _call, capsys):
        mock_load.return_value = _fix_state(finding_counts={"M": 1})
        try:
            _cmd_fix([], make_ctx(head_sha="abc123"))
        except RuntimeError:
            pass
        else:
            raise AssertionError("the pass's error was swallowed")
        assert "✗ [1/3] Review failed" in capsys.readouterr().err

    @patch("core.publishing.call_entry_point", return_value=1)
    @patch("pr.state.load_state")
    def test_a_pass_that_returns_non_zero_is_the_failed_stage(self, mock_load, _call, capsys):
        mock_load.return_value = _fix_state(finding_counts={"M": 1})
        trail = Trail.start(script="test", context={})
        assert _cmd_fix([], make_ctx(head_sha="abc123"), trail=trail) == 1
        trail.finish()
        err = capsys.readouterr().err
        assert "✗ [1/3] Review failed" in err
        assert "✗ [2/3] CI failed" in err
        assert "✗ [3/3] Describe failed" in err
        assert " done" not in err
        assert _stage_ends() == {"Review": True, "CI": True, "Describe": True}

    @patch("core.publishing.call_entry_point", return_value=0)
    @patch("pr.state.load_state")
    def test_a_pass_that_succeeds_ends_its_span_without_the_failed_mark(
            self, mock_load, _call, capsys):
        mock_load.return_value = _fix_state(finding_counts={"M": 1})
        trail = Trail.start(script="test", context={})
        assert _cmd_fix([], make_ctx(head_sha="abc123"), trail=trail) == 0
        trail.finish()
        assert "failed" not in capsys.readouterr().err
        assert _stage_ends() == {"Review": False, "CI": False, "Describe": False}



class TestDescribeStages:
    def _run(self, worktree, opts=None, *, trail=None, body="old body"):
        import agent.backend
        import pr.describe
        ctx = make_ctx(branch="isaac/feat/x", pr_number=7, worktree_root=worktree,
                       head_sha="aaaa111", target_dir=worktree / "target")
        answer = ("<<<DESCRIPTION>>>\nNEW BODY\n<<<END_DESCRIPTION>>>", 0)
        with patch.object(pr.describe, "_fetch_refusal", return_value=""), \
             patch.object(pr.describe, "_fetch_pr_body", return_value=("t", body)), \
             patch.object(pr.describe, "_git", return_value=""), \
             patch.object(agent.backend, "prompt", return_value=answer), \
             patch.object(pr.describe, "_apply_body", return_value=True), \
             patch.object(pr.describe, "_apply_title", return_value=True):
            return pr.describe.run_describe(
                ctx, opts or pr.describe.DescribeOptions(), trail=trail)

    def test_a_revision_is_fetch_then_revise_then_write(self, worktree, capsys):
        assert self._run(worktree) == 0
        assert _positions(capsys.readouterr().err) == [
            "1/3 Fetch description…", "2/3 Revise…", "3/3 Write…"]

    def test_a_hand_body_never_starts_the_revise_stage(self, worktree, capsys):
        import pr.describe
        opts = pr.describe.DescribeOptions(body="## What\n\nx\n\n## Why\n\ny\n")
        assert self._run(worktree, opts) == 0
        assert _positions(capsys.readouterr().err) == [
            "1/3 Fetch description…", "2/3 Write…"]

    def test_the_stages_are_recorded_in_the_trail(self, worktree):
        trail = Trail.start(script="test", context={})
        self._run(worktree, trail=trail)
        trail.finish()
        assert _stage_starts() == {
            "Fetch description": {"index": 1, "total": 3},
            "Revise": {"index": 2, "total": 3},
            "Write": {"index": 3, "total": 3},
        }


class TestUpdateStages:
    def _run(self, argv, action, *, trail=None, start_rc=0, merge_rc=0, push_rc=0):
        from unittest import mock
        import cli.pr_update
        import core.publishing
        import rebase.commands
        import rebase.inspect
        import rebase.merge
        import rebase.types
        import rebase.update
        from rebase.update import Action, LookupStatus, UpdatePlan
        plan = UpdatePlan(action=action, base="main", lookup=LookupStatus.NO_PR,
                          target_ref="origin/main", lease_expect="abc" * 8)
        ctx = mock.Mock(repo="o/r", pr_number=7, branch="feat")
        ctx.require_worktree.return_value = "/wt"
        with mock.patch("pr.context.resolve", return_value=ctx), \
             mock.patch.object(rebase.update, "gather",
                               return_value=mock.Mock(snapshot=None)), \
             mock.patch.object(rebase.update, "choose", return_value=plan), \
             mock.patch.object(rebase.inspect, "rebase_in_progress", return_value=False), \
             mock.patch.object(rebase.inspect, "merge_in_progress", return_value=False), \
             mock.patch.object(rebase.types, "recorded_target_base", return_value="o/m"), \
             mock.patch.object(rebase.commands, "cmd_start", return_value=start_rc), \
             mock.patch.object(rebase.commands, "cmd_push", return_value=push_rc), \
             mock.patch.object(rebase.merge, "cmd_merge", return_value=merge_rc), \
             mock.patch.object(core.publishing, "held", return_value=False), \
             mock.patch("core.publishing.run"), \
             mock.patch.object(cli.pr_update.Trail, "start",
                               return_value=trail or mock.MagicMock()):
            return cli.pr_update.main(argv)

    def test_a_rebase_that_pushes_is_plan_rebase_push(self, capsys):
        from rebase.update import Action
        assert self._run([], Action.REBASE) == 0
        assert _positions(capsys.readouterr().err) == [
            "1/3 Plan…", "2/3 Rebase…", "3/3 Push…"]

    def test_a_merge_is_plan_then_merge(self, capsys):
        from rebase.update import Action
        assert self._run([], Action.MERGE) == 0
        assert _positions(capsys.readouterr().err) == ["1/3 Plan…", "2/3 Merge…"]

    def test_a_fix_run_never_starts_the_push_stage(self, capsys):
        from rebase.update import Action
        assert self._run(["--fix"], Action.REBASE) == 0
        assert _positions(capsys.readouterr().err) == ["1/3 Plan…", "2/3 Rebase…"]

    def test_the_stages_are_recorded_in_the_trail(self):
        from rebase.update import Action
        trail = Trail.start(script="test", context={})
        self._run([], Action.REBASE, trail=trail)
        trail.finish()
        assert _stage_starts() == {
            "Plan": {"index": 1, "total": 3},
            "Rebase": {"index": 2, "total": 3},
            "Push": {"index": 3, "total": 3},
        }

    def test_a_rebase_that_stops_is_the_failed_stage_and_never_pushes(self, capsys):
        from rebase.update import Action
        assert self._run([], Action.REBASE, start_rc=3) == 3
        err = capsys.readouterr().err
        assert "✗ [2/3] Rebase failed" in err
        assert _positions(err) == ["1/3 Plan…", "2/3 Rebase…"]

    def test_a_merge_that_stops_is_the_failed_stage(self, capsys):
        from rebase.update import Action
        assert self._run([], Action.MERGE, merge_rc=3) == 3
        assert "✗ [2/3] Merge failed" in capsys.readouterr().err

    def test_a_refused_push_after_a_rebase_is_the_failed_stage(self, capsys):
        from rebase.update import Action
        assert self._run([], Action.REBASE, push_rc=4) == 4
        assert "✗ [3/3] Push failed" in capsys.readouterr().err

    def test_a_refused_push_only_run_is_the_failed_stage(self, capsys):
        assert self._run(["--push-only"], None, push_rc=4) == 4
        assert "✗ [1/3] Push failed" in capsys.readouterr().err
