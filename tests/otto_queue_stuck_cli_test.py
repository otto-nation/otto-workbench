"""`otto-queue status` and `cancel --stuck` on a holder that has made no progress."""

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.otto_queue  # noqa: E402
import otto_queue.holders  # noqa: E402
import otto_queue.lease  # noqa: E402
from otto_queue.holders import TreeSample  # noqa: E402
from otto_queue.ledger import Ledger  # noqa: E402
from otto_queue.model import EntryClass, EntryKind, EntryState, NewEntry  # noqa: E402


@pytest.fixture
def holder(monkeypatch):
    """A running job whose process is a real sleeper, so a cancel's SIGTERM lands on it."""
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    ledger = Ledger.open()
    entry_id = ledger.resolve(
        NewEntry(argv=("sleep", "60"), cwd="/", kind=EntryKind.JOB, entry_class=EntryClass.LIGHT, label="slow job"),
        force=False, pid=None).entry.id
    lease = otto_queue.lease.take(ledger.root, entry_id)
    assert ledger.mark_running(entry_id, sleeper.pid)
    # The tree never changes: no CPU, no new process.
    monkeypatch.setattr(otto_queue.holders, "process_table", lambda: {sleeper.pid: (1, 5.0)})
    yield ledger, entry_id, sleeper
    lease.release()
    sleeper.kill()
    sleeper.wait()


def _idle_for(ledger, entry_id, seconds):
    """Record that the holder was first seen idle *seconds* ago."""
    entry = ledger.get(entry_id)
    otto_queue.holders.idle_seconds(ledger.root, entry, time.time() - seconds, TreeSample(5.0, frozenset({entry.pid})))


def test_status_marks_a_holder_idle_past_the_threshold(holder, capsys):
    ledger, entry_id, _sleeper = holder
    _idle_for(ledger, entry_id, 3600)
    assert cli.otto_queue.main(["status"]) == 0
    line = next(row for row in capsys.readouterr().out.splitlines() if f"#{entry_id} " in row)
    assert "stuck: no CPU or child progress for 1h" in line


def test_status_json_carries_the_stuck_note(holder, capsys):
    ledger, entry_id, _sleeper = holder
    _idle_for(ledger, entry_id, 3600)
    assert cli.otto_queue.main(["status", "--json"]) == 0
    rows = [json.loads(row) for row in capsys.readouterr().out.splitlines()]
    assert next(r for r in rows if r["id"] == entry_id)["stuck"].startswith("stuck: no CPU or child progress")


def test_status_leaves_a_holder_seen_idle_for_less_than_the_threshold_alone(holder, capsys):
    ledger, entry_id, _sleeper = holder
    _idle_for(ledger, entry_id, 60)
    assert cli.otto_queue.main(["status"]) == 0
    line = next(row for row in capsys.readouterr().out.splitlines() if f"#{entry_id} " in row)
    assert "stuck" not in line


def test_cancel_stuck_stops_the_idle_holder_and_exits_0(holder):
    ledger, entry_id, sleeper = holder
    _idle_for(ledger, entry_id, 3600)
    assert cli.otto_queue.main(["cancel", "--stuck"]) == 0
    assert sleeper.wait(timeout=20) == -15
    assert ledger.get(entry_id).state is EntryState.CANCELLED


def test_cancel_stuck_with_nothing_stuck_exits_1_and_cancels_nothing(holder):
    ledger, entry_id, sleeper = holder
    assert cli.otto_queue.main(["cancel", "--stuck"]) == 1
    assert sleeper.poll() is None
    assert ledger.get(entry_id).state is EntryState.RUNNING


@pytest.mark.parametrize("args", [["cancel"], ["cancel", "3", "--stuck"]])
def test_cancel_needs_exactly_one_of_an_id_or_stuck(args):
    with pytest.raises(SystemExit) as exc:
        cli.otto_queue.main(args)
    assert exc.value.code == 2
