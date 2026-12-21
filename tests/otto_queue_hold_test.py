"""Tests for otto_queue.hold: nested bypass, slot hold, wrap_argv, timeout."""

import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import core.signal_relay  # noqa: E402
import otto_queue.hold  # noqa: E402
import otto_queue.lease  # noqa: E402
import otto_queue.paths  # noqa: E402
import otto_queue.slots  # noqa: E402
import otto_queue.supervisor  # noqa: E402
import otto_queue.ticket  # noqa: E402
from otto_queue.hold import HeldTicket, HoldUnavailable, hold_ticket  # noqa: E402
from otto_queue.ledger import Ledger, LedgerBusy, LedgerError  # noqa: E402
from otto_queue.model import ENTRY_CLASS_ENV, ENTRY_ENV, EntryClass, EntryState  # noqa: E402
from otto_queue.ticket import TicketOutcome, TicketRequest  # noqa: E402
from otto_queue_support import Room, touch_argv  # noqa: E402


def _hold(**kw):
    kw.setdefault("label", "heavy-hold")
    kw.setdefault("cwd", os.getcwd())
    kw.setdefault("policy", Room(slots=1))
    return hold_ticket(EntryClass.HEAVY, **kw)


def test_a_heavy_parent_bypasses_a_nested_hold(monkeypatch):
    monkeypatch.setenv(ENTRY_ENV, "1")
    monkeypatch.setenv(ENTRY_CLASS_ENV, "heavy")
    argv = ["git", "commit"]
    with _hold(policy=Room(admit=False)) as held:
        assert isinstance(held, HeldTicket)
        assert held.entry_id is None
        assert held.env == {}
        wrapped = held.wrap_argv(argv)
        assert wrapped == argv
        assert wrapped is not argv
        held.record(1)
    assert Ledger.open().entries() == []


def test_an_agent_parent_acquires_a_nested_heavy_slot(monkeypatch):
    monkeypatch.setenv(ENTRY_ENV, "1")
    monkeypatch.setenv(ENTRY_CLASS_ENV, "agent")
    parent_entry = os.environ[ENTRY_ENV]
    parent_class = os.environ[ENTRY_CLASS_ENV]
    with _hold() as held:
        assert held.entry_id is not None
        assert held.env == {
            ENTRY_ENV: str(held.entry_id),
            ENTRY_CLASS_ENV: EntryClass.HEAVY.value,
        }
        assert os.environ[ENTRY_ENV] == parent_entry
        assert os.environ[ENTRY_CLASS_ENV] == parent_class
        entry = Ledger.open().get(held.entry_id)
        assert entry.entry_class is EntryClass.HEAVY
        assert entry.state is EntryState.RUNNING
        assert not otto_queue.lease.orphaned(otto_queue.paths.queue_root(), held.entry_id)
        again = otto_queue.slots.try_admit(
            otto_queue.paths.queue_root(), Room(slots=1), EntryClass.HEAVY)
        assert not again.admitted
        held.record(0)
    entry = Ledger.open().get(held.entry_id)
    assert entry.state is EntryState.DONE
    assert otto_queue.lease.orphaned(otto_queue.paths.queue_root(), held.entry_id)
    freed = otto_queue.slots.try_admit(
        otto_queue.paths.queue_root(), Room(slots=1), EntryClass.HEAVY)
    assert freed.admitted
    freed.slot.release()


def test_record_nonzero_marks_the_hold_failed():
    with _hold() as held:
        held.record(1)
    assert Ledger.open().get(held.entry_id).state is EntryState.FAILED


def test_an_exception_without_record_marks_the_hold_failed():
    with pytest.raises(RuntimeError, match="boom"):
        with _hold() as held:
            raise RuntimeError("boom")
    assert Ledger.open().get(held.entry_id).state is EntryState.FAILED
    assert Ledger.open().get(held.entry_id).exit_status == 1


def test_a_normal_return_without_record_marks_the_hold_done():
    with _hold() as held:
        pass
    assert Ledger.open().get(held.entry_id).state is EntryState.DONE


def test_wrap_argv_increments_ticket_unit_across_calls(monkeypatch):
    monkeypatch.setattr(otto_queue.supervisor, "scopes_usable",
                        lambda *a, **k: True)
    original = otto_queue.ticket.wrap_heavy_argv

    def linux_wrap(argv, **kw):
        kw["platform"] = "linux"
        return original(argv, **kw)

    monkeypatch.setattr(otto_queue.ticket, "wrap_heavy_argv", linux_wrap)
    with _hold() as held:
        first = held.wrap_argv(["git", "commit"])
        second = held.wrap_argv(["git", "commit"])
    unit_1 = otto_queue.supervisor.ticket_unit(held.entry_id, 1)
    unit_2 = otto_queue.supervisor.ticket_unit(held.entry_id, 2)
    assert f"--unit={unit_1}" in first
    assert f"--unit={unit_2}" in second
    assert f"--slice={otto_queue.supervisor.SLICE_HEAVY}" in first
    assert first != second


