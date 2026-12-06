"""Plan and escalate stages in the shared engine, driven by StubAdapter."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

LIB_DIR = str(Path(__file__).resolve().parent.parent / "ai" / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import agent.invoke
import fix.containment
import core.trail
import fix.engine
from core.phases import Phase
from pr.fix import Escalation, FixOutcome, Handoff

from fix_engine_support import StubAdapter, _answer, _run, head, landed, snapshots  # noqa: F401
from fix_suite_support import _RecordingTrail

REVIEWER = "UNIQUE_REVIEWER_ASK"


class StagedAdapter(StubAdapter):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.plan_phase = Phase.COMMENTS_PLAN
        self.implement_phase = Phase.COMMENTS_IMPLEMENT
        self.escalate_phase = Phase.COMMENTS_ESCALATE
        self.model = "adapter-model"

    def items(self):
        items = super().items()
        for item in items:
            item.body = REVIEWER
        return items


def _tick(path: Path, label: str, reason: str = "") -> None:
    text = path.read_text()
    old = f"- [ ] {label}"
    if reason and f"{old} — <why>" in text:
        text = text.replace(f"{old} — <why>", f"- [x] {label} — {reason}", 1)
    else:
        text = text.replace(old, f"- [x] {label}", 1)
    path.write_text(text)


def _fill_scaffold(text: str) -> str:
    """Answer the fix box the way the scaffold asks: in place, on its own lines."""
    return (
        text.replace("<paths>", "a.py")
        .replace("<what to change>", "edit f")
        .replace("<test id — asserts, or No test: why>", "test_x")
    )


def _write_plan(adapter, plan):
    for path in sorted(adapter.artifacts.glob("plan-tracking-*.md")):
        _tick(path, plan)
        if plan == "fix":
            path.write_text(_fill_scaffold(path.read_text()))


def _write_escalate(adapter, escalate, reason, analysis):
    box = escalate or "needs a person"
    for path in sorted(adapter.artifacts.glob("escalate-tracking-*.md")):
        _tick(path, box, reason)
        if analysis:
            path.write_text(path.read_text().replace(
                f"- [x] {box}", f"Analysis: {analysis}\n\n- [x] {box}", 1,
            ))


def _staged_fix(
    adapter, *, plan="fix", implement="fixed", escalate=None,
    implement_reason="test_x — asserts x", escalate_reason="ask the author",
    analysis="",
):
    captured = []

    def run_fix(phase, prompt, **kwargs):
        captured.append((phase, prompt, kwargs))
        if phase is Phase.COMMENTS_PLAN:
            _write_plan(adapter, plan)
        elif phase is Phase.COMMENTS_IMPLEMENT:
            _tick(adapter.tracking_path, implement, implement_reason)
        elif phase is Phase.COMMENTS_ESCALATE:
            _write_escalate(adapter, escalate, escalate_reason, analysis)
        else:
            return _answer(adapter)(phase, prompt, **kwargs)
        return agent.invoke.FixResult(0, None)

    run_fix.captured = captured  # type: ignore[attr-defined]
    return run_fix


def test_no_hooks_matches_today_s_run_fix_calls(tmp_path, landed, head):
    adapter = StubAdapter(tmp_path)
    run, inv = _run(adapter)
    assert inv.call_count == 1
    assert inv.call_args.args[0] is Phase.CI_FIX
    assert run.outcomes[0].outcome is FixOutcome.FIXED
    assert inv.call_args.kwargs.get("model") is None


def test_plan_fix_implement_sees_only_the_plan(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    stub = _staged_fix(adapter)
    run, inv = _run(adapter, run_fix=stub)
    assert [o.outcome for o in run.outcomes] == [FixOutcome.FIXED]
    phases = [c.args[0] for c in inv.call_args_list]
    assert Phase.COMMENTS_PLAN in phases
    assert Phase.COMMENTS_IMPLEMENT in phases
    implement_prompts = [
        c.args[1] for c in inv.call_args_list
        if c.args[0] is Phase.COMMENTS_IMPLEMENT
    ]
    assert implement_prompts
    assert REVIEWER not in implement_prompts[0]
    assert "edit f" in implement_prompts[0]


def test_plan_failed_is_escalated_and_can_fix(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    stub = _staged_fix(
        adapter, implement="plan failed", implement_reason="no such fn",
        escalate="fixed", escalate_reason="test_x",
    )
    run, inv = _run(adapter, run_fix=stub)
    phases = [c.args[0] for c in inv.call_args_list]
    assert Phase.COMMENTS_ESCALATE in phases
    assert run.outcomes[0].outcome is FixOutcome.FIXED
    assert run.outcomes[0].handoff is None
    assert run.outcomes[0].escalation is Escalation.RESOLVED


def test_escalation_confirms_needs_human_with_its_reason(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    stub = _staged_fix(
        adapter, implement="plan failed", implement_reason="no such fn",
        escalate="needs a person", escalate_reason="ask the author",
        analysis="the plan named a missing helper",
    )
    run, _ = _run(adapter, run_fix=stub)
    outcome = run.outcomes[0]
    assert outcome.outcome is FixOutcome.NEEDS_HUMAN
    assert outcome.escalation is Escalation.CONFIRMED
    assert outcome.reason == "ask the author"
    assert "missing helper" in outcome.escalation_note


def test_plan_needs_human_is_not_escalated(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)

    def run_fix(phase, prompt, **kwargs):
        if phase is Phase.COMMENTS_PLAN:
            for path in sorted(adapter.artifacts.glob("plan-tracking-*.md")):
                _tick(path, "needs a person", "design call")
            return agent.invoke.FixResult(0, None)
        raise AssertionError(f"unexpected phase {phase}")
    run, inv = _run(adapter, run_fix=run_fix)
    assert inv.call_count == 1
    assert inv.call_args.args[0] is Phase.COMMENTS_PLAN
    assert run.outcomes[0].outcome is FixOutcome.NEEDS_HUMAN
    assert run.outcomes[0].handoff is Handoff.PLAN_NEEDS_HUMAN


def test_partially_usable_plan_hands_the_unusable_item_back(
    tmp_path, landed, head,
):
    adapter = StagedAdapter(tmp_path, count=2)
    inner = _staged_fix(adapter, escalate="needs a person")

    def run_fix(phase, prompt, **kwargs):
        result = inner(phase, prompt, **kwargs)
        if phase is Phase.COMMENTS_PLAN:
            for path in sorted(adapter.artifacts.glob("plan-tracking-*.md")):
                # Un-answer the second item's section.
                before, mark, tail = path.read_text().partition("<!-- fix:i1 -->")
                path.write_text(before + mark + tail.replace("- [x]", "- [ ]"))
        return result
    run, inv = _run(adapter, run_fix=run_fix)
    by_id = {o.id: o for o in run.outcomes}
    assert Phase.CI_FIX not in [c.args[0] for c in inv.call_args_list]
    assert by_id["i1"].outcome is FixOutcome.NEEDS_HUMAN
    assert by_id["i1"].handoff is Handoff.PLAN_INVALID
    assert by_id["i0"].outcome is FixOutcome.FIXED


def test_adapter_escalates_false_skips_escalation(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    adapter.escalates = lambda outcome, staged=None: False  # type: ignore[method-assign]
    stub = _staged_fix(
        adapter, implement="plan failed", implement_reason="no such fn",
    )
    run, inv = _run(adapter, run_fix=stub)
    phases = [c.args[0] for c in inv.call_args_list]
    assert Phase.COMMENTS_ESCALATE not in phases
    assert run.outcomes[0].handoff is Handoff.PLAN_FAILED


def test_escalate_is_one_shot_and_plan_passes_no_model(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    stub = _staged_fix(
        adapter, implement="plan failed", implement_reason="x",
        escalate="needs a person",
    )
    _, inv = _run(adapter, run_fix=stub)
    by_phase = {c.args[0]: c for c in inv.call_args_list}
    assert by_phase[Phase.COMMENTS_PLAN].kwargs.get("model") is None
    assert by_phase[Phase.COMMENTS_ESCALATE].kwargs.get("model") is None
    assert by_phase[Phase.COMMENTS_IMPLEMENT].kwargs.get("model") == "adapter-model"
    assert by_phase[Phase.COMMENTS_ESCALATE].kwargs.get("produced") is None


def test_plan_stage_is_wrapped_in_containment(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    stub = _staged_fix(adapter)
    phases = []
    real = fix.containment.around

    def wrapped(workdir, artifacts, phase, trail):
        phases.append(phase)
        return real(workdir, artifacts, phase, trail)

    with patch.object(fix.containment, "around", side_effect=wrapped):
        _run(adapter, run_fix=stub)
    assert "plan" in phases


def test_unusable_plan_takes_today_s_path(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    def run_fix(phase, prompt, **kwargs):
        if phase is Phase.COMMENTS_PLAN:
            return agent.invoke.FixResult(0, None)
        return _answer(adapter)(phase, prompt, **kwargs)
    run, inv = _run(adapter, run_fix=run_fix)
    phases = [c.args[0] for c in inv.call_args_list]
    assert Phase.COMMENTS_PLAN in phases
    assert Phase.CI_FIX in phases
    assert run.outcomes[0].outcome is FixOutcome.FIXED


# ── the plan stage falling back, and saying why ─────────────────────────────


def _plan_failures(trail):
    return [e for e in trail.events if e[0] == "failure" and e[1] == "plan_unusable"]


def _plan_summaries(trail):
    return [e for e in trail.events if e[0] == "info" and e[1] == "plan_stage_complete"]


def _answer_legacy(adapter, plan_answer):
    """A run_fix that lets `plan_answer` answer the plan and the engine answer the rest."""
    def run_fix(phase, prompt, **kwargs):
        if phase is Phase.COMMENTS_PLAN:
            return plan_answer(phase, prompt, **kwargs)
        return _answer(adapter)(phase, prompt, **kwargs)
    return run_fix


def _tick_plan_fix(adapter, fill=lambda text: text):
    for path in sorted(adapter.artifacts.glob("plan-tracking-*.md")):
        _tick(path, "fix")
        path.write_text(fill(path.read_text()))
    return agent.invoke.FixResult(0, None)


def test_an_unticked_plan_is_trailed_with_its_reason_and_the_raw_file(
    tmp_path, landed, head,
):
    adapter = StagedAdapter(tmp_path)
    trail = _RecordingTrail()
    _run(adapter, trail=trail, run_fix=_answer_legacy(
        adapter, lambda *_a, **_k: agent.invoke.FixResult(0, None),
    ))
    [(_, _, detail, kwargs)] = _plan_failures(trail)
    assert kwargs["data"]["cause"] == "no_usable_plan"
    assert kwargs["data"]["items"] == {"i0": {"problems": ["unticked"]}}
    assert "unticked" in detail
    assert "<!-- fix:i0 -->" in kwargs["output"]
    assert "- [ ] fix\n  Files: <paths>" in kwargs["output"]


def test_a_ticked_fix_with_an_unfilled_scaffold_says_which_fields_are_missing(
    tmp_path, landed, head,
):
    adapter = StagedAdapter(tmp_path)
    trail = _RecordingTrail()
    _run(adapter, trail=trail, run_fix=_answer_legacy(
        adapter, lambda *_a, **_k: _tick_plan_fix(adapter),
    ))
    [(_, _, _, kwargs)] = _plan_failures(trail)
    assert kwargs["data"]["items"] == {
        "i0": {"problems": ["no_files", "no_change"]},
    }
    assert "- [x] fix\n  Files: <paths>" in kwargs["output"]


def test_an_unsafe_path_is_named(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    trail = _RecordingTrail()

    def plan(*_a, **_k):
        return _tick_plan_fix(
            adapter, lambda text: _fill_scaffold(text).replace(
                "Files: a.py", "Files: /etc/passwd"),
        )
    _run(adapter, trail=trail, run_fix=_answer_legacy(adapter, plan))
    [(_, _, _, kwargs)] = _plan_failures(trail)
    assert kwargs["data"]["items"] == {
        "i0": {"problems": ["unsafe_path"], "unsafe_paths": ["/etc/passwd"]},
    }


def test_a_decline_without_a_reason_is_named(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    trail = _RecordingTrail()

    def plan(*_a, **_k):
        for path in sorted(adapter.artifacts.glob("plan-tracking-*.md")):
            _tick(path, "dismiss")
        return agent.invoke.FixResult(0, None)
    _run(adapter, trail=trail, run_fix=_answer_legacy(adapter, plan))
    [(_, _, _, kwargs)] = _plan_failures(trail)
    assert kwargs["data"]["items"] == {"i0": {"problems": ["no_reason"]}}


def test_the_console_line_names_why_the_plan_was_unusable(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    with patch("core.log.error") as error:
        _run(adapter, trail=_RecordingTrail(), run_fix=_answer_legacy(
            adapter, lambda *_a, **_k: _tick_plan_fix(adapter),
        ))
    [message] = [c.args[0] for c in error.call_args_list]
    assert message == (
        "plan stage returned unusable output — 1 item(s): no_files=1, "
        "no_change=1 — running today's path"
    )


def test_a_plan_stage_that_raises_is_trailed_with_the_exception(
    tmp_path, landed, head,
):
    adapter = StagedAdapter(tmp_path)
    trail = _RecordingTrail()

    def plan(*_a, **_k):
        raise RuntimeError("agent exploded")
    _run(adapter, trail=trail, run_fix=_answer_legacy(adapter, plan))
    [(_, _, detail, kwargs)] = _plan_failures(trail)
    assert kwargs["data"]["cause"] == "exception"
    assert "agent exploded" in detail
    assert "RuntimeError: agent exploded" in kwargs["output"]
    assert "<!-- fix:i0 -->" in kwargs["output"]


def test_a_missing_implement_phase_is_trailed(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    adapter.implement_phase = None
    trail = _RecordingTrail()
    _run(adapter, trail=trail)
    [(_, _, _, kwargs)] = _plan_failures(trail)
    assert kwargs["data"]["cause"] == "no_implement_phase"


def test_the_raw_plan_survives_as_a_trail_artifact(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    trail = core.trail.Trail.start(script="test", context={})
    _run(adapter, trail=trail, run_fix=_answer_legacy(
        adapter, lambda *_a, **_k: _tick_plan_fix(adapter),
    ))
    raw = adapter.plan_tracking_path(1).read_text()
    adapter.plan_tracking_path(1).write_text("overwritten by the next pass")
    root = core.trail.artifacts_dir()
    [artifact] = [p for p in root.rglob("*-plan_unusable.log")]
    assert artifact.read_text() == raw


def test_a_usable_plan_is_summarised(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    trail = _RecordingTrail()
    stub = _staged_fix(adapter)
    _run(adapter, trail=trail, run_fix=stub)
    assert _plan_failures(trail) == []
    [(_, _, _, data)] = _plan_summaries(trail)
    assert data == {
        "items": 1, "planned": 1, "usable": 1, "invalid": {}, "model": "",
    }


def test_a_partly_usable_plan_summarises_the_item_it_lost(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path, count=2)
    trail = _RecordingTrail()
    inner = _staged_fix(adapter)

    def run_fix(phase, prompt, **kwargs):
        result = inner(phase, prompt, **kwargs)
        if phase is Phase.COMMENTS_PLAN:
            for path in sorted(adapter.artifacts.glob("plan-tracking-*.md")):
                before, mark, tail = path.read_text().partition("<!-- fix:i1 -->")
                path.write_text(before + mark + tail.replace("- [x]", "- [ ]"))
        return result
    _run(adapter, trail=trail, run_fix=run_fix)
    [(_, _, _, data)] = _plan_summaries(trail)
    assert data["items"] == 2
    assert data["planned"] == 1
    assert data["usable"] == 1
    assert data["invalid"] == {"i1": {"problems": ["unticked"]}}


def test_the_saved_plan_names_the_model_that_wrote_it(tmp_path, landed, head):
    adapter = StagedAdapter(tmp_path)
    inner = _staged_fix(adapter)

    def run_fix(phase, prompt, **kwargs):
        result = inner(phase, prompt, **kwargs)
        if phase is Phase.COMMENTS_PLAN:
            return agent.invoke.FixResult(0, None, model="plan-model")
        return result
    trail = _RecordingTrail()
    _run(adapter, trail=trail, run_fix=run_fix)
    saved = json.loads((adapter.plans_dir / "i0.json").read_text())
    assert saved["model"] == "plan-model"
    [(_, _, _, data)] = _plan_summaries(trail)
    assert data["model"] == "plan-model"
