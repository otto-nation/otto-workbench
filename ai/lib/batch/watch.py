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


@dataclass(frozen=True)
class TickResult:
    skipped: str | None
    submitted: tuple[Need, ...]
    notified: tuple[Hold, ...]
    sessions: tuple[str, ...]


@dataclass
class WatchState:
    paged: set[tuple[str, str]]


def live_label(key: str, step: str) -> str:
    """Same string submit_ready uses: f'pr batch · {step} · {key}'."""
    return f"pr batch · {step} · {key}"


def tick(
    *,
    load_needs: Callable[[], tuple[Need, ...]],
    live_labels: Callable[[], frozenset[str]],
    submit: Callable[[tuple[Need, ...]], SubmitTick],
    holds: Callable[[], tuple[Hold, ...]],
    notify: Callable[[Hold], None],
    ensure_session: Callable[[Hold], str | None],
    state: WatchState,
) -> TickResult:
    """Submit needs that are not already live.

    If load_needs raises TickSkip, return skipped=kind and do not submit or ping.
    Filter needs whose live_label is in live_labels before submit.
    If submit.busy, do not ping (whole tick skip after whatever submit returned).
    Otherwise page each new hold once; drop paged entries whose finding is gone.
    """
    try:
        needs = load_needs()
    except TickSkip as err:
        return TickResult(skipped=err.kind, submitted=(), notified=(), sessions=())

    live = live_labels()
    ready = tuple(need for need in needs if live_label(need.key, need.step) not in live)
    outcome = submit(ready)
    if outcome.busy:
        return TickResult(
            skipped="busy",
            submitted=outcome.submitted,
            notified=(),
            sessions=(),
        )
    current = {(h.key, h.finding) for h in holds()}
    # Drop paged entries whose finding is gone so a later recurrence pings.
    state.paged &= current
    notified: list[Hold] = []
    sessions: list[str] = []
    for h in holds():
        ident = (h.key, h.finding)
        if ident in state.paged:
            continue
        notify(h)
        sid = ensure_session(h)
        state.paged.add(ident)
        notified.append(h)
        if sid is not None:
            sessions.append(sid)
    return TickResult(
        skipped=None,
        submitted=outcome.submitted,
        notified=tuple(notified),
        sessions=tuple(sessions),
    )
