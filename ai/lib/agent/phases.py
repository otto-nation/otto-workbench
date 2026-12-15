"""What a phase resolves to here: the spec, the config file, the environment.

``agent.registry`` says what a phase's built-in defaults are. This module answers
the question a caller actually has — which model, thinking level, provider and
turn budget *this* invocation runs with — by layering the config file and the
environment over that spec.

One precedence chain, most specific first, for every knob a phase has:

    explicit argument  >  WORKBENCH_AI_<PHASE>_*  >  WORKBENCH_AI_*
                       >  agent.phases.<phase>.*  >  agent.*  >  built-in

A model is chosen by the same chain, with the phase's tier as its last layer:
``agent.phases.<phase>.model`` beats ``models.<spec.tier>``. Every layer is
written in `agent.models`' grammar, so a value names a provider and a thinking
level as well as an id, and a tier name borrows that tier's model.

Each part of the chosen reference ranks where the layer that wrote it ranks.
Its provider belongs to its id — an id is a name in one provider's catalogue —
so a provider is written on the reference (``xai/grok-4.6``) and nowhere else;
a reference that names none leaves the backend's own default provider in
charge. There is no setting that supplies one to every phase, because that would
send an id to a catalogue it is not a name in. Its level joins the thinking
chain at its layer's height (`phase_settings`).

The effort preset sits between the config and the built-in for thinking level,
the one knob a review's depth setting flattens. It also scales the turn budget,
but multiplicatively rather than as a layer in that chain: a deeper review buys
turns on top of whatever the winning layer said, where a level it flattened
would discard a per-phase override.

**Reviews, plan and escalation never run on the light tier.** Every
review-domain phase, plus ``comments_plan``, ``comments_escalate``,
``ci_plan`` and ``prepush_plan``, reads
the standard or deep tier, and a phase that ``refuses_light`` and resolves to
the light tier or a Haiku model — from any layer, a tier set to Haiku included
— raises `ReviewModelTooLight`. A review pass that finds nothing on a light
model cannot be told from a clean PR; ``models.light`` serves only the phases
that are not on that floor. A review phase can be pinned to another provider
by config alone on
the ``pi`` backend (``agent.phases.scout.model:
google-vertex/gemini-3.1-pro-preview:medium``); the Claude backend serves only
Anthropic, Vertex-Claude and Bedrock models.

**No built-in model.** A phase names a tier, not a model, so when no layer
sets one — the tier unset in ``models`` too — the model is ``None`` and the
backend gets no ``--model``: the Claude CLI and Pi then use their own defaults.
Pi refuses a provider without a model; a reference always carries its id, so
no phase reaches that, and ``agent.pi_models.require_model_with_provider`` stays
as the spawn's own guard for a caller that hands a provider in directly.

`otto-workbench config phases` reports these answers per phase; the JSON shape
is `agent.phase_report`.
"""

# doc-group: pipeline

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from enum import Enum, auto
from pathlib import Path

import agent.context_ceiling
import config.workbench_config
import core.errors
from agent.models import ModelLayer, ModelRef, ModelTarget, ResolvedModel, parse_ref, resolve_layer, tier_chain
from agent.registry import LIGHT_FLOOR_PHASES, PHASES, REVIEW_PHASES
from agent.types import EFFORT_PRESETS
from core.phases import ENV_PREFIX, Effort, Phase, PhaseDomain, Tier
from config.workbench_config import ModelsConfig, WorkbenchConfig

# The keys that cover every phase at once, one layer below the per-phase ones.
GLOBAL_MODEL_ENV = f"{ENV_PREFIX}MODEL"
GLOBAL_THINKING_ENV = f"{ENV_PREFIX}THINKING"

# Read only to refuse it: it once supplied a provider to every reference that
# named none, and a value left in a shell must not go on quietly doing nothing.
REMOVED_PROVIDER_ENV = f"{ENV_PREFIX}PROVIDER"

