"""A review body GitHub shows answered is not owed, with or without local state.

Two things answer it: a reply block the viewer published on or after the
review's latest write, and a later approval from the same reviewer.
`mark_report_seen` applies the same test so triage skips what the planner,
board and standup no longer count.
"""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import pr.owed_feedback  # noqa: E402
import pr.published_record  # noqa: E402
import review.comment_threads  # noqa: E402
from gh.pr_data import PRData  # noqa: E402
from pr.domains import CommentsSummary  # noqa: E402
from pr.owed_feedback import OwedFeedback, owed_feedback  # noqa: E402
from pr.thread_models import PRReport  # noqa: E402

_T1, _T2, _T3 = ("2026-01-01T00:00:00Z", "2026-01-02T00:00:00Z", "2026-01-03T00:00:00Z")


def _review(rid, *, login="rev", state="COMMENTED", body="please fix",
            submitted=_T1, edited=None):
    return {"databaseId": rid, "state": state, "body": body, "minimizedReason": None,
            "submittedAt": submitted, "lastEditedAt": edited,
            "author": {"login": login, "__typename": "User"}}


def _reply(rid, *, login="me", created=_T2, edited=None):
    body = pr.published_record.mark_reply_block(str(rid), "Fixed it.")
    return {"databaseId": 900 + rid, "body": f"summary\n\n{body}", "createdAt": created,
            "lastEditedAt": edited, "author": {"login": login, "__typename": "User"}}


def _data(reviews, comments=()):
    return PRData(viewer_login="me", head_sha="h", head_ref="b", base_ref="main",
                  reviews=list(reviews), issue_comments=list(comments))


def _owed(data, seen=None):
    return owed_feedback(data, set(), seen)


def test_a_published_reply_clears_the_review_body_with_no_state():
    assert _owed(_data([_review(7)], [_reply(7)])) == OwedFeedback()


def test_a_reply_for_another_review_clears_nothing():
    assert _owed(_data([_review(7)], [_reply(8)])) == OwedFeedback(review_bodies=1)


def test_a_review_edited_after_the_reply_is_owed_again():
    data = _data([_review(7, edited=_T3)], [_reply(7, created=_T2)])
    assert _owed(data) == OwedFeedback(review_bodies=1)


def test_a_reply_edited_after_the_review_edit_still_answers_it():
    data = _data([_review(7, edited=_T2)], [_reply(7, created=_T1, edited=_T3)])
    assert _owed(data) == OwedFeedback()


def test_a_reply_marker_in_someone_elses_comment_clears_nothing():
    data = _data([_review(7)], [_reply(7, login="rev")])
    assert pr.owed_feedback.answered_review_body_ids(data) == set()
    assert _owed(data).review_bodies == 1


def test_a_later_approval_from_the_same_reviewer_clears_the_review_body():
    data = _data([_review(7), _review(8, state="APPROVED", body="", submitted=_T2)])
    assert _owed(data) == OwedFeedback()


def test_an_approval_from_another_reviewer_clears_nothing():
    data = _data([_review(7), _review(8, login="other", state="APPROVED", body="",
                                      submitted=_T2)])
    assert _owed(data) == OwedFeedback(review_bodies=1)


def test_an_approval_older_than_the_review_clears_nothing():
    data = _data([_review(7, submitted=_T2), _review(8, state="APPROVED", body="",
                                                     submitted=_T1)])
    assert _owed(data) == OwedFeedback(review_bodies=1)


def test_a_review_edited_after_the_approval_is_owed_again():
    data = _data([_review(7, edited=_T3),
                  _review(8, state="APPROVED", body="", submitted=_T2)])
    assert _owed(data) == OwedFeedback(review_bodies=1)


def test_a_reviewers_approval_clears_each_of_their_earlier_bodies_only():
    data = _data([_review(7, submitted=_T1),
                  _review(8, state="APPROVED", body="", submitted=_T2),
                  _review(9, state="CHANGES_REQUESTED", submitted=_T3)])
    assert pr.owed_feedback.answered_review_body_ids(data) == {7}


def test_the_search_node_carries_the_fields_the_answer_is_read_from():
    fields = pr.owed_feedback.COMMENTS_NODE_FIELDS
    assert "submittedAt" in fields
    assert "createdAt" in fields
    assert "body createdAt" in fields.split("comments(last:")[-1]


def test_comments_need_over_a_search_node_applies_the_published_reply():
    node = {"reviews": {"nodes": [_review(7)]}, "comments": {"nodes": [_reply(7)]}}
    assert not pr.owed_feedback.comments_need(node, "me", None).owed


def _report(*ids):
    return PRReport(review_body_comments=[
        {"id": i, "last_edited_at": "", "submitted_at": _T1, "user": "rev"} for i in ids])


def test_triage_skips_a_review_body_the_pr_shows_answered():
    report = _report(7, 8)
    review.comment_threads.mark_report_seen(
        report, CommentsSummary(), _data([_review(7), _review(8)], [_reply(7)]))
    assert [c["seen"] for c in report.review_body_comments] == [True, False]


def test_triage_keeps_a_review_body_the_local_record_has_seen():
    report = _report(7)
    review.comment_threads.mark_report_seen(
        report, CommentsSummary(seen_review_body_comments={7: ""}), _data([_review(7)]))
    assert report.review_body_comments[0]["seen"] is True


def test_an_id_less_review_is_never_answered_by_a_later_approval():
    data = _data([_review(None, submitted=_T1),
                  _review(8, state="APPROVED", body="", submitted=_T2)])
    assert None not in pr.owed_feedback.answered_review_body_ids(data)


def test_reply_stamps_ignore_null_author_comments_without_a_viewer():
    data = PRData(viewer_login="", head_sha="h", head_ref="b", base_ref="main",
                  reviews=[], issue_comments=[{**_reply(7), "author": None}])
    assert pr.owed_feedback._reply_stamps(data) == {}


def test_an_approving_review_with_a_body_does_not_answer_itself():
    data = _data([_review(7, state="APPROVED", submitted=_T2)])
    assert _owed(data) == OwedFeedback(review_bodies=1)


def test_a_resumed_pass_does_not_store_an_answered_review_body_as_owed(tmp_path):
    from types import SimpleNamespace
    import pr.state
    ctx_args = dict(target_dir=tmp_path, worktree_root=str(tmp_path), repo="o/r",
                    branch="b", pr_number=1, head_sha="h")
    ckpt = SimpleNamespace(seen_issue_comments={}, seen_review_body_comments={})
    data = _data([_review(7), _review(8)], [_reply(7)])
    review.comment_threads.record_triaged_seen(
        ctx_args, _report(7, 8), None, data, triaged=ckpt)
    assert pr.state.load_state(tmp_path).comments.owed_review_bodies == 1
