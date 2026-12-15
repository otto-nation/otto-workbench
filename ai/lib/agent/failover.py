"""Provider-error failover: which failures move a run to a backup, and the loop that does it.

A tier's backups (``models.backups.<tier>``, resolved onto a phase as
`agent.models.ModelTarget` entries) serve a call only after the model before
them fails with a *provider-side* error: quota, overload or capacity, a 5xx, or
a model the provider does not serve. This module is the one owner of that
distinction (`classify`) and of the loop that acts on it (`run_chain`).

**Triggers** (the reason says which): ``QUOTA`` — a 429, ``Quota exceeded``,
``TPM quota exhausted``, ``RESOURCE_EXHAUSTED``, ``Too many requests``, and
Claude's ``api_retry`` with ``error_status: 429``; ``PROVIDER_ERROR`` — 529 and
``overloaded``, text-only capacity or degradation notices, a 5xx
(500, 502, 503, 504, 520, 524, 525, 529), ``Internal error during token
generation``, a 404 or ``model_not_found``, and a refusal before spawn because
the catalogue does not serve the model (`RefusalKind.MODEL_NOT_SERVED`).

**Never a trigger** — checked first, so a 400 or 403 whose text mentions a model
cannot read as ``not found``: a user abort, 401/403 and anything about
credentials or permission, 400 / ``INVALID_ARGUMENT`` and ``prompt is too
long`` (a second model would reject the same prompt), timeouts, stalls and
socket drops, ``max_turns`` / ``max_budget`` / ``no_write_tool``, and a local
setup refusal (`RefusalKind.LOCAL_CONFIG`: no pi, no model configured).

The classifier reads what the backend reported for *that attempt* — never a
session log that carries earlier attempts, where one attempt's 429 would
replay the whole chain after a different failure on the next.

Not: which backups a phase has (`agent.phases.resolve_backups`), how an attempt
is spawned and recorded (`agent.backend`).
"""

# doc-group: backend

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Protocol, TypeVar

import core.log
import core.trail
from agent.models import ModelRef, ModelTarget, PhaseChains

TRAIL_ACTION = "model_failover"

_T = TypeVar("_T", ModelRef, ModelTarget)


class RefusalKind(Enum):
    """Why a backend refused a run before spawning it."""

    # The catalogue the run would spawn against does not list the model.
    MODEL_NOT_SERVED = "model_not_served"
    # No pi could be chosen, or a provider was named with no model: this
    # machine's setup, which a second model cannot cure.
    LOCAL_CONFIG = "local_config"


class Reason(Enum):
    """What a failed attempt was, as failover reads it."""

    QUOTA = "quota"
    PROVIDER_ERROR = "provider_error"
    NON_TRIGGER = "non_trigger"


@dataclass(frozen=True)
class InvocationOutcome:
    """How one agent or fix attempt ended: its exit code and, when it failed, why.

    ``error`` is the backend's own account of that attempt (Pi's run failure,
    Claude's result envelope, its stderr) and None when it reported none.
    ``refusal_kind`` is set only for a run refused before it spawned.
    """

    exit_code: int
    error: str | None = None
    refusal_kind: RefusalKind | None = None


@dataclass(frozen=True)
class PromptOutcome:
    """How one stateless prompt ended: the reply, exit code, usage and failure."""

    text: str
    exit_code: int
    usage: object | None = None
    error: str | None = None
    refusal_kind: RefusalKind | None = None


class _Outcome(Protocol):
    exit_code: int
    error: str | None
    refusal_kind: RefusalKind | None


@dataclass(frozen=True)
class FailoverResult:
    """What a chain of attempts ended on, and which model's attempt that was.

    ``served_*`` name the last attempt made — the model that served the call
    when it succeeded, and the last one that failed when none did. ``attempts``
    counts the attempts made. ``final_is_quota`` is whether that last attempt's
    own failure was quota, which is the only evidence `agent.invoke.run_agent`
    backs off on.
    """

    exit_code: int
    text: str = ""
    served_model: str | None = None
    served_provider: str | None = None
    served_thinking: str | None = None
    attempts: int = 1
    final_is_quota: bool = False


