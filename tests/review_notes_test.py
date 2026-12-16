"""Questions and Verified notes as inline review threads.

Covers `review.notes` (placement, the verified-thread sweep), the markers in
`review.grammar`, how `run_post` wires them into a post, and how a re-review's
prompt shows the prior round's questions with the author's replies.
"""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

LIB_DIR = Path(__file__).resolve().parent.parent / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import review.dedup
from gh.pr_data import PRData
from review.grammar import (
    NoteKind, note_kind_of, note_marker, sid_marker, strip_note_markers,
)
from review.notes import NotePlacement, note_stable_id, place_notes, resolve_verified_threads
from review.prompt_prior import _build_prior_section
from review.record import Question, VerifiedNote
from review.reply_threads import ReplyThreads
from review.store import StoredReview
from review.types import ReplyState, ReviewMeta
from review_record_support import finding, record, store_record

DIFF = (
    "diff --git a/file.go b/file.go\n"
    "--- a/file.go\n"
    "+++ b/file.go\n"
    "@@ -1,3 +1,10 @@\n"
    "+line\n"
)
# A later diff in which file.go's added lines moved out from under line 5.
MOVED_DIFF = DIFF.replace("@@ -1,3 +1,10 @@", "@@ -1,3 +20,4 @@")


def _thread(thread_id, body, *, author="bot", resolved=False, replies=()):
    nodes = [{"author": {"login": author}, "body": body}]
    nodes += [{"author": {"login": who}, "body": text} for who, text in replies]
    return {"id": thread_id, "isResolved": resolved, "path": "file.go", "line": 5,
            "comments": {"nodes": nodes}}


def _pr_data(*threads, complete=True):
    return PRData(
        viewer_login="bot", head_sha="abc", head_ref="feat", base_ref="main",
        review_threads=list(threads), threads_complete=complete,
    )


QUESTION = Question("Q1", "file.go", 5, "Is the retry bounded?")
NOTE = VerifiedNote("file.go", 5, "Checked the lock order, no cycle")


class TestMarkers:
    def test_the_kind_is_read_back_off_the_posted_body(self):
        body = f"**[Verified]**{note_marker(NoteKind.VERIFIED)} text"
        assert note_kind_of(body) is NoteKind.VERIFIED

    def test_an_unknown_kind_is_not_a_neighbour(self):
        assert note_kind_of("x <!-- note:other --> y") is None

    def test_no_marker_is_no_kind(self):
        assert note_kind_of("**[M1]** a finding") is None

    def test_stripping_leaves_the_words(self):
        text = f"**[Q1]**{sid_marker('abc')}{note_marker(NoteKind.QUESTION)} why"
        assert strip_note_markers(text) == f"**[Q1]**{sid_marker('abc')} why"


class TestPlaceNotes:
    def test_an_anchored_question_is_an_inline_comment(self):
        placement = place_notes(record(questions=(QUESTION,)), DIFF, "o/r", "1", None, dry_run=True)
        sid = note_stable_id("file.go", 5, "Is the retry bounded?")
        assert placement.comments == [{
            "path": "file.go", "side": "RIGHT", "line": 5,
            "body": f"**[Q1]** <!-- sid:{sid} --> <!-- note:question --> Is the retry bounded?",
        }]

    def test_an_anchored_note_is_a_verified_comment(self):
        placement = place_notes(record(verified=(NOTE,)), DIFF, "o/r", "1", None, dry_run=True)
        (comment,) = placement.comments
        assert comment["body"].startswith("**[Verified]**")
        assert "<!-- note:verified -->" in comment["body"]
        assert comment["body"].endswith(" Checked the lock order, no cycle")

    def test_the_body_record_loses_what_is_inline(self):
        placement = place_notes(
            record(questions=(QUESTION,), verified=(NOTE,)), DIFF, "o/r", "1", None, dry_run=True)
        assert placement.record.questions == ()
        assert placement.record.verified == ()

    def test_a_note_without_a_location_stays_in_the_body(self):
        loose = Question("Q1", None, None, "Why this design?")
        placement = place_notes(record(questions=(loose,)), DIFF, "o/r", "1", None, dry_run=True)
        assert placement.comments == []
        assert placement.record.questions == (loose,)

    def test_a_line_outside_the_diff_stays_in_the_body(self):
        far = Question("Q1", "file.go", 400, "Why?")
        placement = place_notes(record(questions=(far,)), DIFF, "o/r", "1", None, dry_run=True)
        assert placement.comments == []
        assert placement.record.questions == (far,)

    def test_a_file_outside_the_diff_stays_in_the_body(self):
        other = Question("Q1", "other.go", 5, "Why?")
        placement = place_notes(record(questions=(other,)), DIFF, "o/r", "1", None, dry_run=True)
        assert placement.comments == []
        assert placement.record.questions == (other,)

    def test_a_note_already_on_the_pr_is_dropped_everywhere(self):
        posted = _thread("T1", f"**[Q1]**{sid_marker('x')}{note_marker(NoteKind.QUESTION)} "
                               "Is the retry bounded?")
        placement = place_notes(
            record(questions=(QUESTION,)), DIFF, "o/r", "1", _pr_data(posted))
        assert placement.comments == []
        assert placement.record.questions == ()

    def test_a_different_note_on_the_same_file_is_still_posted(self):
        posted = _thread("T1", "**[Q1]** Does the cache ever evict a pinned entry?")
        placement = place_notes(
            record(questions=(QUESTION,)), DIFF, "o/r", "1", _pr_data(posted))
        assert len(placement.comments) == 1

    def test_a_dry_run_does_not_look_at_the_pr(self):
        posted = _thread("T1", "**[Q1]** Is the retry bounded?")
        placement = place_notes(
            record(questions=(QUESTION,)), DIFF, "o/r", "1", _pr_data(posted), dry_run=True)
        assert len(placement.comments) == 1


