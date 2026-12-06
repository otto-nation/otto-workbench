"""Plan / implement / escalate checklist vocabularies."""

import sys
from pathlib import Path

import pytest

LIB_DIR = str(Path(__file__).resolve().parent.parent / "ai" / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import fix.stage_tracking
import fix.tracking
from fix.plan_model import PlanVerdict
from fix.types import FixItem
from pr.fix import Escalation, FixOutcome, Handoff


def _item():
    return FixItem(id="T1", file="a.py", line=3, label="@r", body="reviewer text")


def _tick(text: str, label: str, reason: str = "") -> str:
    old = f"- [ ] {label}"
    if reason:
        return text.replace(f"{old} — <why>", f"- [x] {label} — {reason}", 1)
    return text.replace(old, f"- [x] {label}", 1)


def _answered(path: Path, label: str, after: str, reason: str = "") -> Path:
    """Tick `label` and write `after` straight under the ticked box, as an agent does."""
    text = _tick(path.read_text(), label, reason)
    marker = f"- [x] {label}"
    start = text.index(marker)
    eol = text.index("\n", start)
    # Whatever the scaffold put under the box is what the agent edited away.
    nxt = text.find("\n- [ ] ", eol)
    end = nxt if nxt != -1 else len(text.rstrip("\n"))
    path.write_text(text[:eol] + "\n" + after.rstrip("\n") + text[end:])
    return path


def _write(path: Path, boxes, body="", title="t"):
    fix.tracking.write(path, title, [_item()], boxes)
    if body:
        text = path.read_text()
        text = text.replace("- [ ] ", body.rstrip() + "\n\n- [ ] ", 1)
        path.write_text(text)
    return path


class TestPlanVocabulary:
    def test_fix_round_trip_with_labelled_fields(self, tmp_path):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES, body=(
            "Files: a.py, tests/a_test.py\n"
            "Change: rename f to g\n"
            "more change\n"
            "Test: test_g — asserts g\n"
        ))
        path.write_text(_tick(path.read_text(), "fix"))
        plans = fix.stage_tracking.parse_plan(path, [_item()])
        plan = plans["T1"]
        assert plan.verdict is PlanVerdict.FIX
        assert plan.files == ("a.py", "tests/a_test.py")
        assert "rename f to g" in plan.change
        assert "more change" in plan.change
        assert plan.test == "test_g — asserts g"
        assert plan.valid

    def test_dashed_file_names_survive(self, tmp_path):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES, body=(
            "Files:\n- -foo.py\n- a-\nChange: x\nTest: t\n"
        ))
        path.write_text(_tick(path.read_text(), "fix"))
        assert fix.stage_tracking.parse_plan(path, [_item()])["T1"].files == ("-foo.py", "a-")

    def test_untouched_item_is_absent(self, tmp_path):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES)
        assert fix.stage_tracking.parse_plan(path, [_item()]) == {}

    def test_dismiss_keeps_its_reason(self, tmp_path):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES)
        path.write_text(_tick(path.read_text(), "dismiss", "not our bug"))
        plan = fix.stage_tracking.parse_plan(path, [_item()])["T1"]
        assert plan.verdict is PlanVerdict.DISMISS
        assert plan.reason == "not our bug"
        assert plan.valid


_PR_FILES = frozenset({"a.py", "tests/a_test.py"})

# The shapes agents write the plan fields in. Every one has to read back as the
# same plan: the template can only promise one, and the agent will not keep it.
_FIELD_SHAPES = {
    "indented bold bullets": (
        "  - **Files:** `a.py`, `tests/a_test.py`\n"
        "  - **Change:** rename f to g\n"
        "  - **Test:** test_g — asserts g\n"
    ),
    "bold label after the colon": (
        "  - **Files**: a.py, tests/a_test.py\n"
        "  - **Change**: rename f to g\n"
        "  - **Test**: test_g — asserts g\n"
    ),
    "column-0 bold labels": (
        "**Files:** a.py, tests/a_test.py\n"
        "**Change:** rename f to g\n"
        "**Test:** test_g — asserts g\n"
    ),
    "plain bullets": (
        "- Files: a.py, tests/a_test.py\n"
        "- Change: rename f to g\n"
        "* Test: test_g — asserts g\n"
    ),
    "plain canonical": (
        "Files: a.py, tests/a_test.py\n"
        "Change: rename f to g\n"
        "Test: test_g — asserts g\n"
    ),
    "indented plain": (
        "  Files: a.py, tests/a_test.py\n"
        "  Change: rename f to g\n"
        "  Test: test_g — asserts g\n"
    ),
}


