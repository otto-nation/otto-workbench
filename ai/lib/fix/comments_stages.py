"""Comments-domain wiring for the plan / implement / escalate stages.

The stage switch, availability check and branch-file listing are
`fix.stage_wiring`'s, shared with every other domain; this module names the
comments stages and holds what is comments-only — which threads may escalate,
and whether triage routes high-complexity valids to the plan.
"""

# doc-group: pipeline

from __future__ import annotations

import fix.stage_wiring
from config.workbench_config import load_config_or_default
from core.phases import Phase
from pr.comments_state import ThreadState
from pr.fix import Handoff
from pr.thread_models import Classification, CommentItem

STAGES = fix.stage_wiring.Stages(
    plan=Phase.COMMENTS_PLAN,
    implement=Phase.COMMENTS_IMPLEMENT,
    escalate=Phase.COMMENTS_ESCALATE,
    fallback=Phase.COMMENTS_FIX,
)

_SKIP_CLASSIFICATIONS = frozenset({
    Classification.QUESTION,
    Classification.CONFLICTING,
})


def apply(adapter) -> None:
    """Set or clear the staged-pass hooks from config."""
    fix.stage_wiring.apply(adapter, STAGES)


def active(cfg) -> bool:
    """True when the staged comments path (and complex→fixable routing) will run."""
    return fix.stage_wiring.active(cfg, STAGES)


def plan_complex_for(workdir) -> bool:
    """Whether triage should send high-complexity valids to the agent."""
    return active(load_config_or_default(workdir))


def unavailable(cfg) -> str:
    """Why the plan stage cannot run, or empty when it can."""
    return fix.stage_wiring.unavailable(cfg, STAGES)


def escalates(adapter, outcome, staged=None) -> bool:
    """C1, plus skip question / conflicting / contested (never staged)."""
    entry = _entry(adapter, outcome.id)
    if entry is not None and entry.classification in _SKIP_CLASSIFICATIONS:
        return False
    thread = getattr(adapter, "threads_by_id", {}).get(outcome.id)
    states = {str(getattr(entry, "state", "")), str(getattr(thread, "state", ""))}
    if ThreadState.CONTESTED.value in states:
        return False
    if outcome.handoff is Handoff.PLAN_NEEDS_HUMAN:
        return True
    import fix.engine
    return fix.engine.FixAdapter.escalates(adapter, outcome, staged)


def pr_files(adapter) -> frozenset[str] | None:
    """Names in the branch diff against the default branch."""
    return fix.stage_wiring.pr_files(adapter)


def _entry(adapter, item_id: str) -> CommentItem | None:
    round_ = getattr(adapter, "round", None)
    if round_ is None:
        return None
    entries = (
        entry for bucket in
        (round_.fixable, round_.fixable_items, round_.needs_human)
        for entry in bucket
    )
    return next((entry for entry in entries if entry.id == item_id), None)