# What one file preflight could not fit into the prompt costs a phase that has
# to open it itself: one turn to read, one to act on what it found.
OMITTED_FILE_TURNS = 2


# ── Review floor ─────────────────────────────────────────────────────────────


class ReviewModelTooLight(core.errors.OperatorError):
    """A review, plan or escalation phase was pointed at the light tier or a Haiku model."""

    def __init__(self, phase: Phase, where: str, model: str):
        self.phase = phase
        super().__init__(
            f"{where} puts the phase '{phase.value}' on {model}. Review, plan "
            "and escalation phases never run on the light tier or a Haiku "
            "model: a pass that finds nothing there cannot be told from a "
            "clean PR. Name a standard or deep model (for example "
            "claude-sonnet-5-5, or google-vertex/gemini-3.1-pro-preview), or "
            "a tier other than light.")


def is_light_model(model_id: str) -> bool:
    return "haiku" in model_id.lower()


def clears_review_floor(ref_id: str, tier: Tier | None = None) -> bool:
    """Whether *ref_id* at *tier* is allowed on a review-domain phase.

    False for the light tier or a Haiku id. *tier* is the named tier a value
    borrowed (``light``), not the phase's own tier. A catalogue row passes
    *tier* as None and is judged on the id alone.
    """
    if tier is Tier.LIGHT:
        return False
    return not is_light_model(ref_id)


def refuses_light(phase: Phase) -> bool:
    """Whether *phase* must not run on the light tier or a Haiku model."""
    return PHASES[phase].domain is PhaseDomain.REVIEW or phase in LIGHT_FLOOR_PHASES


def _chain_tier(phase: Phase, resolved: ResolvedModel) -> Tier | None:
    """The tier whose backups follow *resolved*: the one it borrowed, or the phase's own at the tier layer."""
    if resolved.tier is not None:
        return resolved.tier
    return PHASES[phase].tier if resolved.layer is ModelLayer.TIER else None


def _refuse_light_review(
    phase: Phase, resolved: ResolvedModel, allow_light: bool, models: ModelsConfig,
) -> None:
    """Raise `ReviewModelTooLight` when a floored phase resolved to a light model.

    Checked on the resolved reference rather than per layer, so ``--model``,
    both env keys, ``agent.phases`` and ``models.<tier>`` are held to one rule:
    a tier name that resolves to Haiku is caught the same as Haiku spelled out.
    Every backup in the chain the phase would fail over to is held to it too,
    named by its place in ``models.backups.<tier>``: a failover must not move a
    review onto the model its primary was refused for.
    """
    if allow_light or not refuses_light(phase):
        return
    if not clears_review_floor(resolved.ref.id, resolved.tier):
        raise ReviewModelTooLight(phase, resolved.key, resolved.ref.id)
    tier = _chain_tier(phase, resolved)
    if tier is None or not resolved.backups:
        return
    for i, value in enumerate(getattr(models.backups, tier.value)):
        if is_light_model(parse_ref(value).id):
            raise ReviewModelTooLight(phase, f"models.backups.{tier.value}[{i}]", value)


# ── Per-run overrides ────────────────────────────────────────────────────────


class BadPhaseModel(core.errors.OperatorError):
    """A ``--phase-model`` value that is not ``PHASE=MODEL`` for a real phase."""


