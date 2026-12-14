"""Every phase the workbench knows how to run, and what each one defaults to.

``phases`` says what a phase is *named*; ``agent.types`` says what a phase's
*shape* is; this module says which ones there are.
One entry per phase, and the entry is the whole declaration — the config key,
the ``WORKBENCH_AI_*`` override keys, the review directory's filenames and the
preflight model list are all derived from it, so adding a phase is a member on
``Phase`` and a spec here. Not only the review pipeline: the conflict
resolutions behind ``pr update --fix``, the description ``pr describe`` writes,
and the thread triage ``pr comments`` runs each resolve their model and thinking
level from this registry through the same chain, so ``WORKBENCH_AI_REBASE_MODEL``,
``WORKBENCH_AI_DESCRIBE_THINKING`` and their siblings set those calls' model and
thinking level the same way they set a review phase's.

The registry is a dict keyed by phase, but it is written as a tuple and keyed
afterwards: a literal keyed by hand spells every phase name twice and can drift
between the two spellings, which is a whole class of bug that no longer has
anywhere to live.

Nothing here is required to reach a caller through ``PHASES``. A ``PhaseSpec``
is an ordinary value, and an invocation that must not be operator-tunable —
a benchmark whose numbers stop comparing if a config file can move them — is
better served by a spec of its own than by an entry here that quietly ignores
the keys it advertises.

The ``--no-<phase>`` flags at the bottom are the registry read from the command
line: which phases may be switched off is a property of the specs above, so the
flags are generated from them rather than listed a second time in each script
that offers them. The flags a script has are in its generated flag table in
``docs/tools.md``, or in ``ai/bin/review --help``.

Phase 1 is one scan chosen from ``SCAN_PHASES``. ``--no-holistic`` alone falls
back to the scout scan and ``--no-scout`` alone falls back to the holistic
scan; only both together drop phase 1. ``review.steps._scan_phase`` is the
choice.

``--no-group`` and ``--no-synthesis`` leave the review *partial* rather than
clean: the merge still runs, every group reports as skipped, and the status
header says ``partial``. A review that reviewed nothing must not read like one
that found nothing — ``review.pipeline`` owns that path.

The ``--effort`` preset drops optional phases the same way. ``low`` skips both
phase-1 scans, synthesis, and the disprove gate (see ``EFFORT_PRESETS`` in
``agent.types``). ``--disprove`` buys the gate back from a preset that dropped
it; ``--no-disprove`` is read off ``skip_phases`` and beats ``--disprove`` —
``review.phases._should_disprove``.

Each phase's model is resolved elsewhere: ``agent.phases`` layers
``--model`` / ``WORKBENCH_AI_<PHASE>_MODEL`` / ``WORKBENCH_AI_MODEL`` and
``agent.phases.<phase>.model`` over ``models.<tier>`` for the tier the spec here
names. A spec names a tier, never a model, and a tier left unset runs its
phases on the backend's own default.
"""

# doc-group: pipeline

from __future__ import annotations

import argparse

from agent.types import ItemScaling, PhaseSpec, RetryBudget
from core.phases import AgentKind, Mode, Phase, PhaseDomain, PhaseShape, Thinking, Tier

