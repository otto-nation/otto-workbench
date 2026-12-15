"""What a model setting names: a provider, a model id, and a thinking level.

Every layer that names a model — ``--model``, ``WORKBENCH_AI_*_MODEL``,
``agent.phases.<p>.model`` and ``models.<tier>`` — is written in one grammar,
``[provider/]id[:level]`` or a tier name, and read here. It is Pi's own
``--model`` grammar. A value is parsed once and everything downstream takes the
parts it needs: the review budget wants the id, Pi wants the provider as
``--provider``, the thinking resolver wants the level.

Two separators, each read so that a real id cannot be misread:

- ``provider/`` is split at the *first* slash, and only when what precedes it
  is shaped like a provider id — letters, digits, ``.``, ``_`` and ``-``. A
  later slash is the id's: OpenRouter ids carry their own
  (``openrouter/anthropic/claude-x``). A first segment holding a ``:`` is no
  provider, so a Bedrock ARN (``arn:aws:bedrock:…:inference-profile/abc``) is a
  bare id. The cost: an id whose first segment *is* provider-shaped always
  names its provider, even the default one — ``anthropic/claude-x`` is
  provider ``anthropic``.
- ``:level`` is a suffix only when it is one of ``Thinking``'s values. Bedrock
  ids end ``:0`` and some local ones ``:latest``; those stay part of the id.

A tier name takes a level too: ``deep:high`` is the deep tier's model at high.

**Backups.** ``models.backups.<tier>`` lists the models a tier falls back to, in
order, when its primary fails with a provider-side error (`agent.failover`);
`tier_chain` is the primary followed by them. A chain follows the *tier*: a
value that names a tier (``--model deep``, ``agent.phases.scout.model: deep``)
and the phase's own tier layer carry it, while a concrete model carries none. A
level written on the tier name (``deep:low``) applies to the whole chain.
Writing a backup equal to the same file's primary, a tier name, or a repeated
``provider/id`` is refused; a backup equal to the winning primary — a repo
overriding only ``models.deep`` — is dropped on read, and ``models.backups.<tier>:
[]`` drops the inherited list. Standard and deep backups are held to the review
floor with their primaries (`agent.phases`).

Not: which layer wins (``agent.phases``), what a backend does with the parts.
"""

# doc-group: pipeline

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum, auto
from typing import TypeAlias

from config.workbench_config import ModelsConfig
from core.errors import OperatorError
from core.phases import Phase, Thinking, Tier

_LEVELS = frozenset(level.value for level in Thinking)
_TIERS = frozenset(tier.value for tier in Tier)
# What a provider id looks like, so a first segment that is not one — an ARN's,
# which carries colons — stays part of the id.
_PROVIDER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


@dataclass(frozen=True)
class ModelRef:
    """One model setting, parsed. ``provider`` and ``level`` are None when unwritten."""

    id: str
    provider: str | None = None
    level: str | None = None

    def spec(self) -> str:
        """The reference written back out — ``[provider/]id[:level]``, as `parse_ref` reads it."""
        provider = f"{self.provider}/" if self.provider else ""
        level = f":{self.level}" if self.level else ""
        return f"{provider}{self.id}{level}"


# What a preflight is handed: each model reference a run would use, with the
# phases that request it. Keyed by reference rather than id because an id is a
# name in one provider's catalogue.
PhaseModels: TypeAlias = Mapping[ModelRef, Sequence[Phase]]
# What a preflight is handed instead, once a phase can fail over: each phase's
# ordered chain, primary first, so a phase passes when any member is servable.
PhaseChains: TypeAlias = Mapping[Phase, Sequence[ModelRef]]


@dataclass(frozen=True)
class ModelTarget:
    """One model a run may spawn: its id, provider and the thinking level it runs at."""

    model: str
    provider: str | None
    thinking: str | None


class ModelLayer(Enum):
    """Which layer of the model chain supplied a phase's model, highest first.

    A reference carries a provider and a level as well as an id, and each part
    ranks where the layer that wrote it ranks; `agent.phases.phase_settings`
    states the thinking chain those levels join.
    """

    EXPLICIT = auto()
    PHASE_ENV = auto()
    GLOBAL_ENV = auto()
    PHASE_CONFIG = auto()
    TIER = auto()


