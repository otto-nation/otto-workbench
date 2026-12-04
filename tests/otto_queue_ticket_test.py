"""Tests for otto_queue.ticket: admission, idempotency, cancellation and the budget across processes.

`run_ticket` installs signal handlers while its command runs, so it is always
called on the main thread; timers on other threads stand in for a second process.
"""

import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import core.proc  # noqa: E402
import core.signal_relay  # noqa: E402
import core.timeouts  # noqa: E402
import otto_queue.paths  # noqa: E402
import otto_queue.ticket  # noqa: E402
import otto_queue.admission  # noqa: E402
import otto_queue.lease  # noqa: E402
import otto_queue.slots  # noqa: E402
import otto_queue.supervisor  # noqa: E402
from admission_support import BUSY, CFG  # noqa: E402
from otto_queue.ledger import Ledger  # noqa: E402
from otto_queue.model import LIVE_STATES, EntryClass, EntryKind, EntryState, NewEntry  # noqa: E402
from otto_queue.ticket import (  # noqa: E402
    TERMINAL_ENV, AdoptOutcome, TicketOutcome, TicketRequest, TicketResult, adopt_job)
from otto_queue_support import PEAK, Room, exit_argv, set_columns, touch_argv  # noqa: E402

PY = sys.executable


@pytest.fixture(autouse=True)
def _clear_terminal_env(monkeypatch):
    monkeypatch.delenv(TERMINAL_ENV, raising=False)

# One process per ticket, each admitting against a fixed limit of 2.
DRIVER = """
import os, sys
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import otto_queue.ticket

class Room:
    def limit(self, entry_class):
        return 2

    def verdict(self, entry_class, running, *, host_room=True):
        return SimpleNamespace(admit=True, reason="room")

request = otto_queue.ticket.TicketRequest(argv=tuple(sys.argv[2:]), cwd=os.getcwd())
result = otto_queue.ticket.run_ticket(request, Room(), poll_s=0.05, notify=lambda _m: None)
sys.exit(result.exit_status)
"""

def _run(argv, policy=None, messages=None, **kw):
    request = TicketRequest(argv=tuple(argv), cwd=os.getcwd(), **kw)
    sink = messages if messages is not None else []
    return otto_queue.ticket.run_ticket(request, policy or Room(), poll_s=0.05, notify=sink.append)


def test_a_ticket_runs_its_command_and_records_done(tmp_path):
    result = _run(touch_argv(tmp_path / "ran"))
    assert (result.exit_status, result.outcome) == (0, TicketOutcome.RAN)
    assert (tmp_path / "ran").exists()
    assert Ledger.open().get(result.entry_id).state is EntryState.DONE


@pytest.mark.parametrize("code,state", [(os.EX_TEMPFAIL, EntryState.TEMPFAIL), (3, EntryState.FAILED)])
def test_the_commands_status_is_returned_and_recorded(code, state):
    result = _run(exit_argv(code))
    assert (result.exit_status, result.outcome) == (code, TicketOutcome.RAN)
    entry = Ledger.open().get(result.entry_id)
    assert (entry.state, entry.exit_status) == (state, code)


def test_a_command_that_cannot_start_is_failed_with_127():
    result = _run(["/nonexistent/otto-queue-test"])
    assert result.exit_status == core.proc.MISSING_RETURNCODE
    assert Ledger.open().get(result.entry_id).state is EntryState.FAILED


def test_the_command_sees_its_entry_id(tmp_path):
    out = tmp_path / "id"
    result = _run((PY, "-c", f"import os; open({str(out)!r}, 'w').write(os.environ['OTTO_QUEUE_ENTRY'])"))
    assert out.read_text() == str(result.entry_id)


def test_a_done_key_returns_its_status_without_running(tmp_path):
    first = _run(touch_argv(tmp_path / "first"), idem_key="k")
    second = _run(touch_argv(tmp_path / "second"), idem_key="k")
    assert second == TicketResult(0, TicketOutcome.REUSED, first.entry_id)
    assert not (tmp_path / "second").exists()


def test_force_runs_even_when_the_key_is_done(tmp_path):
    _run(touch_argv(tmp_path / "first"), idem_key="k")
    forced = _run(touch_argv(tmp_path / "second"), idem_key="k", force=True)
    assert forced.outcome is TicketOutcome.RAN and (tmp_path / "second").exists()


