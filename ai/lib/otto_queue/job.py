"""The process that runs one job: `otto-queue job-exec ID --slot-fd N`, started by the worker.

The worker admits the job and starts this process holding the admitted slot:
the descriptor is inherited, so the slot stays held exactly as long as this
process lives, whether or not the worker does. Here the job's lease is taken,
then the row moves to `running`, so only one copy of this process ever runs a
job — a second, started by a worker that restarted, finds the lease held or the
row no longer `queued` and leaves. The command runs in its own session with
stdin empty and its output appended to `queue/logs/<id>.log`. `otto-queue
cancel` sends SIGTERM to this process, which forwards it to the command's group.

When the command exits, this process records the result itself, so a worker
that died meanwhile loses nothing:

| Exit | Recorded |
|---|---|
| 75, before the job has run `MAX_JOB_ATTEMPTS` times | `queued` again, `not_before` = now + `retry_delay(attempts)`, the 75 kept as `exit_status` |
| 75 on the last attempt | `tempfail` |
| anything else | the state `state_for_exit` gives; a cancelled entry stays `cancelled` |

A runner killed while its command runs takes the command with it
(`die_with_parent`, Linux), and the row is re-queued: the job runs again, once.

ceiling: that covers the command itself, not what it started, and not macOS,
where a killed runner leaves its command running untracked. An uncaught SIGTERM
outside the relay window (after mark_running before forwarding_signals, or
after run_child before _record) re-queues the row and the job may run again.
Upgrade trigger: if a job is seen running twice, or a descendant outlives its
runner, signal the command's whole group from a reaper that finds the orphan.

A waiter with no worker (`otto_queue.ticket.adopt_job`) runs a job through
`run_leased(foreground=True)`, holding a slot it was admitted to itself. Its command
stays in the waiter's group with the terminal and does not die with it.
"""

# doc-group: queue

from __future__ import annotations

import contextlib
import os
import shlex
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import core.log
import core.signal_relay
import otto_queue.lease
import otto_queue.ledger
import otto_queue.paths
from otto_queue.model import ENTRY_CLASS_ENV, ENTRY_ENV, MAX_JOB_ATTEMPTS, Entry, EntryState, retry_delay


class JobOutcome(StrEnum):
    NOT_CLAIMED = "not_claimed"
    RETRY = "retry"
    FINISHED = "finished"


@dataclass(frozen=True)
class JobResult:
    """How the run ended, the command's status, and the state recorded for it."""

    outcome: JobOutcome
    exit_status: int = 0
    state: EntryState | None = None


def run_job(entry_id: int, slot_fd: int | None, *, root: Path | None = None,
            clock: Callable[[], float] = time.time) -> JobResult:
    """Run queued job *entry_id*, holding the slot on *slot_fd*; see the module docstring."""
    if slot_fd is not None:
        try:
            os.fstat(slot_fd)
        except OSError:
            core.log.warn(
                f"otto-queue: job {entry_id} was handed no slot descriptor (fd {slot_fd}): "
                "admission is not holding its slot")
    try:
        return run_leased(otto_queue.ledger.Ledger.open(root), entry_id, clock)
    finally:
        _close(slot_fd)


def _close(fd: int | None) -> None:
    if fd is None:
        return
    with contextlib.suppress(OSError):
        os.close(fd)


def run_leased(ledger: otto_queue.ledger.Ledger, entry_id: int,
               clock: Callable[[], float], *, foreground: bool = False) -> JobResult:
    """Take *entry_id*'s lease, move it to running and run it; NOT_CLAIMED when another runner has it.

    *foreground* keeps the command in this process's group (a waiter running a
    job), so the terminal's Ctrl-C and hangup reach it as they would an unqueued run.
    """
    try:
        lease = otto_queue.lease.take(ledger.root, entry_id)
    except otto_queue.lease.LeaseHeld:
        return JobResult(JobOutcome.NOT_CLAIMED)
    try:
        return _run_claimed(ledger, entry_id, clock, foreground)
    finally:
        lease.release()


def _run_claimed(ledger: otto_queue.ledger.Ledger, entry_id: int,
                 clock: Callable[[], float], foreground: bool) -> JobResult:
    log = otto_queue.paths.log_path(ledger.root, entry_id)
    if not ledger.mark_running(entry_id, os.getpid(), log_path=str(log)):
        return JobResult(JobOutcome.NOT_CLAIMED)
    entry = ledger.get(entry_id)
    try:
        code = _execute(entry, log, foreground=foreground)
    except BaseException:
        # Terminal before the lease is released, or the reaper re-queues it.
        with contextlib.suppress(BaseException):
            ledger.fail(entry_id)
        raise
    try:
        return _record(ledger, entry, code, clock)
    except BaseException:
        with contextlib.suppress(BaseException):
            ledger.fail(entry_id)
        raise


def job_env(entry: Entry) -> dict[str, str]:
    """The environment *entry*'s command runs with.

    An empty `env_allow` inherits this process's whole environment. A non-empty
    one is an allow-list: only the named variables that are set here pass, plus
    the queue's own `ENTRY_ENV` and `ENTRY_CLASS_ENV`. `PATH` is not implied, so
    a list that omits it leaves the command to Python's default search path.
    """
    if entry.env_allow:
        env = {name: os.environ[name] for name in entry.env_allow if name in os.environ}
    else:
        env = dict(os.environ)
    env[ENTRY_ENV] = str(entry.id)
    env[ENTRY_CLASS_ENV] = entry.entry_class.value
    return env


def _execute(entry: Entry, log: Path, *, foreground: bool = False) -> int:
    log.parent.mkdir(parents=True, exist_ok=True)
    env = job_env(entry)
    with open(log, "ab") as out:
        out.write(f"otto-queue: entry {entry.id}, attempt {entry.attempts}: {shlex.join(entry.argv)}\n".encode())
        out.flush()
        code = core.signal_relay.run_child(list(entry.argv), env=env, cwd=entry.cwd,
                                           origin="otto-queue", output=out, foreground=foreground,
                                           die_with_parent=not foreground)
        out.write(f"otto-queue: exit {code}\n".encode())
    return code


def _record(ledger: otto_queue.ledger.Ledger, entry: Entry, code: int,
            clock: Callable[[], float]) -> JobResult:
    if code == os.EX_TEMPFAIL and entry.attempts < MAX_JOB_ATTEMPTS:
        if ledger.requeue(entry.id, code, clock() + retry_delay(entry.attempts)):
            return JobResult(JobOutcome.RETRY, code, EntryState.QUEUED)
    return JobResult(JobOutcome.FINISHED, code, ledger.finish(entry.id, code))