@dataclass(frozen=True)
class ResolvedModel:
    """A phase's model reference, the layer that supplied it, and the setting it was read from.

    ``key`` is that setting as a reader would edit it: ``--model``, an env var
    name, ``agent.phases.<phase>.model``, or ``models.<tier>`` for the tier
    layer. ``tier`` is the tier a value borrowed by name (``synthesis: {model:
    deep}``), and None when the value named a model itself — including the tier
    layer, whose ``key`` already names it.

    ``backups`` is the rest of that tier's chain (`tier_chain`), populated for
    the tier layer and for a value that borrowed a tier by name; a concrete
    model has none. ``chain_level`` is the level written on the tier name
    itself (``deep:low``), which every member of the chain runs at.
    """

    ref: ModelRef
    layer: ModelLayer
    key: str | None = None
    tier: Tier | None = None
    backups: tuple[ModelRef, ...] = ()
    chain_level: str | None = None


class UnsetTier(OperatorError):
    """A layer names a tier by name, and ``models.<tier>`` does not set it."""

    def __init__(self, value: str, where: str):
        super().__init__(
            f"{where} names the {value} tier, but models.{value} is not set — "
            f"set models.{value} or name a model instead"
        )


class BadBackups(OperatorError):
    """``models.backups.<tier>`` names something a chain cannot use."""


def _split_level(value: str) -> ModelRef:
    """*value* with a trailing ``:level`` split off: the rest as ``id``, unparsed."""
    head, sep, tail = value.rpartition(":")
    return ModelRef(id=head, level=tail) if sep and tail in _LEVELS else ModelRef(id=value)


def parse_ref(value: str) -> ModelRef:
    """``[provider/]id[:level]`` as a `ModelRef`. A tier name is not a ref; see `resolve`."""
    split = _split_level(value)
    provider, sep, model_id = split.id.partition("/")
    if sep and _PROVIDER_ID.fullmatch(provider):
        return ModelRef(id=model_id, provider=provider, level=split.level)
    return split


def unversioned_id(model_id: str) -> str:
    """*model_id* without its ``@version`` suffix: ``claude-haiku-4-5@20251001`` -> ``claude-haiku-4-5``.

    For lookups keyed by model family — Vertex quota and the review budget's
    window table. Never for a spawn or a catalogue check: a provider that lists
    only the dated id refuses the undated one.
    """
    return model_id.partition("@")[0]


def default_thinking(ref: ModelRef) -> str | None:
    """The thinking level this model runs at when the reference names none.

    A written ``:level`` always wins (`with_default_level`). Unknown ids stay
    unset so `agent.thinking` and the phase spec still answer. Review phases
    do not read this table: their spec and ``agent.thinking`` stay the budget.
    """
    model_id = _claude_family_id(unversioned_id(ref.id).lower())
    # Grok cannot disable reasoning. xAI's API default is high; xhigh is the
    # quality-max effort for hard one-shot problems, not the all-day driver.
    if model_id.startswith("grok-"):
        return Thinking.HIGH.value
    # Carbon's catalogue maps low/medium/high only. Deep and planning work
    # uses that top mapped level rather than leaving thinking to the session.
    if model_id == "gemini-4-carbon":
        return Thinking.HIGH.value
    # Neon is the Pi deep/judgement pin. high is the driver; xhigh is
    # quality-max, the same split as Grok vs xhigh.
    if model_id == "gemini-4-neon":
        return Thinking.HIGH.value
    # Opus 5.5 and Sonnet 5.5 always think (off/minimal are unmapped). high is
    # the driver; xhigh and max are quality-max, the same split as Grok vs xhigh.
    if _id_is(model_id, "claude-opus-5-5") or _id_is(model_id, "claude-sonnet-5-5"):
        return Thinking.HIGH.value
    # Haiku is the light tier: compaction summaries, titles, cheap follow-ups.
    # Low keeps those calls from paying for a deliberation budget they do not use.
    if model_id.startswith("claude-haiku-"):
        return Thinking.LOW.value
    return None


def _claude_family_id(model_id: str) -> str:
    """Bedrock-shaped ``[region.]anthropic.claude-…`` as the ``claude-…`` segment."""
    marker = "anthropic."
    i = model_id.find(marker)
    if i != -1 and model_id[i + len(marker):].startswith("claude-"):
        return model_id[i + len(marker):]
    return model_id


def _id_is(model_id: str, family: str) -> bool:
    """Whether *model_id* is *family*, *family@version*, or *family-…* (Bedrock -v1)."""
    if not model_id.startswith(family):
        return False
    rest = model_id[len(family):]
    return not rest or rest[:1] in "@-"


def with_default_level(ref: ModelRef) -> ModelRef:
    """*ref* with `default_thinking` filled in when it named no level."""
    if ref.level is not None:
        return ref
    level = default_thinking(ref)
    return replace(ref, level=level) if level else ref


