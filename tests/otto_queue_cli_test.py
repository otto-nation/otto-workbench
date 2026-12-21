"""Tests for the otto-queue CLI, through the real shim where a process boundary matters."""

import contextlib
import json
import os
import signal
import sqlite3
import stat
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
import core.proc  # noqa: E402
import core.timeouts  # noqa: E402
import otto_queue.lease  # noqa: E402
import otto_queue.paths  # noqa: E402
import otto_queue.supervisor  # noqa: E402
import otto_queue.ticket  # noqa: E402
from otto_queue.ledger import Ledger, LedgerBusy  # noqa: E402
from otto_queue.model import EntryClass, EntryKind, EntryState, NewEntry  # noqa: E402
from otto_queue_support import set_columns  # noqa: E402

SHIM = REPO_ROOT / "ai" / "bin" / "otto-queue"
PY = sys.executable


def _shim(*args):
    return subprocess.run([str(SHIM), *args], capture_output=True, text=True, timeout=120)


def _shim_env(args, env):
    return subprocess.run([str(SHIM), *args], capture_output=True, text=True, timeout=120, env=env)


def _no_supervisor_env(tmp_path):
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name in ("systemctl", "launchctl"):
        path = stubs / name
        path.write_text(
            '#!/usr/bin/env bash\necho "Could not find service otto-queue-worker" >&2\nexit 5\n'
        )
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return {**os.environ, "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}"}


def _light(code):
    return _shim("run", "--ticket", "--class", "light", "--", PY, "-c", f"raise SystemExit({code})")


def _await_running():
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        running = [e for e in Ledger.open().entries() if e.state is EntryState.RUNNING]
        if running:
            return running[0]
        time.sleep(0.05)
    pytest.fail("no entry reached running")


def _await_path(path):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if path.exists():
            return
        time.sleep(0.05)
    pytest.fail(f"{path} was never created")


def test_run_exits_with_the_commands_status_and_records_it():
    assert _light(3).returncode == 3
    [entry] = Ledger.open().entries()
    assert (entry.state, entry.exit_status, entry.entry_class) == (EntryState.FAILED, 3, EntryClass.LIGHT)


def test_run_returns_75_and_records_tempfail():
    assert _light(75).returncode == 75
    assert Ledger.open().entries()[0].state is EntryState.TEMPFAIL


def test_a_heavy_ticket_with_nothing_running_is_admitted():
    proc = _shim("run", "--ticket", "--", PY, "-c", "pass")
    assert proc.returncode == 0
    assert Ledger.open().entries()[0].entry_class is EntryClass.HEAVY


def test_run_without_a_command_is_a_usage_error():
    proc = _shim("run", "--ticket")
    assert proc.returncode == 2 and "needs a command" in proc.stderr


def test_run_without_ticket_is_refused():
    proc = _shim("run", "--", PY, "-c", "pass")
    assert proc.returncode == 2 and "--ticket" in proc.stderr


def test_run_records_the_label():
    proc = _shim("run", "--ticket", "--label", "L", "--", "true")
    assert proc.returncode == 0
    assert Ledger.open().entries()[0].label == "L"


def test_status_json_prints_one_object_per_entry(capsys):
    _light(0)
    _light(3)
    assert cli.otto_queue.main(["status", "--json"]) == 0
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(r["state"], r["exit_status"], r["argv"][0]) for r in rows] == [("done", 0, PY), ("failed", 3, PY)]
    assert all("label" in r for r in rows)
    assert all("id" in r and "slots" not in r for r in rows)
    assert all("subject" in r and "action" in r and "terminal" in r for r in rows)


def test_status_json_includes_subject_action_and_terminal(capsys):
    Ledger.open().resolve(
        NewEntry(argv=("true",), cwd="/", subject="owner/repo#1",
                 action="review", terminal="term-9"),
        force=False, pid=os.getpid())
    assert cli.otto_queue.main(["status", "--json"]) == 0
    [row] = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert (row["subject"], row["action"], row["terminal"]) == (
        "owner/repo#1", "review", "term-9")


