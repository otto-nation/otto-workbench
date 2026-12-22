"""Tests for otto_queue priority ordering, anti-starvation aging, place-keeping, and wiring."""

import os
import sqlite3
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.heavy_gate  # noqa: E402
import cli.otto_queue  # noqa: E402
import otto_queue.hold  # noqa: E402
import otto_queue.ledger  # noqa: E402
import otto_queue.heavy_repos  # noqa: E402
import otto_queue.paths  # noqa: E402
import otto_queue.ticket  # noqa: E402
from core.heavy_gate import HeavyWork  # noqa: E402
from otto_queue.ledger import Ledger  # noqa: E402
from otto_queue.model import (  # noqa: E402
    PRIORITY_AGING_S,
    PRIORITY_HIGH,
    PRIORITY_LOW,
    PRIORITY_NORMAL,
    EntryClass,
    EntryKind,
    NewEntry,
)
from otto_queue_support import Room, set_columns  # noqa: E402


@pytest.fixture
def ledger(tmp_path):
    return Ledger.open(tmp_path)


@pytest.fixture
def leases():
    held = []
    yield held
    for lease in held:
        lease.release()


def _resolve(ledger, leases, **kw):
    kw.setdefault("argv", ("true",))
    kw.setdefault("cwd", "/wt")
    res = ledger.resolve(NewEntry(**kw), force=False, pid=os.getpid())
    if res.lease is not None:
        leases.append(res.lease)
    return res


def test_high_priority_ticket_overtakes_fresh_normal_ticket(ledger, leases):
    push = _resolve(ledger, leases, label="git push (feat)", priority=PRIORITY_NORMAL)
    commit = _resolve(ledger, leases, label="git commit (wt)", priority=PRIORITY_HIGH)
    assert ledger.first_waiting(EntryClass.HEAVY) == commit.entry.id
    ledger.finish(commit.entry.id, 0)
    assert ledger.first_waiting(EntryClass.HEAVY) == push.entry.id


def test_normal_job_overtakes_fresh_low_priority_job(ledger, leases):
    maint = _resolve(ledger, leases, kind=EntryKind.JOB, label="maintenance",
                     priority=PRIORITY_LOW)
    work = _resolve(ledger, leases, kind=EntryKind.JOB, label="go test",
                    priority=PRIORITY_NORMAL)
    now = time.time()
    assert ledger.next_job(EntryClass.HEAVY, now).id == work.entry.id
    assert ledger.first_waiting(EntryClass.HEAVY, jobs=True, now=now) == work.entry.id
    ledger.finish(work.entry.id, 0)
    assert ledger.next_job(EntryClass.HEAVY, now).id == maint.entry.id


def test_aged_normal_entry_overtakes_fresh_high_priority_entry(ledger, leases):
    now = time.time()
    push = _resolve(ledger, leases, label="git push (feat)", priority=PRIORITY_NORMAL)
    set_columns(ledger.root, push.entry.id, created_at=now - (PRIORITY_AGING_S + 5.0))
    commit = _resolve(ledger, leases, label="git commit (wt)", priority=PRIORITY_HIGH)
    set_columns(ledger.root, commit.entry.id, created_at=now)
    assert ledger.first_waiting(EntryClass.HEAVY) == push.entry.id


def test_aged_low_priority_job_overtakes_fresh_normal_job(ledger, leases):
    now = time.time()
    maint = _resolve(ledger, leases, kind=EntryKind.JOB, label="maintenance",
                     priority=PRIORITY_LOW)
    set_columns(ledger.root, maint.entry.id, created_at=now - (PRIORITY_AGING_S + 5.0))
    work = _resolve(ledger, leases, kind=EntryKind.JOB, label="go test",
                    priority=PRIORITY_NORMAL)
    set_columns(ledger.root, work.entry.id, created_at=now)
    assert ledger.next_job(EntryClass.HEAVY, now).id == maint.entry.id
    assert ledger.first_waiting(EntryClass.HEAVY, jobs=True, now=now) == maint.entry.id


def test_retried_ticket_after_tempfail_keeps_original_fifo_place(ledger, leases):
    now = time.time()
    first = _resolve(ledger, leases, argv=(), cwd="/wt/a", label="git push (feat-a)")
    set_columns(ledger.root, first.entry.id, created_at=now - 1000.0)
    later = _resolve(ledger, leases, argv=(), cwd="/wt/b", label="git push (feat-b)")
    set_columns(ledger.root, later.entry.id, created_at=now - 500.0)

    ledger.finish(first.entry.id, os.EX_TEMPFAIL)
    set_columns(ledger.root, first.entry.id, finished_at=now - 10.0)

    retry = _resolve(ledger, leases, argv=(), cwd="/wt/a", label="git push (feat-a)")
    assert retry.entry.queued_at == pytest.approx(now - 1000.0)
    assert retry.entry.created_at > later.entry.created_at
    assert ledger.first_waiting(EntryClass.HEAVY) == retry.entry.id

    # A second tempfail carries the original queued_at forward again.
    ledger.finish(retry.entry.id, os.EX_TEMPFAIL)
    set_columns(ledger.root, retry.entry.id, finished_at=now - 1.0)
    retry2 = _resolve(ledger, leases, argv=(), cwd="/wt/a", label="git push (feat-a)")
    assert retry2.entry.queued_at == pytest.approx(now - 1000.0)


