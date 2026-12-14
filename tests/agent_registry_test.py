"""Tests for agent.registry — what the phases the workbench ships are set to.

The rules a spec applies to its own fields are ``agent_types_test``. Here the
subject is the inventory: that every phase has an entry, and that the numbers
and pins in those entries are still the ones each call site had before it
became a phase. A change to any of these should be a deliberate edit here.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import agent.phases
import agent.registry
from agent.registry import (
    LIGHT_FLOOR_PHASES, ONE_SHOT_FIX_PHASES, PHASES, READ_ONLY_FIX_PHASES,
    RETRYABLE_FIX_PHASES, REVIEW_PHASES,
)
from agent.types import EFFORT_PRESETS
from core.phases import AgentKind, Effort, Phase, PhaseDomain, PhaseShape, Thinking, Tier


class TestPhasesRegistry:
    def test_covers_every_phase(self):
        assert set(PHASES) == set(Phase)

    def test_no_phase_names_a_model_only_a_tier(self):
        """Which model serves a tier is the config's answer; a spec names how much model."""
        assert all(not hasattr(s, "model") for s in PHASES.values())
        assert all(s.tier is not None for s in PHASES.values())

    def test_every_phase_carries_a_label(self):
        assert all(s.label for s in PHASES.values())

    def test_no_phase_is_declared_twice(self):
        """Keying the specs by their own phase is what stops the two drifting.

        The cost is that a second spec for a phase already declared overwrites
        the first with no error — the count is the only place that shows.
        """
        assert len(agent.registry._SPECS) == len(PHASES)


class TestPhaseDomains:
    """Which entry point runs a phase is registry data, not a naming guess."""

    def test_preserves_current_domains(self):
        expected = {
            Phase.SINGLE: PhaseDomain.REVIEW,
            Phase.HOLISTIC: PhaseDomain.REVIEW,
            Phase.SCOUT: PhaseDomain.REVIEW,
            Phase.GROUP: PhaseDomain.REVIEW,
            Phase.SYNTHESIS: PhaseDomain.REVIEW,
            Phase.DISPROVE: PhaseDomain.REVIEW,
            Phase.FIX: PhaseDomain.REVIEW,
            Phase.FIX_VERIFY: PhaseDomain.REVIEW,
            Phase.FIX_PLAN: PhaseDomain.REVIEW,
            Phase.FIX_IMPLEMENT: PhaseDomain.REVIEW,
            Phase.FIX_ESCALATE: PhaseDomain.REVIEW,
            Phase.COMMENTS_FIX: PhaseDomain.COMMENTS,
            Phase.COMMENTS_VERIFY: PhaseDomain.COMMENTS,
            Phase.COMMENTS_TRIAGE: PhaseDomain.COMMENTS,
            Phase.COMMENTS_PLAN: PhaseDomain.COMMENTS,
            Phase.COMMENTS_IMPLEMENT: PhaseDomain.COMMENTS,
            Phase.COMMENTS_ESCALATE: PhaseDomain.COMMENTS,
            Phase.CI_FIX: PhaseDomain.CI,
            Phase.CI_VERIFY: PhaseDomain.CI,
            Phase.CI_PLAN: PhaseDomain.CI,
            Phase.CI_IMPLEMENT: PhaseDomain.CI,
            Phase.REBASE: PhaseDomain.REBASE,
            Phase.PREPUSH_FIX: PhaseDomain.REBASE,
            Phase.PREPUSH_PLAN: PhaseDomain.REBASE,
            Phase.PREPUSH_IMPLEMENT: PhaseDomain.REBASE,
            Phase.DESCRIBE: PhaseDomain.DESCRIBE,
            Phase.CREATE: PhaseDomain.DESCRIBE,
            Phase.FOCUS: PhaseDomain.FOCUS,
            Phase.EXPLAIN: PhaseDomain.EXPLAIN,
        }
        assert {p: s.domain for p, s in PHASES.items()} == expected

    def test_review_phases_are_the_review_domain(self):
        assert set(REVIEW_PHASES) == {
            p for p, s in PHASES.items() if s.domain is PhaseDomain.REVIEW
        }

    def test_review_phases_keep_the_registry_order(self):
        # review.paths globs artifacts in this order, and a reader of
        # docs/ai-review.md reads the pipeline in it.
        assert REVIEW_PHASES == tuple(
            p for p in PHASES if PHASES[p].domain is PhaseDomain.REVIEW
        )