def test_status_json_slots_prints_one_leading_line(capsys):
    ledger = Ledger.open()
    held = ledger.resolve(
        NewEntry(argv=("true",), cwd="/", entry_class=EntryClass.HEAVY),
        force=False, pid=os.getpid())
    try:
        ledger.mark_running(held.entry.id, os.getpid())
        ledger.resolve(
            NewEntry(argv=("true",), cwd="/", kind=EntryKind.JOB,
                     entry_class=EntryClass.LIGHT),
            force=False, pid=None)
        assert cli.otto_queue.main(["status", "--json", "--slots"]) == 0
        lines = capsys.readouterr().out.splitlines()
        header, rows = json.loads(lines[0]), [json.loads(line) for line in lines[1:]]
        policy = cli.otto_queue.machine_policy()
        assert header["slots"] == {
            "heavy": {"running": 1, "limit": policy.limit(EntryClass.HEAVY)},
            "agent": {"running": 0, "limit": policy.limit(EntryClass.AGENT)},
            "light": {"running": 0, "limit": policy.limit(EntryClass.LIGHT)},
        }
        assert header["schema"] == 1
        assert "id" not in header
        assert all("id" in r for r in rows)
        assert {r["entry_class"] for r in rows} == {"heavy", "light"}
    finally:
        held.lease.release()


def test_status_text_shows_the_budget_and_each_entry(capsys):
    _light(0)
    assert cli.otto_queue.main(["status"]) == 0
    first, second = capsys.readouterr().out.splitlines()
    assert first.startswith("heavy 0/") and "agent 0/" in first and "light 0/" in first
    assert "#1" in second and "done" in second and "exit 0" in second


def test_status_text_shows_the_label_instead_of_the_command(capsys):
    proc = _shim("run", "--ticket", "--class", "light", "--label", "nightly-build",
                 "--", PY, "-c", "pass")
    assert proc.returncode == 0
    assert cli.otto_queue.main(["status"]) == 0
    _header, line = capsys.readouterr().out.splitlines()
    assert "nightly-build" in line
    assert PY not in line


def test_cancel_of_an_unknown_entry_exits_1():
    assert cli.otto_queue.main(["cancel", "99"]) == 1


def test_status_on_a_busy_ledger_exits_without_a_traceback(capsys, monkeypatch):
    Ledger.open()
    holder = sqlite3.connect(str(otto_queue.paths.db_path(Ledger.open().root)), isolation_level=None,
                             timeout=0)
    try:
        holder.execute("BEGIN EXCLUSIVE")
        monkeypatch.setattr(core.timeouts, "LOCAL", 0.2)
        code = cli.otto_queue.main(["status"])
        err = capsys.readouterr().err
        assert code == os.EX_TEMPFAIL
        assert "Traceback" not in err
        assert "otto-queue:" in err
    finally:
        holder.close()


def test_ctrl_c_on_the_join_path_exits_130(monkeypatch):
    ledger = Ledger.open()
    held = ledger.resolve(NewEntry(argv=("true",), cwd="/", idem_key="join-k"),
                          force=False, pid=os.getpid())

    def boom(_seconds):
        raise KeyboardInterrupt

    monkeypatch.setattr(otto_queue.ticket.time, "sleep", boom)
    try:
        assert cli.otto_queue.main(
            ["run", "--ticket", "--class", "light", "--key", "join-k", "--", PY, "-c", "pass"]
        ) == core.proc.INTERRUPT_RETURNCODE
    finally:
        held.lease.release()


def test_cancel_stops_a_running_ticket(tmp_path):
    marker = tmp_path / "running"
    proc = subprocess.Popen([str(SHIM), "run", "--ticket", "--class", "light", "--",
                             PY, "-c",
                             f"import pathlib, time; pathlib.Path({str(marker)!r}).write_text('1'); time.sleep(30)"],
                            start_new_session=True)
    try:
        _await_path(marker)
        entry = _await_running()
        assert cli.otto_queue.main(["cancel", str(entry.id)]) == 0
        assert proc.wait(timeout=30) == 128 + signal.SIGTERM
        ended = Ledger.open().get(entry.id)
        assert (ended.state, ended.exit_status) == (EntryState.CANCELLED, 128 + signal.SIGTERM)
    finally:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()


def test_cancel_of_a_finished_entry_exits_1():
    _light(0)
    assert cli.otto_queue.main(["cancel", "1"]) == 1


def test_run_no_reuse_runs_a_finished_key_again():
    _shim("run", "--ticket", "--class", "light", "--key", "k", "--", PY, "-c", "pass")
    _shim("run", "--ticket", "--class", "light", "--key", "k", "--no-reuse", "--", PY, "-c", "pass")
    assert len([e for e in Ledger.open().entries() if e.state is EntryState.DONE]) == 2


def test_job_exec_is_not_advertised():
    proc = _shim("--help")
    assert proc.returncode == 0
    usage = proc.stdout.splitlines()[0]
    assert "job-exec" not in proc.stdout
    assert "job-exec" not in usage
    assert "job-exec" not in SHIM.read_text()


