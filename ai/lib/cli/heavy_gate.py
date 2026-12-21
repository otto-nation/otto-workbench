"""The Layer 9 factory behind `core.heavy_gate.hold`.

Installed lazily from `cli/__init__.py` so `import cli` does not pull
`otto_queue.hold`. `--no-queue` / `WORKBENCH_PR_NO_QUEUE=1` skip nested
holds only when this process is not already a queued job.
"""

# doc-group: cli

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from core.heavy_gate import GateUnavailable, HeavyHold, HeavyWork, NO_HOLD

_no_queue = False


def set_no_queue(enabled: bool) -> None:
    """Honor `--no-queue` for nested holds in this process."""
    global _no_queue
    _no_queue = enabled


def install() -> None:
    """Register `open_hold` as the process-wide factory."""
    import core.heavy_gate

    core.heavy_gate.install(open_hold)


@contextmanager
def open_hold(work: HeavyWork, *, cwd: str | Path, label: str,
              hooks: bool = True) -> Iterator[HeavyHold]:
    """Wait for a nested slot, or yield `NO_HOLD` when the work is exempt.

    The class is heavy except for `GENERATE`, which is agent. Both `PUSH` and
    `GENERATE` are held in every repo; every other work only in a repo listed
    in `queue.heavy_repos`.
    """
    if not hooks:
        yield NO_HOLD
        return
    from cli.queue_gate import NO_QUEUE_ENV
    from otto_queue.model import (
        ENTRY_ENV, PRIORITY_HIGH, PRIORITY_NORMAL, EntryClass)

    bypass = _no_queue or os.environ.get(NO_QUEUE_ENV) == "1"
    if bypass and not os.environ.get(ENTRY_ENV):
        yield NO_HOLD
        return
    import otto_queue.heavy_repos

    always_held = work in (HeavyWork.PUSH, HeavyWork.GENERATE)
    if not always_held and not otto_queue.heavy_repos.is_listed(cwd):
        yield NO_HOLD
        return
    import cli.otto_queue
    import otto_queue.hold

    entry_class = EntryClass.AGENT if work is HeavyWork.GENERATE else EntryClass.HEAVY
    priority = PRIORITY_HIGH if work is HeavyWork.COMMIT else PRIORITY_NORMAL
    try:
        with otto_queue.hold.hold_ticket(
            entry_class, label=label, cwd=cwd,
            policy=cli.otto_queue.machine_policy(),
            priority=priority,
        ) as ticket:
            yield ticket
    except otto_queue.hold.HoldUnavailable as exc:
        import otto_queue.ticket

        retryable = exc.outcome is otto_queue.ticket.TicketOutcome.TIMED_OUT
        raise GateUnavailable(str(exc), retryable=retryable) from exc