def test_interrupt_in_mark_running_releases_the_slot(tmp_path, monkeypatch):
    def boom(_self, _entry_id, _pid):
        raise KeyboardInterrupt

    monkeypatch.setattr(Ledger, "mark_running", boom)
    result = _run(touch_argv(tmp_path / "ran"), policy=Room(slots=1))
    assert result.outcome is TicketOutcome.CANCELLED
    again = otto_queue.slots.try_admit(
        otto_queue.paths.queue_root(), Room(slots=1), EntryClass.HEAVY)
    assert again.admitted
    again.slot.release()


def test_joining_a_live_entry_times_out_without_cancelling_it(tmp_path):
    ledger = Ledger.open()
    held = ledger.resolve(NewEntry(argv=("x",), cwd="/", idem_key="k"), force=False, pid=os.getpid())
    ledger.mark_running(held.entry.id, os.getpid())
    result = _run(touch_argv(tmp_path / "ran"), idem_key="k", wait_s=0.3)
    assert result == TicketResult(os.EX_TEMPFAIL, TicketOutcome.TIMED_OUT, held.entry.id)
    assert ledger.get(held.entry.id).state is EntryState.RUNNING
    assert not (tmp_path / "ran").exists()
    held.lease.release()


def test_a_live_key_is_joined_and_its_status_returned(tmp_path):
    ledger = Ledger.open()
    held = ledger.resolve(NewEntry(argv=("x",), cwd="/", idem_key="k"), force=False, pid=os.getpid())
    ledger.mark_running(held.entry.id, os.getpid())
    threading.Timer(0.3, ledger.finish, (held.entry.id, 3)).start()
    result = _run(touch_argv(tmp_path / "ran"), idem_key="k")
    held.lease.release()
    assert result == TicketResult(3, TicketOutcome.JOINED, held.entry.id)
    assert not (tmp_path / "ran").exists()


def test_a_joined_entry_whose_holder_dies_is_run_here(tmp_path):
    ledger = Ledger.open()
    held = ledger.resolve(NewEntry(argv=("x",), cwd="/", idem_key="k"), force=False, pid=os.getpid())
    threading.Timer(0.3, held.lease.release).start()
    result = _run(touch_argv(tmp_path / "ran"), idem_key="k")
    assert result.outcome is TicketOutcome.RAN and result.entry_id != held.entry.id
    assert (tmp_path / "ran").exists()


def test_a_ticket_waits_behind_an_older_one_and_times_out_as_tempfail(tmp_path):
    ledger = Ledger.open()
    older = ledger.resolve(NewEntry(argv=("x",), cwd="/"), force=False, pid=os.getpid())
    messages = []
    result = _run(touch_argv(tmp_path / "ran"), messages=messages, wait_s=0.3)
    older.lease.release()
    assert (result.exit_status, result.outcome) == (os.EX_TEMPFAIL, TicketOutcome.TIMED_OUT)
    assert ledger.get(result.entry_id).state is EntryState.TEMPFAIL
    assert any("behind an older entry" in m for m in messages)
    assert not (tmp_path / "ran").exists()


def test_cancelling_a_waiting_ticket_ends_it_with_130(tmp_path):
    ledger = Ledger.open()

    def cancel_waiting():
        waiting = [e for e in ledger.entries() if e.state is EntryState.QUEUED]
        ledger.cancel(waiting[0].id)

    threading.Timer(0.3, cancel_waiting).start()
    result = _run(touch_argv(tmp_path / "ran"), policy=Room(admit=False), wait_s=10)
    assert (result.exit_status, result.outcome) == (core.proc.INTERRUPT_RETURNCODE, TicketOutcome.CANCELLED)
    assert ledger.get(result.entry_id).state is EntryState.CANCELLED
    assert not (tmp_path / "ran").exists()


def test_ctrl_c_while_waiting_cancels_the_entry(tmp_path):
    result = _run(touch_argv(tmp_path / "ran"), policy=Room(raises=KeyboardInterrupt()))
    assert result.outcome is TicketOutcome.CANCELLED
    assert Ledger.open().get(result.entry_id).state is EntryState.CANCELLED


def test_a_stop_signal_while_waiting_cancels_the_entry(tmp_path):
    with pytest.raises(SystemExit) as exc:
        _run(touch_argv(tmp_path / "ran"), policy=Room(raises=SystemExit(143)))
    assert exc.value.code == 143
    [entry] = Ledger.open().entries()
    assert (entry.state, entry.exit_status) == (EntryState.CANCELLED, 143)