class TestPhaseThinkingDefaults:
    def test_preserves_current_levels(self):
        expected = {
            Phase.SINGLE: Thinking.MEDIUM,
            Phase.HOLISTIC: Thinking.MEDIUM,
            Phase.SCOUT: Thinking.MEDIUM,
            Phase.GROUP: Thinking.MEDIUM,
            Phase.SYNTHESIS: Thinking.MEDIUM,
            Phase.DISPROVE: Thinking.MEDIUM,
            Phase.FIX: Thinking.LOW,
            Phase.FIX_VERIFY: Thinking.LOW,
            Phase.FIX_PLAN: Thinking.MEDIUM,
            Phase.FIX_IMPLEMENT: Thinking.LOW,
            Phase.FIX_ESCALATE: Thinking.MEDIUM,
            # Neither fix pass named a thinking level before it was a phase —
            # both called the backend without one and took its default.
            Phase.COMMENTS_FIX: None,
            Phase.COMMENTS_VERIFY: Thinking.LOW,
            Phase.COMMENTS_PLAN: Thinking.MEDIUM,
            Phase.COMMENTS_IMPLEMENT: Thinking.LOW,
            Phase.COMMENTS_ESCALATE: Thinking.MEDIUM,
            Phase.CI_FIX: None,
            Phase.CI_VERIFY: Thinking.LOW,
            Phase.CI_PLAN: Thinking.MEDIUM,
            Phase.CI_IMPLEMENT: Thinking.LOW,
            # Nor did any prompt-shaped call, which had no way to name one:
            # ai_backend.prompt took no thinking argument until they became
            # phases. Their default is still the backend's.
            Phase.COMMENTS_TRIAGE: None,
            Phase.REBASE: None,
            Phase.PREPUSH_FIX: None,
            Phase.PREPUSH_PLAN: Thinking.MEDIUM,
            Phase.PREPUSH_IMPLEMENT: Thinking.LOW,
            Phase.DESCRIBE: None,
            Phase.CREATE: None,
            Phase.FOCUS: Thinking.MEDIUM,
            Phase.EXPLAIN: None,
        }
        assert {p: s.thinking for p, s in PHASES.items()} == expected


class TestPhaseMaxTurnsDefaults:
    """Only a phase that runs an agent loop has turns to spend.

    A prompt-shaped phase is one stateless call, so ``run_prompt`` reads
    neither ``max_turns`` nor ``max_budget`` and whatever the field defaults to
    is inert. Pinning a number for it here would assert a default nothing
    reads; that ``run_prompt`` reads neither is ``agent_invoke_test``'s.
    """

    def test_preserves_current_budgets(self):
        expected = {
            Phase.SINGLE: 15,
            Phase.HOLISTIC: 15,
            Phase.SCOUT: 10,
            Phase.GROUP: 15,
            Phase.SYNTHESIS: 15,
            Phase.DISPROVE: 15,
            Phase.FIX: 20,
            Phase.FIX_VERIFY: 15,
            Phase.FIX_PLAN: 16,
            Phase.FIX_IMPLEMENT: 16,
            Phase.FIX_ESCALATE: 16,
            Phase.COMMENTS_FIX: 20,
            Phase.COMMENTS_VERIFY: 15,
            Phase.COMMENTS_PLAN: 16,
            Phase.COMMENTS_IMPLEMENT: 16,
            Phase.COMMENTS_ESCALATE: 16,
            Phase.CI_FIX: 20,
            Phase.CI_VERIFY: 15,
            Phase.CI_PLAN: 16,
            Phase.CI_IMPLEMENT: 16,
            Phase.PREPUSH_FIX: 20,
            Phase.PREPUSH_PLAN: 16,
            Phase.PREPUSH_IMPLEMENT: 16,
        }
        assert {
            p: s.max_turns for p, s in PHASES.items()
            if s.shape is not PhaseShape.PROMPT
        } == expected