def tier_ref(tier: Tier, models: ModelsConfig) -> ModelRef | None:
    """The model ``models.<tier>`` names, or None when the tier is unset."""
    value = getattr(models, tier.value)
    return parse_ref(value) if value else None


def _identity(ref: ModelRef) -> tuple[str | None, str]:
    """What a backend serves: the provider and id, not the level run on them."""
    return ref.provider, ref.id


def parse_backups(
    tier: Tier, values: Sequence[str], *, primary: str | None = None, key: str | None = None,
) -> tuple[ModelRef, ...]:
    """*values* — one tier's ``models.backups.<tier>`` — as references, in order.

    Raises `BadBackups`, naming ``models.backups.<tier>[i]``, for an empty
    entry, a tier name (a backup is a model, and a chain never nests), or a
    ``(provider, id)`` an earlier entry already named. *primary* is the raw
    ``models.<tier>`` the list will sit beside: an entry equal to it is refused
    too, which is the write-time rule; `tier_chain` instead drops it, because
    a repo overriding only the primary must not fail on the machine's list.
    """
    key = key or f"models.backups.{tier.value}"
    refs: list[ModelRef] = []
    seen = {_identity(parse_ref(primary))} if primary else set()
    for i, value in enumerate(values):
        where = f"{key}[{i}]"
        if not value.strip():
            raise BadBackups(f"{where} is empty — name a [provider/]model[:level]")
        if named_tier(value) is not None:
            raise BadBackups(f"{where} cannot be the tier name '{value}': a backup is a model")
        ref = parse_ref(value.strip())
        if _identity(ref) in seen:
            raise BadBackups(f"{where} repeats {replace(ref, level=None).spec()}")
        seen.add(_identity(ref))
        refs.append(ref)
    return tuple(refs)


def tier_chain(tier: Tier, models: ModelsConfig) -> tuple[ModelRef, ...]:
    """``models.<tier>`` then its backups, in the order a run tries them; empty when the primary is unset.

    A backup naming the primary is dropped without a word. Scopes merge key by
    key, so a repo that sets only ``models.deep`` to a model the machine lists
    as a backup would otherwise chain a model to itself; the write path refuses
    that same entry in a single scope (`parse_backups`). A repo wanting none of
    the inherited backups sets ``models.backups.<tier>: []``.
    """
    primary = tier_ref(tier, models)
    if primary is None:
        return ()
    backups = parse_backups(tier, getattr(models.backups, tier.value))
    return (primary, *(ref for ref in backups if _identity(ref) != _identity(primary)))


def named_tier(value: str | None) -> Tier | None:
    """The tier *value* names — ``deep``, ``deep:high`` — or None when it names a model or nothing."""
    if not value:
        return None
    split = _split_level(value)
    return Tier(split.id) if split.id in _TIERS else None


def resolve(value: str | None, models: ModelsConfig, *, where: str = "a model setting") -> ModelRef | None:
    """A layer's value as a `ModelRef`: a tier name read through *models*, else parsed.

    None for an empty value — that layer names nothing, and the next one
    answers. A tier name is never read as a model id: ``deep`` is reserved, which
    is what lets a setting borrow another tier's model without spelling it out.
    A level on a tier name replaces the one its model carries. One naming a
    tier that is unset raises `UnsetTier`, naming *where* it was written: asking for a tier is asking for that model, and silently running
    the next layer's instead is a different choice than the one made.
    """
    if not value:
        return None
    tier = named_tier(value)
    if tier is None:
        return parse_ref(value)
    ref = tier_ref(tier, models)
    if ref is None:
        raise UnsetTier(tier.value, where)
    level = _split_level(value).level
    return replace(ref, level=level) if level else ref


def resolve_layer(
    value: str | None, models: ModelsConfig, layer: ModelLayer, *, where: str,
) -> ResolvedModel | None:
    """*value*, read by `resolve`, as a `ResolvedModel` of *layer*; None for an empty value.

    A value that names a tier carries that tier's backups and any level written
    on the name, so the chain follows the tier wherever it is borrowed.
    """
    ref = resolve(value, models, where=where)
    if ref is None:
        return None
    tier = named_tier(value)
    if tier is None:
        return ResolvedModel(ref, layer, key=where)
    return ResolvedModel(
        ref, layer, key=where, tier=tier,
        backups=tier_chain(tier, models)[1:], chain_level=_split_level(value).level,
    )