@pytest.mark.parametrize("exit_code", [0, 1])
def test_non_tempfail_completion_does_not_inherit_queue_place(ledger, leases, exit_code):
    now = time.time()
    first = _resolve(ledger, leases, argv=(), cwd="/wt/a", label="git push (feat-a)")
    set_columns(ledger.root, first.entry.id, created_at=now - 1000.0)
    later = _resolve(ledger, leases, argv=(), cwd="/wt/b", label="git push (feat-b)")
    set_columns(ledger.root, later.entry.id, created_at=now - 500.0)
    ledger.finish(first.entry.id, exit_code)

    again = _resolve(ledger, leases, argv=(), cwd="/wt/a", label="git push (feat-a)")
    assert again.entry.queued_at is None
    assert ledger.first_waiting(EntryClass.HEAVY) == later.entry.id


def test_stale_tempfail_beyond_window_does_not_inherit_queue_place(ledger, leases):
    now = time.time()
    first = _resolve(ledger, leases, argv=(), cwd="/wt/a", label="git push (feat-a)")
    set_columns(ledger.root, first.entry.id, created_at=now - 5000.0)
    ledger.finish(first.entry.id, os.EX_TEMPFAIL)
    set_columns(ledger.root, first.entry.id,
                finished_at=now - (otto_queue.ledger.RETRY_PLACE_WINDOW_S + 60.0))

    again = _resolve(ledger, leases, argv=(), cwd="/wt/a", label="git push (feat-a)")
    assert again.entry.queued_at is None


def test_migration_from_v4_adds_priority_and_queued_at(tmp_path, monkeypatch):
    v4 = otto_queue.ledger.MIGRATIONS[:-1]
    monkeypatch.setattr(otto_queue.ledger, "MIGRATIONS", v4)
    old = Ledger.open(tmp_path)
    assert old.schema_version() == len(v4)
    conn = sqlite3.connect(str(otto_queue.paths.db_path(tmp_path)), isolation_level=None)
    try:
        conn.execute(
            "INSERT INTO entries (kind, entry_class, argv, cwd, state, created_at) "
            "VALUES ('ticket', 'heavy', '[\"true\"]', '/', 'queued', 100.0)"
        )
    finally:
        conn.close()

    monkeypatch.undo()
    upgraded = Ledger.open(tmp_path)
    assert upgraded.schema_version() == len(otto_queue.ledger.MIGRATIONS)
    entry = upgraded.get(1)
    assert entry is not None
    assert entry.priority == 0
    assert entry.queued_at is None


def test_cli_run_auto_prioritizes_git_commit_and_honors_explicit_priority(monkeypatch):
    seen = []

    def fake_run_ticket(request, _policy, **_kw):
        seen.append(request)
        return otto_queue.ticket.TicketResult(0, otto_queue.ticket.TicketOutcome.RAN, 1)

    monkeypatch.setattr(otto_queue.ticket, "run_ticket", fake_run_ticket)
    monkeypatch.setattr(cli.otto_queue, "machine_policy", lambda: Room())

    assert cli.otto_queue.main(["run", "--ticket", "--", "git", "commit", "-m", "hi"]) == 0
    assert cli.otto_queue.main(["run", "--ticket", "--priority", "low", "--", "git", "commit", "-m", "hi"]) == 0
    assert cli.otto_queue.main(["run", "--ticket", "--", "git", "push", "origin", "feat"]) == 0
    assert [r.priority for r in seen] == [10, -10, 0]


def test_heavy_gate_uses_high_priority_for_commit_and_normal_for_push(monkeypatch, tmp_path):
    seen = []
    real_hold = otto_queue.hold.hold_ticket

    def spy_hold(entry_class, *, label, cwd, policy, root=None, wait_s=otto_queue.hold.HOLD_WAIT_S,
                 priority=PRIORITY_NORMAL):
        seen.append((label, priority))
        return real_hold(entry_class, label=label, cwd=cwd, policy=Room(), root=tmp_path,
                         wait_s=wait_s, priority=priority)

    monkeypatch.setattr(otto_queue.hold, "hold_ticket", spy_hold)
    monkeypatch.setattr(otto_queue.heavy_repos, "is_listed", lambda _cwd: True)
    monkeypatch.setattr(cli.otto_queue, "machine_policy", lambda: Room())
    monkeypatch.delenv("OTTO_QUEUE_ENTRY", raising=False)
    monkeypatch.delenv("WORKBENCH_PR_NO_QUEUE", raising=False)
    cli.heavy_gate.set_no_queue(False)

    with cli.heavy_gate.open_hold(HeavyWork.COMMIT, cwd=tmp_path, label="git commit (wt)"):
        pass
    with cli.heavy_gate.open_hold(HeavyWork.PUSH, cwd=tmp_path, label="git push (feat)"):
        pass
    assert seen == [("git commit (wt)", 10), ("git push (feat)", 0)]


def test_commit_through_wrappers_is_auto_high():
    from cli.otto_queue import _priority_for
    for argv in (("git", "commit", "-m", "x"),
                 ("env", "A=1", "git", "commit", "-m", "x"),
                 ("timeout", "5", "git", "commit", "-m", "x"),
                 ("bash", "-c", "git commit -m x")):
        assert _priority_for(None, argv) == PRIORITY_HIGH, argv
    assert _priority_for(None, ("git", "status")) == PRIORITY_NORMAL


def test_keyed_tempfail_inheritance_matches_idem_key_only(ledger, leases):
    now = time.time()
    kw = dict(argv=("pr", "review"), cwd="/wt/a", label="pr review --self")
    first = _resolve(ledger, leases, idem_key="sha1", **kw)
    set_columns(ledger.root, first.entry.id, created_at=now - 1000.0)
    ledger.finish(first.entry.id, os.EX_TEMPFAIL)
    set_columns(ledger.root, first.entry.id, finished_at=now - 10.0)
    other = _resolve(ledger, leases, idem_key="sha2", **kw)
    assert other.entry.queued_at is None
    same = _resolve(ledger, leases, idem_key="sha1", **kw)
    assert same.entry.queued_at == pytest.approx(now - 1000.0)