def test_job_exec_runs_a_queued_job():
    entry_id = Ledger.open().resolve(NewEntry(argv=(PY, "-c", "raise SystemExit(4)"), cwd="/", kind=EntryKind.JOB),
                                     force=False, pid=None).entry.id
    assert _shim("job-exec", str(entry_id)).returncode == 4
    assert Ledger.open().get(entry_id).state is EntryState.FAILED


def test_submit_without_a_supervisor_runs_here_and_says_so(tmp_path):
    result = _shim_env(["submit", "--run-here", "--", PY, "-c", "raise SystemExit(3)"], _no_supervisor_env(tmp_path))
    assert result.returncode == 3
    assert "running entry" in result.stderr and "here" in result.stderr and "Could not find service" in result.stderr


def test_submit_without_a_supervisor_adds_and_prints_only_the_id(tmp_path):
    ran = tmp_path / "ran"
    result = _shim_env(["submit", "--", PY, "-c", f"open({str(ran)!r}, 'w')"], _no_supervisor_env(tmp_path))
    entry_id = int(result.stdout.strip())
    entry = Ledger.open().get(entry_id)
    assert result.returncode == 0
    assert (entry.kind, entry.state) == (EntryKind.JOB, EntryState.QUEUED)
    assert not ran.exists()
    assert "otto-queue wait" in result.stderr


def test_submit_then_wait_runs_it_and_exits_with_its_status(tmp_path):
    env = _no_supervisor_env(tmp_path)
    submitted = _shim_env(["submit", "--", PY, "-c", "raise SystemExit(3)"], env)
    entry_id = int(submitted.stdout.strip())
    waited = _shim_env(["wait", str(entry_id)], env)
    assert submitted.returncode == 0
    assert waited.returncode == 3
    assert f"logs/{entry_id}.log" in waited.stderr


def test_wait_on_an_unknown_id_exits_1(tmp_path):
    Ledger.open()
    result = _shim_env(["wait", "999"], _no_supervisor_env(tmp_path))
    assert result.returncode == 1
    assert "no entry 999" in result.stderr


def test_submit_on_a_busy_ledger_exits_75_and_records_nothing(monkeypatch):
    def busy(*_a, **_k):
        raise LedgerBusy("busy")

    monkeypatch.setattr(Ledger, "open", classmethod(busy))
    assert cli.otto_queue.main(["submit", "--", "true"]) == 75


def test_submit_run_here_without_a_supervisor_runs_here(tmp_path):
    result = _shim_env(["submit", "--run-here", "--", PY, "-c", "raise SystemExit(3)"], _no_supervisor_env(tmp_path))
    assert result.returncode == 3
    assert "running entry" in result.stderr


def test_submit_run_here_and_queue_only_are_exclusive():
    with pytest.raises(SystemExit) as exc:
        cli.otto_queue.main(["submit", "--run-here", "--queue-only", "--", "true"])
    assert exc.value.code == 2


def test_submit_queue_only_without_a_supervisor_exits_69_and_runs_nothing(tmp_path):
    ran = tmp_path / "ran"
    result = _shim_env(["submit", "--queue-only", "--", PY, "-c", f"open({str(ran)!r}, 'w')"],
                       _no_supervisor_env(tmp_path))
    assert result.returncode == 69
    assert "withdrew entry" in result.stderr
    assert not ran.exists()


def test_status_shows_a_jobs_kind_and_retry_time(capsys):
    ledger = Ledger.open()
    entry_id = ledger.resolve(NewEntry(argv=("true",), cwd="/", kind=EntryKind.JOB), force=False, pid=None).entry.id
    ledger.mark_running(entry_id, os.getpid())
    ledger.requeue(entry_id, os.EX_TEMPFAIL, time.time() + 600)
    assert cli.otto_queue.main(["status"]) == 0
    line = capsys.readouterr().out.splitlines()[1]
    assert "job" in line and "retry in 10m, attempt 2" in line


def _status_policy(*, hogs=None):
    from admission_support import CFG, HEALTHY
    import otto_queue.admission
    return otto_queue.admission.QueuePolicy(
        CFG, host=lambda: HEALTHY, hogs=hogs or (lambda _t: ()), platform="linux", cores=4)


def _queued_job(*, entry_class=EntryClass.HEAVY, age_s=3600):
    root = otto_queue.paths.queue_root()
    ledger = Ledger.open()
    job = ledger.resolve(
        NewEntry(argv=("true",), cwd="/", kind=EntryKind.JOB, entry_class=entry_class,
                 label="maintenance"),
        force=False, pid=None).entry
    set_columns(root, job.id, created_at=time.time() - age_s)
    return root, job


