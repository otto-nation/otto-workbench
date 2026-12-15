"""The model tiers as each harness's own settings read them.

``models.*`` in the config is the one place a model is named. Claude Code and
Pi each keep model settings of their own, which the workbench's sync writes
from that one place; this module is what both syncs ask, so neither re-parses
a reference in bash and the two cannot read one differently.

Claude Code:

- ``ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL`` take the deep, standard and
  light tiers, so the CLI's own ``opus``/``sonnet``/``haiku`` aliases — and the
  subagents and ``opusplan`` that use them — follow the tiers. They take a
  model id, never an alias: Claude Code resolves ``opus``/``sonnet``/``haiku``
  for ``--model`` and ``model`` but sends an env value to the API as written, so
  a tier written as an alias leaves its variable unset and is reported, while
  an agent that names the tier still runs the alias the CLI resolves.
- ``model`` and ``effortLevel`` take ``models.session``, which may be an alias.
- An agent declaring ``tier:`` in its source frontmatter is installed with
  that tier's model and level as its ``model:`` and ``effort:``, and with
  ``model: inherit`` when the tier names no Claude model (``tiers``). A tier
  at ``off`` installs ``effort: low`` and still thinks: agent frontmatter has
  no counterpart to the ``MAX_THINKING_TOKENS=0`` a pipeline phase at ``off``
  is spawned with.
- ``fallbackModel`` takes the backups of the tier ``models.session`` names
  (``models.session: standard`` → ``models.backups.standard``), and of the
  standard tier under ``auto``, whose ``opusplan`` builds on it. A concrete
  session model or none has no backups to follow. Claude Code switches to a
  fallback for the current turn only, on overload and unavailable-model errors
  — not on a rate limit or quota, which is what the pipeline's own failover
  adds. It takes model ids, at most `CLAUDE_FALLBACK_MAX` of them, and refuses
  one equal to the session model, so a backup that is not a Claude model, repeats
  the session model or another entry, or falls past the cap is dropped and
  reported. The sync owns the key outright, as it does the env block: Claude
  Code has no command that writes it, so a hand edit is overwritten.
- A tier naming a provider the Claude CLI cannot be pointed at, or a bare id
  that is not a Claude model, has no Claude model, and is reported rather than
  written: the CLI runs Claude models only.

Pi:

- ``defaultModel``, ``defaultProvider`` and ``defaultThinkingLevel`` take
  ``models.session``; each is left out when the session does not name it, so
  Pi keeps the value it has.
- ``enabledModels`` lists every tier, then a named session, as ``/model``
  offers them; ``modelThinkingLevels`` carries each one's level, including a
  family default when the reference named none (`agent.models.with_default_level`).
  Both are keyed ``provider/id`` where the reference names a provider and by the bare
  id where it does not: Pi's sync qualifies a bare id with the
  ``defaultProvider`` the settings end up with, which only the live file knows.
  Every tier's backups follow the session, so Pi's sync checks them for typos too and
  the router can fail over to one by provider and id.
  ``models.session: auto`` is the exception: ``workbench/auto`` is prepended
  because Pi uses ``scopedModels[0]`` when the saved default is not in that
  list — a project ``defaultProvider`` that cannot resolve ``auto`` would
  otherwise open on the deep tier.

``models.session: auto`` routes instead of naming one model. Claude Code takes
it as ``opusplan`` — the deep tier (its ``opus`` alias) while planning, the
standard tier (``sonnet``) otherwise. Pi takes it as the ``workbench/auto``
virtual model the ``model-router`` extension registers, which routes each
request to a tier and reads the tiers from ``config models``' ``tiers``. It
needs all three tiers set and each to name its provider, and so does every
backup: the router looks a model up by provider and id, and a bare id would be
qualified with ``workbench``, the virtual model's provider, on its way into ``enabledModels``.

Not: writing the settings files (``ai/claude/steps.sh``, ``ai/pi/steps.sh``),
the grammar a reference is written in (``agent.models``), routing a request
(``ai/pi/extensions/model-router``).
"""

# doc-group: pipeline

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

import agent.backend_claude
import config.workbench_config
import config.workbench_config_write
from agent.models import BadBackups, ModelRef, named_tier, parse_ref, resolve, tier_chain, with_default_level
from core.errors import OperatorError
from config.workbench_config import ModelsConfig
from core.phases import Tier