class TestPlanFieldShapes:
    @pytest.mark.parametrize("shape", sorted(_FIELD_SHAPES))
    def test_every_shape_reads_back_as_the_same_plan(self, tmp_path, shape):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES)
        _answered(path, "fix", _FIELD_SHAPES[shape])
        plan = fix.stage_tracking.parse_plan(
            path, [_item()], pr_files=_PR_FILES,
        )["T1"]
        assert plan.files == ("a.py", "tests/a_test.py")
        assert plan.change == "rename f to g"
        assert plan.test == "test_g — asserts g"
        assert plan.outside_pr == ()
        assert plan.valid

    def test_backticked_paths_are_the_paths(self, tmp_path):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES)
        _answered(path, "fix", (
            "Files:\n- `a.py`\n- `tests/a_test.py`\n"
            "Change: x\nTest: t\n"
        ))
        plan = fix.stage_tracking.parse_plan(
            path, [_item()], pr_files=_PR_FILES,
        )["T1"]
        assert plan.files == ("a.py", "tests/a_test.py")
        assert plan.outside_pr == ()

    def test_a_fix_verdict_does_not_swallow_its_field_block_as_a_reason(
        self, tmp_path,
    ):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES)
        _answered(path, "fix", _FIELD_SHAPES["indented bold bullets"])
        plan = fix.stage_tracking.parse_plan(path, [_item()])["T1"]
        assert plan.reason == ""

    def test_a_decline_keeps_its_reason_and_not_the_fields_under_it(self, tmp_path):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES)
        _answered(path, "dismiss", "  - **Files:** a.py\n", reason="not our bug")
        plan = fix.stage_tracking.parse_plan(path, [_item()])["T1"]
        assert plan.reason == "not our bug"

    def test_a_multi_line_change_runs_to_the_next_field(self, tmp_path):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES)
        _answered(path, "fix", (
            "  - **Files:** a.py\n"
            "  - **Change:** rename f to g\n"
            "    and update the caller\n"
            "  - **Test:** test_g\n"
        ))
        plan = fix.stage_tracking.parse_plan(path, [_item()])["T1"]
        assert plan.change == "rename f to g\n    and update the caller"
        assert plan.test == "test_g"

    def test_a_field_looking_line_in_quoted_code_is_not_an_answer(self, tmp_path):
        item = FixItem(
            id="T1", file="a.py", line=3, label="@r",
            body="```\nclass Row:\n    Files: list[str]\n    Change: str\n```",
        )
        path = tmp_path / "p.md"
        fix.tracking.write(path, "t", [item], fix.stage_tracking.PLAN_BOXES)
        path.write_text(_tick(path.read_text(), "fix"))
        plan = fix.stage_tracking.parse_plan(path, [item])["T1"]
        assert plan.files == ()
        assert plan.change == ""
        assert not plan.valid


class TestPlanScaffold:
    def test_the_fix_box_carries_the_field_lines_the_parser_reads(self, tmp_path):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES)
        lines = path.read_text().splitlines()
        at = lines.index("- [ ] fix")
        assert lines[at + 1:at + 4] == [
            "  Files: <paths>",
            "  Change: <what to change>",
            "  Test: <test id — asserts, or No test: why>",
        ]
        assert lines[at + 4] == "- [ ] already addressed — <why>"

    def test_an_untouched_scaffold_is_not_a_plan(self, tmp_path):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES)
        path.write_text(_tick(path.read_text(), "fix"))
        plan = fix.stage_tracking.parse_plan(path, [_item()])["T1"]
        assert plan.files == ()
        assert plan.change == ""
        assert plan.test == ""
        assert not plan.valid

    def test_the_scaffold_filled_in_place_round_trips(self, tmp_path):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES)
        text = _tick(path.read_text(), "fix")
        text = text.replace("<paths>", "a.py, tests/a_test.py", 1)
        text = text.replace("<what to change>", "rename f to g", 1)
        text = text.replace(
            "<test id — asserts, or No test: why>", "test_g — asserts g", 1,
        )
        path.write_text(text)
        plan = fix.stage_tracking.parse_plan(
            path, [_item()], pr_files=_PR_FILES,
        )["T1"]
        assert plan.files == ("a.py", "tests/a_test.py")
        assert plan.change == "rename f to g"
        assert plan.test == "test_g — asserts g"
        assert plan.reason == ""
        assert plan.valid

    def test_implement_boxes_carry_no_field_lines(self, tmp_path):
        path = _write(tmp_path / "i.md", fix.stage_tracking.IMPLEMENT_BOXES)
        assert "Files:" not in path.read_text()


class TestPlanBody:
    def test_a_fix_plan_is_shown_without_an_empty_reason(self, tmp_path):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES)
        _answered(path, "fix", _FIELD_SHAPES["indented bold bullets"])
        plan = fix.stage_tracking.parse_plan(path, [_item()])["T1"]
        assert fix.stage_tracking.render_plan_body(plan) == (
            "Verdict: fix\n"
            "Files: a.py, tests/a_test.py\n"
            "Change: rename f to g\n"
            "Test: test_g — asserts g\n"
        )

    def test_a_decline_is_shown_with_its_reason(self, tmp_path):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES)
        _answered(path, "dismiss", "", reason="not our bug")
        plan = fix.stage_tracking.parse_plan(path, [_item()])["T1"]
        assert fix.stage_tracking.render_plan_body(plan).splitlines()[:2] == [
            "Verdict: dismiss", "Reason: not our bug",
        ]