def test_status_json_marks_an_unclaimed_job_the_worker_is_not_starting(capsys, monkeypatch):
    monkeypatch.setattr(cli.otto_queue, "machine_policy", _status_policy)
    root, _job = _queued_job()
    worker = otto_queue.lease.take_worker(root)
    try:
        assert cli.otto_queue.main(["status", "--json"]) == 0
    finally:
        worker.release()
    row = json.loads(capsys.readouterr().out.splitlines()[0])
    assert "stuck" in row and "never claimed" in row["stuck"]


def test_status_marks_an_unclaimed_job_the_worker_is_not_starting(capsys, monkeypatch):
    monkeypatch.setattr(cli.otto_queue, "machine_policy", _status_policy)
    root, _job = _queued_job()
    worker = otto_queue.lease.take_worker(root)
    try:
        assert cli.otto_queue.main(["status"]) == 0
    finally:
        worker.release()
    line = capsys.readouterr().out.splitlines()[1]
    assert "stuck" in line and "never claimed" in line


def test_status_does_not_mark_heavy_stuck_when_a_hog_blocks_admit(capsys, monkeypatch):
    from otto_queue.hogs import Hog
    hog = Hog(99, "golangci-lint", "agent-maximum", 12)
    monkeypatch.setattr(
        cli.otto_queue, "machine_policy",
        lambda: _status_policy(hogs=lambda _t: (hog,)))
    root, _job = _queued_job()
    worker = otto_queue.lease.take_worker(root)
    try:
        assert cli.otto_queue.main(["status"]) == 0
        text = capsys.readouterr().out
        assert cli.otto_queue.main(["status", "--json"]) == 0
        row = json.loads(capsys.readouterr().out.splitlines()[0])
    finally:
        worker.release()
    assert "never claimed" not in text
    assert "heavy blocked: untracked heavy process: golangci-lint (pid 99, user agent-maximum)" in text.splitlines()[0]
    assert "stuck" not in row


def test_status_text_omits_heavy_blocked_when_host_admits_heavy(capsys, monkeypatch):
    monkeypatch.setattr(cli.otto_queue, "machine_policy", _status_policy)
    Ledger.open()
    assert cli.otto_queue.main(["status"]) == 0
    header = capsys.readouterr().out.splitlines()[0]
    assert header.startswith("heavy 0/")
    assert "heavy blocked:" not in header


def test_status_text_names_host_pressure_when_heavy_is_blocked(capsys, monkeypatch):
    from admission_support import CFG
    import otto_queue.admission
    pressured = otto_queue.admission.HostSample(8 * otto_queue.admission.GB, 45.5, 0.0)
    policy = otto_queue.admission.QueuePolicy(
        CFG, host=lambda: pressured, hogs=lambda _t: (), platform="linux", cores=4)
    monkeypatch.setattr(cli.otto_queue, "machine_policy", lambda: policy)
    Ledger.open()
    assert cli.otto_queue.main(["status"]) == 0
    header = capsys.readouterr().out.splitlines()[0]
    assert "heavy blocked: CPU pressure 45.5% >= 30%" in header


def test_status_still_marks_agent_stuck_when_a_hog_blocks_heavy(capsys, monkeypatch):
    from otto_queue.hogs import Hog
    hog = Hog(99, "golangci-lint", "agent-maximum", 12)
    monkeypatch.setattr(
        cli.otto_queue, "machine_policy",
        lambda: _status_policy(hogs=lambda _t: (hog,)))
    root, _job = _queued_job(entry_class=EntryClass.AGENT)
    worker = otto_queue.lease.take_worker(root)
    try:
        assert cli.otto_queue.main(["status"]) == 0
        assert cli.otto_queue.main(["status", "--json"]) == 0
    finally:
        worker.release()
    out = capsys.readouterr().out
    assert "never claimed" in out
    row = json.loads([ln for ln in out.splitlines() if ln.startswith("{")][0])
    assert "stuck" in row and "never claimed" in row["stuck"]


def test_job_slice_requires_every_child_slice(monkeypatch):
    monkeypatch.setattr(cli.otto_queue.sys, "platform", "linux")
    seen = []

    def usable(name, **_k):
        seen.append(name)
        return name != "workbench-heavy.slice"

    monkeypatch.setattr(otto_queue.supervisor, "scopes_usable", usable)
    assert cli.otto_queue._job_slice("workbench.slice") is None
    assert "workbench-agent.slice" in seen
    assert "workbench-heavy.slice" in seen
    assert "workbench.slice" not in seen


def test_job_slice_when_children_are_usable(monkeypatch):
    monkeypatch.setattr(cli.otto_queue.sys, "platform", "linux")
    monkeypatch.setattr(otto_queue.supervisor, "scopes_usable", lambda *_a, **_k: True)
    assert cli.otto_queue._job_slice("workbench.slice") == "workbench.slice"
