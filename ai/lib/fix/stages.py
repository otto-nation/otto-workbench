"""Plan then implement, or fall back to today's agent path.

Called from the engine only when ``adapter.plan_phase`` is set. Existing
adapters leave that unset and never reach this module.
"""

# doc-group: pipeline

from __future__ import annotations

import traceback
from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

import core.log
import agent.phases
import fix.containment
import fix.engine
import fix.pass_resume
from agent.registry import PHASES
from fix.batches import Batch, BatchStage, chunks, run_batch, settle
from core.trail import tfail, tinfo
from fix.plan_model import ItemPlan, PlanMode, PlanVerdict, StagedItem, unsafe_relpath
from fix.plan_store import save
from fix.stage_tracking import (
    IMPLEMENT_BOXES, PLAN_BOXES, PlanProblem, parse_implement, parse_plan,
    plan_is_usable, plan_problems, render_plan_body,
)
from fix.types import FixItem
from pr.fix_checkpoint import CheckpointPhase
from pr.fix import FixOutcome, Handoff, ItemOutcome


class PlanFallback(StrEnum):
    """Why the plan stage handed the pass back to today's path. Trail values."""

    NO_IMPLEMENT_PHASE = "no_implement_phase"
    EXCEPTION = "exception"
    NO_USABLE_PLAN = "no_usable_plan"


@dataclass
class _PlanRun:
    """What the plan stage produced so far, kept even when the stage then fails.

    Filled in as chunks complete rather than returned at the end, so an
    exception in the third chunk still leaves the first two's raw files for the
    trail.
    """

    plans: dict[str, ItemPlan] = field(default_factory=dict)
    raw: list[str] = field(default_factory=list)
    model: str = ""


def run_planned(adapter: fix.engine.FixAdapter, start: fix.engine._PassStart):
    """Plan, implement what the plan said to fix, else today's path."""
    items = list(start.items)
    if adapter.implement_phase is None:
        message = "plan stage has no implement_phase"
        core.log.error(f"{message} — running today's path")
        return _fell_back(
            adapter, start, items, PlanFallback.NO_IMPLEMENT_PHASE, message,
            _PlanRun(),
        )
    staged = adapter.staged_items() or [StagedItem(item=item) for item in items]
    work = [entry.item for entry in staged]
    by_staged = {entry.item.id: entry for entry in staged}
    ran = _PlanRun()
    try:
        _plan(adapter, start, work, ran)
    except Exception as exc:
        core.log.error(
            f"plan stage failed — running today's path ({exc})\n"
            f"{traceback.format_exc()}"
        )
        return _fell_back(
            adapter, start, items, PlanFallback.EXCEPTION,
            f"plan stage failed: {exc}", ran,
            error=traceback.format_exc(),
        )
    usable = {
        item_id: plan for item_id, plan in ran.plans.items()
        if plan_is_usable(plan)
    }
    problems = _problems(work, ran.plans)
    if work and not usable:
        summary = _problem_summary(problems)
        core.log.error(
            f"plan stage returned unusable output — {summary} — "
            "running today's path"
        )
        return _fell_back(
            adapter, start, items, PlanFallback.NO_USABLE_PLAN,
            f"plan stage returned unusable output — {summary}", ran,
            reports=problems,
        )
    invalid = {
        item_id: report for item_id, report in problems.items()
        if item_id not in usable
    }
    tinfo(
        start.trail, "plan_stage_complete",
        f"plan stage: {len(usable)} of {len(work)} item(s) usable",
        data={
            "items": len(work), "planned": len(ran.plans),
            "usable": len(usable), "invalid": invalid, "model": ran.model,
        },
    )
    return _act(adapter, start, work, by_staged, usable, items)


def _problems(
    work: list[FixItem], plans: dict[str, ItemPlan],
) -> dict[str, dict[str, list[str]]]:
    """Per item that has no usable plan, what is wrong with it."""
    reports: dict[str, dict[str, list[str]]] = {}
    for item in work:
        plan = plans.get(item.id)
        found = plan_problems(plan)
        if not found:
            continue
        report = {"problems": [problem.value for problem in found]}
        if plan is not None and PlanProblem.UNSAFE_PATH in found:
            report["unsafe_paths"] = [
                path for path in plan.files if unsafe_relpath(path)
            ]
        reports[item.id] = report
    return reports


def _problem_summary(reports: dict[str, dict[str, list[str]]]) -> str:
    """`2 item(s): no_files=2, no_change=1`, for the console and the event detail."""
    counts = Counter(
        problem for report in reports.values() for problem in report["problems"]
    )
    named = ", ".join(f"{problem}={n}" for problem, n in counts.items())
    return f"{len(reports)} item(s): {named}"


