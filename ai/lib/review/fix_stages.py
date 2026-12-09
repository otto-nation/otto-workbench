"""Review-domain wiring for the plan / implement / escalate stages.

`fix.stage_wiring` owns the switch and the availability check; this module names
the review's stages and holds what only a review can answer: which items are
planned, what the pass has spent against ``--max-cost``, and how an infrastructure
failure in a stage is reported.

Three kinds of item stay off the stages and take the single-agent fix path in the
same pass, and so in the same commit: static-analysis violations (a checker's
measurement is not a claim a deep plan can improve on), nits and idioms (a
plan costs more than the finding is worth), and everything when no finding is
left to plan. Nits the review withheld never reach the adapter at all — that
filter is `review.convergence.fix_candidates`.

``--max-cost`` bounds the review's whole spend. The pipeline already measures it
from the session logs its phases leave; the fix pass reads those same logs plus
its own, so a plan or an escalation that would start past the cap does not.
``--model`` never reaches the plan or escalate stages (`fix.stages` and
`fix.escalate` run them with ``use_adapter_model=False``); they resolve their
model from the deep tier like any other phase.
"""

# doc-group: findings

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import core.log
import fix.batches
import fix.plan_model
import fix.plan_store
import fix.stage_wiring
from agent.registry import PHASES
from agent.session import _parse_session_cost
from core.phases import Phase
from pr.fix import FixOutcome, Handoff, ItemOutcome
from review.convergence import NIT_SEVERITIES

STAGES = fix.stage_wiring.Stages(
    plan=Phase.FIX_PLAN,
    implement=Phase.FIX_IMPLEMENT,
    escalate=Phase.FIX_ESCALATE,
    fallback=Phase.FIX,
)

# A stage that produced nothing usable says nothing about the finding, so the
# finding stays open for the next round instead of being handed to a person.
_INFRASTRUCTURE = frozenset({Handoff.PLAN_INVALID})

# Phases whose single session log a review leaves in its directory, and the
# indexed ones, read as the `--max-cost` spend. `Phase.SINGLE` names no log of
# its own, so a single-agent review's cost is not in this sum.
#
# ceiling: the single-agent review's spend is not counted. Upgrade trigger: if a
# `--max-cost` overrun is seen on a single-agent review with `--fix`, read the
# job's session log here as well.
_LOG_PHASES = (
    Phase.HOLISTIC, Phase.SCOUT, Phase.SYNTHESIS, Phase.DISPROVE, Phase.FIX,
)
_INDEXED_LOG_PHASES = (Phase.GROUP, Phase.FIX_VERIFY)


def stageable_ids(adapter) -> frozenset[str]:
    """Ids of the findings the stages plan: every finding but a nit or idiom."""
    return frozenset(
        f.id for f in adapter.findings.values() if f.severity not in NIT_SEVERITIES
    )


def spent(review_file: str) -> float:
    """What the review at *review_file* has spent so far, from its session logs."""
    review_dir = Path(review_file).parent
    logs = [review_dir / PHASES[phase].log_filename for phase in _LOG_PHASES]
    for phase in _INDEXED_LOG_PHASES:
        logs.extend(sorted(review_dir.glob(PHASES[phase].log_filename.format("*"))))
    for pattern in fix.batches.STAGE_SESSION_GLOBS:
        logs.extend(sorted(review_dir.glob(pattern)))
    return sum(_parse_session_cost(str(log)) for log in logs)


def over_budget(adapter) -> bool:
    """Whether the review has spent its ``--max-cost``; never when none was given."""
    cap = adapter.max_cost
    return cap is not None and spent(adapter.job.review_file) >= cap


def apply(adapter) -> None:
    """Turn the stages on for *adapter*, or leave it on the single-agent path."""
    if not stageable_ids(adapter):
        fix.stage_wiring.clear(adapter)
        return
    if over_budget(adapter):
        core.log.warn(
            "plan stage skipped: the review has spent its --max-cost — "
            f"using today's {Phase.FIX.value} path"
        )
        fix.stage_wiring.clear(adapter)
        return
    fix.stage_wiring.apply(adapter, STAGES)


def staged_items(adapter) -> list:
    """The items the stages plan, in the order `items()` gives them."""
    ids = stageable_ids(adapter)
    return [
        fix.plan_model.StagedItem(item=item)
        for item in adapter.items() if item.id in ids
    ]


def escalates(adapter, outcome: ItemOutcome, staged=None) -> bool:
    """The engine's rule, for a planned finding while the review is inside its budget."""
    if outcome.id not in stageable_ids(adapter) or over_budget(adapter):
        return False
    import fix.engine
    return fix.engine.FixAdapter.escalates(adapter, outcome, staged)


def planned_tests(adapter) -> dict[str, str]:
    """Item id to the `Test:` line of the plan this pass saved for it.

    Only a plan written for the item as it stands now counts: the digest ties it
    to the rendered item, so a plan a previous pass left in the same directory
    cannot decide what this pass's fix is owed.
    """
    found: dict[str, str] = {}
    for item in adapter.items():
        plan = fix.plan_store.load(adapter.plans_dir, item.id)
        if plan is None or plan.item_digest != fix.plan_model.item_digest(item):
            continue
        if plan.verdict is fix.plan_model.PlanVerdict.FIX and plan.test.strip():
            found[item.id] = plan.test
    return found


def settled(outcomes: list[ItemOutcome]) -> list[ItemOutcome]:
    """*outcomes* with a stage's infrastructure failure put back as work still owed.

    A plan stage that returned nothing usable hands the item to a person in the
    engine's own terms, which `apply_outcomes` would write into the review as a
    skip and `mark_skips` would make permanent. It is a fault in the pass, not a
    verdict on the finding, so the item reads as deferred. Mutates no argument.
    """
    out: list[ItemOutcome] = []
    for outcome in outcomes:
        if outcome.outcome is FixOutcome.NEEDS_HUMAN and outcome.handoff in _INFRASTRUCTURE:
            outcome = replace(outcome, outcome=FixOutcome.DEFERRED)
        out.append(outcome)
    return out