def phase_model_overrides(
    specs: list[str], cfg: WorkbenchConfig | None = None, *, source: str = "--phase-model",
) -> dict[str, str]:
    """The ``WORKBENCH_AI_<PHASE>_MODEL`` entries *specs* (``PHASE=MODEL``) name.

    Every spec is checked before any is returned: the phase must exist, the
    model must parse (a tier name must be set), and a review phase must clear
    the review floor — the same rule a configured model meets, so a per-run
    override cannot reach what a saved one cannot. Later specs for one phase
    win. The result is the environment layer, which ``--model`` still outranks.
    """
    cfg = _config(cfg)
    out: dict[str, str] = {}
    for spec in specs:
        name, sep, value = spec.partition("=")
        name, value = name.strip(), value.strip()
        if not sep or not name or not value:
            raise BadPhaseModel(f"{source} takes PHASE=MODEL, got '{spec}'")
        try:
            phase = Phase(name)
        except ValueError:
            known = ", ".join(p.value for p in Phase)
            raise BadPhaseModel(f"{source} names no phase '{name}'. Phases: {known}") from None
        where = f"{source} {name}"
        resolved = resolve_layer(value, cfg.models, ModelLayer.PHASE_ENV, where=where)
        if resolved is None:
            raise BadPhaseModel(f"{where}= names no model")
        _refuse_light_review(phase, resolved, False, cfg.models)
        out[phase.model_env_key] = value
    return out


# ── Environment layers ───────────────────────────────────────────────────────


class RemovedSetting(core.errors.OperatorError):
    """A setting this machine still carries that nothing reads any more."""

    def __init__(self, name: str, instead: str):
        self.name = name
        super().__init__(f"{name} is no longer read. {instead}")


def reject_removed_provider_env() -> None:
    """Raise `RemovedSetting` when WORKBENCH_AI_PROVIDER is set, even to "".

    Ignoring it would send a run to Pi's default provider with no sign that the
    operator asked for another. Refused where a phase's settings are resolved,
    so every path that names a model — `phase_model`, `collect_phase_chains`,
    `phase_settings` — stops on it.
    """
    if REMOVED_PROVIDER_ENV in os.environ:
        raise RemovedSetting(
            REMOVED_PROVIDER_ENV,
            "A model names its provider: write provider/id in models.<tier>, "
            "agent.phases.<phase>.model, WORKBENCH_AI_MODEL or --model "
            "(for example xai/grok-4.6), and unset the variable.",
        )


# ── Config layers ────────────────────────────────────────────────────────────


def _config(cfg: WorkbenchConfig | None) -> WorkbenchConfig:
    """The caller's config, or the one on disk.

    Callers resolving several values in a row pass the config they already
    loaded; the default is for the ones resolving a single value.
    """
    return cfg if cfg is not None else config.workbench_config.load_config_or_default()


def resolve_phase_model(
    phase: Phase, explicit: str | None, cfg: WorkbenchConfig | None = None,
    *, allow_light: bool = False,
) -> ResolvedModel | None:
    """The model a phase runs on and the layer that named it; None when none does.

    Precedence, highest first: the explicit argument, the phase env key, the
    global env key, ``agent.phases.<phase>.model``, then ``models.<tier>`` for
    the phase's tier. A review-domain phase resolving to the light tier or a Haiku
    model raises `ReviewModelTooLight` from any layer. Any layer but the last may name a tier instead of a model,
    and one naming an unset tier raises `agent.models.UnsetTier` rather than
    letting a lower layer answer. The phase's own tier unset is not an error:
    it runs on the backend's default.

    *allow_light* skips the review floor; only `eval.task` passes it, so
    `eval-models` can measure a light model against the review baselines.
    """
    reject_removed_provider_env()
    phase = Phase(phase)
    cfg = _config(cfg)
    override = cfg.agent.phases.get(phase)
    layers = (
        (ModelLayer.EXPLICIT, explicit, "--model"),
        (ModelLayer.PHASE_ENV, os.environ.get(phase.model_env_key), phase.model_env_key),
        (ModelLayer.GLOBAL_ENV, os.environ.get(GLOBAL_MODEL_ENV), GLOBAL_MODEL_ENV),
        (ModelLayer.PHASE_CONFIG, override.model if override is not None else None,
         f"agent.phases.{phase.value}.model"),
    )
    for layer, value, where in layers:
        resolved = resolve_layer(value, cfg.models, layer, where=where)
        if resolved is not None:
            _refuse_light_review(phase, resolved, allow_light, cfg.models)
            return resolved
    tier = PHASES[phase].tier
    chain = tier_chain(tier, cfg.models)
    if not chain:
        return None
    resolved = ResolvedModel(chain[0], ModelLayer.TIER, key=f"models.{tier.value}", backups=chain[1:])
    _refuse_light_review(phase, resolved, allow_light, cfg.models)
    return resolved