def test_a_clean_exit_during_a_wait_records_130_not_0(tmp_path):
    with pytest.raises(SystemExit):
        _run(touch_argv(tmp_path / "ran"), policy=Room(raises=SystemExit(0)))
    [entry] = Ledger.open().entries()
    assert (entry.state, entry.exit_status) == (
        EntryState.CANCELLED, core.proc.INTERRUPT_RETURNCODE)


def test_a_ticket_inside_a_ticket_runs_directly(tmp_path, monkeypatch):
    monkeypatch.setenv(otto_queue.ticket.ENTRY_ENV, "41")
    result = _run(touch_argv(tmp_path / "ran"), policy=Room(admit=False), wait_s=10)
    assert result == TicketResult(0, TicketOutcome.NESTED)
    assert Ledger.open().entries() == []


def test_an_unopenable_ledger_runs_the_command_unqueued(tmp_path):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("")
    request = TicketRequest(argv=touch_argv(tmp_path / "ran"), cwd=os.getcwd())
    result = otto_queue.ticket.run_ticket(request, Room(), root=blocker / "queue", notify=list().append)
    assert result == TicketResult(0, TicketOutcome.UNQUEUED)
    assert (tmp_path / "ran").exists()


def test_a_busy_ledger_does_not_run_unqueued(tmp_path, monkeypatch):
    Ledger.open(tmp_path)
    holder = sqlite3.connect(str(otto_queue.paths.db_path(tmp_path)), isolation_level=None, timeout=0)
    try:
        holder.execute("BEGIN EXCLUSIVE")
        monkeypatch.setattr(core.timeouts, "LOCAL", 0.2)
        request = TicketRequest(argv=touch_argv(tmp_path / "ran"), cwd=os.getcwd())
        result = otto_queue.ticket.run_ticket(request, Room(), root=tmp_path, notify=list().append)
        assert result.exit_status == os.EX_TEMPFAIL
        assert not (tmp_path / "ran").exists()
    finally:
        holder.close()


