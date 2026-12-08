"""Triage replies may only name handles that were in the prompt.

A one-character slip in a GraphQL node id used to be persisted as a real
thread. Handles (`T1`, `C1`) make that unrepresentable; unknown or duplicate
handles fail the round rather than writing a phantom.
"""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from review_threads_support import _no_published_summary  # noqa: E402,F401
import agent.backend
import pr.thread_context
import pr.triage
from pr.thread_models import PRReport, ReportThread


REAL_THREAD = "PRRT_kwDOABCDEFGHIJKLMN69"
PHANTOM_THREAD = "PRRT_kwDOABCDEFGHIJKLMN6-"
REVIEW_ID = 5506752759


def _thread_report(tid=REAL_THREAD):
    return PRReport(threads=[ReportThread(id=tid, reviewer="kgn")])


def _comment_report():
    return PRReport(review_body_comments=[{
        "id": REVIEW_ID, "user": "bob", "body": "nit: rename x", "seen": False,
    }])


def _thread_json(tid, **extra):
    entry = {"id": tid, "classification": "question", "summary": "s"}
    entry.update(extra)
    return json.dumps({"threads": [entry]})


def _run(tmp_path, report, replies, trail=None):
    remaining = list(replies)

    def prompt(text, **kw):
        prompts.append(text)
        return (remaining.pop(0) if remaining else replies[-1], 0)

    prompts = []
    with (
        patch.object(agent.backend, "prompt", side_effect=prompt),
        patch.object(pr.thread_context, "branch_commit_log", return_value=""),
    ):
        result, rc = pr.triage.run_triage(report, tmp_path, {}, trail)
    return result, rc, prompts


class TestUnknownAndDuplicateHandlesFailTheRound:
    def test_an_unknown_thread_handle_retries_once_then_fails(self, tmp_path):
        trail = MagicMock()
        result, rc, prompts = _run(
            tmp_path, _thread_report(),
            [_thread_json("T99"), _thread_json("T99")],
            trail,
        )
        assert (result, rc) == (None, 1)
        assert len(prompts) == 2
        hint = prompts[1].replace(prompts[0], "")
        assert "T99" in hint
        assert "T1" in hint
        assert "T99" in trail.failure.call_args.args[1]

    def test_a_mangled_graphql_id_is_unknown_not_persisted(self, tmp_path):
        result, rc, prompts = _run(
            tmp_path, _thread_report(),
            [_thread_json(PHANTOM_THREAD), _thread_json(PHANTOM_THREAD)],
        )
        assert (result, rc) == (None, 1)
        assert len(prompts) == 2
        assert PHANTOM_THREAD in prompts[1].replace(prompts[0], "")

    def test_echoing_the_raw_github_id_is_also_unknown(self, tmp_path):
        result, rc, _ = _run(
            tmp_path, _thread_report(),
            [_thread_json(REAL_THREAD), _thread_json(REAL_THREAD)],
        )
        assert (result, rc) == (None, 1)

    def test_a_duplicate_thread_handle_retries_once_then_fails(self, tmp_path):
        dup = json.dumps({"threads": [
            {"id": "T1", "classification": "question", "summary": "a"},
            {"id": "T1", "classification": "question", "summary": "b"},
        ]})
        result, rc, prompts = _run(tmp_path, _thread_report(), [dup, dup])
        assert (result, rc) == (None, 1)
        assert len(prompts) == 2
        assert "T1" in prompts[1].replace(prompts[0], "")

    def test_an_unknown_comment_source_id_retries_once_then_fails(self, tmp_path):
        bad = json.dumps({"threads": [], "comment_items": [{
            "source_id": "C99", "source_type": "review_body", "index": 0,
            "classification": "actionable_suggestion", "verification": "valid",
            "summary": "rename x",
        }]})
        result, rc, prompts = _run(tmp_path, _comment_report(), [bad, bad])
        assert (result, rc) == (None, 1)
        assert len(prompts) == 2
        hint = prompts[1].replace(prompts[0], "")
        assert "C99" in hint
        assert "C1" in hint

    def test_an_empty_thread_id_is_rejected(self, tmp_path):
        result, rc, prompts = _run(
            tmp_path, _thread_report(),
            [_thread_json(""), _thread_json("")],
        )
        assert (result, rc) == (None, 1)
        assert len(prompts) == 2

    def test_the_retry_can_supply_the_real_handle(self, tmp_path):
        result, rc, prompts = _run(
            tmp_path, _thread_report(),
            [_thread_json("T99"), _thread_json("T1")],
        )
        assert rc == 0
        assert result is not None
        assert [t.id for t in result.threads] == [REAL_THREAD]
        assert len(prompts) == 2