def phase_model(
    phase: Phase, explicit: str | None, cfg: WorkbenchConfig | None = None,
) -> str | None:
    """The model id a phase runs on, None when nothing configures one (see `resolve_phase_model`)."""
    resolved = resolve_phase_model(phase, explicit, cfg)
    return resolved.ref.id if resolved is not None else None


@dataclass(frozen=True)
class PhaseSettings:
    """What one invocation of a phase runs with, resolved from one reading of its model.

    ``compact_at`` is ``context.compact_at``, which is machine-wide
    (`agent.context_ceiling.machine_ceiling`), the same value the review budget
    plans against. ``backups`` are the models tried, in order, after the
    primary fails with a provider-side error (`agent.failover`); empty for a
    phase that names a concrete model.
    """

    model: str | None
    provider: str | None
    thinking: str | None
    compact_at: int | None = None
    backups: tuple[ModelTarget, ...] = ()


def _level_from(resolved: ResolvedModel | None, *layers: ModelLayer) -> str | None:
    """The level on *resolved*'s reference, when one of *layers* supplied it."""
    if resolved is None or resolved.layer not in layers:
        return None
    return resolved.ref.level


class ThinkingLayer(Enum):
    """Which layer of the thinking chain supplied a phase's level, highest first.

    A ``*_MODEL`` member is a level carried on the model reference that layer
    wrote; each sits directly below the thinking key at the same height, so a
    thinking key beats a level on a model at the same height.
    """

    EXPLICIT_MODEL = auto()
    PHASE_ENV = auto()
    PHASE_ENV_MODEL = auto()
    GLOBAL_ENV = auto()
    GLOBAL_ENV_MODEL = auto()
    PHASE_CONFIG = auto()
    PHASE_CONFIG_MODEL = auto()
    TIER_MODEL = auto()
    AGENT_CONFIG = auto()
    EFFORT = auto()
    SPEC = auto()


@dataclass(frozen=True)
class ResolvedThinking:
    """A phase's thinking level, the layer that supplied it, and the setting it was read from.

    ``key`` is an env var, a dotted config key or ``--model``; None for an
    effort preset or the phase's spec, which no setting names. ``tier`` is the
    tier a model value borrowed by name, when the level rode on that model.
    """

    level: str
    layer: ThinkingLayer
    key: str | None = None
    tier: Tier | None = None


def _thinking_candidates(
    phase: Phase, resolved: ResolvedModel | None, cfg: WorkbenchConfig,
    effort: Effort | None,
) -> list[ResolvedThinking]:
    """Every layer of the thinking chain that sets a level, highest first.

    The one statement of the chain: `resolve_phase_thinking` takes the first
    entry, so the level a run uses and the one `config phases` reports are
    read from the same rows.
    """
    override = cfg.agent.phases.get(phase)
    preset = EFFORT_PRESETS[effort].thinking if effort is not None else None
    model_key = resolved.key if resolved is not None else None
    model_tier = resolved.tier if resolved is not None else None
    table = (
        (ThinkingLayer.EXPLICIT_MODEL, _level_from(resolved, ModelLayer.EXPLICIT), model_key, model_tier),
        (ThinkingLayer.PHASE_ENV, os.environ.get(phase.thinking_env_key), phase.thinking_env_key, None),
        (ThinkingLayer.PHASE_ENV_MODEL, _level_from(resolved, ModelLayer.PHASE_ENV), model_key, model_tier),
        (ThinkingLayer.GLOBAL_ENV, os.environ.get(GLOBAL_THINKING_ENV), GLOBAL_THINKING_ENV, None),
        (ThinkingLayer.GLOBAL_ENV_MODEL, _level_from(resolved, ModelLayer.GLOBAL_ENV), model_key, model_tier),
        (ThinkingLayer.PHASE_CONFIG, override.thinking if override is not None else None,
         f"agent.phases.{phase.value}.thinking", None),
        (ThinkingLayer.PHASE_CONFIG_MODEL, _level_from(resolved, ModelLayer.PHASE_CONFIG), model_key, model_tier),
        (ThinkingLayer.TIER_MODEL, _level_from(resolved, ModelLayer.TIER), model_key, None),
        (ThinkingLayer.AGENT_CONFIG, cfg.agent.thinking, "agent.thinking", None),
        (ThinkingLayer.EFFORT, preset, None, None),
        (ThinkingLayer.SPEC, PHASES[phase].thinking, None, None),
    )
    return [ResolvedThinking(level, layer, key, tier) for layer, level, key, tier in table if level]


