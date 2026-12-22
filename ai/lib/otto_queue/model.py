"""The queue's vocabulary: what an entry is, which class it runs in, and the states it moves through.

Every value here is persisted in the ledger, so the enums' string values are
stable. A machine mid-sync runs old and new code against one file, so a value
is added, never renamed or removed — the rule the schema follows too.
A `label` is display-only: `status` shows it in place of the command; it is
never used to match entries. `subject` (`owner/repo#N`), `action` (the `pr`
subcommand) and `terminal` (the herdr pane) are optional facts about the work;
they are never used to match entries either.

| State | Meaning |
|---|---|
| `queued` | accepted; waiting for a slot (ticket), or for the worker or its retry time (job) |
| `running` | admitted and started; its lease is held |
| `done` | exited 0 |
| `failed` | exited non-zero, could not start, or its holder died (no exit status) |
| `cancelled` | stopped by `otto-queue cancel`, or Ctrl-C while waiting |
| `tempfail` | exited 75 (EX_TEMPFAIL), or never got a slot: its resource was busy, which is not a failure |
"""

# doc-group: queue

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum


class EntryKind(StrEnum):
    """A ticket runs in its caller's process; a job is run by the worker."""

    TICKET = "ticket"
    JOB = "job"


class EntryClass(StrEnum):
    """Heavy entries serialize compute/RAM hogs; agent entries bound LLM loops; light entries are short reads."""

    HEAVY = "heavy"
    AGENT = "agent"
    LIGHT = "light"


class Priority(StrEnum):
    """Named queue priorities within a class."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"


# Queue priority within a class: higher runs first; ties break by oldest id.
# Each PRIORITY_HIGH step (+10) grants a PRIORITY_AGING_S head start over
# normal priority, so short commits go ahead of fresh pushes while any entry
# waiting past PRIORITY_AGING_S promotes ahead of fresh work and never starves.
PRIORITY_LOW = -10
PRIORITY_NORMAL = 0
PRIORITY_HIGH = 10
PRIORITY_AGING_S = 600.0
PRIORITY_STEP_S = PRIORITY_AGING_S / PRIORITY_HIGH

PRIORITY_VALUES = {
    Priority.LOW: PRIORITY_LOW,
    Priority.NORMAL: PRIORITY_NORMAL,
    Priority.HIGH: PRIORITY_HIGH,
}


# Read by `cli.queue_gate` (and set by `pr batch`); `run_ticket` does not. Here rather than in
# `ticket` so a caller that only names them does not import the whole ticket machinery.
LABEL_ENV = "OTTO_QUEUE_LABEL"
WAIT_ENV = "OTTO_QUEUE_WAIT_S"
SUBJECT_ENV = "OTTO_QUEUE_SUBJECT"
ACTION_ENV = "OTTO_QUEUE_ACTION"
# The entry id a running command sees; `ticket` re-exports it.
ENTRY_ENV = "OTTO_QUEUE_ENTRY"
ENTRY_CLASS_ENV = "OTTO_QUEUE_CLASS"
# A parent hands a child an already-held lease: the entry id and the inherited
# fd. `cli.queue_gate` pops both before any re-exec so grandchildren never see them.
ADOPT_ENV = "OTTO_QUEUE_ADOPT"
LEASE_FD_ENV = "OTTO_QUEUE_LEASE_FD"

_CLASS_RANK = {
    EntryClass.LIGHT: 0,
    EntryClass.AGENT: 1,
    EntryClass.HEAVY: 2,
}


def nested_bypasses(requested: EntryClass, env: Mapping[str, str]) -> bool:
    """Whether an existing queue entry in *env* already covers *requested*.

    Strict partial order `light < agent < heavy`: an `agent` entry still
    queues for nested `heavy` work; a `heavy` entry bypasses every nested
    request. An `OTTO_QUEUE_ENTRY` with no `OTTO_QUEUE_CLASS` (from a
    pre-upgrade process during rolling sync) reads as `heavy` so it never
    deadlocks.
    """
    if not env.get(ENTRY_ENV):
        return False
    raw_class = env.get(ENTRY_CLASS_ENV, "").strip()
    if not raw_class:
        return True
    try:
        current = EntryClass(raw_class)
    except ValueError:
        return True
    return _CLASS_RANK[current] >= _CLASS_RANK[requested]


class EntryState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TEMPFAIL = "tempfail"

    @property
    def live(self) -> bool:
        """Still waiting or running."""
        return self in LIVE_STATES


LIVE_STATES = frozenset({EntryState.QUEUED, EntryState.RUNNING})


def state_for_exit(exit_status: int) -> EntryState:
    """The state an exit status records: 0 is done, 75 (EX_TEMPFAIL) tempfail, anything else failed."""
    if exit_status == 0:
        return EntryState.DONE
    if exit_status == os.EX_TEMPFAIL:
        return EntryState.TEMPFAIL
    return EntryState.FAILED


# A job that exits 75 runs again after RETRY_BASE_S, doubling per run up to
# RETRY_CAP_S, and ends `tempfail` once it has run MAX_JOB_ATTEMPTS times. An
# orphaned job is re-queued under the same cap, so a job whose runner dies every
# time ends `failed` rather than looping.
MAX_JOB_ATTEMPTS = 10
RETRY_BASE_S = 60.0
RETRY_CAP_S = 1800.0


def retry_delay(attempts: int) -> float:
    """Seconds before a job that has run *attempts* times and exited 75 may run again."""
    return min(RETRY_BASE_S * 2 ** max(0, attempts - 1), RETRY_CAP_S)


@dataclass(frozen=True)
class NewEntry:
    """A request to accept: what to run, where, and how to identify repeats of it."""

    argv: tuple[str, ...]
    cwd: str
    kind: EntryKind = EntryKind.TICKET
    entry_class: EntryClass = EntryClass.HEAVY
    idem_key: str | None = None
    env_allow: tuple[str, ...] = ()
    label: str | None = None
    subject: str | None = None
    action: str | None = None
    terminal: str | None = None
    priority: int = PRIORITY_NORMAL


@dataclass(frozen=True)
class Entry:
    """One ledger row."""

    id: int
    kind: EntryKind
    entry_class: EntryClass
    idem_key: str | None
    argv: tuple[str, ...]
    cwd: str
    env_allow: tuple[str, ...]
    state: EntryState
    attempts: int
    exit_status: int | None
    log_path: str | None
    result: str | None
    pid: int | None
    created_at: float
    started_at: float | None
    finished_at: float | None
    not_before: float | None = None
    label: str | None = None
    subject: str | None = None
    action: str | None = None
    terminal: str | None = None
    priority: int = PRIORITY_NORMAL
    queued_at: float | None = None

    @property
    def holds_lease(self) -> bool:
        """Whether a live process must hold this entry's lease: any running entry, and a waiting ticket."""
        return self.state is EntryState.RUNNING or (
            self.kind is EntryKind.TICKET and self.state is EntryState.QUEUED)
