"""`pr comments` and `pr ci` announce their steps as numbered stages.

Driven through `run_threads` and `ci_check.run_ci` for the same reason the stage
owner is tested at its own seam: the narration is wired at these call sites, and
a stage that prints but is never recorded would not reach `otto-log`.
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

# `_no_published_summary` is autouse: imported so pytest applies it here,
# never referenced by name.
from review_threads_support import _no_published_summary  # noqa: E402,F401
from conftest import make_ctx
from gh.pr_data import PRData
import agent.invoke
import cli.review_threads
import core.workbench_paths
import fix.comments
import pr.ci_check
import pr.comments
import pr.thread_context
from core.trail import Trail
from pr.thread_models import CommentFixResult
import review.comment_threads

DECOMPOSED = json.dumps({"threads": [], "comment_items": []})


def _ctx(tmp_path):
    work = tmp_path / "wt"
    (work / ".git").mkdir(parents=True, exist_ok=True)
    return make_ctx(repo="owner/repo", pr_number=34, branch="isaac/x/y",
                    worktree_root=work, head_sha="abc1234",
                    target_dir=tmp_path / "target")


def _run_threads(tmp_path, argv, trail):
    pr_data = PRData(viewer_login="isaacg", head_sha="abc1234", head_ref="isaac/x/y",
                     base_ref="main", review_threads=[], reviews=[], threads_complete=True)
    args = cli.review_threads.build_parser().parse_args(argv)
    if args.fix:
        args.triage = True
    answer = agent.invoke.PromptResult(DECOMPOSED, 0, True)
    with patch.object(review.comment_threads, "fetch_pr_data", return_value=pr_data), \
         patch.object(pr.comments, "fetch_review_body_comments", return_value=[]), \
         patch.object(pr.comments, "fetch_issue_comments", return_value=[]), \
         patch.object(pr.comments, "fetch_reviewer_verdicts", return_value=[]), \
         patch.object(pr.thread_context, "branch_commit_log", return_value=""), \
         patch.object(agent.invoke, "run_prompt", MagicMock(return_value=answer)), \
         patch.object(fix.comments, "run_pass", MagicMock(return_value=CommentFixResult())):
        return review.comment_threads.run_threads(trail, args, _ctx(tmp_path))


def _positions(err):
    return [ln.split("] ")[0].split("[")[1] + " " + ln.split("] ")[1]
            for ln in err.splitlines() if ln.endswith("…")]


def _stage_starts():
    root = core.workbench_paths.trail_dir()
    events = [json.loads(ln) for p in sorted(root.glob("*.jsonl"))
              for ln in p.read_text().splitlines() if ln.strip()]
    return {e["span"]: e["data"]["stage"] for e in events
            if e.get("event_type") == "span_start" and "stage" in (e.get("data") or {})}


class TestCommentsStages:
    def test_a_plain_read_is_one_stage_of_one(self, tmp_path, capsys):
        assert _run_threads(tmp_path, [], MagicMock()) == 0
        assert _positions(capsys.readouterr().err) == ["1/1 Fetch threads…"]

    def test_triage_adds_a_stage(self, tmp_path, capsys):
        assert _run_threads(tmp_path, ["--triage"], MagicMock()) == 0
        assert _positions(capsys.readouterr().err) == [
            "1/2 Fetch threads…", "2/2 Triage…"]

    def test_fix_adds_triage_and_the_fix_pass(self, tmp_path, capsys):
        assert _run_threads(tmp_path, ["--fix"], MagicMock()) == 0
        assert _positions(capsys.readouterr().err) == [
            "1/3 Fetch threads…", "2/3 Triage…", "3/3 Fix pass…"]

    def test_the_stages_are_recorded_in_the_trail(self, tmp_path):
        trail = Trail.start(script="test", context={})
        _run_threads(tmp_path, ["--fix"], trail)
        trail.finish()
        assert _stage_starts() == {
            "Fetch threads": {"index": 1, "total": 3},
            "Triage": {"index": 2, "total": 3},
            "Fix pass": {"index": 3, "total": 3},
        }

    def test_a_fetch_that_fails_is_reported_as_the_failed_stage(self, tmp_path, capsys):
        args = cli.review_threads.build_parser().parse_args([])
        with patch.object(review.comment_threads, "fetch_pr_data",
                          side_effect=RuntimeError("rate limited")):
            with pytest.raises(RuntimeError, match="rate limited"):
                review.comment_threads.run_threads(MagicMock(), args, _ctx(tmp_path))
        assert "✗ [1/1] Fetch threads failed" in capsys.readouterr().err


class TestCiStages:
    def _args(self):
        return SimpleNamespace(run=None, head_sha=None, wait_timeout=1, wait_interval=1)

    def _run(self, trail, tmp_path):
        report = SimpleNamespace(failures=[])
        with patch.object(pr.ci_check, "_fetch_run",
                          return_value=(SimpleNamespace(merged={}), [1])), \
             patch.object(pr.ci_check, "report_run", return_value=report):
            return pr.ci_check.run_ci(trail, self._args(), _ctx(tmp_path))

    def test_a_single_read_announces_the_fetch_then_the_report(self, tmp_path, capsys):
        self._run(MagicMock(), tmp_path)
        assert _positions(capsys.readouterr().err) == ["1/2 Fetch runs…", "2/2 Report…"]

    def test_a_wait_announces_the_wait_then_the_report(self, tmp_path, capsys):
        poll = SimpleNamespace(merged={}, run_ids=[1], counts=None, changed_paths=None)
        report = SimpleNamespace(failures=[], to_json=lambda: {})
        with patch.object(pr.ci_check.pr.ci_wait, "poll_until_complete", return_value=poll), \
             patch.object(pr.ci_check, "report_run", return_value=report), \
             patch.object(pr.ci_check.core.report, "emit_stream_json"):
            pr.ci_check.run_ci_wait(MagicMock(), self._args(), _ctx(tmp_path))
        assert _positions(capsys.readouterr().err) == ["1/2 Wait for CI…", "2/2 Report…"]

    def test_a_fetch_that_finds_no_runs_is_the_failed_stage(self, tmp_path, capsys):
        with patch.object(pr.ci_check, "_fetch_run",
                          side_effect=pr.ci_runs.RunUnavailable("No checks found")):
            with pytest.raises(pr.ci_runs.RunUnavailable):
                pr.ci_check.run_ci(MagicMock(), self._args(), _ctx(tmp_path))
        assert "✗ [1/2] Fetch runs failed" in capsys.readouterr().err