def _fell_back(
    adapter, start, items, cause: PlanFallback, detail: str, ran: _PlanRun, *,
    error: str = "", reports: dict | None = None,
):
    """Record why the plan stage was abandoned, then run today's path.

    The raw plan-tracking text goes in as the event's artifact: the next pass
    overwrites `plan-tracking-N.md`, and what the agent actually wrote is the one
    piece of evidence that says whether the fault was its answer or our reading
    of it.
    """
    raw = "\n\n".join(ran.raw)
    output = "\n\n".join(part for part in (error, raw) if part)
    data = {"cause": cause.value, "model": ran.model}
    if reports is not None:
        data["items"] = reports
    tfail(start.trail, "plan_unusable", detail, output=output, data=data)
    return _legacy(adapter, start, items)


def _plan(adapter, start, items, ran: _PlanRun) -> None:
    phase = adapter.plan_phase
    assert phase is not None
    batched = chunks(items, agent.phases.phase_chunk_size(phase))
    if batched == [[]]:
        batched = []
    name = PHASES[phase].label
    with fix.containment.around(
        adapter.workdir, adapter.artifacts, "plan", start.trail,
    ):
        for n, chunk in enumerate(batched, start=1):
            label = name if len(batched) == 1 else f"{name} (batch {n}/{len(batched)})"
            _plan_chunk(adapter, start, phase, chunk, n, label, ran)


def _plan_chunk(adapter, start, phase, chunk, n, label, ran: _PlanRun) -> None:
    stage = BatchStage(
        phase=phase,
        template=PHASES[phase].template_for(),
        boxes=PLAN_BOXES,
        title="Plan",
        tracking_path=adapter.plan_tracking_path(n),
        session_log=adapter.plan_session_log(n),
        use_adapter_model=False,
    )
    try:
        ran_batch = run_batch(adapter, chunk, label, stage=stage)
    finally:
        _keep_raw(adapter.plan_tracking_path(n), ran)
    ran.model = ran_batch.model
    parsed = parse_plan(
        adapter.plan_tracking_path(n), chunk,
        head_sha=start.head_before,
        model=ran_batch.model,
        pr_files=adapter.pr_files(),
    )
    for plan in parsed.values():
        save(plan, adapter.plans_dir)
    ran.plans.update(parsed)


def _keep_raw(path: Path, ran: _PlanRun) -> None:
    if path.exists():
        ran.raw.append(path.read_text())


def _act(adapter, start, work, by_staged, usable, original):
    decided: list[ItemOutcome] = []
    implement: list[FixItem] = []
    plan_paths: dict[str, str] = {}
    for item in work:
        plan = usable.get(item.id)
        if plan is None:
            decided.append(_plan_invalid(item))
            continue
        path = save(plan, adapter.plans_dir)
        plan_paths[item.id] = str(path)
        mode = by_staged[item.id].mode if item.id in by_staged else PlanMode.ACT
        if plan.verdict is PlanVerdict.FIX and mode is PlanMode.ACT:
            implement.append(FixItem(
                id=item.id, file=item.file, line=item.line,
                label=item.label, body=render_plan_body(plan),
            ))
            continue
        decided.append(_from_plan(item, plan, str(path), mode))
    results: list[Batch] = []
    if decided:
        results.append(_batch(decided))
    local = 0
    if implement:
        impl_results, start, n = _run_stage(
            adapter, start, implement, _implement_stage(adapter),
        )
        settled = settle(
            adapter, impl_results, {item.id: item for item in implement},
            start.trail, stage=_implement_stage(adapter),
        )
        for outcome in settled.outcomes:
            _carry_plan(outcome, plan_paths, usable)
        results.append(_batch(settled.outcomes, settled.exit_code, settled.stop))
        local += n
    # Items the adapter left out of `staged_items` are not planned: they take
    # today's single-agent path in the same pass, and so the same commit.
    planned_ids = {item.id for item in work}
    rest = [item for item in original if item.id not in planned_ids]
    if rest:
        rest_results, start, n = _run_stage(
            adapter, start, rest, None, after_edits=bool(implement),
        )
        results.extend(rest_results)
        local += n
    if not results:
        return _legacy(adapter, start, original)
    return fix.engine._AgentRun(start, tuple(results), local)


def _carry_plan(
    outcome: ItemOutcome, plan_paths: dict[str, str], usable: dict[str, ItemPlan],
) -> None:
    """What the plan holds that the comment-blind implementer could not record.

    Its path, and the planner's answer to a question: the implementer was not
    shown the reviewer's comment, so a fix it ticked is answered from the plan.
    """
    outcome.plan_path = plan_paths.get(outcome.id, outcome.plan_path)
    if outcome.outcome is FixOutcome.FIXED:
        outcome.answer = usable[outcome.id].answer