class TestReanchor:
    def test_a_note_that_no_longer_anchors_returns_to_the_body(self):
        placement = place_notes(record(questions=(QUESTION,)), DIFF, "o/r", "1", None, dry_run=True)
        moved = placement.reanchor(MOVED_DIFF)
        assert moved.comments == []
        assert moved.record.questions == (QUESTION,)

    def test_a_note_that_still_anchors_stays_inline(self):
        placement = place_notes(record(questions=(QUESTION,)), DIFF, "o/r", "1", None, dry_run=True)
        assert placement.reanchor(DIFF).comments == placement.comments

    def test_the_full_record_keeps_every_note_for_a_body_only_post(self):
        placement = place_notes(
            record(questions=(QUESTION,), verified=(NOTE,)), DIFF, "o/r", "1", None, dry_run=True)
        assert placement.full.questions == (QUESTION,)
        assert placement.full.verified == (NOTE,)

    def test_an_empty_placement_is_the_record_untouched(self):
        rec = record(questions=(QUESTION,))
        placement = NotePlacement.empty(rec)
        assert placement.record == rec
        assert placement.comments == []


class TestResolveVerifiedThreads:
    VERIFIED = f"**[Verified]**{note_marker(NoteKind.VERIFIED)} checked"

    def _resolve(self, *threads, complete=True):
        with patch("review.notes.resolve_thread", return_value=True) as resolve:
            count = resolve_verified_threads("o/r", _pr_data(*threads, complete=complete))
        return count, [c.args[0] for c in resolve.call_args_list]

    def test_an_open_verified_thread_is_resolved(self):
        count, ids = self._resolve(_thread("T1", self.VERIFIED))
        assert (count, ids) == (1, ["T1"])

    def test_a_resolved_thread_is_left_alone(self):
        assert self._resolve(_thread("T1", self.VERIFIED, resolved=True)) == (0, [])

    def test_a_question_thread_is_never_resolved(self):
        question = f"**[Q1]**{note_marker(NoteKind.QUESTION)} why"
        assert self._resolve(_thread("T1", question)) == (0, [])

    def test_a_finding_thread_is_never_resolved(self):
        assert self._resolve(_thread("T1", "**[M1] [Must-fix]** a bug")) == (0, [])

    def test_a_thread_someone_else_opened_is_left_alone(self):
        assert self._resolve(_thread("T1", self.VERIFIED, author="alice")) == (0, [])

    def test_a_thread_the_author_replied_to_is_left_open(self):
        replied = _thread("T1", self.VERIFIED, replies=[("alice", "not so fast")])
        assert self._resolve(replied) == (0, [])

    def test_the_sweep_is_idempotent(self):
        assert self._resolve(_thread("T1", self.VERIFIED)) == (1, ["T1"])
        assert self._resolve(_thread("T1", self.VERIFIED, resolved=True)) == (0, [])

    def test_a_failed_resolve_is_not_counted(self):
        with patch("review.notes.resolve_thread", return_value=False):
            assert resolve_verified_threads("o/r", _pr_data(_thread("T1", self.VERIFIED))) == 0

    def test_a_draft_is_not_reported_as_a_failed_resolve(self, capsys):
        data = _pr_data(_thread("T1", self.VERIFIED))
        assert resolve_verified_threads("o/r", data) == 0
        err = capsys.readouterr().err
        assert "DRAFT (not published) — resolve thread T1" in err
        assert "Could not resolve" not in err

    def test_a_failed_resolve_is_warned_when_publishing(self, publishing_on, capsys):
        data = _pr_data(_thread("T1", self.VERIFIED))
        with patch("review.notes.resolve_thread", return_value=False):
            assert resolve_verified_threads("o/r", data) == 0
        assert "Could not resolve [Verified] thread T1" in capsys.readouterr().err

    def test_a_graphql_error_reason_is_logged(self, publishing_on, capsys):
        from core.proc import CmdResult
        data = _pr_data(_thread("T1", self.VERIFIED))
        failed = CmdResult(returncode=1, stderr="GraphQL: Forbidden")
        with patch("gh.client.graphql", return_value=failed):
            assert resolve_verified_threads("o/r", data) == 0
        err = capsys.readouterr().err
        assert "resolve thread T1 failed: GraphQL: Forbidden" in err
        assert "Could not resolve [Verified] thread T1" in err

    def test_without_a_login_nothing_is_resolved(self):
        data = PRData(viewer_login="", head_sha="a", head_ref="f", base_ref="m",
                      review_threads=[_thread("T1", self.VERIFIED)])
        with patch("review.notes.resolve_thread") as resolve:
            assert resolve_verified_threads("o/r", data) == 0
        resolve.assert_not_called()