def _status(codes: str) -> str:
    """*codes* as an HTTP status in a status context, not as any bare number.

    Written in the syntax Python and JavaScript share (``^`` where Python has its own
    start-of-string escape), because the Pi router compiles these same sources (`marker_sources`).
    """
    return (
        rf"^\s*(?:{codes})\b"
        rf"|\bHTTP(?:/[\d.]+)?\s+(?:{codes})\b"
        rf"|\b(?:API error|status|error|code)\W{{0,4}}(?:{codes})\b"
        rf"|\((?:{codes})\)"
        rf"|\"code\"\s*:\s*(?:{codes})\b"
        rf"|\b(?:{codes}) status code\b"
    )


# Checked in this order: a message that is both (a 403 naming a model that was
# "not found" in a fallback list) is the non-trigger. Transport and timeout
# texts are non-triggers by default, after the provider's own status codes.
_NON_TRIGGER = re.compile(
    r"\baborted\b|" + _status("40[013]") + r"|permission denied|authentication|invalid_api_key"
    r"|provider is not configured|no credentials|invalid_argument|prompt is too long"
    r"|max_turns|max_budget|no_write_tool|PiUnresolvable|ModelNotConfigured",
    re.IGNORECASE,
)
_QUOTA = re.compile(
    _status("429") + r"|rate[_ ]limit|quota exceeded|quota exhausted|resource_exhausted|too many requests",
    re.IGNORECASE,
)
_PROVIDER_ERROR = re.compile(
    _status("500|502|503|504|520|524|525|529") + r"|overloaded(?:_error)?"
    r"|at capacity|availability is currently degraded|service temporarily unavailable"
    r"|internal error during token generation|ModelNotServed"
    r"|" + _status("404") + r"|not_found_error|model_not_found|model not found|is not available on",
    re.IGNORECASE,
)


def marker_sources() -> dict[str, str]:
    """The three classifier patterns as source text, for the Pi router to compile.

    Case-insensitive, no other flag. The router classifies a Pi error message
    with the same patterns in the same order as `classify`
    (``non_trigger``, then ``quota``, then ``provider_error``), so the two
    cannot read one message differently; a test holds them to one table.
    """
    return {
        "non_trigger": _NON_TRIGGER.pattern,
        "quota": _QUOTA.pattern,
        "provider_error": _PROVIDER_ERROR.pattern,
    }


def classify(error: str | None, refusal_kind: RefusalKind | None = None) -> Reason:
    """The `Reason` an attempt failed for, from the error it reported.

    No error text is a non-trigger: an unexplained failure is not evidence the
    provider is at fault, and failing over on it would spend a second model on a
    bug in the first call.
    """
    if refusal_kind is RefusalKind.MODEL_NOT_SERVED:
        return Reason.PROVIDER_ERROR
    if refusal_kind is RefusalKind.LOCAL_CONFIG or not error:
        return Reason.NON_TRIGGER
    if _NON_TRIGGER.search(error):
        return Reason.NON_TRIGGER
    if _QUOTA.search(error):
        return Reason.QUOTA
    if _PROVIDER_ERROR.search(error):
        return Reason.PROVIDER_ERROR
    return Reason.NON_TRIGGER


def reason_of(outcome: _Outcome) -> Reason:
    """`classify` an attempt's outcome; a success is never a trigger."""
    if outcome.exit_code == 0:
        return Reason.NON_TRIGGER
    return classify(outcome.error, outcome.refusal_kind)


def label_of(target: ModelTarget) -> str:
    """``provider/model`` as a person reads it; the backend's default when it names neither."""
    name = target.model or "the provider default"
    return f"{target.provider}/{name}" if target.provider else name


def servable(
    backups: Sequence[_T], only_provider: str | None,
) -> tuple[list[_T], list[_T]]:
    """*backups* split into those the backend can run and those it cannot.

    A backup is a `ModelTarget` or a `ModelRef`: anything with a ``provider``.
    *only_provider* is the one provider a backend that takes no ``--provider``
    serves (the Claude CLI, `agent.backend_claude.ledger_provider`), or None for
    a backend that serves any. A backup naming another would run its id on the
    wrong catalogue, the rule `agent.backend_claude.unservable` already applies to
    a primary.
    """
    if only_provider is None:
        return list(backups), []
    kept = [b for b in backups if b.provider in (None, only_provider)]
    return kept, [b for b in backups if b not in kept]


@dataclass(frozen=True)
class ChainRun:
    """The last attempt of a chain: its outcome, the target it ran, and how many ran."""

    outcome: _Outcome
    target: ModelTarget
    attempts: int
    reason: Reason

    def result(self, text: str = "") -> FailoverResult:
        return FailoverResult(
            exit_code=self.outcome.exit_code, text=text,
            served_model=self.target.model or None, served_provider=self.target.provider,
            served_thinking=self.target.thinking, attempts=self.attempts,
            final_is_quota=self.reason is Reason.QUOTA,
        )


