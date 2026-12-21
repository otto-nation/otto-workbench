"""`--finish --follow-up` records an existing issue and projects the ledger into the PR body."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from batch_git_support import remote_and_clone, remote_tip
from conftest import make_ctx
from review_threads_support import _fix, _no_published_summary  # noqa: F401
from config.workbench_config import IssueProvider
import cli.review_threads
import pr.describe
import pr.state
import pr.summary_publish
from pr.state import PRIdentity, PRState
from pr.thread_models import PRReport
import review.closeout
import review.deferred_issue
import review.issue


def _setup(tmp_path):
    pair = remote_and_clone(tmp_path)
    tip = remote_tip(pair.origin, "feat")
    target = pair.work / "target"
    ctx = make_ctx(repo="owner/repo", branch="feat", pr_number=1,
                   worktree_root=pair.work, head_sha=tip, target_dir=target)
    pr.state.save_state(target, PRState(
        identity=PRIdentity(repo="owner/repo", branch="feat", pr_number=1,
                            head_sha=tip, worktree_root=str(pair.work)),
        fix=_fix(items=[], head_sha=tip, commit_sha=tip, commit_status="pushed"),
    ))
    return ctx, target


def _finish(ctx, specs):
    with patch.object(review.closeout, "post_pending_fix_replies"), \
            patch.object(review.deferred_issue, "finalize_deferred", return_value=True), \
            patch.object(review.issue, "load_issue_provider",
                         return_value=MagicMock(**{"name": "linear"})) as provider, \
            patch.object(pr.summary_publish, "render_deferred_summary",
                         return_value=pr.summary_publish.DeferredRender(None)), \
            patch.object(pr.describe, "_fetch_pr_body", return_value=("t", "## Follow-ups\n- old\n")), \
            patch.object(pr.describe, "_apply_body", return_value=True) as apply_body:
        provider.return_value.name = "linear"
        ok = review.closeout.finish_deferred_work(ctx, PRReport(), follow_up=specs)
    return ok, apply_body


def test_a_named_issue_reaches_the_pr_body_and_is_marked_projected(tmp_path, publishing_on):
    ctx, target = _setup(tmp_path)
    ok, apply_body = _finish(ctx, ["ENG-8317=rollup"])
    assert ok is True
    body = apply_body.call_args.args[2]
    assert "- ENG-8317 — rollup" in body
    assert body.index("ENG-8317") > body.index("## Follow-ups")
    entries = pr.state.load_state(target).follow_ups.entries
    assert [(e.ref.id, e.ref.provider, e.in_pr_body) for e in entries] == [
        ("ENG-8317", IssueProvider.LINEAR, True)]


def test_a_draft_finish_records_the_entry_but_edits_no_body(tmp_path):
    ctx, target = _setup(tmp_path)
    ok, apply_body = _finish(ctx, ["ENG-8317"])
    assert ok is True
    apply_body.assert_not_called()
    entries = pr.state.load_state(target).follow_ups.entries
    assert [(e.ref.id, e.in_pr_body) for e in entries] == [("ENG-8317", False)]


def test_a_blank_issue_id_is_refused_and_writes_nothing(tmp_path, publishing_on):
    ctx, target = _setup(tmp_path)
    ok, apply_body = _finish(ctx, ["=just a title"])
    assert ok is False
    apply_body.assert_not_called()
    assert pr.state.load_state(target).follow_ups.entries == []


def test_follow_up_without_finish_is_refused(capsys):
    code = cli.review_threads.main(["--follow-up", "ENG-1"])
    assert code == 1
    assert "--finish" in capsys.readouterr().err


def test_a_blank_issue_id_is_refused_before_anything_is_published(tmp_path, publishing_on):
    ctx, _ = _setup(tmp_path)
    with patch.object(review.closeout, "push_held_commit") as push, \
            patch.object(review.closeout, "post_pending_fix_replies") as replies, \
            patch.object(review.deferred_issue, "finalize_deferred") as finalize:
        ok = review.closeout.finish_deferred_work(ctx, PRReport(), follow_up=["=title"])
    assert ok is False
    push.assert_not_called()
    replies.assert_not_called()
    finalize.assert_not_called()
