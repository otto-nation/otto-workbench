"""`--finish --post` settles a review-body item that restates a thread it answers.

Triage can hand the same finding over twice: once as the inline thread and once
as a fragment of the review body that restated it. The thread's reply is the one
that publishes, so the copy has to end where the thread did in the same run —
left declined, it keeps the review reading as unanswered on every surface that
asks what is still owed.
"""

import sys
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

# `_no_published_summary` is autouse: imported so pytest applies it here,
# never referenced by name.
from review_threads_support import _fix, _no_published_summary  # noqa: E402
from conftest import make_ctx  # noqa: E402
from git.land import CommitStatus  # noqa: E402
from pr.comments_state import ThreadState  # noqa: E402
from pr.domains import CommentsSummary  # noqa: E402
from pr.fix import FixOutcome, ItemOutcome  # noqa: E402
from pr.state import PRIdentity, PRState  # noqa: E402
from pr.thread_models import PRReport, ReportThread  # noqa: E402
import core.publishing
import git.client
import git.push
import pr.attribution
import pr.comments
import pr.history_rewrite
import pr.owed_feedback
import pr.state
import review.closeout
import review.deferred_issue

REVIEW_ID = 6264481593
FILE = "dev-cd/devcd/provision/mlsigning.py"
SUMMARY_URL = "https://github.com/owner/repo/pull/42#issuecomment-9"


def _thread(tid="PRRT_one", line=280, root_id=5):
    return ReportThread(
        id=tid, file=FILE, line=line, reviewer="kgn", my_login="me",
        state=ThreadState.NEW, is_resolved=False,
        comments=[{
            "databaseId": root_id, "body": "the signing key is read twice",
            "author": {"login": "kgn"}, "createdAt": "2026-03-01T10:00:00Z",
        }],
    )


def _thread_item(outcome, tid="PRRT_one", line=280):
    return ItemOutcome(
        id=tid, outcome=outcome, file=FILE, line=line,
        summary="the signing key is read twice", reason="the second read is a cache hit",
        commit_sha="abc1234" if outcome is FixOutcome.FIXED else "",
    )


def _duplicate_item(line=280):
    return ItemOutcome(
        id=f"rb-{REVIEW_ID}-0", outcome=FixOutcome.DECLINED, file=FILE, line=line,
        summary="the signing key is read twice",
        reason="Duplicate of PRRT_one",
    )


def _save(worktree, items, threads, **fix_kw):
    target = worktree / "target"
    reviewers = {i.id: "kgn" for i in items}
    pr.state.save_state(target, PRState(
        identity=PRIdentity(
            repo="owner/repo", branch="b", pr_number=42,
            head_sha="abc1234", worktree_root=str(worktree),
        ),
        fix=_fix(items=items, reviewers=reviewers, summary_deferred=True,
                 replies_pending=True, **fix_kw),
        comments=CommentsSummary(
            seen_review_body_comments={REVIEW_ID: ""},
            updated_at="2026-03-01T10:00:00Z",
        ),
    ))
    return make_ctx(
        branch="b", worktree_root=worktree, head_sha="abc1234",
        target_dir=target, pr_number=42,
    ), PRReport(my_login="me", threads=threads)


def _finish(ctx, report, *, reply_posts=None, summaries=None, listings=None):
    """`--finish` over the real reply, reconcile and summary path.

    Only GitHub's writes and the git/issue plumbing are stubbed. A write
    reports success exactly when publishing is on, as the real one does, unless
    `reply_posts` names what a thread reply answers instead. Each summary body
    posted is appended to `summaries` when it is given, and each PR-comment
    listing fetched is counted into `listings`.
    """
    gated = lambda *_a, **_k: core.publishing.enabled()  # noqa: E731
    with patch("pr.comments.fetch_issue_comments",
               side_effect=lambda *_a, **_k: (
                   listings.append(1) if listings is not None else None) or []), \
            patch.object(pr.comments, "post_thread_reply",
                         side_effect=reply_posts or gated), \
            patch.object(pr.comments, "resolve_thread", side_effect=gated), \
            patch.object(pr.comments, "post_issue_comment",
                         side_effect=lambda _r, _n, body, **_k: (
                             summaries.append(body) if summaries is not None else None
                         ) or SUMMARY_URL), \
            patch.object(git.client, "head_sha", return_value="abc1234"), \
            patch.object(git.push, "holds", return_value=True), \
            patch.object(pr.attribution, "landing_of",
                         return_value=pr.attribution.FixLanding.LANDED), \
            patch.object(pr.history_rewrite, "reconciled_commit",
                         return_value=pr.attribution.CommitPushResult("abc1234", "pushed", "")), \
            patch.object(review.deferred_issue, "finalize_deferred", return_value=True), \
            patch.object(review.deferred_issue, "report_unfiled_deferrals"):
        return review.closeout.finish_deferred_work(ctx, report)


