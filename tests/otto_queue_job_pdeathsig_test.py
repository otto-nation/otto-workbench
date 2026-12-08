"""A job's command dies with its runner: `core.signal_relay.run_child(die_with_parent=True)`."""

import contextlib
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

PY = sys.executable

CHILD = "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(60)"

RUNNER = """
import sys
sys.path.insert(0, sys.argv[1])
import core.signal_relay
core.signal_relay.run_child([sys.executable, "-c", sys.argv[2], sys.argv[3]],
                            die_with_parent=(sys.argv[4] == "1"))
"""


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A killed child is a zombie until init reaps it; /proc says so.
    with contextlib.suppress(OSError):
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    return True


def _await(predicate, what):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    pytest.fail(what)


def _kill_runner_and_report(tmp_path, die_with_parent):
    pidfile = tmp_path / "child.pid"
    runner = subprocess.Popen([PY, "-c", RUNNER, str(LIB_DIR), CHILD, str(pidfile),
                               "1" if die_with_parent else "0"])
    try:
        _await(lambda: pidfile.exists() and pidfile.read_text(), "the command never started")
        child = int(pidfile.read_text())
        runner.send_signal(signal.SIGKILL)
        runner.wait(timeout=20)
        time.sleep(1.0)
        return child, _alive(child)
    finally:
        with contextlib.suppress(OSError, ValueError):
            os.kill(int(pidfile.read_text()), signal.SIGKILL)
        runner.kill()


# platform-only: PR_SET_PDEATHSIG is a Linux prctl
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="PR_SET_PDEATHSIG is Linux-only")
def test_a_command_dies_when_its_runner_is_sigkilled(tmp_path):
    _child, alive = _kill_runner_and_report(tmp_path, die_with_parent=True)
    assert alive is False


# platform-only: PR_SET_PDEATHSIG is a Linux prctl
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="PR_SET_PDEATHSIG is Linux-only")
def test_without_die_with_parent_a_sigkilled_runner_leaves_the_command_running(tmp_path):
    _child, alive = _kill_runner_and_report(tmp_path, die_with_parent=False)
    assert alive is True


# platform-only: PR_SET_PDEATHSIG is a Linux prctl
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="PR_SET_PDEATHSIG is Linux-only")
def test_a_queued_jobs_command_dies_when_its_runner_is_sigkilled(tmp_path):
    import otto_queue.ledger
    import otto_queue.model

    pidfile = tmp_path / "child.pid"
    entry_id = otto_queue.ledger.Ledger.open().resolve(
        otto_queue.model.NewEntry(argv=(PY, "-c", CHILD, str(pidfile)), cwd="/",
                                  kind=otto_queue.model.EntryKind.JOB),
        force=False, pid=None).entry.id
    runner = subprocess.Popen([str(REPO_ROOT / "ai" / "bin" / "otto-queue"), "job-exec", str(entry_id)])
    try:
        _await(lambda: pidfile.exists() and pidfile.read_text(), "the job's command never started")
        child = int(pidfile.read_text())
        runner.send_signal(signal.SIGKILL)
        runner.wait(timeout=20)
        time.sleep(1.0)
        assert _alive(child) is False
    finally:
        with contextlib.suppress(OSError, ValueError):
            os.kill(int(pidfile.read_text()), signal.SIGKILL)
        runner.kill()