class TestPhaseBudgetDefaults:
    """A fix phase outside a review pins its own dollar cap.

    There is no ``--effort`` at those entry points, so a ``None`` budget would
    resolve to nothing at all rather than to a preset. A prompt-shaped phase
    pins nothing because it spends no budget the pipeline caps.
    """

    def test_only_the_non_review_phases_pin_a_budget(self):
        pinned = {p for p, s in PHASES.items() if s.max_budget is not None}
        assert pinned == {
            Phase.COMMENTS_FIX, Phase.COMMENTS_VERIFY, Phase.COMMENTS_PLAN,
            Phase.COMMENTS_IMPLEMENT, Phase.COMMENTS_ESCALATE, Phase.CI_FIX,
            Phase.CI_VERIFY, Phase.CI_PLAN, Phase.CI_IMPLEMENT, Phase.PREPUSH_FIX,
            Phase.PREPUSH_PLAN, Phase.PREPUSH_IMPLEMENT,
        }

    def test_preserves_current_caps(self):
        assert PHASES[Phase.COMMENTS_FIX].max_budget == 2.0
        assert PHASES[Phase.CI_FIX].max_budget == 3.0

    def test_the_ci_gate_is_sized_as_the_comments_gate(self):
        """Neither runs under an `--effort`, so both pin the same cap and rates."""
        ci, comments = PHASES[Phase.CI_VERIFY], PHASES[Phase.COMMENTS_VERIFY]
        assert ci.max_budget == comments.max_budget
        assert ci.scaling == comments.scaling


class TestPhaseChunking:
    def test_the_comment_fix_pass_chunks_at_ten(self):
        # 60 turns at 5 each allows 12; $5 at $0.50 each allows 10.
        assert PHASES[Phase.COMMENTS_FIX].scaling.chunk_size == 10

    def test_the_ci_fix_pass_chunks_at_ten(self):
        """The rates restate the flat budget the pass always had, over ten items.

        Both caps therefore have to land on the same ten, or the flat numbers
        `phase_turns` and `phase_budget` answer would no longer be what one
        chunk actually costs.
        """
        # 20 turns at 2 each allows 10; $3 at $0.25 each allows 12.
        assert PHASES[Phase.CI_FIX].scaling.chunk_size == 10


class TestVerifyPhases:
    """Each gated domain has a gate phase of its own, and no gate is retried."""

    def test_the_gates_are_the_three_verify_phases(self):
        assert agent.registry.VERIFY_PHASES == {
            Phase.FIX_VERIFY, Phase.COMMENTS_VERIFY, Phase.CI_VERIFY,
        }

    def test_every_gate_renders_the_gate_template(self):
        gates = {
            p for p, s in PHASES.items()
            if s.template and s.template_for() == "verify-fixes.md"
        }
        assert gates == agent.registry.VERIFY_PHASES

    def test_no_gate_is_a_retryable_fix_pass(self):
        assert not agent.registry.VERIFY_PHASES & set(RETRYABLE_FIX_PHASES)

    def test_an_unknown_phase_string_is_not_a_gate(self):
        assert not agent.registry.is_verify_phase("")
        assert not agent.registry.is_verify_phase("nope")
        assert not agent.registry.is_verify_phase("fix")
        assert agent.registry.is_verify_phase("ci_verify")


class TestPhaseShapes:
    """A phase's shape is the backend entry point it is allowed to reach."""

    def test_only_the_fix_phases_edit_the_workspace(self):
        editing = {p for p, s in PHASES.items() if s.shape is PhaseShape.FIX}
        assert editing == {
            Phase.FIX, Phase.FIX_VERIFY, Phase.FIX_PLAN, Phase.FIX_IMPLEMENT,
            Phase.FIX_ESCALATE, Phase.COMMENTS_FIX,
            Phase.COMMENTS_VERIFY, Phase.COMMENTS_PLAN,
            Phase.COMMENTS_IMPLEMENT, Phase.COMMENTS_ESCALATE,
            Phase.CI_FIX, Phase.CI_VERIFY, Phase.CI_PLAN, Phase.CI_IMPLEMENT,
            Phase.PREPUSH_FIX, Phase.PREPUSH_PLAN, Phase.PREPUSH_IMPLEMENT,
        }

    def test_only_the_stateless_phases_are_prompts(self):
        stateless = {p for p, s in PHASES.items() if s.shape is PhaseShape.PROMPT}
        assert stateless == {
            Phase.COMMENTS_TRIAGE, Phase.REBASE, Phase.DESCRIBE, Phase.CREATE,
            Phase.FOCUS, Phase.EXPLAIN,
        }

    def test_every_shape_the_vocabulary_names_is_in_use(self):
        # The remaining phases are tool-using agents. PhaseShape is closed at
        # three because ai_backend has three entry points, so a shape no phase
        # reaches would be a fourth one nothing runs.
        assert {s.shape for s in PHASES.values()} == set(PhaseShape)