class TestImplementVocabulary:
    def test_plan_failed_is_needs_human_with_handoff(self, tmp_path):
        path = _write(tmp_path / "i.md", fix.stage_tracking.IMPLEMENT_BOXES)
        path.write_text(_tick(
            path.read_text(), "plan failed", "no such function",
        ))
        [outcome] = fix.stage_tracking.parse_implement(path)
        assert outcome.outcome is FixOutcome.NEEDS_HUMAN
        assert outcome.handoff is Handoff.PLAN_FAILED
        assert outcome.reason == "no such function"

    def test_fixed_round_trip(self, tmp_path):
        path = _write(tmp_path / "i.md", fix.stage_tracking.IMPLEMENT_BOXES)
        path.write_text(_tick(path.read_text(), "fixed", "test_g — asserts g"))
        [outcome] = fix.stage_tracking.parse_implement(path)
        assert outcome.outcome is FixOutcome.FIXED
        assert outcome.handoff is None
        assert outcome.reason == "test_g — asserts g"

    def test_untouched_item_is_deferred(self, tmp_path):
        path = _write(tmp_path / "i.md", fix.stage_tracking.IMPLEMENT_BOXES)
        [outcome] = fix.stage_tracking.parse_implement(path)
        assert outcome.outcome is FixOutcome.DEFERRED


class TestEscalateVocabulary:
    def test_needs_a_person_carries_analysis(self, tmp_path):
        path = _write(tmp_path / "e.md", fix.stage_tracking.ESCALATE_BOXES, body=(
            "Analysis: two options\n"
            "pick the second\n"
        ))
        path.write_text(_tick(path.read_text(), "needs a person", "ask the author"))
        [outcome] = fix.stage_tracking.parse_escalate(path)
        assert outcome.outcome is FixOutcome.NEEDS_HUMAN
        assert outcome.escalation is Escalation.CONFIRMED
        assert "two options" in outcome.escalation_note
        assert "pick the second" in outcome.escalation_note
        assert outcome.reason == "ask the author"

    @pytest.mark.parametrize(("written", "note"), [
        ("**Analysis:** two options\npick the second", "two options\npick the second"),
        ("  - **Analysis:** two options\n    pick the second",
         "two options\n    pick the second"),
        ("**Analysis**: two options", "two options"),
    ])
    def test_analysis_under_the_box_in_any_shape_is_the_note_not_the_reason(
        self, tmp_path, written, note,
    ):
        path = _write(tmp_path / "e.md", fix.stage_tracking.ESCALATE_BOXES)
        _answered(path, "needs a person", written, reason="ask the author")
        [outcome] = fix.stage_tracking.parse_escalate(path)
        assert outcome.reason == "ask the author"
        assert outcome.escalation_note == note

    def test_an_untouched_analysis_placeholder_is_no_note(self, tmp_path):
        path = _write(tmp_path / "e.md", fix.stage_tracking.ESCALATE_BOXES)
        path.write_text(_tick(path.read_text(), "needs a person", "ask the author"))
        [outcome] = fix.stage_tracking.parse_escalate(path)
        assert outcome.escalation_note == ""
        assert outcome.reason == "ask the author"

    def test_fixed_is_resolved(self, tmp_path):
        path = _write(tmp_path / "e.md", fix.stage_tracking.ESCALATE_BOXES)
        path.write_text(_tick(path.read_text(), "fixed", "test_g"))
        [outcome] = fix.stage_tracking.parse_escalate(path)
        assert outcome.outcome is FixOutcome.FIXED
        assert outcome.escalation is Escalation.RESOLVED


class TestReviewFixes:
    def test_indented_fence_in_diff_does_not_close_outer_fence(self):
        body = "```diff\n ```\n- **Files:** old/path.py\n```\n"
        marks = fix.stage_tracking._field_marks(body.splitlines())
        assert all(m is None for m in marks)

    def test_valid_plan_logs_no_evidence_warning(self, tmp_path, capsys):
        path = _write(tmp_path / "p.md", fix.stage_tracking.PLAN_BOXES, body=(
            "Files: a.py\nChange: x\nTest: t — y\n"))
        path.write_text(_tick(path.read_text(), "fix"))
        fix.tracking.parse(path, fix.stage_tracking.PLAN_BOXES)
        assert "no test evidence" not in capsys.readouterr().err

    def test_field_guide_keeps_why_suffix(self):
        text = fix.tracking.instructions("item", fix.stage_tracking.ESCALATE_BOXES)
        assert "- [x] needs a person — <why>\n" in text
