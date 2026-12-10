"""`--finish --post` refuses when HEAD moved and the commit is not on the remote."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from batch_git_support import remote_and_clone, remote_tip
from conftest import commit_all, git_out, make_ctx
from review_threads_support import _fix, _no_published_summary  # noqa: F401
from gh.pr_data import PRData
import cli.review_threads
import git.push
import pr.comments
import pr.comments_state
import pr.state
import pr.summary_publish
from pr.fix import FixOutcome, ItemOutcome, SettledBy
from pr.state import PRIdentity, PRState
from pr.comments_state import ThreadState
from pr.thread_models import PRReport
import review.closeout
import review.comment_threads
import review.deferred_issue


def _item():
    return ItemOutcome(id="t1")


def _save(work, target, *, head_sha, commit_sha="", commit_status=None,
          items=None):
    pr.state.save_state(target, PRState(
        identity=PRIdentity(
            repo="owner/repo", branch="feat", pr_number=1,
            head_sha=head_sha, worktree_root=str(work),
        ),
        fix=_fix(items=list(items) if items is not None else [_item()],
                 head_sha=head_sha, commit_sha=commit_sha,
                 commit_status=commit_status),
    ))


def _verified_thread(tid="T_verified"):
    return {
        "id": tid, "isResolved": False, "path": "handler.go", "line": 42,
        "comments": {"totalCount": 3, "nodes": [
            {"id": f"c-{tid}-1", "databaseId": 1000,
             "author": {"login": "alice"}, "body": "Fix this",
             "createdAt": "2026-06-14T12:00:00Z"},
            {"id": f"c-{tid}-2", "databaseId": 1001,
             "author": {"login": "isaacg"}, "body": "Done",
             "createdAt": "2026-06-14T13:00:00Z"},
            {"id": f"c-{tid}-3", "databaseId": 1002,
             "author": {"login": "alice"}, "body": "lgtm",
             "createdAt": "2026-06-14T14:00:00Z"},
        ]},
    }


def _pr_data(threads):
    return PRData(
        viewer_login="isaacg", head_sha="abc1234", head_ref="feat",
        base_ref="main", review_threads=threads, threads_complete=True,
    )


def test_head_moved_unpushed_is_a_push_block(tmp_path, publishing_on):
    pair = remote_and_clone(tmp_path)
    snap = remote_tip(pair.origin, "feat")
    (pair.work / "op.txt").write_text("op\n")
    commit_all(pair.work, "op")
    target = pair.work / "target"
    ctx = make_ctx(repo="owner/repo", branch="feat", pr_number=1,
                   worktree_root=pair.work, head_sha=git_out(pair.work, "rev-parse", "HEAD").strip(),
                   target_dir=target)
    _save(pair.work, target, head_sha=snap)
    with patch.object(review.closeout, "post_pending_fix_replies") as replies, \
            patch.object(review.deferred_issue, "finalize_deferred") as issue, \
            patch.object(pr.summary_publish, "render_deferred_summary") as summary:
        ok = review.closeout.finish_deferred_work(ctx, PRReport())
    assert ok is False
    replies.assert_not_called()
    issue.assert_not_called()
    summary.assert_not_called()


def test_finish_post_refuses_before_resolving(tmp_path, publishing_on, capsys):
    pair = remote_and_clone(tmp_path)
    snap = remote_tip(pair.origin, "feat")
    (pair.work / "op.txt").write_text("op\n")
    commit_all(pair.work, "op")
    target = pair.work / "target"
    ctx = make_ctx(repo="owner/repo", branch="feat", pr_number=1,
                   worktree_root=pair.work, head_sha=git_out(pair.work, "rev-parse", "HEAD").strip(),
                   target_dir=target)
    _save(pair.work, target, head_sha=snap)
    args = cli.review_threads.build_parser().parse_args(["--finish", "--post"])
    with patch.object(review.comment_threads, "fetch_pr_data",
                      return_value=_pr_data([_verified_thread()])), \
            patch.object(pr.comments, "resolve_thread") as resolve:
        code = review.comment_threads.run_threads(MagicMock(), args, ctx)
    captured = capsys.readouterr()
    lines = captured.err.strip().splitlines()
    assert code == 1
    assert "nothing was published: push" in lines[-2]
    assert "Finish failed" in lines[-1]
    assert captured.out.strip() == ""
    resolve.assert_not_called()


def test_a_pushed_commit_is_not_a_push_block(tmp_path, publishing_on):
    pair = remote_and_clone(tmp_path)
    tip = remote_tip(pair.origin, "feat")
    target = pair.work / "target"
    ctx = make_ctx(repo="owner/repo", branch="feat", pr_number=1,
                   worktree_root=pair.work, head_sha=tip, target_dir=target)
    _save(pair.work, target, head_sha=tip, commit_sha=tip, commit_status="pushed")
    with patch.object(review.closeout, "post_pending_fix_replies"), \
            patch.object(review.deferred_issue, "finalize_deferred", return_value=True), \
            patch.object(pr.summary_publish, "render_deferred_summary",
                         return_value=pr.summary_publish.DeferredRender(None)):
        assert review.closeout.finish_deferred_work(ctx, PRReport()) is True


def _unpushed_ctx(tmp_path):
    pair = remote_and_clone(tmp_path)
    (pair.work / "op.txt").write_text("op\n")
    commit_all(pair.work, "op")
    head = git_out(pair.work, "rev-parse", "HEAD").strip()
    target = pair.work / "target"
    ctx = make_ctx(repo="owner/repo", branch="feat", pr_number=1,
                   worktree_root=pair.work, head_sha=head, target_dir=target)
    return pair, ctx, target, head


def test_already_addressed_only_at_unpushed_head_is_a_push_block(
    tmp_path, publishing_on, capsys,
):
    pair, ctx, target, head = _unpushed_ctx(tmp_path)
    _save(pair.work, target, head_sha=head, items=[
        ItemOutcome(id="t1", outcome=FixOutcome.ALREADY_ADDRESSED),
    ])
    args = cli.review_threads.build_parser().parse_args(["--finish", "--post"])
    with patch.object(review.comment_threads, "fetch_pr_data",
                      return_value=_pr_data([])), \
            patch.object(pr.comments, "resolve_thread") as resolve, \
            patch.object(pr.comments, "post_thread_reply") as reply:
        code = review.comment_threads.run_threads(MagicMock(), args, ctx)
    lines = capsys.readouterr().err.strip().splitlines()
    assert code == 1
    assert "nothing was published: push" in lines[-2]
    assert "Finish failed" in lines[-1]
    resolve.assert_not_called()
    reply.assert_not_called()


def test_a_settle_row_at_unpushed_head_is_a_push_block(
    tmp_path, publishing_on, capsys,
):
    pair, ctx, target, head = _unpushed_ctx(tmp_path)
    _save(pair.work, target, head_sha=head, items=[
        ItemOutcome(id="t1", outcome=FixOutcome.ALREADY_ADDRESSED,
                    settled_by=SettledBy.OPERATOR),
    ])
    args = cli.review_threads.build_parser().parse_args(["--finish", "--post"])
    with patch.object(review.comment_threads, "fetch_pr_data",
                      return_value=_pr_data([])), \
            patch.object(pr.comments, "resolve_thread") as resolve, \
            patch.object(pr.comments, "post_thread_reply") as reply:
        code = review.comment_threads.run_threads(MagicMock(), args, ctx)
    lines = capsys.readouterr().err.strip().splitlines()
    assert code == 1
    assert "nothing was published: push" in lines[-2]
    assert "Finish failed" in lines[-1]
    resolve.assert_not_called()
    reply.assert_not_called()


def test_bare_finish_prints_no_json(tmp_path, capsys):
    work = tmp_path / "wt"
    (work / ".git").mkdir(parents=True)
    ctx = make_ctx(repo="owner/repo", pr_number=1, branch="feat",
                   worktree_root=work, head_sha="abc1234",
                   target_dir=tmp_path / "target")
    args = cli.review_threads.build_parser().parse_args(["--finish"])
    with patch.object(review.comment_threads, "fetch_pr_data",
                      return_value=_pr_data([])), \
            patch.object(review.closeout, "finish_deferred_work", return_value=True):
        code = review.comment_threads.run_threads(MagicMock(), args, ctx)
    assert code == 0
    assert capsys.readouterr().out.strip() == ""


def _handback_thread(tid="T_handback"):
    return {
        "id": tid, "isResolved": False, "path": "handler.go", "line": 7,
        "comments": {"totalCount": 1, "nodes": [
            {"id": f"c-{tid}-1", "databaseId": 2000,
             "author": {"login": "alice"}, "body": "please discuss",
             "createdAt": "2026-06-14T12:00:00Z"},
        ]},
    }


def _held_unpushed(tmp_path, items):
    pair, ctx, target, head = _unpushed_ctx(tmp_path)
    _save(pair.work, target, head_sha=head, commit_sha=head,
          commit_status="push_held", items=items)
    return pair, ctx


def test_unanswered_needs_human_does_not_push_or_resolve(
    tmp_path, publishing_on,
):
    pair, ctx = _held_unpushed(tmp_path, [
        ItemOutcome(
            id="T_handback", outcome=FixOutcome.NEEDS_HUMAN,
            summary="design call", decided_at="2026-06-14T13:00:00Z",
        ),
    ])
    origin_tip = remote_tip(pair.origin, "feat")
    args = cli.review_threads.build_parser().parse_args(["--finish", "--post"])
    with patch.object(review.comment_threads, "fetch_pr_data",
                      return_value=_pr_data([
                          _handback_thread(), _verified_thread(),
                      ])), \
            patch.object(pr.comments, "resolve_thread") as resolve, \
            patch.object(git.push, "push") as push:
        code = review.comment_threads.run_threads(MagicMock(), args, ctx)
    assert code == 1
    push.assert_not_called()
    resolve.assert_not_called()
    assert remote_tip(pair.origin, "feat") == origin_tip


def test_unanswered_declined_does_not_push_or_resolve(
    tmp_path, publishing_on,
):
    pair, ctx = _held_unpushed(tmp_path, [
        ItemOutcome(
            id="T_handback", outcome=FixOutcome.DECLINED,
            summary="premise is wrong", decided_at="2026-06-14T13:00:00Z",
        ),
    ])
    origin_tip = remote_tip(pair.origin, "feat")
    args = cli.review_threads.build_parser().parse_args(["--finish", "--post"])
    with patch.object(review.comment_threads, "fetch_pr_data",
                      return_value=_pr_data([
                          _handback_thread(), _verified_thread(),
                      ])), \
            patch.object(pr.comments, "resolve_thread") as resolve, \
            patch.object(git.push, "push") as push:
        code = review.comment_threads.run_threads(MagicMock(), args, ctx)
    assert code == 1
    push.assert_not_called()
    resolve.assert_not_called()
    assert remote_tip(pair.origin, "feat") == origin_tip


def test_track_covers_needs_human_and_resolves_verified(
    tmp_path, publishing_on,
):
    pair = remote_and_clone(tmp_path)
    tip = remote_tip(pair.origin, "feat")
    target = pair.work / "target"
    ctx = make_ctx(repo="owner/repo", branch="feat", pr_number=1,
                   worktree_root=pair.work, head_sha=tip, target_dir=target)
    _save(pair.work, target, head_sha=tip, commit_sha=tip, commit_status="pushed",
          items=[ItemOutcome(
              id="T_handback", outcome=FixOutcome.NEEDS_HUMAN,
              summary="design call", decided_at="2026-06-14T13:00:00Z",
          )])
    args = cli.review_threads.build_parser().parse_args(
        ["--finish", "--post", "--track", "T_handback"])
    with patch.object(review.comment_threads, "fetch_pr_data",
                      return_value=_pr_data([
                          _handback_thread(), _verified_thread(),
                      ])), \
            patch.object(pr.comments, "resolve_thread", return_value=True) as resolve, \
            patch.object(git.push, "push") as push, \
            patch.object(review.deferred_issue, "finalize_deferred",
                         return_value=True), \
            patch.object(pr.summary_publish, "render_deferred_summary",
                         return_value=pr.summary_publish.DeferredRender(None)):
        code = review.comment_threads.run_threads(MagicMock(), args, ctx)
    assert code == 0
    push.assert_not_called()
    assert [c.args[0] for c in resolve.call_args_list] == ["T_verified"]
    ledger = pr.comments_state.load_state(pr.comments.threads_state_path(target))
    assert ledger is not None
    assert ledger.threads["T_verified"].state == ThreadState.RESOLVED
    comments = pr.state.load_state(target).comments
    assert comments.by_state.get(ThreadState.VERIFIED, 0) == 0
    assert comments.by_state.get(ThreadState.RESOLVED, 0) >= 1
