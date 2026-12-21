"""In-process ticket hold: admit a nested class without running a command.

`hold_ticket` is what a compute boundary (commit, push, verify) uses when the
work stays in this process. It waits for a slot, yields a `HeldTicket` whose
`env` and `wrap_argv` the caller merges into child subprocesses, and records
the caller's exit status. A parent that already covers the class
(`nested_bypasses`) yields a no-op hold: no ledger row, identity wrap.

`HOLD_WAIT_S` matches `DEFAULT_WAIT_S` (one hour) so a nested heavy hold
waiting behind slow pre-push hooks does not drop its FIFO place at fifteen
minutes while outer `pr` runs already wait unbounded.
"""

# doc-group: queue

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import core.log
import otto_queue.ledger
import otto_queue.slots
import otto_queue.ticket
from otto_queue.model import (
    ENTRY_CLASS_ENV, ENTRY_ENV, PRIORITY_NORMAL, EntryClass, nested_bypasses)
from otto_queue.ticket import TicketOutcome, TicketRequest

HOLD_WAIT_S = otto_queue.ticket.DEFAULT_WAIT_S


class HoldUnavailable(RuntimeError):
    """A slot could not be obtained within the wait bound, or the wait was interrupted."""

    def __init__(self, outcome: TicketOutcome, detail: str = "") -> None:
        super().__init__(detail or outcome.value)
        self.outcome = outcome
        self.detail = detail


class HeldTicket:
    """One admitted hold. `wrap_argv` increments a per-hold unit sequence."""

    def __init__(self, entry_id: int | None, env: dict[str, str], *,
                 entry_class: EntryClass | None = None) -> None:
        self.entry_id = entry_id
        self.env = env
        self._entry_class = entry_class
        self._seq = 1
        self._exit_status: int | None = None

    def wrap_argv(self, argv: list[str]) -> list[str]:
        if self.entry_id is None or self._entry_class is None:
            return list(argv)
        seq = self._seq
        self._seq += 1
        return otto_queue.ticket.wrap_heavy_argv(
            argv, entry_class=self._entry_class, entry_id=self.entry_id, seq=seq)

    def record(self, exit_status: int) -> None:
        self._exit_status = exit_status


def _wait_admitted(ledger: otto_queue.ledger.Ledger, entry_id: int,
                   request: TicketRequest, policy: otto_queue.slots.Policy,
                   wait_s: float) -> otto_queue.ticket._Wait:
    try:
        wait = otto_queue.ticket.wait_for_slot(
            ledger, entry_id, request, policy, otto_queue.ticket.POLL_S, core.log.info)
    except BaseException as exc:
        otto_queue.ticket.record_crash(ledger, entry_id, exc)
        raise
    if wait.end is otto_queue.ticket._WaitEnd.TIMED_OUT:
        otto_queue.ticket._record_status(ledger, entry_id, os.EX_TEMPFAIL)
        raise HoldUnavailable(
            TicketOutcome.TIMED_OUT,
            f"entry {entry_id} found no room in {wait_s:g}s")
    if wait.end is otto_queue.ticket._WaitEnd.STUCK:
        otto_queue.ticket._record_status(ledger, entry_id, 1)
        raise HoldUnavailable(TicketOutcome.STUCK, "stuck")
    if wait.end is otto_queue.ticket._WaitEnd.CANCELLED:
        raise HoldUnavailable(TicketOutcome.CANCELLED, "cancelled")
    return wait


def _ledger_unavailable(exc: otto_queue.ledger.LedgerError) -> HoldUnavailable:
    """Map a ledger failure to a hold refusal; never to a no-op hold.

    A busy ledger is a wait that ran out (`TIMED_OUT`). Any other ledger error
    carries `UNQUEUED`, the outcome `run_ticket` names it with, but here it
    refuses the hold: yielding an ungated hold instead would be a fail-open.
    """
    outcome = (TicketOutcome.TIMED_OUT if isinstance(exc, otto_queue.ledger.LedgerBusy)
               else TicketOutcome.UNQUEUED)
    return HoldUnavailable(outcome, f"queue ledger unavailable: {exc}")


def _mark_running(ledger: otto_queue.ledger.Ledger, entry_id: int) -> None:
    """Mark the admitted entry running; the caller's finally frees slot and lease."""
    try:
        running = ledger.mark_running(entry_id, os.getpid())
    except otto_queue.ledger.LedgerError as exc:
        raise _ledger_unavailable(exc) from exc
    if not running:
        raise HoldUnavailable(TicketOutcome.CANCELLED, "cancelled")


def _finish_hold(ledger: otto_queue.ledger.Ledger, entry_id: int,
                 held: HeldTicket, *, failed: bool) -> None:
    if held._exit_status is None:
        held._exit_status = 1 if failed else 0
    otto_queue.ticket._record_status(ledger, entry_id, held._exit_status)


@contextmanager
def hold_ticket(entry_class: EntryClass, *, label: str, cwd: str | Path,
                policy: otto_queue.slots.Policy, root: Path | None = None,
                wait_s: float = HOLD_WAIT_S,
                priority: int = PRIORITY_NORMAL) -> Iterator[HeldTicket]:
    """Admit *entry_class* in this process and yield a hold for the body's duration."""
    if nested_bypasses(entry_class, os.environ):
        yield HeldTicket(None, {})
        return
    request = TicketRequest(argv=(), cwd=os.fspath(cwd), entry_class=entry_class,
                            wait_s=wait_s, label=label, priority=priority)
    try:
        ledger = otto_queue.ledger.Ledger.open(root)
        res = ledger.resolve(request.entry(), force=False, pid=os.getpid())
    except otto_queue.ledger.LedgerError as exc:
        raise _ledger_unavailable(exc) from exc
    entry_id = res.entry.id
    wait: otto_queue.ticket._Wait | None = None
    try:
        wait = _wait_admitted(ledger, entry_id, request, policy, wait_s)
        _mark_running(ledger, entry_id)
        held = HeldTicket(entry_id, {
            ENTRY_ENV: str(entry_id),
            ENTRY_CLASS_ENV: entry_class.value,
        }, entry_class=entry_class)
        failed = True
        try:
            yield held
            failed = False
        finally:
            _finish_hold(ledger, entry_id, held, failed=failed)
    finally:
        otto_queue.ticket._release_slot(None if wait is None else wait.slot)
        res.lease.release()