class TestOptionalPhases:
    """`optional` is what earns a phase a `--no-<phase>` and a place in `skips`.

    Nothing else decides either, so a phase marked optional by accident offers
    the operator a flag the pipeline has no path around.
    """

    def test_the_optional_review_phases(self):
        optional = {p for p in REVIEW_PHASES if PHASES[p].optional}
        assert optional == {
            Phase.HOLISTIC, Phase.SCOUT, Phase.GROUP,
            Phase.SYNTHESIS, Phase.DISPROVE,
        }

    def test_single_is_not_optional(self):
        # A review with no reviewing phase is not a shallower review.
        assert PHASES[Phase.SINGLE].optional is False

    def test_phases_default_to_required(self):
        outside = {p for p, s in PHASES.items() if p not in REVIEW_PHASES}
        assert outside
        assert not any(PHASES[p].optional for p in outside)

    def test_every_preset_skip_is_optional(self):
        for effort, preset in EFFORT_PRESETS.items():
            for phase in preset.skips:
                assert PHASES[phase].optional, f"{effort} skips required {phase}"


class TestReviewTiers:
    """How much model each reviewing phase needs.

    Group agents stay on standard because a later deep pass judges them.
    The single-agent path is the whole review, so it takes the same model
    as synthesis.
    """

    def test_single_uses_the_deep_tier(self):
        assert PHASES[Phase.SINGLE].tier is Tier.DEEP


class TestPhaseAgentPins:
    """Three phases are pinned to reviewer-lite regardless of --effort.

    They receive pre-collected data and do no context gathering, so raising
    effort must not upgrade them. A change to this mapping should be a
    deliberate edit to this test, not an incidental side effect.
    """

    def test_pinned_phases(self):
        pinned = {p for p, s in PHASES.items() if s.agent is not None}
        assert pinned == {Phase.GROUP, Phase.SCOUT, Phase.DISPROVE}

    def test_pinned_phases_use_reviewer_lite(self):
        for phase in (Phase.GROUP, Phase.SCOUT, Phase.DISPROVE):
            assert PHASES[phase].agent is AgentKind.REVIEWER_LITE

    def test_effort_derived_phases(self):
        derived = {
            p for p, s in PHASES.items()
            if s.agent is None and s.shape is PhaseShape.AGENT
        }
        assert derived == {Phase.SINGLE, Phase.HOLISTIC, Phase.SYNTHESIS}

    def test_no_editing_phase_pins_a_reviewer_agent(self):
        # Every AgentKind is a persona forbidden from touching source files.
        for phase, spec in PHASES.items():
            assert not (spec.shape is PhaseShape.FIX and spec.agent), phase

    def test_no_stateless_phase_pins_an_agent(self):
        # A prompt runs no agent definition at all, so a pin here would name a
        # persona the backend is never told about.
        for phase, spec in PHASES.items():
            assert not (spec.shape is PhaseShape.PROMPT and spec.agent), phase


class TestOmittedTurnBump:
    """Which phases pay for omitted files is a property of the spec.

    Before, it was the presence or absence of `+ _omitted_turns(job)` at each
    call site — which is how the parallel group fan-out lost its bump. Changing
    this mapping should be a deliberate edit to this test.
    """

    def test_source_reading_phases_scale(self):
        scaling = {p for p, s in PHASES.items() if s.scales_with_omitted}
        assert scaling == {Phase.SINGLE, Phase.HOLISTIC, Phase.SCOUT, Phase.GROUP}