# Which Claude CLI alias each tier stands behind.
CLAUDE_TIER_ENV = {
    Tier.DEEP: "ANTHROPIC_DEFAULT_OPUS_MODEL",
    Tier.STANDARD: "ANTHROPIC_DEFAULT_SONNET_MODEL",
    Tier.LIGHT: "ANTHROPIC_DEFAULT_HAIKU_MODEL",
}
# Every env key the Claude view manages, including the one it no longer
# writes: `ANTHROPIC_MODEL` was the session model's name in the env block
# before `model` carried it, and a sync clears it so the two cannot disagree.
CLAUDE_MANAGED_ENV = (*CLAUDE_TIER_ENV.values(), "ANTHROPIC_MODEL")
# The model aliases the Claude CLI resolves itself.
CLAUDE_ALIASES = frozenset({"opus", "sonnet", "haiku", "opusplan", "default"})
# A Claude id as each platform spells it: `claude-…` (Anthropic, Vertex), a
# `<region>.anthropic.claude-…` Bedrock id, or a Bedrock ARN. Anchored so an id
# merely containing the word — a fine-tune named for it — is not taken for one.
_CLAUDE_ID = re.compile(r"^(claude-|([a-z]+\.)?anthropic\.claude-|arn:)")
# The session that routes per request rather than naming one model, and what
# each harness calls it: Claude Code's plan-then-build alias, and the virtual
# model ai/pi/extensions/model-router registers. ROUTER_PROVIDER and ROUTER_ID
# are spelled once more in that extension's route.ts, which tests hold equal.
AUTO_SESSION = "auto"
CLAUDE_AUTO_MODEL = "opusplan"
ROUTER_PROVIDER = "workbench"
ROUTER_ID = "auto"
# Claude Code's `fallbackModel` takes at most this many distinct entries.
CLAUDE_FALLBACK_MAX = 3
# The context-window suffix an alias or id may carry, as in `sonnet[1m]`.
_WINDOW_SUFFIX = re.compile(r"\[[^\]]*\]$")


@dataclass(frozen=True)
class ClaudeTier:
    """What an agent on one tier runs: the model id, and the ``--effort`` level or None."""

    model: str
    effort: str | None = None


@dataclass(frozen=True)
class ClaudeModels:
    """Claude Code's model settings: the env block's tier aliases, the session, and each tier."""

    env: dict[str, str] = field(default_factory=dict)
    model: str | None = None
    effort: str | None = None
    skipped: list[str] = field(default_factory=list)
    tiers: dict[Tier, ClaudeTier] = field(default_factory=dict)
    fallback: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PiModels:
    """Pi's model settings, each None or empty when nothing names it."""

    default_model: str | None = None
    default_provider: str | None = None
    default_thinking: str | None = None
    enabled: list[str] = field(default_factory=list)
    thinking_levels: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class HarnessModels:
    """What the model tiers say each harness's settings should hold, and each tier's reference.

    ``backups`` is each set tier's ``models.backups.<tier>`` as references,
    levels filled like the primaries'; informational here, as `tiers` is.
    """

    claude: ClaudeModels
    pi: PiModels
    tiers: dict[Tier, ModelRef] = field(default_factory=dict)
    backups: dict[Tier, list[ModelRef]] = field(default_factory=dict)


class AutoNeedsTiers(OperatorError):
    """``models.session: auto`` with a tier unset, or one naming no provider."""

    def __init__(self, missing: list[str]):
        super().__init__(
            "models.session: auto routes between all three tiers, and each must name its "
            f"provider — fix {', '.join(missing)} (e.g. models.deep: anthropic/claude-opus-5-5)"
        )


class AutoTakesNoLevel(OperatorError):
    """``models.session: auto:<level>`` — the router takes each tier's own level."""

    def __init__(self, value: str):
        super().__init__(
            f"models.session: {value} — auto takes no level; each tier carries its own "
            "(models.deep: anthropic/claude-opus-5-5:high), so write models.session: auto"
        )


def _claude_servable(ref: ModelRef) -> bool:
    """Whether the Claude CLI can run *ref*.

    A named provider answers it. A bare id has none to ask, so it has to look
    like a Claude model — a ``claude`` id on any platform, a Bedrock ARN, or one
    of the CLI's aliases — rather than be given to Claude Code because nothing
    said otherwise: a bare ``gemini-2.5-flash`` is a valid Pi tier.
    """
    if ref.provider is not None:
        return ref.provider in agent.backend_claude.SERVED_PROVIDERS
    bare = _WINDOW_SUFFIX.sub("", ref.id.lower())
    return bool(_CLAUDE_ID.match(bare)) or bare in CLAUDE_ALIASES


