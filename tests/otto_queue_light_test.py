"""Tests for light tickets that get a slot at once: they run without a ledger row.

`run_ticket` installs signal handlers while its command runs, so it is always
called on the main thread.
"""

import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.queue_gate  # noqa: E402
import otto_queue.paths  # noqa: E402
import otto_queue.slots  # noqa: E402
import otto_queue.ticket  # noqa: E402
from otto_queue.ledger import Ledger  # noqa: E402
from otto_queue.model import ENTRY_CLASS_ENV, EntryClass, EntryState  # noqa: E402
from otto_queue.ticket import TERMINAL_ENV, TicketOutcome, TicketRequest, TicketResult  # noqa: E402
from otto_queue_support import Room, exit_argv, touch_argv  # noqa: E402


@pytest.fixture(autouse=True)
def _clear_terminal_env(monkeypatch):
    monkeypatch.delenv(TERMINAL_ENV, raising=False)
    for name in (cli.queue_gate.QUEUED_MARKER, cli.queue_gate.NO_QUEUE_ENV, otto_queue.ticket.ENTRY_ENV,
                 ENTRY_CLASS_ENV, otto_queue.ticket.LABEL_ENV, otto_queue.ticket.SUBJECT_ENV,
                 otto_queue.ticket.ACTION_ENV, otto_queue.ticket.ADOPT_ENV, otto_queue.ticket.LEASE_FD_ENV):
        monkeypatch.delenv(name, raising=False)


def _run(argv, policy=None, messages=None, entry_class=EntryClass.LIGHT, lockless=True, **kw):
    request = TicketRequest(argv=tuple(argv), cwd=os.getcwd(), entry_class=entry_class,
                            lockless=lockless, **kw)
    sink = messages if messages is not None else []
    return otto_queue.ticket.run_ticket(request, policy or Room(), poll_s=0.05, notify=sink.append)


def test_a_light_ticket_with_a_free_slot_runs_and_leaves_no_ledger_row(tmp_path):
    result = _run(touch_argv(tmp_path / "ran"))
    assert result == TicketResult(0, TicketOutcome.RAN)
    assert (tmp_path / "ran").exists()
    assert Ledger.open().entries() == []


def test_an_unledgered_light_ticket_returns_its_commands_status():
    assert _run(exit_argv(3)) == TicketResult(3, TicketOutcome.RAN)


def test_an_unledgered_light_ticket_releases_its_slot(tmp_path):
    room = Room(slots=1)
    _run(touch_argv(tmp_path / "first"), policy=room)
    second = _run(touch_argv(tmp_path / "second"), policy=room, wait_s=0.3)
    assert second == TicketResult(0, TicketOutcome.RAN)
    assert (tmp_path / "second").exists()


def test_a_light_ticket_with_every_slot_taken_queues_in_the_ledger(tmp_path):
    room = Room(slots=1)
    held = otto_queue.slots.try_admit(otto_queue.paths.queue_root(), room, EntryClass.LIGHT)
    assert held.admitted
    try:
        result = _run(touch_argv(tmp_path / "ran"), policy=room, wait_s=0.3)
    finally:
        held.slot.release()
    assert (result.exit_status, result.outcome) == (os.EX_TEMPFAIL, TicketOutcome.TIMED_OUT)
    assert Ledger.open().get(result.entry_id).state is EntryState.TEMPFAIL
    assert not (tmp_path / "ran").exists()


def test_a_light_ticket_that_holds_a_lock_still_records_a_row(tmp_path):
    result = _run(touch_argv(tmp_path / "ran"), lockless=False)
    assert result.entry_id is not None
    assert Ledger.open().get(result.entry_id).state is EntryState.DONE


def test_a_light_ticket_with_a_key_still_takes_the_ledger_path(tmp_path):
    result = _run(touch_argv(tmp_path / "ran"), idem_key="k")
    assert result.outcome is TicketOutcome.RAN
    assert Ledger.open().get(result.entry_id).state is EntryState.DONE


@pytest.mark.parametrize("entry_class", [EntryClass.AGENT, EntryClass.HEAVY])
def test_other_classes_still_record_a_row(tmp_path, entry_class):
    result = _run(touch_argv(tmp_path / "ran"), entry_class=entry_class)
    assert result.entry_id is not None
    assert Ledger.open().get(result.entry_id).state is EntryState.DONE


def test_the_command_of_an_unledgered_light_ticket_sees_no_entry(tmp_path, monkeypatch):
    monkeypatch.delenv(otto_queue.ticket.ENTRY_ENV, raising=False)
    out = tmp_path / "env"
    _run((sys.executable, "-c",
          f"import os; open({str(out)!r}, 'w').write(repr(os.environ.get('OTTO_QUEUE_ENTRY')))"))
    assert out.read_text() == "None"


def test_pr_board_runs_under_a_slot_with_no_ledger_row_but_pr_create_keeps_its_row(tmp_path, monkeypatch):
    board = cli.queue_gate.gate("board", [], reexec=touch_argv(tmp_path / "board"),
                                entry_class=EntryClass.LIGHT, label="pr board")
    assert board == 0
    assert (tmp_path / "board").exists()
    assert Ledger.open().entries() == []
    # The first gate marks this process as a re-exec'd child; a real second `pr` is a fresh process.
    monkeypatch.delenv(cli.queue_gate.QUEUED_MARKER)
    create = cli.queue_gate.gate("create", [], reexec=touch_argv(tmp_path / "create"),
                                 entry_class=EntryClass.LIGHT, label="pr create")
    assert create == 0
    [entry] = Ledger.open().entries()
    assert (entry.label, entry.state) == ("pr create", EntryState.DONE)