class TestRunPostWiring:
    def _post(self, rp, tmp_path, rec, pr_data):
        import argparse
        review_dir = tmp_path / "review"
        review_dir.mkdir(exist_ok=True)
        review_file = review_dir / "review.md"
        store_record(review_file, rec, ReviewMeta(head_sha="abc", repo="o/r"))
        args = argparse.Namespace(
            repo="o/r", pr="1", review_file=str(review_file), dry_run=False,
            chunk_size=30, severity="M,S,N,I", debug=False,
        )
        payloads = []

        def capture(endpoint, **kw):
            if kw.get("input_text"):
                payloads.append(json.loads(kw["input_text"]))
            return {"id": 42}

        with (
            patch.object(rp, "fetch_pr_data", return_value=pr_data),
            patch.object(rp, "_get_diff", return_value=DIFF),
            patch.object(rp, "fetch_bot_reviews", return_value=review.dedup.BotReviews()),
            patch.object(rp, "check_review_already_posted", return_value=set()),
            patch.object(rp, "_check_existing_pending", return_value=rp.PendingReview()),
            patch("gh.client.api_json", side_effect=capture),
            patch("review.notes.resolve_thread", return_value=True) as resolve,
        ):
            rp.run_post(MagicMock(), args, "o/r", rp.ReviewMeta(repo="o/r"), review_file)
        return payloads, resolve

    def test_a_question_is_posted_inline_and_leaves_the_body(self, rp, tmp_path):
        rec = record(finding("M1", "Fix this bug", path="file.go", line=5),
                     summary="Ok", questions=(QUESTION,))
        payloads, _ = self._post(rp, tmp_path, rec, _pr_data())
        (payload,) = payloads
        bodies = [c["body"] for c in payload["comments"]]
        assert any("<!-- note:question -->" in b and "Is the retry bounded?" in b for b in bodies)
        assert "Is the retry bounded?" not in payload["body"]
        assert "### Questions" not in payload["body"]

    def test_an_unanchored_question_stays_in_the_body(self, rp, tmp_path):
        loose = Question("Q1", None, None, "Why this design?")
        rec = record(finding("M1", "Fix this bug", path="file.go", line=5),
                     summary="Ok", questions=(loose,))
        payloads, _ = self._post(rp, tmp_path, rec, _pr_data())
        (payload,) = payloads
        assert "Why this design?" in payload["body"]
        assert all("note:question" not in c["body"] for c in payload["comments"])

    def test_last_rounds_verified_thread_is_resolved_before_posting(self, rp, tmp_path):
        old = _thread("T9", f"**[Verified]**{note_marker(NoteKind.VERIFIED)} old")
        rec = record(finding("M1", "Fix this bug", path="file.go", line=5), summary="Ok")
        _, resolve = self._post(rp, tmp_path, rec, _pr_data(old))
        assert [c.args[0] for c in resolve.call_args_list] == ["T9"]