def _plan_invalid(item: FixItem) -> ItemOutcome:
    """No usable plan: a hand-back, never the raw comment to the cheap agent."""
    return ItemOutcome(
        id=item.id, file=item.file, line=item.line,
        outcome=FixOutcome.NEEDS_HUMAN,
        reason="the plan stage returned no usable plan for this item",
        handoff=Handoff.PLAN_INVALID,
    )


def _from_plan(item: FixItem, plan, path: str, mode: PlanMode) -> ItemOutcome:
    # Agent ALREADY_ADDRESSED/DISMISSED are dropped by by_outcome; C3 maps
    # those plan verdicts to DECLINED so they reach the user as a decline.
    note = plan.reason
    if mode is PlanMode.ADVISE or plan.verdict is PlanVerdict.NEEDS_HUMAN:
        return ItemOutcome(
            id=item.id, file=item.file, line=item.line,
            outcome=FixOutcome.NEEDS_HUMAN, reason=note,
            handoff=(
                Handoff.PLAN_ADVISED if mode is PlanMode.ADVISE
                else Handoff.PLAN_NEEDS_HUMAN
            ),
            evidence_file=plan.evidence_file,
            evidence_line=plan.evidence_line,
            plan_path=path,
        )
    return ItemOutcome(
        id=item.id, file=item.file, line=item.line,
        outcome=FixOutcome.DECLINED, reason=note,
        handoff=Handoff.PLAN_DECLINED,
        evidence_file=plan.evidence_file,
        evidence_line=plan.evidence_line,
        plan_path=path,
    )


def _implement_stage(adapter) -> BatchStage:
    phase = adapter.implement_phase
    assert phase is not None
    return BatchStage(
        phase=phase,
        template=PHASES[phase].template_for(),
        boxes=IMPLEMENT_BOXES,
        title="Implement",
        parse=parse_implement,
        use_adapter_model=True,
    )


def _legacy(adapter, start, items):
    results, start, n = _run_stage(adapter, start, items, None)
    return fix.engine._AgentRun(start, tuple(results), n)


def _run_stage(
    adapter, start, items, stage: BatchStage | None, *, after_edits: bool = False,
):
    """Run *items* in chunks; *after_edits* when an earlier stage already edited.

    The pass baseline is the first batch's "before" reading, so a stage that
    follows another stage's edits takes its own reading: reusing the baseline
    would credit the earlier stage's files to this one's items.
    """
    phase = stage.phase if stage is not None else adapter.phase
    chunk_size = agent.phases.phase_chunk_size(phase)
    prior = {}
    if start.resume_phase is CheckpointPhase.AGENT_RUNNING:
        prior = fix.pass_resume.prior_answers(
            start.prior, adapter.tracking_path, overlay=True,
        )
    remaining = [item for item in items if item.id not in prior]
    batched = chunks(remaining, chunk_size)
    if batched == [[]]:
        batched = []
    name = PHASES[phase].label
    results: list[Batch] = []
    if prior:
        results.append(fix.engine._prior_batch(list(prior.values()), start.prior))
    dirty_before = set(start.dirty_before)
    collected = list(prior.values())
    origin = start.prior.batches if start.prior else 0
    for n, chunk in enumerate(batched, start=1):
        label = name if len(batched) == 1 else f"{name} (ran {n}/{len(batched)})"
        ran = run_batch(
            adapter, chunk, label,
            before=(
                None if (
                    start.resume_phase is not None or n > 1 or prior
                    or after_edits
                ) else dirty_before
            ),
            stage=stage,
        )
        results.append(ran)
        collected.extend(fix.pass_resume.answered(ran.outcomes))
        blobs = fix.pass_resume.recorded_agent_files(
            adapter.workdir, dirty_before, start.head_before,
            fix.engine._records(adapter),
        )
        start = fix.engine._note(
            adapter, start, CheckpointPhase.AGENT_RUNNING,
            answers=collected, blobs=blobs, batches=origin + n,
            max_turns=max((b.max_turns for b in results), default=0),
            max_budget=max((b.max_budget for b in results), default=0.0),
            exit_code=max((b.exit_code for b in results), default=0),
            stop=next((b.stop for b in results if b.stop is not None), None),
        )
    return results, start, len(batched)


def _batch(outcomes, exit_code=0, stop=None) -> Batch:
    return Batch(
        outcomes=outcomes, unproductive=None, exit_code=exit_code,
        max_turns=0, max_budget=0.0, stop=stop,
    )
