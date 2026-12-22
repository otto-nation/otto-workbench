"""A handed-back thread is unpublished until something of ours answers it.

`--finish` used to render NEEDS_HUMAN and DECLINED rows with nothing on the
thread backing them. `pr.settlement.unanswered_handbacks` is the one gate both
publish paths ask.
"""

import sys

import pytest

from conftest import REPO_ROOT

LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import pr.settlement  # noqa: E402
import pr.summary_model  # noqa: E402
from pr.comments_state import ThreadState  # noqa: E402
from pr.fix import FixOutcome, FixRecord, ItemOutcome  # noqa: E402
from pr.thread_models import ReportThread  # noqa: E402

DECIDED_AT = "2026-03-01T12:00:00+00:00"
BEFORE = "2026-03-01T11:00:00Z"
AFTER = "2026-03-01T13:00:00Z"


def _comment(who, created, edited=None, body="x"):
    return {"author": {"login": who}, "body": body,
            "createdAt": created, "lastEditedAt": edited}


def _outcome(tid="t1", outcome=FixOutcome.DECLINED, decided_at=DECIDED_AT,
             summary="premise is wrong"):
    return ItemOutcome(id=tid, outcome=outcome, decided_at=decided_at,
                       summary=summary, file="a.py", line=3)


def _thread(tid="t1", comments=None, *, is_resolved=False, my_login="me"):
    return ReportThread(
        id=tid, my_login=my_login, is_resolved=is_resolved,
        state=ThreadState.RESOLVED if is_resolved else ThreadState.NEW,
        comments=list(comments or [_comment("kgn", BEFORE)]),
    )


def _owed(items, threads, answered_now=frozenset(), reviewers=None, answered_sources=None):
    return [o.id for o in pr.settlement.unanswered_handbacks(
        FixRecord(items=list(items)), threads, answered_now, reviewers, answered_sources,
    )]


