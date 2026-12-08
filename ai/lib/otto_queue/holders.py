"""Who holds a class's slots, for how long, and whether they are making progress.

A waiter used to see only "all slots taken". `holders` names each running entry
of the class and how long it has held its slot (`phrase`), and `Holder.stuck`
marks one whose process tree has used no CPU and started or ended no process for
`queue.stuck_holder_minutes`. `otto-queue cancel --stuck` stops those on request;
nothing cancels one by itself.

Progress needs memory, so each look at a holder is recorded in
`queue/progress/<id>.json`: the tree's CPU seconds and pids, and when either last
changed. Whoever looks (a waiter, `status`, `cancel --stuck`) reads the record,
compares and rewrites it, so several waiters share one history.

ceiling: idleness is counted from the first look that recorded a holder, not from
when it went quiet, and a holder nobody looks at is never flagged. Upgrade
trigger: if a holder is seen stuck for much longer than the threshold before any
look, have the worker poll running holders on its own tick.
"""

# doc-group: queue

from __future__ import annotations

import shlex
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import core.serde
import core.timeouts
import otto_queue.ledger
import otto_queue.paths
import otto_queue.wait_report
from config.workbench_config import QueueConfig
from otto_queue.model import Entry, EntryClass, EntryState

# The wait kinds a holder explains: the slots are full, or an older waiter is
# ahead of this one and the slots are full under it.
HOLDER_KINDS = (otto_queue.wait_report.WaitKind.SLOTS, otto_queue.wait_report.WaitKind.BEHIND)

# Holders named in one message; the rest are counted.
NAMED_MAX = 3

# Longest command shown for a holder.
TITLE_MAX = 60


@dataclass(frozen=True)
class TreeSample:
    """CPU seconds used by a process and all its descendants, and who they are."""

    cpu_s: float
    pids: frozenset[int]


@dataclass(frozen=True)
class Progress:
    """The last sample of a holder's tree and when it last differed from the one before."""

    cpu_s: float
    pids: tuple[int, ...]
    changed_at: float


@dataclass(frozen=True)
class Holder:
    """A running entry, how long it has held its slot, and how long it has made no progress.

    *idle_s* is None when its process tree could not be read, which is never stuck.
    """

    entry: Entry
    held_s: float
    idle_s: float | None
    stuck: bool


def _cpu_seconds(text: str) -> float:
    """`ps` cputime, `[[dd-]hh:]mm:ss[.ff]`, as seconds; 0 when it does not parse."""
    days, _, rest = text.rpartition("-")
    try:
        seconds = 0.0
        for part in rest.split(":"):
            seconds = seconds * 60 + float(part)
        return seconds + (int(days) * 86400 if days else 0)
    except ValueError:
        return 0.0


