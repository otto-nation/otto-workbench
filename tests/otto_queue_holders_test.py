"""Tests for otto_queue.holders: who holds a class's slots, for how long, and whether they are stuck."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import otto_queue.holders  # noqa: E402
import otto_queue.lease  # noqa: E402
import otto_queue.slots  # noqa: E402
import otto_queue.ticket  # noqa: E402
from config.workbench_config import QueueConfig  # noqa: E402
from otto_queue.holders import TreeSample  # noqa: E402
from otto_queue.ledger import Ledger  # noqa: E402
from otto_queue.model import EntryClass, EntryKind, NewEntry  # noqa: E402
from otto_queue.wait_report import WaitReporter  # noqa: E402
from otto_queue_support import Room  # noqa: E402

THRESHOLD_S = 1800.0
LEASES: list = []


@pytest.fixture(autouse=True)
def leases():
    """Leases held for the running rows a test makes: a row with none is reaped as an orphan."""
    yield LEASES
    while LEASES:
        LEASES.pop().release()


def _running(ledger, *, label="pr push", entry_class=EntryClass.HEAVY, pid=4242):
    new = NewEntry(argv=("sleep", "1000"), cwd="/", kind=EntryKind.JOB, entry_class=entry_class, label=label)
    entry_id = ledger.resolve(new, force=False, pid=None).entry.id
    LEASES.append(otto_queue.lease.take(ledger.root, entry_id))
    assert ledger.mark_running(entry_id, pid)
    return ledger.get(entry_id)


def _sample(cpu_s=1.0, pids=(4242,)):
    return TreeSample(cpu_s, frozenset(pids))


@pytest.mark.parametrize("text, seconds", [
    ("00:00:07", 7.0), ("01:02:03", 3723.0), ("2-00:00:01", 172801.0), ("05:30.50", 330.5), ("junk", 0.0)])
def test_cputime_parses_the_ps_forms(text, seconds):
    assert otto_queue.holders._cpu_seconds(text) == seconds


def test_a_tree_sums_the_root_and_its_descendants_only():
    table = {10: (1, 2.0), 11: (10, 3.0), 12: (11, 4.0), 99: (1, 50.0)}
    assert otto_queue.holders.sample_tree(10, table) == TreeSample(9.0, frozenset({10, 11, 12}))
    assert otto_queue.holders.sample_tree(555, table) is None


def test_idleness_counts_from_the_last_change_and_is_shared_across_looks():
    root = Ledger.open().root
    entry = _running(Ledger.open())
    assert otto_queue.holders.idle_seconds(root, entry, 1000.0, _sample()) == 0.0
    assert otto_queue.holders.idle_seconds(root, entry, 1600.0, _sample()) == 600.0
    # CPU used: progress.
    assert otto_queue.holders.idle_seconds(root, entry, 1700.0, _sample(cpu_s=2.0)) == 0.0
    # A child started: progress.
    assert otto_queue.holders.idle_seconds(root, entry, 1900.0, _sample(cpu_s=2.0)) == 200.0
    assert otto_queue.holders.idle_seconds(root, entry, 2000.0, _sample(cpu_s=2.0, pids=(4242, 4243))) == 0.0
    assert otto_queue.holders.idle_seconds(root, entry, 2100.0, None) is None


def test_a_holder_is_stuck_once_idle_for_the_threshold_and_not_before():
    ledger = Ledger.open()
    entry = _running(ledger)
    first = otto_queue.holders.holders(ledger, EntryClass.HEAVY, now=entry.started_at, threshold_s=THRESHOLD_S,
                            sampler=lambda _pid: _sample())
    assert [(h.entry.id, h.stuck) for h in first] == [(entry.id, False)]
    just_short = otto_queue.holders.holders(ledger, EntryClass.HEAVY, now=entry.started_at + THRESHOLD_S - 1,
                                 threshold_s=THRESHOLD_S, sampler=lambda _pid: _sample())
    at = otto_queue.holders.holders(ledger, EntryClass.HEAVY, now=entry.started_at + THRESHOLD_S,
                         threshold_s=THRESHOLD_S, sampler=lambda _pid: _sample())
    assert (just_short[0].stuck, at[0].stuck) == (False, True)
    assert at[0].held_s == THRESHOLD_S


def test_a_holder_whose_tree_cannot_be_read_is_never_stuck():
    ledger = Ledger.open()
    _running(ledger)
    found = otto_queue.holders.holders(ledger, EntryClass.HEAVY, now=1e12, threshold_s=THRESHOLD_S, sampler=lambda _pid: None)
    assert [(h.idle_s, h.stuck) for h in found] == [(None, False)]


def test_only_running_entries_of_the_class_are_holders():
    ledger = Ledger.open()
    mine = _running(ledger, entry_class=EntryClass.AGENT)
    _running(ledger, entry_class=EntryClass.HEAVY)
    ledger.resolve(NewEntry(argv=("true",), cwd="/", kind=EntryKind.JOB, entry_class=EntryClass.AGENT),
                   force=False, pid=None)
    found = otto_queue.holders.holders(ledger, EntryClass.AGENT, threshold_s=THRESHOLD_S, observe=False)
    assert [h.entry.id for h in found] == [mine.id]


def test_the_phrase_names_each_holder_and_how_long_it_has_held():
    ledger = Ledger.open()
    entry = _running(ledger, label="pr push")
    found = otto_queue.holders.holders(ledger, EntryClass.HEAVY, now=entry.started_at + 3723, threshold_s=THRESHOLD_S,
                            observe=False)
    assert otto_queue.holders.phrase(found) == f"held by #{entry.id} `pr push` for 1h 2m 3s"
    assert otto_queue.holders.phrase([]) is None


def test_the_phrase_counts_holders_past_the_named_limit():
    ledger = Ledger.open()
    for index in range(4):
        _running(ledger, label=f"job {index}")
    found = otto_queue.holders.holders(ledger, EntryClass.HEAVY, threshold_s=THRESHOLD_S, observe=False)
    assert otto_queue.holders.phrase(found).endswith("; and 1 more")


def test_the_threshold_is_the_policys_queue_setting_else_the_config_default():
    assert otto_queue.holders.stuck_threshold_s(object()) == 1800.0
    assert otto_queue.holders.stuck_threshold_s(SimpleNamespace(queue=QueueConfig(stuck_holder_minutes=5))) == 300.0
    assert QueueConfig().stuck_holder_minutes == 30


def test_a_zero_stuck_holder_setting_is_refused():
    with pytest.raises(ValueError, match="queue.stuck_holder_minutes must be 1 or more"):
        QueueConfig(stuck_holder_minutes=0)


def test_a_watch_names_a_stuck_holder_once():
    ledger = Ledger.open()
    entry = _running(ledger)
    lines = []
    watch = otto_queue.holders.HolderWatch(ledger, EntryClass.HEAVY, 0.0, lines.append, sampler=lambda _pid: _sample())
    watch.check()
    watch.check()
    assert len(lines) == 1
    assert f"stuck holder #{entry.id} `pr push`" in lines[0]
    assert f"`otto-queue cancel {entry.id}` frees it" in lines[0]


def test_the_reporter_shows_holders_beside_a_slots_wait_only():
    lines = []
    reporter = WaitReporter(7, "heavy", lines.append)
    reporter.waiting("all 1 heavy slots are taken", holders="held by #3 `pr push` for 5s")
    assert lines[0] == ("otto-queue: queued as entry 7 (heavy). "
                        "Waiting for room: all slots taken (held by #3 `pr push` for 5s).")
    other = []
    WaitReporter(8, "heavy", other.append).waiting("memory pressure 90%", holders="held by #3 `x` for 5s")
    assert other[0] == "otto-queue: queued as entry 8 (heavy). Waiting for room: memory."


def _hold_the_only_heavy_slot(ledger):
    holder = _running(ledger, pid=os.getpid())
    slot = otto_queue.slots.try_admit(ledger.root, Room(slots=1), EntryClass.HEAVY, host_room=False).slot
    assert slot is not None
    return holder, slot


def test_a_waiter_names_the_holder_and_calls_out_one_that_makes_no_progress(monkeypatch):
    monkeypatch.setattr(otto_queue.ticket, "REAP_EVERY_S", 0.0)
    ledger = Ledger.open()
    holder, slot = _hold_the_only_heavy_slot(ledger)
    idle = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        # Point the holder at a real idle process, so the tree is readable and shows no progress.
        from otto_queue_support import set_columns
        set_columns(ledger.root, holder.id, pid=idle.pid)
        waiter = ledger.resolve(NewEntry(argv=("true",), cwd="/", kind=EntryKind.TICKET), force=False,
                                pid=os.getpid()).entry
        policy = SimpleNamespace(queue=SimpleNamespace(stuck_holder_minutes=0.001), limit=lambda _c: 1,
                                 verdict=Room(slots=1).verdict)
        lines = []
        request = otto_queue.ticket.TicketRequest(argv=("true",), cwd="/", wait_s=1.5)
        wait = otto_queue.ticket.wait_for_slot(ledger, waiter.id, request, policy, 0.05, lines.append)
        text = "\n".join(lines)
        assert wait.end is otto_queue.ticket._WaitEnd.TIMED_OUT
        assert f"all slots taken (held by #{holder.id}" in text
        assert f"otto-queue: stuck holder #{holder.id} " in text
        assert text.count("stuck holder") == 1
    finally:
        idle.kill()
        idle.wait()
        slot.release()