def is_claude_alias(ref: ModelRef) -> bool:
    """Whether *ref* is one of the Claude CLI's aliases rather than a model id.

    The CLI resolves an alias for ``--model`` and the ``model`` setting, but
    sends an ``ANTHROPIC_DEFAULT_*_MODEL`` value to the API as written, so an
    alias pinned there fails every request with "doesn't recognize the model".
    """
    return ref.provider is None and _WINDOW_SUFFIX.sub("", ref.id.lower()) in CLAUDE_ALIASES


def alias_tier_refusal(key: str, value: str) -> str | None:
    """Why ``config set`` must not write *value* to *key*, or None when it may.

    Only a tier key (``models.deep`` and its siblings) and a tier's backup list
    (``models.backups.deep``, every entry of it) are held to it: the session
    takes an alias because the CLI resolves it there. A write the sync would
    only report is refused where it is made, so the file never holds a tier
    that leaves its env var unset.
    """
    tier = key.removeprefix("models.")
    if tier != key and tier in {t.value for t in Tier}:
        return _alias_refusal(key, value, "claude-sonnet-5-5")
    backups = key.removeprefix("models.backups.")
    if backups == key or backups not in {t.value for t in Tier}:
        return None
    try:
        entries = config.workbench_config_write.coerce_value(key, value)
    except config.workbench_config.ConfigValueError:
        # A list the writer cannot read is the writer's to refuse, in its words.
        return None
    for entry in entries:
        if (why := _alias_refusal(key, entry, "'[claude-sonnet-5-5]'")):
            return why
    return None


def _alias_refusal(key: str, value: str, example: str) -> str | None:
    if not is_claude_alias(parse_ref(value)):
        return None
    return (
        f"{key} cannot be the Claude alias '{value}': Claude Code sends the tier's "
        "ANTHROPIC_DEFAULT_*_MODEL value to the API as written, so name a full "
        f"claude-… model id (e.g. {key} {example})"
    )


def _qualified(ref: ModelRef) -> str:
    return f"{ref.provider}/{ref.id}" if ref.provider else ref.id


def _claude(tiers: dict[Tier, ModelRef], session: ModelRef | None) -> ClaudeModels:
    env: dict[str, str] = {}
    skipped: list[str] = []
    claude_tiers: dict[Tier, ClaudeTier] = {}
    for tier, key in CLAUDE_TIER_ENV.items():
        ref = tiers.get(tier)
        if ref is None:
            continue
        if not _claude_servable(ref):
            skipped.append(f"models.{tier.value}: {ref.spec()} is not a Claude model, so {key} is left unset")
            continue
        # The tier keeps an alias as the model an agent runs by name, which the
        # CLI resolves; only the env pin needs an id.
        claude_tiers[tier] = ClaudeTier(model=ref.id, effort=agent.backend_claude.effort(ref.level))
        if is_claude_alias(ref):
            skipped.append(
                f"models.{tier.value}: {ref.id} is a Claude alias, which Claude Code sends to the API "
                f"as written, so {key} is left unset — name a full claude-… model id"
            )
            continue
        env[key] = ref.id
    model = effort = None
    if session is not None and _claude_servable(session):
        model = session.id
        effort = agent.backend_claude.effort(session.level)
    elif session is not None:
        skipped.append(f"models.session: {session.spec()} is not a Claude model, so Claude Code keeps its own")
    return ClaudeModels(env=env, model=model, effort=effort, skipped=skipped, tiers=claude_tiers)


def _with_fallback(claude: ClaudeModels, backups: list[ModelRef]) -> ClaudeModels:
    """*claude* with ``fallbackModel`` taken from *backups*, the session tier's, in order.

    Needs a session model for Claude Code to fall back from; entries are dropped
    and reported rather than written where Claude Code would refuse them.
    """
    if claude.model is None or not backups:
        return claude
    skipped = list(claude.skipped)
    fallback: list[str] = []
    session_models = {claude.model}
    if claude.model == CLAUDE_AUTO_MODEL and Tier.STANDARD in claude.tiers:
        session_models.add(claude.tiers[Tier.STANDARD].model)
    for ref in backups:
        if not _claude_servable(ref):
            skipped.append(f"models.backups: {replace(ref, level=None).spec()} is not a Claude model, so fallbackModel leaves it out")
        elif ref.id in session_models or ref.id in fallback:
            skipped.append(f"models.backups: {ref.id} repeats the session model or an earlier entry, so fallbackModel leaves it out")
        elif len(fallback) == CLAUDE_FALLBACK_MAX:
            skipped.append(
                f"models.backups: {ref.id} is past the {CLAUDE_FALLBACK_MAX} entries Claude Code's "
                "fallbackModel takes, so it is left out"
            )
        else:
            fallback.append(ref.id)
    return replace(claude, fallback=fallback, skipped=skipped)


