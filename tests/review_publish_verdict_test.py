"""`--publish verdict`: the review's own verdict chooses the GitHub event.

Opt-in, because it changes what is posted on another person's PR and an approve
can satisfy branch protection. Every expected event below is the literal GitHub
spells, not read back through the mapping under test.
"""

import argparse
import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = str(REPO_ROOT / "ai" / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import cli.review_modes  # noqa: E402
import review.dedup  # noqa: E402
import review.publish  # noqa: E402
from core.phases import Mode  # noqa: E402
from core.proc import CmdResult  # noqa: E402
from core.serde import to_dict  # noqa: E402
from gh.pr_data import PRData  # noqa: E402
from pr.domains import ReviewStatus, ReviewVerdict  # noqa: E402
from pr.state import PostedAs, PostEvent, PostTracking  # noqa: E402
from review.paths import FILENAME_POST_SESSION  # noqa: E402
from review.record import Disposition  # noqa: E402
from review.render import comment_body  # noqa: E402
from review.posting import (  # noqa: E402
    PUBLISH_CHOICES, PUBLISH_VERDICT, ReviewEvent, event_for_verdict, resolve_publish,
)
from review.store import StoredReview  # noqa: E402
from review.types import ReviewMeta  # noqa: E402
from review_record_support import finding, record, store_record  # noqa: E402

HEAD = "aaa1111bbb2222"
DIFF = (
    "diff --git a/file.go b/file.go\n--- a/file.go\n+++ b/file.go\n"
    "@@ -1,3 +1,10 @@\n+line\n"
)


def _stored(*findings, **meta):
    meta.setdefault("mode", Mode.PR)
    meta.setdefault("status", ReviewStatus.COMPLETED)
    return StoredReview(record(*findings, summary="Ok"), ReviewMeta(**meta))


def _pr(author="alice", viewer="bot", head=HEAD, **kw):
    return PRData(viewer_login=viewer, author=author, head_sha=head,
                  head_ref="feat", base_ref="main", **kw)


MUST = finding("M1", "Fix this bug", path="file.go", line=5)
SHOULD = finding("S1", "Consider this", path="file.go", line=5)
NIT = finding("N1", "A nit", path="file.go", line=5)


class TestEventForVerdict:
    @pytest.mark.parametrize("verdict, expected", [
        (ReviewVerdict.APPROVE, "approve"),
        (ReviewVerdict.CHANGES_REQUESTED, "request_changes"),
        (ReviewVerdict.NEEDS_DISCUSSION, "comment"),
        (None, "comment"),
    ])
    def test_the_verdict_maps_to_its_event(self, verdict, expected):
        assert event_for_verdict(verdict, own_pr=False).value == expected

    @pytest.mark.parametrize("verdict", [
        ReviewVerdict.APPROVE, ReviewVerdict.CHANGES_REQUESTED,
        ReviewVerdict.NEEDS_DISCUSSION, None,
    ])
    def test_the_reviewer_s_own_pr_is_always_a_comment(self, verdict):
        assert event_for_verdict(verdict, own_pr=True).value == "comment"


class TestResolvePublish:
    def test_an_explicit_event_is_the_event_it_names(self):
        assert resolve_publish("approve", _stored(MUST), _pr()) is ReviewEvent.APPROVE

    def test_a_must_fix_requests_changes(self):
        assert resolve_publish(PUBLISH_VERDICT, _stored(MUST), _pr()).value == "request_changes"

    def test_a_should_fix_is_a_comment(self):
        assert resolve_publish(PUBLISH_VERDICT, _stored(SHOULD), _pr()).value == "comment"

    def test_a_clean_review_approves(self):
        assert resolve_publish(PUBLISH_VERDICT, _stored(NIT), _pr()).value == "approve"

    def test_a_partial_run_cannot_vouch_so_it_comments(self):
        stored = _stored(NIT, status=ReviewStatus.PARTIAL)
        assert resolve_publish(PUBLISH_VERDICT, stored, _pr()).value == "comment"

    def test_a_self_review_states_no_verdict_so_it_comments(self):
        assert resolve_publish(
            PUBLISH_VERDICT, _stored(MUST, mode=Mode.SELF), _pr()).value == "comment"

    def test_your_own_pr_is_a_comment_whatever_the_verdict(self):
        pr = _pr(author="Bot", viewer="bot")
        assert resolve_publish(PUBLISH_VERDICT, _stored(MUST), pr).value == "comment"
        assert resolve_publish(PUBLISH_VERDICT, _stored(NIT), pr).value == "comment"

    def test_without_pr_data_the_pr_is_taken_to_be_someone_else_s(self):
        assert resolve_publish(PUBLISH_VERDICT, _stored(MUST), None).value == "request_changes"

    def test_an_unknown_viewer_is_not_the_author(self):
        pr = _pr(author="", viewer="")
        assert resolve_publish(PUBLISH_VERDICT, _stored(NIT), pr).value == "approve"


def _declined(f):
    return finding(f.id, f.body, path="file.go", line=5, disposition=Disposition.DECLINED)


class TestADeclinedFindingDoesNotBlockTheEvent:
    """The event follows the verdict the posted body states, not the operator ledger."""

    def test_a_declined_should_fix_alone_approves(self):
        stored = _stored(_declined(SHOULD))
        assert resolve_publish(PUBLISH_VERDICT, stored, _pr()).value == "approve"

    def test_a_declined_must_fix_alone_approves(self):
        stored = _stored(_declined(MUST))
        assert resolve_publish(PUBLISH_VERDICT, stored, _pr()).value == "approve"

    def test_an_open_should_fix_beside_a_declined_one_comments(self):
        other = finding("S2", "Another", path="file.go", line=9)
        stored = _stored(_declined(SHOULD), other)
        assert resolve_publish(PUBLISH_VERDICT, stored, _pr()).value == "comment"

    def test_your_own_pr_still_comments(self):
        pr = _pr(author="bot", viewer="bot")
        assert resolve_publish(PUBLISH_VERDICT, _stored(_declined(SHOULD)), pr).value == "comment"

    @pytest.mark.parametrize("findings, word, event", [
        ((_declined(SHOULD),), "Approve", "approve"),
        ((_declined(MUST),), "Approve", "approve"),
        ((SHOULD,), "Needs discussion", "comment"),
        ((MUST,), "Request changes", "request_changes"),
    ])
    def test_the_posted_event_and_the_body_verdict_agree(self, findings, word, event):
        stored = _stored(*findings)
        body = comment_body(
            stored.record, [], meta=stored.meta, has_inline=False, severity_filter=set())
        assert f"**Verdict: {word}.**" in body
        assert resolve_publish(PUBLISH_VERDICT, stored, _pr()).value == event


class TestTheFlagIsAccepted:
    def test_both_entry_points_list_verdict_beside_the_events(self):
        assert PUBLISH_CHOICES == ("comment", "approve", "request_changes", "verdict")
        assert cli.review_modes.MODES["--publish"].choices == PUBLISH_CHOICES

    def test_pr_review_publish_alone_passes_it_to_publish_draft(self, tmp_path):
        from review.publish import DraftPublish
        with patch("cli.review_modes.find_review_file", return_value=tmp_path / "review.md"), \
             patch("review.publish.publish_draft", return_value=DraftPublish.PUBLISHED) as call:
            rc = cli.review_modes.publish(
                ["--publish", "verdict"], MagicMock(repo="o/r", pr_number=1), bin_dir=tmp_path)
        assert rc == 0
        assert call.call_args.args[3] == "verdict"


def _write_tracking(review_dir):
    tracking = PostTracking(
        posted_as=PostedAs.REVIEW.value, status=PostEvent.PENDING.value,
        review_id=7, submitted=False, head_sha_at_post=HEAD, commit_id=HEAD,
    )
    (review_dir / FILENAME_POST_SESSION).write_text(json.dumps(to_dict(tracking)) + "\n")


class TestPublishingADraft:
    def _publish(self, tmp_path, monkeypatch, stored, *, author="alice"):
        review_dir = tmp_path / "review"
        review_dir.mkdir()
        store_record(review_dir / "review.md", stored.record, stored.meta)
        _write_tracking(review_dir)
        data = _pr(author=author, reviews=[{"state": "PENDING", "databaseId": 7}])
        monkeypatch.setattr(review.publish, "fetch_pr_data", lambda *a, **k: data)
        calls = []

        def api(endpoint, **kw):
            calls.append(json.loads(kw["input_text"]))
            return CmdResult(0, "{}")

        monkeypatch.setattr(review.publish.gh.client, "api", api)
        outcome = review.publish.publish_draft(
            "o/r", "1", str(review_dir / "review.md"), PUBLISH_VERDICT)
        return outcome, calls

    def test_a_must_fix_publishes_the_draft_as_request_changes(self, tmp_path, monkeypatch):
        outcome, calls = self._publish(tmp_path, monkeypatch, _stored(MUST))
        assert outcome is review.publish.DraftPublish.PUBLISHED
        assert calls == [{"event": "REQUEST_CHANGES"}]

    def test_a_clean_review_publishes_it_as_approve(self, tmp_path, monkeypatch):
        _, calls = self._publish(tmp_path, monkeypatch, _stored(NIT))
        assert calls == [{"event": "APPROVE"}]

    def test_your_own_pr_publishes_it_as_a_comment(self, tmp_path, monkeypatch):
        _, calls = self._publish(tmp_path, monkeypatch, _stored(MUST), author="bot")
        assert calls == [{"event": "COMMENT"}]

    def test_a_review_without_a_record_is_refused_before_any_write(self, tmp_path, monkeypatch):
        review_dir = tmp_path / "review"
        review_dir.mkdir()
        (review_dir / "review.md").write_text("## Must fix\n")
        _write_tracking(review_dir)
        data = _pr(reviews=[{"state": "PENDING", "databaseId": 7}])
        monkeypatch.setattr(review.publish, "fetch_pr_data", lambda *a, **k: data)
        written = []
        monkeypatch.setattr(review.publish.gh.client, "api",
                            lambda *a, **k: written.append(a) or CmdResult(0, "{}"))
        outcome = review.publish.publish_draft(
            "o/r", "1", str(review_dir / "review.md"), PUBLISH_VERDICT)
        assert outcome is review.publish.DraftPublish.FAILED
        assert written == []


class TestPostingPublished:
    def _post(self, rp, tmp_path, stored, *, author="alice", head_sha=HEAD):
        review_dir = tmp_path / "review"
        review_dir.mkdir(exist_ok=True)
        review_file = review_dir / "review.md"
        store_record(review_file, stored.record, ReviewMeta(
            head_sha=HEAD, repo="o/r", mode=stored.meta.mode, status=stored.meta.status))
        args = argparse.Namespace(
            repo="o/r", pr="1", review_file=str(review_file), dry_run=False,
            chunk_size=30, severity="M,S,N,I", debug=False, publish=PUBLISH_VERDICT)
        payloads = []

        def capture(endpoint, **kw):
            if kw.get("input_text"):
                payloads.append(json.loads(kw["input_text"]))
            return {"id": 42}

        with (
            patch.object(rp, "fetch_pr_data", return_value=_pr(author=author, head=head_sha)),
            patch.object(rp, "_get_diff", return_value=DIFF),
            patch.object(rp, "fetch_bot_reviews", return_value=review.dedup.BotReviews()),
            patch.object(rp, "check_review_already_posted", return_value=set()),
            patch.object(rp, "_check_existing_pending", return_value=rp.PendingReview()),
            patch("gh.client.api_json", side_effect=capture),
        ):
            status = rp.run_post(MagicMock(), args, "o/r", rp.ReviewMeta(repo="o/r"), review_file)
        return status, payloads, args

    def test_a_must_fix_is_posted_as_request_changes(self, rp, tmp_path):
        status, payloads, _ = self._post(rp, tmp_path, _stored(MUST))
        assert status == 0
        assert payloads[-1]["event"] == "REQUEST_CHANGES"

    def test_your_own_pr_is_posted_as_a_comment(self, rp, tmp_path):
        _, payloads, _ = self._post(rp, tmp_path, _stored(MUST), author="bot")
        assert payloads[-1]["event"] == "COMMENT"

    def test_the_callers_namespace_is_left_as_it_was(self, rp, tmp_path):
        _, _, args = self._post(rp, tmp_path, _stored(MUST))
        assert args.publish == "verdict"

    def test_an_approve_the_verdict_chose_is_refused_on_a_drifted_head(self, rp, tmp_path):
        status, payloads, _ = self._post(rp, tmp_path, _stored(NIT), head_sha="ccc3333ddd4444")
        assert status == 1
        assert payloads == []