class TestPriorQuestions:
    SID = note_stable_id("file.go", 5, "Is the retry bounded?")

    def _prior(self, *questions):
        return StoredReview(record(finding("M1", "bug", path="file.go", line=9), questions=questions),
                            ReviewMeta())

    def _threads(self, **fields):
        base = {"state": ReplyState.REPLIED, "stable_id": self.SID, "finding_id": "",
                "replies": [{"author": "alice", "body": "Yes, capped at 3"}]}
        return ReplyThreads(threads=[{**base, **fields}], summary={})

    def test_the_author_s_reply_is_shown_under_the_question(self):
        section = _build_prior_section(self._prior(QUESTION), "", None, self._threads())
        assert "<prior_questions>" in section
        assert "Is the retry bounded?" in section
        assert "reply from @alice: Yes, capped at 3" in section

    def test_an_unanswered_question_is_listed_without_a_reply(self):
        section = _build_prior_section(self._prior(QUESTION), "", None, self._threads(replies=[]))
        assert "Is the retry bounded?" in section
        assert "reply from" not in section

    def test_a_question_posted_in_the_body_has_no_thread_and_is_still_listed(self):
        section = _build_prior_section(self._prior(QUESTION), "", None, None)
        assert "Is the retry bounded?" in section

    def test_a_resolved_thread_says_so(self):
        threads = self._threads(state=ReplyState.RESOLVED, replies=[])
        assert "thread resolved" in _build_prior_section(self._prior(QUESTION), "", None, threads)

    def test_a_reply_matches_by_identity_not_by_number(self):
        other = self._threads(stable_id="ffffffff")
        assert "reply from" not in _build_prior_section(self._prior(QUESTION), "", None, other)

    def test_a_long_reply_is_cut(self):
        threads = self._threads(replies=[{"author": "alice", "body": "x" * 900}])
        section = _build_prior_section(self._prior(QUESTION), "", None, threads)
        assert "x" * 400 + "…" in section
        assert "x" * 401 not in section

    def test_questions_are_scoped_with_the_files(self):
        elsewhere = Question("Q2", "other.go", 3, "Is this reachable?")
        section = _build_prior_section(self._prior(QUESTION, elsewhere), "", ["file.go"], None)
        assert "Is the retry bounded?" in section
        assert "Is this reachable?" not in section

    def test_no_prior_questions_adds_nothing(self):
        assert "prior_questions" not in _build_prior_section(self._prior(), "", None, None)

    def test_a_prior_with_only_questions_still_reaches_the_prompt(self):
        prior = StoredReview(record(questions=(QUESTION,)), ReviewMeta())
        assert "Is the retry bounded?" in _build_prior_section(prior, "", None, None)


class TestRetryKeepsNotes:
    """A retry after an unresolvable line re-anchors the notes with the findings."""

    def _retry(self, rp, fresh_diff, *, fail_first=False):
        import argparse
        rec = record(summary="Ok", questions=(QUESTION,), verified=(NOTE,))
        placement = place_notes(rec, DIFF, "o/r", "1", None, dry_run=True)
        posted = {}
        calls = [0]

        def capture(*a, **kw):
            calls[0] += 1
            if fail_first and calls[0] == 1:
                raise rp.LineResolutionError("still broken")
            posted["body"], posted["comments"] = a[3], a[4]
            return [{"id": 1}]

        with (
            patch("gh.pr_reads._get_diff", return_value=fresh_diff),
            patch("review.posting._post_chunked_review", side_effect=capture),
            patch("gh.pr_reads._check_existing_pending", return_value=rp.PendingReview()),
        ):
            rp._reclassify_and_retry(
                argparse.Namespace(repo="o/r", pr="1"), [], [], "abc", 30, {"M"},
                record=rec, meta=ReviewMeta(), notes=placement,
            )
        return posted

    def test_notes_that_still_anchor_are_posted_inline(self, rp):
        posted = self._retry(rp, DIFF)
        assert len(posted["comments"]) == 2
        assert "Is the retry bounded?" not in posted["body"]

    def test_notes_that_no_longer_anchor_move_to_the_body(self, rp):
        posted = self._retry(rp, MOVED_DIFF)
        assert posted["comments"] == []
        assert "Is the retry bounded?" in posted["body"]

    def test_giving_up_on_inline_posting_puts_every_note_in_the_body(self, rp):
        posted = self._retry(rp, DIFF, fail_first=True)
        assert posted["comments"] == []
        assert "Is the retry bounded?" in posted["body"]