def resolve_phase_thinking(
    phase: Phase, resolved: ResolvedModel | None, cfg: WorkbenchConfig | None = None,
    effort: Effort | None = None,
) -> ResolvedThinking | None:
    """The thinking level *phase* runs at and the setting that supplied it; None when nothing sets one.

    *resolved* is the phase's model from `resolve_phase_model`, whose level
    joins the chain at its layer's height (see `phase_settings`). None means
    the backend's own default.
    """
    phase = Phase(phase)
    candidates = _thinking_candidates(phase, resolved, _config(cfg), effort)
    return candidates[0] if candidates else None


def resolve_backups(
    phase: Phase, resolved: ResolvedModel | None, cfg: WorkbenchConfig | None = None,
    effort: Effort | None = None,
) -> tuple[ModelTarget, ...]:
    """The backup models *resolved*'s chain adds to its primary, each at the level it runs at.

    A level written on the tier name (``--model deep:low``) and a thinking key
    above the tier model apply to the whole chain, because each is read through
    `_thinking_candidates` with the backup standing in for the primary at the
    same layer. Otherwise a backup runs at the level its own reference writes,
    then ``agent.thinking``, the effort preset and the phase's spec.
    """
    if resolved is None or not resolved.backups:
        return ()
    cfg = _config(cfg)
    targets = []
    for backup in resolved.backups:
        level = resolved.chain_level or backup.level
        stand_in = replace(resolved, ref=replace(backup, level=level))
        candidates = _thinking_candidates(phase, stand_in, cfg, effort)
        targets.append(ModelTarget(
            model=backup.id, provider=backup.provider,
            thinking=candidates[0].level if candidates else None,
        ))
    return tuple(targets)


def phase_settings(
    phase: Phase, explicit: str | None, cfg: WorkbenchConfig | None = None,
    effort: Effort | None = None, *, allow_light: bool = False,
) -> PhaseSettings:
    """Model, provider and thinking level for one invocation of *phase*.

    The three are read from one `resolve_phase_model`, so a reference's
    provider and level cannot come from a different layer than its id.

    The provider is the reference's; None leaves the backend's own default
    provider in charge. Raises `RemovedSetting` while WORKBENCH_AI_PROVIDER is
    set.

    The thinking level is the first of these that is set — each a setting for
    one phase before the matching setting for every phase, and a thinking key
    before a level carried on a model at the same height:

        a level on --model
        WORKBENCH_AI_<PHASE>_THINKING, then a level on WORKBENCH_AI_<PHASE>_MODEL
        WORKBENCH_AI_THINKING, then a level on WORKBENCH_AI_MODEL
        the config layers — `_thinking_candidates`, via `resolve_phase_thinking`
    """
    reject_removed_provider_env()
    phase = Phase(phase)
    cfg = _config(cfg)
    resolved = resolve_phase_model(phase, explicit, cfg, allow_light=allow_light)
    thinking = resolve_phase_thinking(phase, resolved, cfg, effort)
    ref = resolved.ref if resolved is not None else None
    return PhaseSettings(
        model=ref.id if ref is not None else None,
        provider=ref.provider if ref is not None else None,
        thinking=thinking.level if thinking is not None else None,
        compact_at=agent.context_ceiling.machine_ceiling(),
        backups=resolve_backups(phase, resolved, cfg, effort),
    )