class TestUnansweredHandbacks:

    @pytest.mark.parametrize("outcome", pr.summary_model.NEEDS_A_PERSON)
    def test_a_reviewer_only_thread_is_returned(self, outcome):
        assert _owed([_outcome(outcome=outcome)], {"t1": _thread()}) == ["t1"]

    def test_our_reply_after_decided_at_is_not_returned(self):
        comments = [_comment("kgn", BEFORE), _comment("me", AFTER)]
        assert _owed([_outcome()], {"t1": _thread(comments=comments)}) == []

    def test_our_reply_before_decided_at_is_still_returned(self):
        comments = [_comment("kgn", BEFORE), _comment("me", BEFORE)]
        assert _owed([_outcome()], {"t1": _thread(comments=comments)}) == ["t1"]

    def test_our_edit_after_the_stamp_is_not_returned(self):
        comments = [_comment("kgn", BEFORE), _comment("me", BEFORE, edited=AFTER)]
        assert _owed([_outcome()], {"t1": _thread(comments=comments)}) == []

    def test_our_own_root_comment_after_the_stamp_is_still_returned(self):
        """Index 0 is the reviewer's original comment, never our answer."""
        comments = [_comment("me", AFTER)]
        assert _owed([_outcome()], {"t1": _thread(comments=comments)}) == ["t1"]

    def test_a_resolved_thread_is_not_returned(self):
        assert _owed([_outcome()], {"t1": _thread(is_resolved=True)}) == []

    def test_an_id_in_answered_now_is_not_returned(self):
        assert _owed([_outcome()], {"t1": _thread()}, answered_now={"t1"}) == []

    @pytest.mark.parametrize("tid,outcome", (
        ("rb-88-1", FixOutcome.DECLINED), ("ic-77-0", FixOutcome.NEEDS_HUMAN),
    ))
    def test_an_unanswered_comment_item_is_returned(self, tid, outcome):
        assert _owed([_outcome(tid=tid, outcome=outcome)], {}) == [tid]

    @pytest.mark.parametrize("tid,source", (("rb-88-1", "88"), ("ic-77-0", "77")))
    def test_a_comment_item_whose_source_is_answered_is_not_returned(self, tid, source):
        answered = {source: FixOutcome.SETTLED_ELSEWHERE}
        assert _owed([_outcome(tid=tid)], {}, answered_sources=answered) == []

    def test_an_answer_to_another_source_does_not_clear_a_comment_item(self):
        answered = {"99": FixOutcome.SETTLED_ELSEWHERE}
        assert _owed([_outcome(tid="rb-88-1")], {}, answered_sources=answered) == ["rb-88-1"]

    def test_a_comment_item_folded_under_a_settled_thread_is_not_returned(self):
        thread = _thread(tid="t1", comments=[_comment("kgn", BEFORE), _comment("me", AFTER)])
        items = [
            _outcome(tid="t1", outcome=FixOutcome.DISMISSED),
            _outcome(tid="rb-88-1"),
        ]
        assert _owed(items, {"t1": thread}) == []

    def test_a_line_less_restatement_is_folded_for_the_reviewer_who_wrote_it(self):
        point = "the retry loop is unbounded"
        thread = _thread(tid="t1", comments=[_comment("kgn", BEFORE), _comment("me", AFTER)])
        thread.reviewer = "kgn"
        restated = ItemOutcome(
            id="rb-88-1", outcome=FixOutcome.DECLINED, decided_at=DECIDED_AT,
            summary=point, file="a.py", line=0,
        )
        items = [_outcome(tid="t1", outcome=FixOutcome.DISMISSED, summary=point), restated]
        assert _owed(items, {"t1": thread}, reviewers={"t1": "kgn", "rb-88-1": "kgn"}) == []
        # Another reviewer's paragraph is another point, however alike the words.
        other = {"t1": "kgn", "rb-88-1": "other"}
        assert _owed(items, {"t1": thread}, reviewers=other) == ["rb-88-1"]

    def test_a_comment_item_at_a_settled_thread_outside_the_record_is_not_returned(self):
        """Reconciliation settles it through `settled_locations`, so the gate excuses it."""
        settled = ReportThread(
            id="t9", file="a.py", line=3, reviewer="kgn", my_login="me",
            state=ThreadState.RESOLVED, is_resolved=True, comments=[_comment("kgn", BEFORE)],
        )
        item = _outcome(tid="rb-88-1")
        assert _owed([item], {"t9": settled}, reviewers={"rb-88-1": "kgn"}) == []
        open_thread = ReportThread(
            id="t9", file="a.py", line=3, reviewer="kgn", my_login="me",
            state=ThreadState.NEW, is_resolved=False, comments=[_comment("kgn", BEFORE)],
        )
        assert _owed([item], {"t9": open_thread}, reviewers={"rb-88-1": "kgn"}) == ["rb-88-1"]

    def test_a_comment_item_at_another_location_is_not_folded(self):
        thread = _thread(tid="t1", comments=[_comment("kgn", BEFORE), _comment("me", AFTER)])
        elsewhere = ItemOutcome(
            id="rb-88-1", outcome=FixOutcome.DECLINED, decided_at=DECIDED_AT,
            summary="premise is wrong", file="b.py", line=9,
        )
        items = [_outcome(tid="t1", outcome=FixOutcome.DISMISSED), elsewhere]
        assert _owed(items, {"t1": thread}) == ["rb-88-1"]

    def test_an_id_missing_from_threads_by_id_is_not_returned(self):
        assert _owed([_outcome()], {}) == []

    @pytest.mark.parametrize("outcome", (
        FixOutcome.FIXED, FixOutcome.DISMISSED, FixOutcome.DEFERRED,
    ))
    def test_a_terminal_or_deferred_outcome_is_not_returned(self, outcome):
        assert _owed([_outcome(outcome=outcome)], {"t1": _thread()}) == []


class TestReportUnansweredHandbacks:
    """The refusal names the commit flag and warns about review-body replies."""

    def test_hint_includes_commit_flag_and_omits_rb_note_for_threads(self, capsys):
        pr.settlement.report_unanswered_handbacks([_outcome(tid="PRRT_1")])
        err = capsys.readouterr().err
        assert "--settle <id> --as fixed|addressed [--commit <sha>]" in err
        assert "a --reply rb-<review> settles open" not in err

    def test_hint_warns_about_review_body_reply_when_rb_item_is_owed(self, capsys):
        pr.settlement.report_unanswered_handbacks([_outcome(tid="rb-88-0")])
        err = capsys.readouterr().err
        assert "--settle <id> --as fixed|addressed [--commit <sha>]" in err
        assert 'a --reply rb-<review> settles open rb-<review>-<n> items' in err
        assert pr.summary_model.ActionCell.OUTSIDE_THE_PASS in err
        assert "--settle <rb-id> --as fixed --commit <sha>" in err