class TestPhaseLogNames:
    """Each review phase's session log is named after the phase.

    Adding a phase must not mean naming its log by hand, so these assert the
    convention over the review domain rather than a hand-written list. The
    exception is the pinning test: it is what proves the convention renamed
    nothing.
    """

    def test_preserves_current_filenames(self):
        expected = {
            Phase.SINGLE: "",
            Phase.HOLISTIC: "holistic.jsonl",
            Phase.SCOUT: "scout.jsonl",
            Phase.GROUP: "group-{}.jsonl",
            Phase.SYNTHESIS: "synthesis.jsonl",
            Phase.DISPROVE: "disprove.jsonl",
            Phase.FIX: "fix.jsonl",
            Phase.FIX_VERIFY: "fix_verify-{}.jsonl",
            Phase.FIX_PLAN: "fix_plan.jsonl",
            Phase.FIX_IMPLEMENT: "fix_implement.jsonl",
            Phase.FIX_ESCALATE: "fix_escalate.jsonl",
        }
        assert {p: PHASES[p].log_filename for p in REVIEW_PHASES} == expected

    def test_every_phase_but_single_has_a_distinct_log(self):
        names = [
            PHASES[p].log_filename for p in REVIEW_PHASES if p is not Phase.SINGLE
        ]
        assert all(names)
        assert len(set(names)) == len(names)

    def test_group_and_fix_verify_are_the_indexed_phases(self):
        indexed = {p for p in REVIEW_PHASES if "{}" in PHASES[p].log_filename}
        assert indexed == {Phase.GROUP, Phase.FIX_VERIFY}


class TestPhaseOutputNames:
    """Each review phase's findings artifact is named after the phase.

    Mirrors TestPhaseLogNames: assert the convention over the review domain
    rather than a hand-written list, with one pinning test proving the
    convention renamed nothing.
    """

    def test_preserves_current_filenames(self):
        expected = {
            Phase.SINGLE: "single.json",
            Phase.HOLISTIC: "holistic.json",
            Phase.SCOUT: "scout.json",
            Phase.GROUP: "group-{}.json",
            Phase.SYNTHESIS: "synthesis.json",
            Phase.DISPROVE: "disprove.json",
            Phase.FIX: "",
            Phase.FIX_VERIFY: "",
            Phase.FIX_PLAN: "",
            Phase.FIX_IMPLEMENT: "",
            Phase.FIX_ESCALATE: "",
        }
        assert {p: PHASES[p].output_filename for p in REVIEW_PHASES} == expected

    def test_phases_that_write_no_findings_artifact(self):
        # fix edits the review through the record, the verify gate and the
        # plan, implement and escalate stages answer on the fix engine's own
        # checklists.
        empty = {p for p in REVIEW_PHASES if not PHASES[p].output_filename}
        assert empty == {
            Phase.FIX, Phase.FIX_VERIFY,
            Phase.FIX_PLAN, Phase.FIX_IMPLEMENT, Phase.FIX_ESCALATE,
        }

    def test_every_artifact_name_is_distinct(self):
        names = [
            PHASES[p].output_filename for p in REVIEW_PHASES
            if PHASES[p].output_filename
        ]
        assert len(set(names)) == len(names)

    def test_group_is_the_only_indexed_phase(self):
        indexed = {p for p in REVIEW_PHASES if "{}" in PHASES[p].output_filename}
        assert indexed == {Phase.GROUP}

    def test_stem_is_shared_with_the_log(self):
        # The two properties differ only by extension. Sharing the stem is
        # what stops them drifting the way the constants drifted from the
        # logs — a phase renamed for one is renamed for both.
        specs = [
            PHASES[p] for p in REVIEW_PHASES
            if PHASES[p].log_filename and PHASES[p].output_filename
        ]
        assert specs
        for spec in specs:
            stem = spec.output_filename.removesuffix(".md").removesuffix(".json")
            assert spec.log_filename.removesuffix(".jsonl") == stem