def _session_backups(session_value: str | None, backups: dict[Tier, list[ModelRef]]) -> list[ModelRef]:
    """The backups ``fallbackModel`` follows: the session tier's, or the standard tier's under auto.

    ceiling: one fallbackModel chain per session — ``opusplan`` plans on the deep
    tier and builds on standard, and only standard's backups are followed.
    Upgrade trigger: plan-mode fallback quality matters.
    """
    if session_value == AUTO_SESSION:
        return backups.get(Tier.STANDARD, [])
    tier = named_tier(session_value)
    return backups.get(tier, []) if tier is not None else []


def _pi(
    tiers: dict[Tier, ModelRef], session: ModelRef | None, backups: dict[Tier, list[ModelRef]],
) -> PiModels:
    refs = [*tiers.values(), *([session] if session is not None else []), *(r for rs in backups.values() for r in rs)]
    enabled = list(dict.fromkeys(_qualified(ref) for ref in refs))
    levels = {_qualified(ref): ref.level for ref in refs if ref.level}
    if session is None:
        return PiModels(enabled=enabled, thinking_levels=levels)
    return PiModels(
        default_model=session.id, default_provider=session.provider,
        default_thinking=session.level, enabled=enabled, thinking_levels=levels,
    )


def _auto(tiers: dict[Tier, ModelRef], backups: dict[Tier, list[ModelRef]]) -> HarnessModels:
    """The routed session: ``opusplan`` on Claude Code, ``workbench/auto`` on Pi."""
    missing = [f"models.{tier.value}" for tier in Tier if tier not in tiers or not tiers[tier].provider]
    # The router looks a backup up by provider and id, as it does a tier.
    missing += [
        f"models.backups.{tier.value}[{i}]"
        for tier, refs in backups.items() for i, ref in enumerate(refs) if not ref.provider
    ]
    if missing:
        raise AutoNeedsTiers(missing)
    claude = _claude(tiers, None)
    # opusplan plans on the `opus` alias and builds on `sonnet`, which name the
    # deep and standard tiers only while both are Claude models. With either on
    # another provider it would plan or build on Claude Code's own default.
    planning_tiers = (CLAUDE_TIER_ENV[Tier.DEEP], CLAUDE_TIER_ENV[Tier.STANDARD])
    if all(key in claude.env for key in planning_tiers):
        claude = replace(claude, model=CLAUDE_AUTO_MODEL)
    else:
        claude = replace(claude, skipped=[*claude.skipped, (
            "models.session: auto needs Claude models on the deep and standard tiers for "
            f"Claude Code's {CLAUDE_AUTO_MODEL}, so Claude Code keeps its own model"
        )])
    pi = _pi(tiers, None, backups)
    return HarnessModels(
        claude=claude,
        pi=replace(pi, default_model=ROUTER_ID, default_provider=ROUTER_PROVIDER,
                   enabled=[f"{ROUTER_PROVIDER}/{ROUTER_ID}", *pi.enabled]),
        tiers=tiers,
    )


def _tier_backups(tier: Tier, models: ModelsConfig) -> list[ModelRef]:
    try:
        return [with_default_level(ref) for ref in tier_chain(tier, models)[1:]]
    except BadBackups:
        return []


def harness_models(models: ModelsConfig) -> HarnessModels:
    """Each harness's model settings, from *models*.

    Raises `agent.models.UnsetTier` when ``models.session`` names a tier that is
    unset, as any other layer naming one does, `AutoNeedsTiers` when it is
    ``auto`` without all three tiers naming a provider, and `AutoTakesNoLevel`
    for ``auto`` with a level.
    """
    tiers = {
        tier: with_default_level(ref)
        for tier in Tier
        if (ref := resolve(getattr(models, tier.value), models, where=f"models.{tier.value}"))
    }
    backups = {tier: _tier_backups(tier, models) for tier in tiers}
    if models.session == AUTO_SESSION:
        auto = _auto(tiers, backups)
        claude = _with_fallback(auto.claude, _session_backups(models.session, backups))
        return replace(auto, claude=claude, backups=backups)
    if (models.session or "").partition(":")[0] == AUTO_SESSION:
        raise AutoTakesNoLevel(models.session)
    session = resolve(models.session, models, where="models.session")
    if session is not None:
        session = with_default_level(session)
    claude = _with_fallback(_claude(tiers, session), _session_backups(models.session, backups))
    return HarnessModels(claude=claude, pi=_pi(tiers, session, backups), tiers=tiers, backups=backups)