def test_wrap_argv_is_identity_when_scopes_are_unusable(monkeypatch):
    monkeypatch.setattr(otto_queue.supervisor, "scopes_usable",
                        lambda *a, **k: False)
    argv = ["git", "commit"]
    with _hold() as held:
        wrapped = held.wrap_argv(argv)
    assert wrapped == argv
    assert wrapped is not argv


def _unavailable(**kw):
    with pytest.raises(HoldUnavailable) as caught:
        with _hold(**kw):
            pytest.fail("hold entered while the slot was occupied")
    return caught.value


def test_hold_unavailable_when_the_slot_stays_occupied():
    occupied = otto_queue.slots.try_admit(
        otto_queue.paths.queue_root(), Room(slots=1), EntryClass.HEAVY)
    assert occupied.admitted
    try:
        exc = _unavailable(wait_s=0.3)
    finally:
        occupied.slot.release()
    assert exc.outcome is TicketOutcome.TIMED_OUT
    assert exc.detail
    [entry] = [e for e in Ledger.open().entries() if e.state is EntryState.TEMPFAIL]
    assert entry.state is EntryState.TEMPFAIL
    assert otto_queue.lease.orphaned(otto_queue.paths.queue_root(), entry.id)
    freed = otto_queue.slots.try_admit(
        otto_queue.paths.queue_root(), Room(slots=1), EntryClass.HEAVY)
    assert freed.admitted
    freed.slot.release()


def _ledger_unavailable(**kw):
    with pytest.raises(HoldUnavailable) as caught:
        with _hold(**kw):
            pytest.fail("hold entered while the ledger was unavailable")
    return caught.value


def test_a_busy_ledger_at_open_refuses_the_hold(monkeypatch):
    def busy(cls, root=None):
        raise LedgerBusy("database is locked")

    monkeypatch.setattr(Ledger, "open", classmethod(busy))
    exc = _ledger_unavailable()
    assert exc.outcome is TicketOutcome.TIMED_OUT
    assert "database is locked" in exc.detail


def test_a_ledger_error_at_open_refuses_the_hold(monkeypatch):
    def broken(cls, root=None):
        raise LedgerError("schema mismatch")

    monkeypatch.setattr(Ledger, "open", classmethod(broken))
    exc = _ledger_unavailable()
    assert exc.outcome is TicketOutcome.UNQUEUED
    assert "schema mismatch" in exc.detail


def test_mark_running_false_cancels_and_releases(monkeypatch):
    monkeypatch.setattr(Ledger, "mark_running", lambda *a, **k: False)
    with pytest.raises(HoldUnavailable) as caught:
        with _hold():
            pytest.fail("hold entered after mark_running returned False")
    assert caught.value.outcome is TicketOutcome.CANCELLED
    [entry] = Ledger.open().entries()
    assert otto_queue.lease.orphaned(otto_queue.paths.queue_root(), entry.id)
    freed = otto_queue.slots.try_admit(
        otto_queue.paths.queue_root(), Room(slots=1), EntryClass.HEAVY)
    assert freed.admitted
    freed.slot.release()


def test_a_busy_ledger_at_mark_running_refuses_and_releases(monkeypatch):
    def busy(self, entry_id, pid, **_kw):
        raise LedgerBusy("database is locked")

    monkeypatch.setattr(Ledger, "mark_running", busy)
    exc = _ledger_unavailable()
    assert exc.outcome is TicketOutcome.TIMED_OUT
    [entry] = Ledger.open().entries()
    assert otto_queue.lease.orphaned(otto_queue.paths.queue_root(), entry.id)
    freed = otto_queue.slots.try_admit(
        otto_queue.paths.queue_root(), Room(slots=1), EntryClass.HEAVY)
    assert freed.admitted
    freed.slot.release()


def test_run_ticket_wraps_heavy_child_argv_via_wrap_heavy_argv(monkeypatch, tmp_path):
    seen = []
    child = []

    def fake_wrap(argv, *, entry_class, entry_id, seq=1, platform=sys.platform):
        seen.append((entry_class, entry_id, seq))
        return ["wrapped", *argv]

    def fake_run(argv, **_kw):
        child.append(argv)
        return 0

    monkeypatch.setattr(otto_queue.ticket, "wrap_heavy_argv", fake_wrap)
    monkeypatch.setattr(core.signal_relay, "run_child", fake_run)
    request = TicketRequest(argv=touch_argv(tmp_path / "ran"), cwd=os.getcwd(),
                            entry_class=EntryClass.HEAVY)
    result = otto_queue.ticket.run_ticket(
        request, Room(), poll_s=0.05, notify=lambda _m: None)
    assert result.outcome is TicketOutcome.RAN
    assert seen == [(EntryClass.HEAVY, result.entry_id, 1)]
    assert child == [["wrapped", *touch_argv(tmp_path / "ran")]]


def test_hold_ticket_default_wait_is_one_hour(monkeypatch):
    seen_waits = []
    real_wait = otto_queue.ticket.wait_for_slot

    def spy_wait(ledger, entry_id, request, policy, poll_s, notify):
        seen_waits.append(request.wait_s)
        return real_wait(ledger, entry_id, request, policy, poll_s, notify)

    monkeypatch.setattr(otto_queue.ticket, "wait_for_slot", spy_wait)
    with _hold() as held:
        held.record(0)
    assert seen_waits == [3600.0]