def run_chain(
    primary: ModelTarget,
    backups: Sequence[ModelTarget],
    attempt: Callable[[ModelTarget], _Outcome],
    *,
    label: str,
    phase: str | None = None,
    throttle=None,
    only_provider: str | None = None,
) -> ChainRun:
    """Try *primary*, then each backup in order, while the failure is the provider's.

    *attempt* runs one call against a target and returns its outcome; the caller
    owns what an attempt writes and records. The chain stops at the first
    success or the first failure that is not a trigger, and otherwise at the
    last candidate, whose failure is returned unchanged.

    With a *throttle*, each candidate waits out its own provider's backoff, and
    a quota failure is reported against that provider so parallel agents back
    off too. The last candidate's quota is left unreported: the caller owns the
    single post-chain backoff (`agent.invoke.run_agent`), and reporting it here
    would count one 429 twice.
    """
    runnable, skipped = servable(backups, only_provider)
    for target in skipped:
        core.log.warn(
            f"{label}: skipping backup {label_of(target)} — this backend serves only {only_provider}")
    candidates = [primary, *runnable]
    for n, target in enumerate(candidates, 1):
        if throttle:
            throttle.wait_if_needed(target.provider)
        outcome = attempt(target)
        reason = reason_of(outcome)
        last = n == len(candidates)
        if reason is Reason.NON_TRIGGER or last:
            return ChainRun(outcome, target, n, reason)
        if reason is Reason.QUOTA and throttle:
            throttle.report_exhausted(target.model or "the provider default", target.provider)
        _announce(label, phase, n, target, candidates[n], reason)
    raise AssertionError("unreachable: the last candidate always returns")


def _announce(
    label: str, phase: str | None, attempt: int, failed: ModelTarget, nxt: ModelTarget, reason: Reason,
) -> None:
    core.log.warn(
        f"{label}: {label_of(failed)} failed ({reason.value}) — failing over to {label_of(nxt)}")
    if not core.trail.inherited_root():
        return
    core.trail.record_event(
        core.trail.script_name(), TRAIL_ACTION,
        detail=f"{label_of(failed)} -> {label_of(nxt)}: {reason.value}",
        data={
            "from_model": failed.model, "from_provider": failed.provider,
            "to_model": nxt.model, "to_provider": nxt.provider,
            "reason": reason.value, "phase": phase, "attempt": attempt,
        },
    )


# ── Preflight over chains ────────────────────────────────────────────────────


def settle_preflight(
    chains: PhaseChains, failures: Mapping[ModelRef, str], trail,
    abort: Callable[[object, str], None],
) -> bool:
    """Whether every phase has at least one servable model in its chain.

    *failures* maps each reference a backend cannot serve to why, as that
    backend's own check worded it. A phase whose whole chain failed aborts the
    run, naming each failure once with every phase it stopped; a phase whose
    primary failed while a backup covers it, or whose backup alone failed, warns
    and goes on — the run can still start, and the chain is what runs.
    """
    stopped: dict[ModelRef, list[str]] = {}
    for phase, chain in chains.items():
        failed = [ref for ref in chain if ref in failures]
        if failed and len(failed) == len(chain):
            _note_stopped(stopped, phase, failed)
        elif failed:
            _warn_covered(trail, phase, chain, failures)
    for ref, phases in sorted(stopped.items(), key=lambda item: item[0].spec()):
        abort(trail, f"{failures[ref]} Phases: {', '.join(phases)}.")
    return not stopped


def _note_stopped(stopped: dict[ModelRef, list[str]], phase, failed: Sequence[ModelRef]) -> None:
    for ref in failed:
        stopped.setdefault(ref, []).append(str(phase))


def _warn_covered(trail, phase, chain: Sequence[ModelRef], failures: Mapping[ModelRef, str]) -> None:
    """Warn for each failed member of *chain*, which still has a servable one."""
    covering = next(ref for ref in chain if ref not in failures)
    for ref in (r for r in chain if r in failures):
        if ref is chain[0]:
            message = f"{phase}: primary {ref.spec()} is unavailable ({failures[ref]}); {covering.spec()} covers it"
        else:
            message = f"{phase}: backup {ref.spec()} is unavailable ({failures[ref]}) and will be skipped"
        core.log.warn(message)
        trail.warn("model_preflight", message)
