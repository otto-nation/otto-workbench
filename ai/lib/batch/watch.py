"""One tick of `pr batch watch`: submit ready needs, skip live jobs and busy/github."""

# doc-group: batch

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Need:
    key: str
    step: str


@dataclass(frozen=True)
class Hold:
    key: str
    finding: str
    worktree: str


class TickSkip(Exception):
    """Raised by load_needs to skip the tick. kind is ``busy`` or ``github``."""

    def __init__(self, kind: str):
        super().__init__(kind)
        self.kind = kind


@dataclass(frozen=True)
class SubmitTick:
    submitted: tuple[Need, ...]
    busy: bool
    failed: bool = False


@dataclass(frozen=True)
class TickResult:
    skipped: str | None
    submitted: tuple[Need, ...]
    notified: tuple[Hold, ...]
    failed: bool = False


@dataclass
class WatchState:
    paged: set[tuple[str, str]]


def live_label(key: str, step: str) -> str:
    """Same string submit_ready uses: f'pr batch · {step} · {key}'."""
    return f"pr batch · {step} · {key}"


def _live_pr_keys(labels: frozenset[str]) -> frozenset[str]:
    keys: set[str] = set()
    for label in labels:
        parts = label.split(" · ", 2)
        if len(parts) == 3 and parts[0] == "pr batch":
            keys.add(parts[2])
    return frozenset(keys)


def _held_steps(holds: tuple[Hold, ...]) -> frozenset[tuple[str, str]]:
    return frozenset((h.key, h.finding.rsplit(":", 1)[-1]) for h in holds)


def tick(
    *,
    load_needs: Callable[[], tuple[Need, ...]],
    live_labels: Callable[[], frozenset[str]],
    submit: Callable[[tuple[Need, ...]], SubmitTick],
    holds: Callable[[], tuple[Hold, ...]],
    notify: Callable[[Hold], bool],
    state: WatchState,
) -> TickResult:
    """Submit needs that are not already live or held.

    If load_needs or live_labels raises TickSkip, return skipped=kind and do
    not submit or ping. Skip every need whose PR already has a live label, and
    every (PR, step) whose saved findings already include that step. If
    submit.busy, do not ping. Otherwise page each new hold once when notify
    returns True; drop paged entries whose finding is gone.
    """
    try:
        live = live_labels()
    except TickSkip as err:
        return TickResult(skipped=err.kind, submitted=(), notified=())

    try:
        needs = load_needs()
    except TickSkip as err:
        return TickResult(skipped=err.kind, submitted=(), notified=())
    current_holds = holds()
    live_prs = _live_pr_keys(live)
    held = _held_steps(current_holds)
    ready = tuple(
        need for need in needs
        if need.key not in live_prs and (need.key, need.step) not in held
    )
    outcome = submit(ready)
    if outcome.busy:
        return TickResult(
            skipped="busy",
            submitted=outcome.submitted,
            notified=(),
            failed=outcome.failed,
        )
    current = {(h.key, h.finding) for h in current_holds}
    # Drop paged entries whose finding is gone so a later recurrence pings.
    state.paged &= current
    notified: list[Hold] = []
    for h in current_holds:
        ident = (h.key, h.finding)
        if ident in state.paged:
            continue
        if not notify(h):
            continue
        state.paged.add(ident)
        notified.append(h)
    return TickResult(
        skipped=None,
        submitted=outcome.submitted,
        notified=tuple(notified),
        failed=outcome.failed,
    )