class TestHandlesRoundTripToRealIds:
    def test_t1_maps_back_to_the_github_thread_id(self, tmp_path):
        result, rc, prompts = _run(
            tmp_path, _thread_report(), [_thread_json("T1")],
        )
        assert rc == 0
        assert [t.id for t in result.threads] == [REAL_THREAD]
        assert '"T1"' in prompts[0]
        assert REAL_THREAD not in prompts[0]

    def test_c1_maps_back_to_the_comment_source(self, tmp_path):
        good = json.dumps({"threads": [], "comment_items": [{
            "source_id": "C1", "source_type": "review_body", "index": 0,
            "classification": "actionable_suggestion", "verification": "valid",
            "summary": "rename x",
        }]})
        result, rc, prompts = _run(tmp_path, _comment_report(), [good])
        assert rc == 0
        assert result.comment_items[0].source_id == str(REVIEW_ID)
        assert result.comment_items[0].source_type.value == "review_body"
        assert '"C1"' in prompts[0]
        assert str(REVIEW_ID) not in prompts[0]

    def test_two_items_may_share_a_comment_handle(self, tmp_path):
        good = json.dumps({"threads": [], "comment_items": [
            {"source_id": "C1", "source_type": "review_body", "index": 0,
             "classification": "actionable_suggestion", "verification": "valid",
             "summary": "rename x"},
            {"source_id": "C1", "source_type": "review_body", "index": 1,
             "classification": "actionable_suggestion", "verification": "valid",
             "summary": "handle errors"},
        ]})
        result, rc, _ = _run(tmp_path, _comment_report(), [good])
        assert rc == 0
        assert [it.source_id for it in result.comment_items] == [
            str(REVIEW_ID), str(REVIEW_ID),
        ]

    def test_a_thread_on_a_comment_only_round_is_rejected(self, tmp_path):
        """Empty expected thread ids still validate; a hallucinated T1 fails."""
        hallucinated = json.dumps({
            "threads": [{"id": "T1", "classification": "question", "summary": "s"}],
            "comment_items": [{
                "source_id": "C1", "source_type": "review_body", "index": 0,
                "classification": "actionable_suggestion", "verification": "valid",
                "summary": "rename x",
            }],
        })
        result, rc, prompts = _run(
            tmp_path, _comment_report(), [hallucinated, hallucinated],
        )
        assert (result, rc) == (None, 1)
        assert len(prompts) == 2

    def test_a_comment_item_on_a_thread_only_round_is_rejected(self, tmp_path):
        hallucinated = json.dumps({
            "threads": [{"id": "T1", "classification": "question", "summary": "s"}],
            "comment_items": [{
                "source_id": "C1", "source_type": "review_body", "index": 0,
                "classification": "actionable_suggestion", "verification": "valid",
                "summary": "rename x",
            }],
        })
        result, rc, prompts = _run(
            tmp_path, _thread_report(), [hallucinated, hallucinated],
        )
        assert (result, rc) == (None, 1)
        assert len(prompts) == 2

    def test_an_invented_enum_on_a_valid_handle_is_dropped_not_a_crash(
            self, tmp_path):
        """serde degrades the entry to a blank id; apply must skip it."""
        degraded = json.dumps({"threads": [
            {"id": "T1", "settled_by": "the-reviewer"},
        ]})
        result, rc, _ = _run(tmp_path, _thread_report(), [degraded])
        assert rc == 0
        assert result is not None
        assert result.threads == []

    def test_a_bad_comment_id_hint_names_comment_source_ids_not_threads(
            self, tmp_path):
        mixed = PRReport(
            threads=[ReportThread(id=REAL_THREAD, reviewer="kgn")],
            review_body_comments=[{
                "id": REVIEW_ID, "user": "bob", "body": "nit: rename x",
                "seen": False,
            }],
        )
        bad = json.dumps({
            "threads": [{"id": "T1", "classification": "question", "summary": "s"}],
            "comment_items": [{
                "source_id": "C99", "source_type": "review_body", "index": 0,
                "classification": "actionable_suggestion", "verification": "valid",
                "summary": "rename x",
            }],
        })
        result, rc, prompts = _run(tmp_path, mixed, [bad, bad])
        assert (result, rc) == (None, 1)
        hint = prompts[1].replace(prompts[0], "")
        assert 'comment_items "source_id"' in hint
        assert "C1" in hint
        assert "C99" in hint
        assert "Use only these thread" not in hint

    def test_omitted_thread_ids_are_not_a_failure(self, tmp_path):
        result, rc, prompts = _run(
            tmp_path, _thread_report(), ['{"threads": []}'],
        )
        assert rc == 0
        assert result is not None
        assert result.threads == []
        assert len(prompts) == 1