def _review_node():
    return {
        "headRefOid": "h", "headRefName": "b", "baseRefName": "main",
        "reviewThreads": {"nodes": []}, "comments": {"nodes": []},
        "reviews": {"nodes": [{
            "databaseId": REVIEW_ID, "state": "COMMENTED", "body": "please fix",
            "minimizedReason": None, "lastEditedAt": None,
            "author": {"login": "kgn", "__typename": "User"},
        }]},
    }


def _outcomes(worktree):
    state = pr.state.load_state(worktree / "target")
    return state, {o.id: o.outcome for o in state.fix.fix.items}


def _genuine_dismissal():
    """A review-body item the fix pass itself dismissed, with its own argument."""
    return ItemOutcome(
        id=f"rb-{REVIEW_ID}-1", outcome=FixOutcome.DISMISSED, file=FILE, line=12,
        summary="rename the helper", reason="the name matches its siblings",
    )


class TestDuplicateReviewBodyItem:

    def test_a_published_dismissal_settles_the_duplicate_in_the_same_run(
        self, worktree, publishing_on,
    ):
        ctx, report = _save(
            worktree, [_thread_item(FixOutcome.DISMISSED), _duplicate_item()],
            [_thread()],
        )
        assert _finish(ctx, report) is True
        state, outcomes = _outcomes(worktree)
        assert outcomes[f"rb-{REVIEW_ID}-0"] is FixOutcome.DISMISSED
        assert state.fix.summary_deferred is False
        assert pr.owed_feedback.comments_need(
            _review_node(), "me", state, require_published=True,
        ).owed is False

    def test_a_line_less_restatement_is_settled_the_same_way(self, worktree, publishing_on):
        """Triage rarely cites a line for a decomposed paragraph, so no location joins it."""
        ctx, report = _save(
            worktree,
            [_thread_item(FixOutcome.DISMISSED), _duplicate_item(line=0)],
            [_thread()],
        )
        assert _finish(ctx, report) is True
        state, outcomes = _outcomes(worktree)
        assert outcomes[f"rb-{REVIEW_ID}-0"] is FixOutcome.DISMISSED
        assert pr.owed_feedback.comments_need(
            _review_node(), "me", state, require_published=True,
        ).owed is False

    def test_a_draft_finish_leaves_the_duplicate_declined(self, worktree):
        ctx, report = _save(
            worktree, [_thread_item(FixOutcome.DISMISSED), _duplicate_item()],
            [_thread()],
        )
        with core.publishing.run(post=False):
            _finish(ctx, report)
        state, outcomes = _outcomes(worktree)
        assert outcomes[f"rb-{REVIEW_ID}-0"] is FixOutcome.DECLINED
        assert pr.owed_feedback.comments_need(
            _review_node(), "me", state, require_published=True,
        ).review_bodies == 1

    def test_a_failed_post_leaves_the_duplicate_declined(self, worktree, publishing_on):
        ctx, report = _save(
            worktree, [_thread_item(FixOutcome.DISMISSED), _duplicate_item()],
            [_thread()],
        )
        _finish(ctx, report, reply_posts=lambda *_a, **_k: False)
        _state, outcomes = _outcomes(worktree)
        assert outcomes[f"rb-{REVIEW_ID}-0"] is FixOutcome.DECLINED

    def test_a_fixed_sibling_thread_gives_the_duplicate_the_fix_not_a_bare_settlement(
        self, worktree, publishing_on,
    ):
        ctx, report = _save(
            worktree,
            [_thread_item(FixOutcome.FIXED), _duplicate_item()],
            [_thread()],
            commit_sha="abc1234", commit_status=CommitStatus.PUSHED,
        )
        _finish(ctx, report)
        _state, outcomes = _outcomes(worktree)
        assert outcomes[f"rb-{REVIEW_ID}-0"] is FixOutcome.FIXED

    def test_a_reconciled_duplicate_publishes_no_dismissal_block_but_a_real_one_does(
        self, worktree, publishing_on,
    ):
        ctx, report = _save(
            worktree,
            [_thread_item(FixOutcome.DISMISSED), _duplicate_item(), _genuine_dismissal()],
            [_thread()],
        )
        summaries: list[str] = []
        assert _finish(ctx, report, summaries=summaries) is True
        _state, outcomes = _outcomes(worktree)
        assert outcomes[f"rb-{REVIEW_ID}-0"] is FixOutcome.DISMISSED
        body = "\n".join(summaries)
        assert "Dismissed: rename the helper — the name matches its siblings" in body
        assert "reconciled:" not in body
        assert "the signing key is read twice — " not in body

    def test_the_pr_comment_listing_is_fetched_once_per_finish(self, worktree, publishing_on):
        ctx, report = _save(
            worktree, [_thread_item(FixOutcome.DISMISSED), _duplicate_item()],
            [_thread()],
        )
        listings: list[int] = []
        assert _finish(ctx, report, listings=listings) is True
        assert len(listings) == 1