# No review-domain phase reads the light tier: a review's findings are only as
# good as the model that reads the code, and a light-tier pass returning "no
# findings" is indistinguishable from a clean PR. `resolve_phase_model` refuses
# a light-tier or Haiku model for these phases from every layer.
_SPECS: tuple[PhaseSpec, ...] = (
    # `single` and `synthesis` are the two phases a self-review prompts
    # differently: there is no PR description to read and no author to address,
    # so each names a template per mode rather than one for both.
    # The single-agent path is the whole review, so it takes the same model as
    # synthesis rather than the group agents' standard tier.
    PhaseSpec(
        Phase.SINGLE, PhaseDomain.REVIEW, "Review",
        tier=Tier.DEEP,
        template={Mode.PR: "single-agent.md", Mode.SELF: "self-review.md"},
        thinking=Thinking.MEDIUM, max_turns=15,
    ),
    # The five multi-phase steps below are `optional`: each has a path around it
    # in the pipeline, so each earns a `--no-<phase>` flag and may appear in an
    # effort preset's `skips`. `single` does not — a review with no reviewing
    # phase is not a shallower review, it is no review.
    PhaseSpec(
        Phase.HOLISTIC, PhaseDomain.REVIEW, "Holistic scan",
        tier=Tier.STANDARD,
        template="holistic.md", optional=True,
        thinking=Thinking.MEDIUM, max_turns=15,
    ),
    PhaseSpec(
        Phase.SCOUT, PhaseDomain.REVIEW, "Scout",
        tier=Tier.STANDARD,
        template="scout.md", optional=True,
        thinking=Thinking.MEDIUM, max_turns=10,
        agent=AgentKind.REVIEWER_LITE,
    ),
    PhaseSpec(
        Phase.GROUP, PhaseDomain.REVIEW, "Group review",
        tier=Tier.STANDARD,
        template="group.md", optional=True,
        thinking=Thinking.MEDIUM, max_turns=15,
        agent=AgentKind.REVIEWER_LITE,
    ),
    # Synthesis and disprove are handed the findings they judge, so an omitted
    # file costs them nothing. The three fix phases scale with the items on
    # their checklist instead, through `scaling`.
    PhaseSpec(
        Phase.SYNTHESIS, PhaseDomain.REVIEW, "Synthesis",
        tier=Tier.DEEP,
        template={Mode.PR: "synthesis.md",
                  Mode.SELF: "self-review-synthesis.md"},
        optional=True,
        thinking=Thinking.MEDIUM, max_turns=15,
        scales_with_omitted=False,
    ),
    PhaseSpec(
        Phase.DISPROVE, PhaseDomain.REVIEW, "Disprove gate",
        tier=Tier.DEEP,
        template="disprove.md", optional=True,
        thinking=Thinking.MEDIUM, max_turns=15,
        agent=AgentKind.REVIEWER_LITE,
        scales_with_omitted=False,
    ),
    PhaseSpec(
        Phase.FIX, PhaseDomain.REVIEW, "Fix pass",
        tier=Tier.STANDARD,
        template="fix-findings.md",
        thinking=Thinking.LOW, max_turns=20,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        # Five turns an item, matching comments_fix, because a finding is
        # disprove-before-edit plus a regression test — not CI's "20 turns / 10
        # failures". Cap raised in step: 5 × 16 = 80, so a full chunk actually
        # gets the new rate. Leaving the cap at 60 would clamp a 16-item invoke
        # back to ~2 turns an item, which is the number that already failed to
        # converge.
        scaling=ItemScaling(turns_per_item=5, turns_cap=80),
        # Ceiling above `turns_cap`, not equal to it: a pass that scaled all the
        # way to 80 and still ran out would otherwise retry at exactly the 80
        # that just failed, which is the one case the bump exists to cover.
        retry=RetryBudget(ceiling=120, turns_min=40, bump=20),
    ),
    # The review fix pass's verify gate, and the same phase as the comments
    # gate in everything but its budget: a review has an `--effort` behind it,
    # so `max_budget=None` takes the preset's per-agent cap the way every other
    # review phase does, where the comments gate has to pin its own.
    #
    # Not `optional`, for the reason COMMENTS_VERIFY is not: the flag and the
    # effort skips it would earn are the review pipeline's own, and what makes
    # this gate skippable is a pass declining to hand `fix.engine.run` a
    # `verify=` at all.
    #
    # The engine chunks the fix pass; the gate chunks itself via the same
    # `phase_chunk_size`. A gate handed every claimed fix in one invoke used to
    # get ~1 turn an item against this cap, which failed the safe way — an item
    # it never reached stayed unverified. Chunking keeps five turns an item
    # without the gate spending more than one pass of this budget at a time.
    PhaseSpec(
        Phase.FIX_VERIFY, PhaseDomain.REVIEW, "Verify gate",
        tier=Tier.STANDARD,
        template="verify-fixes.md",
        thinking=Thinking.LOW, max_turns=15,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=5, turns_cap=40),
    ),
    # The review fix pass's plan, implement and escalate stages, run when
    # `fix.plan_stage` is on. Review-domain, so each takes the effort preset's
    # per-agent dollar cap (`max_budget=None`) and refuses the light tier, and
    # the pass's own `--max-cost` check (`review.fix_stages`) bounds the total.
    # Sized as the comments trio they mirror: a deep read-only plan, a
    # standard-tier implementer, and one deep escalation with no retry.
    PhaseSpec(
        Phase.FIX_PLAN, PhaseDomain.REVIEW, "Fix plan",
        tier=Tier.DEEP,
        template="plan-findings.md",
        thinking=Thinking.MEDIUM, max_turns=16,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=4, turns_cap=40),
    ),
    PhaseSpec(
        Phase.FIX_IMPLEMENT, PhaseDomain.REVIEW, "Fix implement",
        tier=Tier.STANDARD,
        template="implement-findings.md",
        thinking=Thinking.LOW, max_turns=16,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=4, turns_cap=48),
        retry=RetryBudget(ceiling=96, turns_min=24, bump=12),
    ),
    PhaseSpec(
        Phase.FIX_ESCALATE, PhaseDomain.REVIEW, "Fix escalation",
        tier=Tier.DEEP,
        template="escalate-findings.md",
        thinking=Thinking.MEDIUM, max_turns=16,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=8, turns_cap=40),
    ),
    # The comments fix pass runs outside a review, so no effort preset sets its
    # dollar cap: it scales with the checklist it is handed, between a floor
    # that covers a single item and a cap one agent can finish inside.
    PhaseSpec(
        Phase.COMMENTS_FIX, PhaseDomain.COMMENTS, "Fix pass",
        tier=Tier.STANDARD,
        template="fix-comments.md",
        max_turns=20, max_budget=2.0,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=5, turns_cap=60,
                            budget_per_item=0.5, budget_cap=5.0),
        retry=RetryBudget(ceiling=120, turns_min=30, bump=15),
    ),
    # The verify gate. Cheap and bounded like the disprove gate it mirrors: it
    # runs nothing of its own beyond what the project already affords, and its
    # job is to reach a verdict per fix rather than to do more work.
    #
    # Not `optional`: that flag is the review pipeline's own, driving its --no-X
    # flags and effort skips (`optional_review_phases`), and nothing reads it
    # outside REVIEW_PHASES. What makes this gate skippable is the `verify`
    # argument to `fix.engine.run` — a pass that does not pass one never reaches
    # the phase at all.
    PhaseSpec(
        Phase.COMMENTS_VERIFY, PhaseDomain.COMMENTS, "Verify gate",
        tier=Tier.STANDARD,
        template="verify-fixes.md",
        thinking=Thinking.LOW, max_turns=15, max_budget=1.5,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        # Five turns an item rather than four: the gate now also checks the fix
        # pass's claim about what holds each change — does the named test exist,
        # does it pass, would it have failed before — on top of reaching its own
        # verdict. A gate told to be frugal and given more to do answers "not
        # verified" more often, which is the failure that looks like success.
        scaling=ItemScaling(turns_per_item=5, turns_cap=40,
                            budget_per_item=0.4, budget_cap=3.0),
    ),
    # The CI fix pass gets the same 20 turns and $3 whatever it is handed: the
    # rates below sit at exactly that flat budget divided by the ten failures it
    # was always implicitly sized for, and the caps match the flat numbers, so
    # `phase_turns` and `phase_budget` answer what they always did. Naming the
    # ten is what buys the chunk — a run with forty failures now gets four
    # passes of that budget rather than one prompt holding all forty.
    PhaseSpec(
        Phase.CI_FIX, PhaseDomain.CI, "CI fix pass",
        tier=Tier.STANDARD,
        template="fix-ci.md",
        max_turns=20, max_budget=3.0,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=2, turns_cap=20,
                            budget_per_item=0.25, budget_cap=3.0),
        # Both numbers sit above the flat 20 this phase is capped at, so the
        # retry of a maxed pass is the only thing they change: a failure at 20
        # gets 30 rather than the 20 it just exhausted. The dollar cap is
        # unchanged and still binds first on a pass that is failing expensively.
        retry=RetryBudget(ceiling=30, turns_min=30, bump=10),
    ),
    # The CI fix pass's verify gate. The comments gate in everything but its
    # domain: CI has no `--effort` either, so it pins its own dollar cap, and it
    # is skippable the same way — `pr ci --no-verify` hands `fix.engine.run` no
    # `verify=`, which is why this is not `optional`.
    PhaseSpec(
        Phase.CI_VERIFY, PhaseDomain.CI, "Verify gate",
        tier=Tier.STANDARD,
        template="verify-fixes.md",
        thinking=Thinking.LOW, max_turns=15, max_budget=1.5,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=5, turns_cap=40,
                            budget_per_item=0.4, budget_cap=3.0),
    ),
    # The CI fix pass's plan and implement stages, run when `fix.plan_stage` is
    # on. Sized and floored as the comments pair they mirror: a deep read-only
    # plan, then a standard-tier implementer that is not shown the failure log.
    # No escalation phase yet — a failure the plan hands back is reported as is.
    PhaseSpec(
        Phase.CI_PLAN, PhaseDomain.CI, "CI plan",
        tier=Tier.DEEP,
        template="plan-ci.md",
        thinking=Thinking.MEDIUM, max_turns=16, max_budget=2.0,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=4, turns_cap=40,
                            budget_per_item=0.50, budget_cap=4.0),
    ),
    PhaseSpec(
        Phase.CI_IMPLEMENT, PhaseDomain.CI, "CI implement",
        tier=Tier.STANDARD,
        template="implement-ci.md",
        thinking=Thinking.LOW, max_turns=16, max_budget=1.6,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=4, turns_cap=48,
                            budget_per_item=0.40, budget_cap=4.0),
        retry=RetryBudget(ceiling=96, turns_min=24, bump=12),
    ),
    # The prompt-shaped phases below are one stateless call each: no agent
    # loop, so no turn budget, no dollar cap and no agent persona to pick.
    # What they have that a hardcoded call did not is a model and a thinking
    # level an operator can move, which is the whole reason they are phases.
    PhaseSpec(
        Phase.COMMENTS_TRIAGE, PhaseDomain.COMMENTS, "Triage",
        tier=Tier.STANDARD,
        shape=PhaseShape.PROMPT,
        scales_with_omitted=False,
    ),
    # Deep, read-only plan for a comments fix round. One-shot (guard retry
    # only) and on the light floor: a cheap model planning edits is the same
    # failure as a cheap model reviewing them.
    PhaseSpec(
        Phase.COMMENTS_PLAN, PhaseDomain.COMMENTS, "Plan",
        tier=Tier.DEEP,
        template="plan-comments.md",
        thinking=Thinking.MEDIUM, max_turns=16, max_budget=2.0,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=4, turns_cap=40,
                            budget_per_item=0.50, budget_cap=4.0),
    ),
    # Standard-tier implementer that carries out a plan. Thinking low; the
    # retry ceiling sits above the first-pass cap so a maxed chunk can grow.
    PhaseSpec(
        Phase.COMMENTS_IMPLEMENT, PhaseDomain.COMMENTS, "Implement",
        tier=Tier.STANDARD,
        template="implement-plan.md",
        thinking=Thinking.LOW, max_turns=16, max_budget=1.6,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=4, turns_cap=48,
                            budget_per_item=0.40, budget_cap=4.0),
        retry=RetryBudget(ceiling=96, turns_min=24, bump=12),
    ),
    # Deep last look before an item reaches the operator. No retry: the
    # engine passes produced=None. On the light floor with the plan stage.
    PhaseSpec(
        Phase.COMMENTS_ESCALATE, PhaseDomain.COMMENTS, "Escalation",
        tier=Tier.DEEP,
        template="escalate-comments.md",
        thinking=Thinking.MEDIUM, max_turns=16, max_budget=1.6,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=8, turns_cap=40,
                            budget_per_item=0.80, budget_cap=4.0),
    ),
    # One phase, three ledger labels: pr update asks for conflict resolutions,
    # chunked resolutions and stash resolutions. They are the same call sized
    # the same way, and an operator moving the rebase model means all of them.
    # Repairing the checks a rebased branch failed was a fourth until it became
    # a fix pass of its own below — an agent editing in place is not one
    # stateless call, and sizing it as one is what left it unbatched.
    PhaseSpec(
        Phase.REBASE, PhaseDomain.REBASE, "Rebase assist",
        tier=Tier.STANDARD,
        shape=PhaseShape.PROMPT,
        scales_with_omitted=False,
    ),
    # Sized as CI's fix pass, and for the same reason: both are handed a set of
    # files a check complained about, and neither knows anything about an item
    # beyond the complaint. The rates below are that flat 20 turns and $3
    # divided by the ten files it is sized for, so a rebase that resolved forty
    # gets four passes of that budget rather than one prompt holding all forty.
    PhaseSpec(
        Phase.PREPUSH_FIX, PhaseDomain.REBASE, "Pre-push fix pass",
        tier=Tier.STANDARD,
        template="fix-prepush.md",
        max_turns=20, max_budget=3.0,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=2, turns_cap=20,
                            budget_per_item=0.25, budget_cap=3.0),
        # Sized as CI's fix pass here too, for the reason the comment above
        # gives: the same flat 20, so the same retry above it.
        retry=RetryBudget(ceiling=30, turns_min=30, bump=10),
    ),
    # The pre-push pass's plan and implement stages, run when `fix.plan_stage`
    # is on. Sized and floored as the CI pair they mirror. No escalation phase:
    # this pass has no verify gate, and a plan that hands a file back is
    # reported as is.
    PhaseSpec(
        Phase.PREPUSH_PLAN, PhaseDomain.REBASE, "Pre-push plan",
        tier=Tier.DEEP,
        template="plan-prepush.md",
        thinking=Thinking.MEDIUM, max_turns=16, max_budget=2.0,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=4, turns_cap=40,
                            budget_per_item=0.50, budget_cap=4.0),
    ),
    PhaseSpec(
        Phase.PREPUSH_IMPLEMENT, PhaseDomain.REBASE, "Pre-push implement",
        tier=Tier.STANDARD,
        template="implement-prepush.md",
        thinking=Thinking.LOW, max_turns=16, max_budget=1.6,
        shape=PhaseShape.FIX,
        scales_with_omitted=False,
        scaling=ItemScaling(turns_per_item=4, turns_cap=48,
                            budget_per_item=0.40, budget_cap=4.0),
        retry=RetryBudget(ceiling=96, turns_min=24, bump=12),
    ),
    PhaseSpec(
        Phase.DESCRIBE, PhaseDomain.DESCRIBE, "Describe",
        tier=Tier.LIGHT,
        shape=PhaseShape.PROMPT,
        scales_with_omitted=False,
    ),
    PhaseSpec(
        Phase.CREATE, PhaseDomain.DESCRIBE, "Create",
        tier=Tier.LIGHT,
        shape=PhaseShape.PROMPT,
        scales_with_omitted=False,
    ),
    PhaseSpec(
        Phase.FOCUS, PhaseDomain.FOCUS, "Focus expand",
        tier=Tier.DEEP,
        thinking=Thinking.MEDIUM,
        shape=PhaseShape.PROMPT,
        scales_with_omitted=False,
    ),
    PhaseSpec(
        Phase.EXPLAIN, PhaseDomain.EXPLAIN, "PR explain",
        tier=Tier.STANDARD,
        shape=PhaseShape.PROMPT,
        scales_with_omitted=False,
    ),
)