def process_table() -> dict[int, tuple[int, float]]:
    """Every process as `pid -> (ppid, cpu seconds)`; empty when `ps` cannot be read."""
    try:
        out = subprocess.run(["ps", "-axo", "pid=,ppid=,cputime="], capture_output=True,
                             text=True, timeout=core.timeouts.LOCAL, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    table: dict[int, tuple[int, float]] = {}
    for line in out.splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[0].isdigit() and fields[1].isdigit():
            table[int(fields[0])] = (int(fields[1]), _cpu_seconds(fields[2]))
    return table


def sample_tree(root_pid: int, table: dict[int, tuple[int, float]] | None = None) -> TreeSample | None:
    """*root_pid* and its descendants from *table* (this machine's, by default); None when it is not there."""
    table = process_table() if table is None else table
    if root_pid not in table:
        return None
    children: dict[int, list[int]] = {}
    for pid, (ppid, _cpu) in table.items():
        children.setdefault(ppid, []).append(pid)
    seen: set[int] = set()
    pending = [root_pid]
    while pending:
        pid = pending.pop()
        if pid not in seen:
            seen.add(pid)
            pending.extend(children.get(pid, ()))
    return TreeSample(sum(table[p][1] for p in seen), frozenset(seen))


def idle_seconds(root: Path, entry: Entry, now: float, sample: TreeSample | None) -> float | None:
    """Seconds *entry*'s tree has made no progress, recording this look; None when it cannot be read."""
    if sample is None:
        return None
    path = otto_queue.paths.progress_path(root, entry.id)
    previous = core.serde.load_file(Progress, path)
    pids = tuple(sorted(sample.pids))
    moved = previous is None or sample.cpu_s > previous.cpu_s or pids != previous.pids
    changed_at = now if moved else previous.changed_at
    core.serde.write_json(path, core.serde.to_dict(Progress(sample.cpu_s, pids, changed_at)))
    return now - changed_at


def stuck_threshold_s(policy: object) -> float:
    """Seconds without progress that make a holder stuck: *policy*'s `queue.stuck_holder_minutes`, else the config default."""
    queue = getattr(policy, "queue", None)
    minutes = getattr(queue, "stuck_holder_minutes", None) or QueueConfig().stuck_holder_minutes
    return minutes * 60.0


def holders(ledger: otto_queue.ledger.Ledger, entry_class: EntryClass | None, *, now: float | None = None,
            threshold_s: float, sampler: Callable[[int], TreeSample | None] = sample_tree,
            observe: bool = True) -> list[Holder]:
    """The running entries of *entry_class* (every class when None), oldest first.

    With *observe* each is sampled and its progress recorded; without it `idle_s`
    is None and nothing is stuck, so naming holders costs only a ledger read.
    """
    now = time.time() if now is None else now
    running = [e for e in ledger.entries(recent=0)
               if e.state is EntryState.RUNNING and (entry_class is None or e.entry_class is entry_class)]
    running.sort(key=lambda e: (e.started_at or e.created_at, e.id))
    result = []
    for entry in running:
        idle = None
        if observe and entry.pid is not None:
            idle = idle_seconds(ledger.root, entry, now, sampler(entry.pid))
        held = now - (entry.started_at or entry.created_at)
        result.append(Holder(entry, held, idle, idle is not None and idle >= threshold_s))
    return result


def _title(entry: Entry) -> str:
    text = entry.label if entry.label else shlex.join(entry.argv)
    return text if len(text) <= TITLE_MAX else text[:TITLE_MAX - 1] + "…"


def phrase(found: list[Holder]) -> str | None:
    """`held by #12 pr push for 1h 2m; #13 ...` for a waiter's message; None with no holder."""
    if not found:
        return None
    named = [f"#{h.entry.id} `{_title(h.entry)}` for {otto_queue.wait_report.format_duration(h.held_s)}"
             for h in found[:NAMED_MAX]]
    more = len(found) - NAMED_MAX
    return "held by " + "; ".join(named) + (f"; and {more} more" if more > 0 else "")


def idle_note(holder: Holder) -> str:
    """`stuck: no CPU or child progress for 40m`, for a row of `status`."""
    return f"stuck: no CPU or child progress for {otto_queue.wait_report.format_duration(holder.idle_s or 0)}"


def stuck_note(holder: Holder) -> str:
    """One line saying which holder is stuck, why, and how to free its slot."""
    entry = holder.entry
    fmt = otto_queue.wait_report.format_duration
    return (f"stuck holder #{entry.id} `{_title(entry)}` has held its slot {fmt(holder.held_s)} "
            f"with no CPU or child progress for {fmt(holder.idle_s or 0)}; "
            f"`otto-queue cancel {entry.id}` frees it")


class HolderWatch:
    """What a waiting entry says about the holders of its class: the phrase, and each stuck holder once."""

    def __init__(self, ledger: otto_queue.ledger.Ledger, entry_class: EntryClass, threshold_s: float,
                 notify: Callable[[str], None],
                 sampler: Callable[[int], TreeSample | None] = sample_tree) -> None:
        self._sampler = sampler
        self._ledger = ledger
        self._class = entry_class
        self._threshold_s = threshold_s
        self._notify = notify
        self._said: set[int] = set()

    def phrase(self) -> str | None:
        """Who holds the slots, or None when the ledger cannot say right now."""
        try:
            return phrase(holders(self._ledger, self._class, threshold_s=self._threshold_s, observe=False))
        except otto_queue.ledger.LedgerError:
            return None

    def check(self) -> None:
        """Say so, once, about each holder that has made no progress for the threshold."""
        try:
            found = holders(self._ledger, self._class, threshold_s=self._threshold_s, sampler=self._sampler)
        except otto_queue.ledger.LedgerError:
            return
        for holder in found:
            if holder.stuck and holder.entry.id not in self._said:
                self._said.add(holder.entry.id)
                self._notify(f"otto-queue: {stuck_note(holder)}")