def test_interrupt_while_running_records_exit_130(tmp_path, monkeypatch):
    def boom(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(core.signal_relay, "run_child", boom)
    result = _run(touch_argv(tmp_path / "ran"))
    assert result.exit_status == core.proc.INTERRUPT_RETURNCODE
    assert result.outcome is TicketOutcome.CANCELLED
    entry = Ledger.open().get(result.entry_id)
    assert (entry.state, entry.exit_status) == (EntryState.CANCELLED, core.proc.INTERRUPT_RETURNCODE)


def test_a_crash_in_the_queue_is_recorded_failed(tmp_path, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("queue crashed")

    monkeypatch.setattr(core.signal_relay, "run_child", boom)
    with pytest.raises(RuntimeError, match="queue crashed"):
        _run(touch_argv(tmp_path / "ran"))
    [entry] = Ledger.open().entries()
    assert (entry.state, entry.exit_status) == (EntryState.FAILED, None)


@pytest.mark.parametrize("kwargs,outcome,interrupt_run",
                         [({}, TicketOutcome.RAN, False),
                          ({"policy": Room(admit=False), "wait_s": 0.3}, TicketOutcome.TIMED_OUT, False),
                          ({"policy": Room(raises=KeyboardInterrupt())}, TicketOutcome.CANCELLED, False),
                          ({}, TicketOutcome.CANCELLED, True)])
def test_the_row_is_terminal_before_lease_and_slot_release(
        tmp_path, monkeypatch, kwargs, outcome, interrupt_run):
    seen = []
    lease_release = otto_queue.lease.Lease.release
    slot_release = otto_queue.slots.Slot.release

    def row_state():
        entries = Ledger.open().entries()
        assert entries, "release with no ledger row"
        return Ledger.open().get(entries[-1].id).state

    def spy_lease(self):
        seen.append(row_state())
        lease_release(self)

    def spy_slot(self):
        # Admission rollbacks release a probe while the row is still queued;
        # the ticket's own slot is only released once it has been admitted.
        state = row_state()
        if state is not EntryState.QUEUED:
            seen.append(state)
        slot_release(self)

    monkeypatch.setattr(otto_queue.lease.Lease, "release", spy_lease)
    monkeypatch.setattr(otto_queue.slots.Slot, "release", spy_slot)
    if interrupt_run:
        def boom(*_args, **_kwargs):
            raise KeyboardInterrupt

        monkeypatch.setattr(core.signal_relay, "run_child", boom)
    result = _run(touch_argv(tmp_path / "ran"), **kwargs)
    assert result.outcome is outcome
    assert seen
    assert all(state not in LIVE_STATES for state in seen)


def test_six_heavy_tickets_never_run_more_than_two_at_once(tmp_path):
    counter = tmp_path / "peak.json"
    procs = [subprocess.Popen([PY, "-c", DRIVER, str(LIB_DIR), PY, "-c", PEAK, str(counter)])
             for _ in range(6)]
    assert [p.wait(timeout=120) for p in procs] == [0] * 6
    assert json.loads(counter.read_text())["peak"] == 2
    assert [e.state for e in Ledger.open().entries()] == [EntryState.DONE] * 6


def test_adopt_job_behind_an_unclaimed_older_job_leaves_both_queued(tmp_path):
    root = otto_queue.paths.queue_root()
    ledger = Ledger.open()
    older = ledger.resolve(
        NewEntry(argv=("true",), cwd="/", kind=EntryKind.JOB, label="maintenance"),
        force=False, pid=None).entry
    set_columns(root, older.id, created_at=time.time() - 60)
    newer = ledger.resolve(
        NewEntry(argv=tuple(touch_argv(tmp_path / "ran")), cwd=os.getcwd(), kind=EntryKind.JOB),
        force=False, pid=None).entry
    worker = otto_queue.lease.take_worker(root)
    try:
        adoption = adopt_job(ledger, newer, Room(), wait_s=2.0, poll_s=0.05,
                             notify=lambda _m: None)
    finally:
        worker.release()
    assert adoption.outcome is AdoptOutcome.TIMED_OUT
    assert ledger.get(newer.id).state is EntryState.QUEUED
    assert ledger.get(older.id).state is EntryState.QUEUED
    assert not (tmp_path / "ran").exists()


class HostBusy(Room):
    """Jobs need host room; tickets do not. Matches production QueuePolicy."""

    def verdict(self, entry_class, running, *, host_room=True):
        if host_room:
            return SimpleNamespace(admit=False, reason="memory pressure 99% >= 5%")
        return SimpleNamespace(admit=True, reason="in-process work is bounded by count alone")


def test_a_ticket_fails_behind_an_unclaimed_job_the_worker_is_not_starting(tmp_path):
    root = otto_queue.paths.queue_root()
    ledger = Ledger.open()
    job = ledger.resolve(
        NewEntry(argv=("true",), cwd="/", kind=EntryKind.JOB, label="maintenance"),
        force=False, pid=None).entry
    set_columns(root, job.id, created_at=time.time() - 60)
    worker = otto_queue.lease.take_worker(root)
    messages = []
    try:
        result = _run(touch_argv(tmp_path / "ran"), messages=messages, wait_s=10)
    finally:
        worker.release()
    assert (result.exit_status, result.outcome) == (1, TicketOutcome.STUCK)
    assert ledger.get(result.entry_id).state is EntryState.FAILED
    assert ledger.get(job.id).state is EntryState.QUEUED
    assert any("stuck:" in m and "never claimed" in m for m in messages)
    assert not (tmp_path / "ran").exists()


def test_a_ticket_runs_when_the_older_job_cannot_admit(tmp_path):
    root = otto_queue.paths.queue_root()
    ledger = Ledger.open()
    job = ledger.resolve(
        NewEntry(argv=("true",), cwd="/", kind=EntryKind.JOB, label="maintenance"),
        force=False, pid=None).entry
    set_columns(root, job.id, created_at=time.time() - 60)
    worker = otto_queue.lease.take_worker(root)
    try:
        result = _run(touch_argv(tmp_path / "ran"), policy=HostBusy(), wait_s=6)
    finally:
        worker.release()
    assert result.outcome is TicketOutcome.RAN
    assert (tmp_path / "ran").exists()
    assert ledger.get(job.id).state is EntryState.QUEUED


def test_an_older_ticket_still_goes_first_when_a_job_cannot_admit(tmp_path):
    root = otto_queue.paths.queue_root()
    ledger = Ledger.open()
    job = ledger.resolve(
        NewEntry(argv=("true",), cwd="/", kind=EntryKind.JOB),
        force=False, pid=None).entry
    set_columns(root, job.id, created_at=time.time() - 60)
    older = ledger.resolve(
        NewEntry(argv=("true",), cwd="/", kind=EntryKind.TICKET),
        force=False, pid=os.getpid()).entry
    worker = otto_queue.lease.take_worker(root)
    messages = []
    try:
        result = _run(touch_argv(tmp_path / "ran"), policy=HostBusy(),
                      messages=messages, wait_s=6)
    finally:
        worker.release()
    assert result.outcome is TicketOutcome.TIMED_OUT
    assert ledger.get(older.id).state is EntryState.QUEUED
    assert not any("stuck:" in m for m in messages)
    assert not (tmp_path / "ran").exists()


def test_a_ticket_waits_behind_an_older_job_while_a_worker_is_alive(tmp_path):
    root = otto_queue.paths.queue_root()
    job = Ledger.open().resolve(NewEntry(argv=("true",), cwd="/", kind=EntryKind.JOB),
                                force=False, pid=None).entry.id
    worker = otto_queue.lease.take_worker(root)
    messages = []
    try:
        result = _run(touch_argv(tmp_path / "ran"), messages=messages, wait_s=0.3)
    finally:
        worker.release()
    assert result.outcome is TicketOutcome.TIMED_OUT
    assert any("behind an older entry" in m for m in messages)
    assert not (tmp_path / "ran").exists()


# passes-at-base: a job nobody will start must not block a ticket
def test_a_ticket_ignores_a_queued_job_when_no_worker_is_alive(tmp_path):
    Ledger.open().resolve(NewEntry(argv=("true",), cwd="/", kind=EntryKind.JOB), force=False, pid=None)
    result = _run(touch_argv(tmp_path / "ran"), wait_s=0.3)
    assert result.outcome is TicketOutcome.RAN


def test_a_ticket_joining_an_unstarted_job_with_no_worker_runs_it(tmp_path):
    marker = tmp_path / "ran"
    job = Ledger.open().resolve(
        NewEntry(argv=touch_argv(marker), cwd=os.getcwd(), kind=EntryKind.JOB, idem_key="K"),
        force=False, pid=None)
    result = _run(touch_argv(tmp_path / "ticket"), idem_key="K", wait_s=0.3)
    assert (result.exit_status, result.outcome, result.entry_id) == (0, TicketOutcome.RAN, job.entry.id)
    assert marker.exists()
    assert not (tmp_path / "ticket").exists()
    assert Ledger.open().get(job.entry.id).state is EntryState.DONE


# Waits on a queued job keyed K, announcing itself once it is about to run it here.
JOIN_DRIVER = """
import os, sys
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import otto_queue.ticket

class Never:
    def limit(self, entry_class):
        return 2

    def verdict(self, entry_class, running, *, host_room=True):
        return SimpleNamespace(admit=False, reason="no room")

def say(message):
    if "running entry" in message:
        open(sys.argv[2], "w").write("waiting")

request = otto_queue.ticket.TicketRequest(argv=("true",), cwd=os.getcwd(), idem_key="K", wait_s=60)
otto_queue.ticket.run_ticket(request, Never(), poll_s=0.05, notify=say)
"""


def test_a_ticket_killed_while_waiting_to_run_a_job_leaves_it_queued(tmp_path):
    ledger = Ledger.open()
    job = ledger.resolve(
        NewEntry(argv=touch_argv(tmp_path / "ran"), cwd=os.getcwd(), kind=EntryKind.JOB, idem_key="K"),
        force=False, pid=None)
    waiting = tmp_path / "waiting"
    proc = subprocess.Popen([PY, "-c", JOIN_DRIVER, str(LIB_DIR), str(waiting)])
    try:
        deadline = time.monotonic() + 20
        while not waiting.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert waiting.exists()
    finally:
        proc.kill()
        proc.wait()
    ledger.reap_orphans()
    row = ledger.get(job.entry.id)
    assert (row.kind, row.state) == (EntryKind.JOB, EntryState.QUEUED)
    result = _run(touch_argv(tmp_path / "ticket"), idem_key="K", wait_s=5)
    assert (result.outcome, result.entry_id) == (TicketOutcome.RAN, job.entry.id)
    assert Ledger.open().get(job.entry.id).state is EntryState.DONE
    assert (tmp_path / "ran").exists()


def test_a_ticket_joining_a_queued_job_with_a_worker_does_not_claim(tmp_path):
    marker = tmp_path / "ran"
    ledger = Ledger.open()
    job = ledger.resolve(
        NewEntry(argv=touch_argv(marker), cwd=os.getcwd(), kind=EntryKind.JOB, idem_key="K"),
        force=False, pid=None)
    worker = otto_queue.lease.take_worker(ledger.root)
    try:
        ran = otto_queue.ticket._run_unstarted(
            ledger, job.entry, Room(), 0.05, lambda _m: None, time.monotonic() + 1)
    finally:
        worker.release()
    assert ran is None
    assert not marker.exists()
    entry = Ledger.open().get(job.entry.id)
    assert (entry.state, entry.kind) == (EntryState.QUEUED, EntryKind.JOB)


def test_without_reuse_a_done_key_runs_again(tmp_path):
    first = _run(exit_argv(0), idem_key="k")
    second = _run(touch_argv(tmp_path / "again"), idem_key="k", reuse=False)
    assert (second.outcome, (tmp_path / "again").exists()) == (TicketOutcome.RAN, True)
    assert second.entry_id != first.entry_id


def test_a_tickets_label_is_on_its_entry():
    result = _run(exit_argv(0), label="nightly")
    assert Ledger.open().get(result.entry_id).label == "nightly"


def test_a_tickets_subject_and_action_are_on_its_entry():
    result = _run(exit_argv(0), subject="owner/repo#1", action="review")
    got = Ledger.open().get(result.entry_id)
    assert (got.subject, got.action) == ("owner/repo#1", "review")


def test_a_ticket_records_hc_terminal_id_when_set(monkeypatch):
    monkeypatch.setenv(TERMINAL_ENV, "term-9")
    result = _run(exit_argv(0))
    assert Ledger.open().get(result.entry_id).terminal == "term-9"


# passes-at-base: asserts behaviour this change was careful not to break
def test_a_ticket_leaves_terminal_blank_without_hc_terminal_id():
    result = _run(exit_argv(0))
    assert Ledger.open().get(result.entry_id).terminal is None


@pytest.mark.parametrize("reason", [
    "waiting for memory: 0.0 of 1.5 GB",
    "CPU pressure 99% >= 30%",
])
def test_a_ticket_does_not_wait_on_memory_or_cpu(tmp_path, reason):
    class Starve:
        def limit(self, entry_class):
            return 2

        def verdict(self, entry_class, running, *, host_room=True):
            return SimpleNamespace(admit=False, reason=reason)

    t0 = time.monotonic()
    result = _run(touch_argv(tmp_path / "ran"), policy=Starve(), wait_s=10)
    assert time.monotonic() - t0 < 1.0
    assert (result.exit_status, result.outcome) == (
        os.EX_TEMPFAIL, TicketOutcome.TIMED_OUT)
    assert not (tmp_path / "ran").exists()


def test_a_ticket_runs_when_the_host_is_starved(tmp_path):
    policy = otto_queue.admission.QueuePolicy(
        CFG, host=lambda: BUSY, platform="linux", cores=4)
    result = _run(touch_argv(tmp_path / "ran"), policy=policy)
    assert (result.exit_status, result.outcome) == (0, TicketOutcome.RAN)
    assert (tmp_path / "ran").exists()


def test_wrap_heavy_argv_wraps_on_linux_when_scopes_are_usable(monkeypatch):
    seen = []

    def fake_usable(slice_name, *, quiet=False, use_cache=False, **_kw):
        seen.append((slice_name, quiet, use_cache))
        return True

    monkeypatch.setattr(otto_queue.supervisor, "scopes_usable", fake_usable)
    wrapped = otto_queue.ticket.wrap_heavy_argv(
        ["echo", "hi"], entry_class=EntryClass.HEAVY, entry_id=7, seq=2,
        platform="linux")
    assert seen == [(otto_queue.supervisor.SLICE_HEAVY, True, True)]
    assert f"--slice={otto_queue.supervisor.SLICE_HEAVY}" in wrapped
    assert f"--unit={otto_queue.supervisor.ticket_unit(7, 2)}" in wrapped
    assert wrapped[-2:] == ["echo", "hi"]


def test_wrap_heavy_argv_is_identity_when_scopes_are_unusable(monkeypatch):
    monkeypatch.setattr(otto_queue.supervisor, "scopes_usable",
                        lambda *a, **k: False)
    argv = ["echo", "hi"]
    wrapped = otto_queue.ticket.wrap_heavy_argv(
        argv, entry_class=EntryClass.HEAVY, entry_id=7, platform="linux")
    assert wrapped == argv
    assert wrapped is not argv


def test_wrap_heavy_argv_is_identity_for_agent_and_non_linux():
    argv = ["echo", "hi"]
    agent = otto_queue.ticket.wrap_heavy_argv(
        argv, entry_class=EntryClass.AGENT, entry_id=7, platform="linux")
    mac = otto_queue.ticket.wrap_heavy_argv(
        argv, entry_class=EntryClass.HEAVY, entry_id=7, platform="darwin")
    assert agent == argv and agent is not argv
    assert mac == argv and mac is not argv