PHASES: dict[Phase, PhaseSpec] = {s.phase: s for s in _SPECS}

# The phases a review runs, in registry order. Preflight, artifact globbing and
# the review directory's filenames all cover exactly these — derived from the
# domain so a phase added for another entry point joins neither by accident.
REVIEW_PHASES: tuple[Phase, ...] = tuple(
    p for p, s in PHASES.items() if s.domain is PhaseDomain.REVIEW
)

# The fix-shaped phases that are a gate rather than a pass. An adapter names
# one as its `verify_phase`, so `fix.verify` sizes it with `phase_turns` and
# `fix.batches._retry` never sees it. Listed rather than derived for the reason
# `SCAN_PHASES` is: nothing on a `PhaseSpec` says "gate", and the field that
# would say so is declared on the adapter, which this module sits beneath.
VERIFY_PHASES: frozenset[Phase] = frozenset(
    {Phase.FIX_VERIFY, Phase.COMMENTS_VERIFY, Phase.CI_VERIFY}
)


def is_verify_phase(phase: str) -> bool:
    """Whether *phase* (an ``AgentInvocation.phase`` string) is a verify gate."""
    try:
        return Phase(phase) in VERIFY_PHASES
    except ValueError:
        # "" is AgentInvocation's default and names no phase at all.
        return False