def chain_of(resolved: ResolvedModel | None) -> tuple[ModelRef, ...]:
    """*resolved*'s primary then its backups, each without its level; empty when nothing resolved.

    Keyed without the level because an id is a name in one provider's
    catalogue: what a backend can serve is the provider and id together, and the
    level is a setting on a call to it.
    """
    if resolved is None:
        return ()
    return tuple(replace(ref, level=None) for ref in (resolved.ref, *resolved.backups))


def phase_chain(
    phase: Phase, explicit: str | None, cfg: WorkbenchConfig | None = None,
) -> tuple[ModelRef, ...]:
    """The models *phase* would try, in order (`chain_of`); empty when no layer names one."""
    return chain_of(resolve_phase_model(phase, explicit, cfg))


def collect_phase_chains(
    explicit: str | None, project_root: Path | str | None = None,
) -> dict[Phase, tuple[ModelRef, ...]]:
    """Map each review phase the pipeline would run to the chain of models it would try.

    Each chain is the phase's model followed by its backups (`chain_of`), so a
    preflight can pass a phase when any member is servable and a budget can
    plan against the narrowest window in it.

    Callers use this to check every distinct model once up front and to name
    the env keys worth changing when one of them is unusable.

    Scoped to the review phases: preflight fails the run when a model is
    unreachable, and a review has no business refusing to start over the model
    a CI fix pass would have used.

    ``project_root`` is the worktree whose config applies, and a caller
    checking models a review will actually use must pass it. Without one only
    the global scope is read, while the review itself resolves against
    `ReviewJob.config` — project- and container-scoped — so a repo overriding
    a tier in its own `.workbench.yml` would be checked against a model it
    never runs.
    """
    cfg = config.workbench_config.load_config_or_default(project_root)
    chains: dict[Phase, tuple[ModelRef, ...]] = {}
    for phase in REVIEW_PHASES:
        # A phase with no model runs on the backend's default, which preflight
        # cannot name; `unset_review_phases` reports those for the budget floor.
        if chain := phase_chain(phase, explicit, cfg):
            chains[phase] = chain
    return chains


def unset_review_phases(
    explicit: str | None, project_root: Path | str | None = None,
) -> list[Phase]:
    """The review phases no layer names a model for (see `collect_phase_chains`)."""
    cfg = config.workbench_config.load_config_or_default(project_root)
    return [phase for phase in REVIEW_PHASES if not phase_model(phase, explicit, cfg)]


def resolve_effort(
    explicit: Effort | None, cfg: WorkbenchConfig | None = None,
) -> Effort:
    """The effort preset: the flag, the config, then medium."""
    if explicit is not None:
        return explicit
    return _config(cfg).review.effort or Effort.MEDIUM


# ── Turn and dollar budgets ──────────────────────────────────────────────────


def omitted_turns(effort: Effort, omitted_files: int) -> int:
    """What files left out of the prompt cost a phase that has to open them.

    Zero when the effort preset drops omitted files from the prompt's remit
    altogether — no phase is expected to go looking for them.
    """
    if EFFORT_PRESETS[effort].skip_omitted_files:
        return 0
    return omitted_files * OMITTED_FILE_TURNS


def phase_omitted_bump(
    phase: Phase, effort: Effort | None, omitted_files: int,
) -> int:
    """The omitted-file bump this phase takes, zero when its spec opts out.

    Separate from ``phase_turns`` because a caller escalating past the registry
    default still owes the phase its bump — the retry ceiling is not a default,
    but whether the phase scales at all is still the spec's answer.

    Zero without an effort too: the bump measures what a review's preflight had
    to leave out of the prompt, and a phase running outside a review has no
    preflight behind it.
    """
    if effort is None or not PHASES[phase].scales_with_omitted:
        return 0
    return omitted_turns(effort, omitted_files)


