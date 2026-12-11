"""Round scoping of `### Questions` bullets against real `build_summary_body` output."""

import dataclasses
import sys
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from review_threads_support import (  # noqa: E402
    _fix, _lookup_returns, _make_state, _no_published_summary,  # noqa: F401
)
import pr.attribution  # noqa: E402
import pr.comments  # noqa: E402
import pr.published_record  # noqa: E402
import pr.summary_model  # noqa: E402
import pr.summary_publish  # noqa: E402
import pr.summary_render  # noqa: E402
from pr.fix import FixOutcome, ItemOutcome  # noqa: E402
from pr.thread_models import CommentItem, PRReport, ReportThread  # noqa: E402


_SUMMARY_POSTED_AT = "2026-01-02T00:00:00Z"
_AFTER_THE_SUMMARY = "2026-01-03T00:00:00Z"
_BEFORE_THE_SUMMARY = "2026-01-01T00:00:00Z"
_ROUND_ONE_URL = "https://github.com/owner/repo/pull/1#issuecomment-11"

_OPEN = ItemOutcome(
    id="t1", summary="drop the guard", file="old.go", line=4,
    outcome=FixOutcome.NEEDS_HUMAN, reason="conflicting",
)
_ROUND_TWO = ItemOutcome(
    id="t2", summary="round two work", file="new.go", line=1,
    outcome=FixOutcome.FIXED,
)


def _open_body(threads=None):
    entry = CommentItem.from_outcome(_OPEN, "kgn")
    return pr.summary_render.build_summary_body(
        pr.summary_model.RoundContent(
            by_outcome={FixOutcome.NEEDS_HUMAN: [entry]},
            issue_comments=[], review_body_comments=[], source_replies={},
            record_items=[entry],
        ),
        pr.attribution.CommitPushResult(None, "no_changes", ""),
        "owner/repo", 1, threads or {},
        has_comment_items=True,
    )


def _answered_handbacks(*outcomes):
    return frozenset(
        o.id for o in outcomes if o.outcome in pr.summary_model.NEEDS_A_PERSON)


def _round_one_marker(body, **overrides):
    defaults = dict(
        found=True, comment_id=11, body=body,
        created_at=_SUMMARY_POSTED_AT, newest_other_at=_AFTER_THE_SUMMARY,
        url=_ROUND_ONE_URL,
    )
    defaults.update(overrides)
    return pr.comments.MarkerComment(**defaults)


def _repost(outcomes=(), threads=None, marker=None):
    items = [_ROUND_TWO, *outcomes]
    state = _make_state(_fix(
        items=items, reviewers={o.id: "kgn" for o in items},
        commit_status="no_changes", summary_deferred=True,
    ))
    with _lookup_returns(marker or _round_one_marker(_open_body(threads))), \
            patch("pr.comments.post_issue_comment", return_value="https://url") as post:
        pr.summary_publish.render_deferred_summary(
            state, PRReport(), "owner/repo", 1, threads or {},
            answered_now=_answered_handbacks(*items))
    assert "marker" not in post.call_args.kwargs
    return post.call_args[0][2]


def _reviewed_thread(created_at, login="kgn", thread_id="t1"):
    return {thread_id: ReportThread(
        id=thread_id, my_login="me",
        comments=[{"databaseId": 111, "author": {"login": login},
                   "createdAt": created_at}],
    )}


def test_round_one_questions_body_declares_a_question_key():
    keys = pr.published_record.published_question_keys(_open_body())
    assert len(keys) == 1
    assert all(len(k) == 16 for k in keys)


def test_a_quiet_open_question_is_left_where_it_was_published():
    body = _repost(
        outcomes=[_OPEN],
        threads=_reviewed_thread(_BEFORE_THE_SUMMARY),
    )
    assert "drop the guard" not in body
    assert "### Questions" not in body
    assert "1 thread still open" in body


def test_an_open_question_spoken_on_since_comes_back():
    body = _repost(
        outcomes=[_OPEN],
        threads=_reviewed_thread(_AFTER_THE_SUMMARY),
    )
    assert "drop the guard" in body
    assert "### Questions" in body
    assert "still open" not in body


def test_a_question_that_became_a_fix_is_written_as_a_row():
    fixed = dataclasses.replace(_OPEN, outcome=FixOutcome.FIXED)
    body = _repost(
        outcomes=[fixed],
        threads=_reviewed_thread(_BEFORE_THE_SUMMARY),
    )
    assert "drop the guard" in body
    assert "### Questions" not in body
    assert any(
        "drop the guard" in row
        for row in body.splitlines() if row.startswith("|")
    )