# Plan and escalate run once. Listed rather than derived, for the reason
# VERIFY_PHASES is: nothing on a PhaseSpec says "one shot".
ONE_SHOT_FIX_PHASES: frozenset[Phase] = frozenset(
    {
        Phase.COMMENTS_PLAN, Phase.COMMENTS_ESCALATE, Phase.CI_PLAN,
        Phase.PREPUSH_PLAN, Phase.FIX_PLAN, Phase.FIX_ESCALATE,
    }
)

# Verify gates plus the plan stages. Claude denies Edit/Write and Pi
# sets REVIEW_VERIFY_PHASE for these. is_verify_phase stays the narrower set.
READ_ONLY_FIX_PHASES: frozenset[Phase] = VERIFY_PHASES | {
    Phase.COMMENTS_PLAN, Phase.CI_PLAN, Phase.PREPUSH_PLAN, Phase.FIX_PLAN,
}


def is_read_only_fix_phase(phase: str) -> bool:
    """Whether *phase* must not Edit/Write the worktree."""
    try:
        return Phase(phase) in READ_ONLY_FIX_PHASES
    except ValueError:
        return False


# Deep comments stages that refuse the light tier, same as the review domain.
LIGHT_FLOOR_PHASES: frozenset[Phase] = frozenset(
    {Phase.COMMENTS_PLAN, Phase.COMMENTS_ESCALATE, Phase.CI_PLAN,
     Phase.PREPUSH_PLAN, Phase.FOCUS}
)