def phase_turns(
    phase: Phase, effort: Effort | None = None, omitted_files: int = 0,
    *, items: int = 0,
) -> int:
    """A phase's turn budget: its registry default, scaled by the work it faces.

    Three scalings. ``effort`` is how deep a review was asked to go, and its
    preset's ``turn_multiplier`` moves every phase's registry default together —
    a deeper review buys turns, not only thinking level and dollars.
    ``omitted_files`` is what a review's preflight left out of the prompt, which
    a phase that reads branch source has to open itself. ``items`` is the length
    of the checklist a fix pass is handed: each item costs ``turns_per_item``,
    clamped between the phase's flat default as a floor and ``turns_cap`` as the
    most one agent gets.

    The multiplier lands on the registry default before the item clamp, so
    ``turns_cap`` still bounds a fix pass however deep the review around it —
    the cap is what one agent can finish inside, which effort does not change.
    No phase takes both scalings today: the item-scaled phases are the fix
    passes, which run outside a review and so arrive with ``effort=None``.
    """
    spec = PHASES[phase]
    base = spec.max_turns
    if effort is not None:
        base = round(base * EFFORT_PRESETS[effort].turn_multiplier)
    if spec.scaling.turns_per_item:
        base = min(
            max(base, items * spec.scaling.turns_per_item), spec.scaling.turns_cap,
        )
    return base + phase_omitted_bump(phase, effort, omitted_files)


def phase_budget(
    phase: Phase, effort: Effort | None = None, *, items: int = 0,
) -> float | None:
    """The dollar cap on one invocation of a phase.

    ``max_budget=None`` in the spec defers to the effort preset's per-agent
    budget, which is how every review phase is sized. A phase that pins its own
    takes it flat, or scales it with ``items`` the way ``phase_turns`` does when
    its spec names a per-item rate.
    """
    spec = PHASES[phase]
    if spec.max_budget is None:
        return EFFORT_PRESETS[effort].agent_budget if effort is not None else None
    if not spec.scaling.budget_per_item:
        return spec.max_budget
    return min(
        max(spec.max_budget, items * spec.scaling.budget_per_item),
        spec.scaling.budget_cap,
    )


def phase_retry_turns(phase: Phase, original: int) -> int:
    """Turns for a second attempt at a phase whose first came back empty.

    The unproductive-path retry (`agent.retry.turns_for`) doubles the original
    budget. This function is the leftovers path, and the two used to disagree:
    a pass that ticked nothing got `2n`, a pass that ticked one box got
    `n + bump`, and at n=30 that is 60 against 50 — progress shrank the second
    attempt. Doubling is therefore in the max here too, so one phase has one
    retry policy and partial progress never gets less than a no-progress retry.

    Floored at the spec's minimum, then capped by the retry ceiling rather than
    the first pass's cap: clamping a retry to the budget that just ran out
    guarantees the same failure, which is what made the bump dead precisely
    when it was warranted.

    Only the four phases a `FixAdapter` names as its own reach here, through
    `fix.batches._retry`: `fix`, `comments_fix`, `ci_fix` and `prepush_fix`. The
    three verify gates are a `verify_phase`, sized by `phase_turns` in
    `fix.verify` and never retried, and the review phases escalate through
    `agent.retry.turns_for` instead. A ceiling at or below a phase's
    `turns_cap` therefore silently disables the bump for that phase, which is
    why every spec that reaches here sets one above its cap.
    """
    retry = PHASES[phase].retry
    return min(
        max(retry.turns_min, original + retry.bump, original * 2),
        retry.ceiling,
    )


def phase_chunk_size(phase: Phase) -> int:
    """How many items one invocation of a phase may be handed at once.

    Derived from the per-item rates and caps, so raising a cap or lowering a
    rate widens the chunk rather than needing a second number kept in step.
    """
    return PHASES[phase].scaling.chunk_size
