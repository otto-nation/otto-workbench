"""A question's answer: asked in the tracking file, read back, carried to the row.

The tracking file is a serialization format, so these are round trips: render a
flagged item, edit the result the way an agent would, and check the parse says
what the edit meant.
"""

import sys
from pathlib import Path
from unittest.mock import patch

LIB_DIR = str(Path(__file__).resolve().parent.parent / "ai" / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import fix.comment_checklist  # noqa: E402
import fix.stage_tracking  # noqa: E402
import fix.tracking  # noqa: E402
import git.topology  # noqa: E402
import pr.thread_context  # noqa: E402
from fix.types import FixItem  # noqa: E402
from pr.fix import FixOutcome  # noqa: E402
from pr.thread_models import CommentItem, triage_result_from_dict  # noqa: E402

_PLACEHOLDER = f"Answer: {fix.tracking.ANSWER.placeholder}"


def _rendered(question=True, body="**Summary:** which watermark?\n"):
    return fix.tracking.render(
        "Fix", [FixItem(id="Q1", file="plan.md", line=9, label="@r",
                        body=body, question=question)])


def _parsed(tmp_path, text):
    path = tmp_path / "tracking.md"
    path.write_text(text)
    return fix.tracking.parse(path)[0]


class TestRender:
    def test_a_question_carries_the_note_and_an_answer_line_under_fixed(self):
        text = _rendered()
        assert "asks a question" in text
        assert f"- [ ] fixed — <why>\n  {_PLACEHOLDER}\n- [ ] declined" in text

    def test_a_plain_item_carries_neither(self):
        text = _rendered(question=False)
        assert "Answer:" not in text
        assert "asks a question" not in text

    def test_the_plan_stage_is_asked_under_its_fix_box(self):
        """Only the planner is shown the reviewer's comment, so it answers."""
        text = fix.tracking.render(
            "Plan", [FixItem(id="Q1", question=True)],
            fix.stage_tracking.PLAN_BOXES)
        assert "asks a question" in text
        assert f"  Test: <test id — asserts, or No test: why>\n  {_PLACEHOLDER}\n" in text

    def test_the_comment_blind_implement_stage_is_not_asked(self):
        text = fix.tracking.render(
            "Implement", [FixItem(id="Q1", question=True)],
            fix.stage_tracking.IMPLEMENT_BOXES)
        assert "Answer:" not in text
        assert "asks a question" not in text

    def test_the_escalate_stage_is_asked(self):
        text = fix.tracking.render(
            "Escalate", [FixItem(id="Q1", question=True)],
            fix.stage_tracking.ESCALATE_BOXES)
        assert f"  {_PLACEHOLDER}\n" in text


class TestParse:
    def test_the_answer_is_read_and_the_reason_keeps_its_own_words(self, tmp_path):
        text = _rendered().replace(
            f"- [ ] fixed — <why>\n  {_PLACEHOLDER}",
            "- [x] fixed — No test: prose\n"
            "  Answer: Cap W at the oldest in-flight start;\n"
            "    both bounds exclusive.")
        outcome = _parsed(tmp_path, text)
        assert outcome.outcome is FixOutcome.FIXED
        assert outcome.reason == "No test: prose"
        assert outcome.answer == (
            "Cap W at the oldest in-flight start; both bounds exclusive.")

    def test_an_unreplaced_placeholder_is_no_answer(self, tmp_path):
        text = _rendered().replace("- [ ] fixed — <why>", "- [x] fixed — No test: prose")
        assert _parsed(tmp_path, text).answer == ""

    def test_a_reviewer_quoted_answer_line_above_the_boxes_is_not_the_answer(
            self, tmp_path):
        text = _rendered(body="Answer: from the reviewer's comment\n").replace(
            "- [ ] fixed — <why>", "- [x] fixed — No test: prose")
        assert _parsed(tmp_path, text).answer == ""

    def test_checkbox_and_answer_in_fenced_code_context_are_ignored(self, tmp_path):
        body = "```markdown\n- [ ] sample\nAnswer: quoted from the code\n```\n"
        text = _rendered(body=body).replace(
            "- [ ] fixed — <why>", "- [x] fixed — No test: prose")
        assert _parsed(tmp_path, text).answer == ""

    def test_an_answer_under_a_box_that_was_not_fixed_is_dropped(self, tmp_path):
        text = _rendered().replace(
            "- [ ] declined — <why>", "- [x] declined — not applicable").replace(
            _PLACEHOLDER, "Answer: left over")
        outcome = _parsed(tmp_path, text)
        assert outcome.outcome is FixOutcome.DECLINED
        assert outcome.answer == ""


class TestWhereTheFlagComesFrom:
    def test_the_checklist_flags_an_item_triage_marked_as_asking(self, tmp_path):
        asked = CommentItem(id="ic-1-0", reviewer="r", summary="s", asks_question=True)
        plain = CommentItem(id="ic-1-1", reviewer="r", summary="s")
        with patch.object(pr.thread_context, "diff_context_for_file", return_value=""), \
             patch.object(git.topology, "default_branch_cached", return_value="main"):
            items = fix.comment_checklist.fix_items(
                [], {}, tmp_path, fixable_items=[asked, plain])
        assert [i.question for i in items] == [True, False]

    def test_triage_json_sets_the_flag(self):
        result = triage_result_from_dict({"threads": [
            {"id": "t1", "asks_question": True},
            {"id": "t2"},
        ]})
        assert [t.asks_question for t in result.threads] == [True, False]