class TestCommentsPlanImplementEscalate:
    """The staged comments phases: tier, thinking, shape, read-only, retry."""

    def test_plan_is_deep_medium_fix_and_read_only(self):
        spec = PHASES[Phase.COMMENTS_PLAN]
        assert spec.tier is Tier.DEEP
        assert spec.thinking is Thinking.MEDIUM
        assert spec.shape is PhaseShape.FIX
        assert spec.label == "Plan"
        assert spec.template_for() == "plan-comments.md"
        assert Phase.COMMENTS_PLAN in READ_ONLY_FIX_PHASES
        assert Phase.COMMENTS_PLAN in ONE_SHOT_FIX_PHASES
        assert Phase.COMMENTS_PLAN in LIGHT_FLOOR_PHASES
        assert Phase.COMMENTS_PLAN not in RETRYABLE_FIX_PHASES
        assert agent.registry.is_read_only_fix_phase("comments_plan")
        assert not agent.registry.is_verify_phase("comments_plan")

    def test_implement_is_standard_low_fix_and_retryable(self):
        spec = PHASES[Phase.COMMENTS_IMPLEMENT]
        assert spec.tier is Tier.STANDARD
        assert spec.thinking is Thinking.LOW
        assert spec.shape is PhaseShape.FIX
        assert spec.label == "Implement"
        assert spec.template_for() == "implement-plan.md"
        assert Phase.COMMENTS_IMPLEMENT not in READ_ONLY_FIX_PHASES
        assert Phase.COMMENTS_IMPLEMENT not in ONE_SHOT_FIX_PHASES
        assert Phase.COMMENTS_IMPLEMENT not in LIGHT_FLOOR_PHASES
        assert Phase.COMMENTS_IMPLEMENT in RETRYABLE_FIX_PHASES
        assert not agent.registry.is_read_only_fix_phase("comments_implement")
        assert spec.retry.ceiling == 96
        assert spec.retry.turns_min == 24
        assert spec.retry.bump == 12

    def test_escalate_is_deep_medium_fix_one_shot_not_read_only(self):
        spec = PHASES[Phase.COMMENTS_ESCALATE]
        assert spec.tier is Tier.DEEP
        assert spec.thinking is Thinking.MEDIUM
        assert spec.shape is PhaseShape.FIX
        assert spec.label == "Escalation"
        assert spec.template_for() == "escalate-comments.md"
        assert Phase.COMMENTS_ESCALATE not in READ_ONLY_FIX_PHASES
        assert Phase.COMMENTS_ESCALATE in ONE_SHOT_FIX_PHASES
        assert Phase.COMMENTS_ESCALATE in LIGHT_FLOOR_PHASES
        assert Phase.COMMENTS_ESCALATE not in RETRYABLE_FIX_PHASES
        assert not agent.registry.is_read_only_fix_phase("comments_escalate")
        assert not agent.registry.is_verify_phase("comments_escalate")

    def test_one_shots_are_excluded_from_retryable_fix_phases(self):
        assert not ONE_SHOT_FIX_PHASES & set(RETRYABLE_FIX_PHASES)

    def test_plan_is_read_only_and_escalate_is_not(self):
        assert Phase.COMMENTS_PLAN in READ_ONLY_FIX_PHASES
        assert Phase.COMMENTS_ESCALATE not in READ_ONLY_FIX_PHASES
        assert not agent.registry.is_read_only_fix_phase("")
        assert not agent.registry.is_read_only_fix_phase("nope")


class TestCIPlanImplement:
    """The CI pair mirrors the comments pair and runs no escalation."""

    def test_plan_is_deep_medium_fix_read_only_one_shot_and_light_floored(self):
        spec = PHASES[Phase.CI_PLAN]
        assert spec.tier is Tier.DEEP
        assert spec.thinking is Thinking.MEDIUM
        assert spec.shape is PhaseShape.FIX
        assert spec.template_for() == "plan-ci.md"
        assert Phase.CI_PLAN in READ_ONLY_FIX_PHASES
        assert Phase.CI_PLAN in ONE_SHOT_FIX_PHASES
        assert Phase.CI_PLAN in LIGHT_FLOOR_PHASES
        assert Phase.CI_PLAN not in RETRYABLE_FIX_PHASES
        assert agent.registry.is_read_only_fix_phase("ci_plan")
        assert not agent.registry.is_verify_phase("ci_plan")

    def test_implement_is_standard_low_fix_and_retryable(self):
        spec = PHASES[Phase.CI_IMPLEMENT]
        assert spec.tier is Tier.STANDARD
        assert spec.thinking is Thinking.LOW
        assert spec.shape is PhaseShape.FIX
        assert spec.template_for() == "implement-ci.md"
        assert Phase.CI_IMPLEMENT not in READ_ONLY_FIX_PHASES
        assert Phase.CI_IMPLEMENT not in ONE_SHOT_FIX_PHASES
        assert Phase.CI_IMPLEMENT not in LIGHT_FLOOR_PHASES
        assert Phase.CI_IMPLEMENT in RETRYABLE_FIX_PHASES
        assert not agent.registry.is_read_only_fix_phase("ci_implement")