# The phases whose retry budget `agent.phases.phase_retry_turns` actually
# decides: a fix-shaped phase is the only thing a `FixAdapter` names as its own,
# and `fix.batches._retry` is that function's one caller. Derived from the shape
# so a fix pass added later inherits the retry invariant its tests assert
# instead of being a fifth entry somebody has to remember to list — and a gate
# added later fails that invariant loudly until it joins `VERIFY_PHASES`,
# which is the safe direction for this to break in. One-shot phases are
# excluded on purpose: they pass produced=None and must not grow a retry.
RETRYABLE_FIX_PHASES: tuple[Phase, ...] = tuple(
    p for p, s in PHASES.items()
    if s.shape is PhaseShape.FIX and p not in VERIFY_PHASES
    and p not in ONE_SHOT_FIX_PHASES
)

# A review's phase 1 is one scan chosen from these two, so every question about
# phase 1 — did it run, was it switched off, is it behind a resumed run — is a
# question about the pair rather than about either member. Listed rather than
# derived: nothing on a `PhaseSpec` says "candidate for phase 1", and inventing
# a field read by one frozenset would be the parallel table this epic removes.
SCAN_PHASES: frozenset[Phase] = frozenset({Phase.SCOUT, Phase.HOLISTIC})


# ── Switching a phase off from the command line ──────────────────────────────
#
# `review` and `review-orchestrate` both offer the flags and one forwards
# them to the other, so all three sides are generated from the same registry
# read: a phase declared `optional` gets its flag, its parse and its argv entry
# at once, and nothing can offer a flag the pipeline has no path around.

def _switchable() -> tuple[Phase, ...]:
    return tuple(p for p in REVIEW_PHASES if PHASES[p].optional)


def add_phase_skip_flags(parser: argparse.ArgumentParser) -> None:
    """Add a ``--no-<phase>`` for every review phase that may be switched off."""
    for phase in _switchable():
        parser.add_argument(
            f"--no-{phase}", action="store_true",
            help=f"Skip the {PHASES[phase].label.lower()} phase",
        )


def phase_skips(args: argparse.Namespace) -> frozenset[Phase]:
    """The phases ``--no-<phase>`` switched off on this command line."""
    return frozenset(p for p in _switchable() if getattr(args, f"no_{p}", False))


def phase_skip_argv(skips: frozenset[Phase]) -> list[str]:
    """``skips`` as the flags that reproduce it on a child process's argv."""
    return [f"--no-{p}" for p in _switchable() if p in skips]