class TestPrePushPlanImplement:
    """The pre-push pair mirrors the CI pair and runs no escalation."""

    def test_plan_is_deep_medium_fix_read_only_one_shot_and_light_floored(self):
        spec = PHASES[Phase.PREPUSH_PLAN]
        assert spec.tier is Tier.DEEP
        assert spec.thinking is Thinking.MEDIUM
        assert spec.shape is PhaseShape.FIX
        assert spec.template_for() == "plan-prepush.md"
        assert Phase.PREPUSH_PLAN in READ_ONLY_FIX_PHASES
        assert Phase.PREPUSH_PLAN in ONE_SHOT_FIX_PHASES
        assert Phase.PREPUSH_PLAN in LIGHT_FLOOR_PHASES
        assert Phase.PREPUSH_PLAN not in RETRYABLE_FIX_PHASES
        assert agent.registry.is_read_only_fix_phase("prepush_plan")

    def test_implement_is_standard_low_fix_and_retryable(self):
        spec = PHASES[Phase.PREPUSH_IMPLEMENT]
        assert spec.tier is Tier.STANDARD
        assert spec.thinking is Thinking.LOW
        assert spec.template_for() == "implement-prepush.md"
        assert Phase.PREPUSH_IMPLEMENT not in READ_ONLY_FIX_PHASES
        assert Phase.PREPUSH_IMPLEMENT not in LIGHT_FLOOR_PHASES
        assert Phase.PREPUSH_IMPLEMENT in RETRYABLE_FIX_PHASES
        assert not agent.registry.is_read_only_fix_phase("prepush_implement")


class TestReviewFixStages:
    """The review trio takes the effort preset's dollar cap and the light floor."""

    def test_plan_is_deep_read_only_one_shot_and_takes_the_effort_cap(self):
        spec = PHASES[Phase.FIX_PLAN]
        assert spec.tier is Tier.DEEP
        assert spec.template_for() == "plan-findings.md"
        assert spec.max_budget is None
        assert Phase.FIX_PLAN in READ_ONLY_FIX_PHASES
        assert Phase.FIX_PLAN in ONE_SHOT_FIX_PHASES
        assert Phase.FIX_PLAN not in RETRYABLE_FIX_PHASES
        assert agent.phases.refuses_light(Phase.FIX_PLAN)

    def test_implement_is_standard_retryable_and_may_edit(self):
        spec = PHASES[Phase.FIX_IMPLEMENT]
        assert spec.tier is Tier.STANDARD
        assert spec.template_for() == "implement-findings.md"
        assert spec.max_budget is None
        assert Phase.FIX_IMPLEMENT in RETRYABLE_FIX_PHASES
        assert Phase.FIX_IMPLEMENT not in READ_ONLY_FIX_PHASES
        assert agent.phases.refuses_light(Phase.FIX_IMPLEMENT)

    def test_escalate_is_deep_one_shot_and_may_edit(self):
        spec = PHASES[Phase.FIX_ESCALATE]
        assert spec.tier is Tier.DEEP
        assert spec.template_for() == "escalate-findings.md"
        assert Phase.FIX_ESCALATE in ONE_SHOT_FIX_PHASES
        assert Phase.FIX_ESCALATE not in READ_ONLY_FIX_PHASES
        assert Phase.FIX_ESCALATE not in RETRYABLE_FIX_PHASES

    def test_each_phase_budget_is_the_effort_presets(self):
        for phase in (Phase.FIX_PLAN, Phase.FIX_IMPLEMENT, Phase.FIX_ESCALATE):
            assert agent.phases.phase_budget(phase, Effort.HIGH, items=3) == (
                EFFORT_PRESETS[Effort.HIGH].agent_budget)


class TestFocusPhase:
    """Stateless deep expansion of operator focus text."""

    def test_focus_is_deep_medium_prompt_outside_review_with_light_floor(self):
        spec = PHASES[Phase.FOCUS]
        assert spec.domain is PhaseDomain.FOCUS
        assert spec.tier is Tier.DEEP
        assert spec.thinking is Thinking.MEDIUM
        assert spec.shape is PhaseShape.PROMPT
        assert spec.label == "Focus expand"
        assert spec.scales_with_omitted is False
        assert Phase.FOCUS in LIGHT_FLOOR_PHASES
        assert Phase.FOCUS not in REVIEW_PHASES
