"""`otto-queue submit --follow`: queue the job, then wait for it and exit with its status."""

import os
import stat
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from otto_queue.ledger import Ledger  # noqa: E402
from otto_queue.model import EntryState  # noqa: E402

SHIM = REPO_ROOT / "ai" / "bin" / "otto-queue"
PY = sys.executable


def _no_supervisor_env(tmp_path):
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for name in ("systemctl", "launchctl"):
        path = stubs / name
        path.write_text('#!/usr/bin/env bash\necho "Could not find service otto-queue-worker" >&2\nexit 5\n')
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return {**os.environ, "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}"}


def _shim(tmp_path, *args):
    return subprocess.run([str(SHIM), *args], capture_output=True, text=True, timeout=120,
                          env=_no_supervisor_env(tmp_path))


def test_follow_prints_the_id_then_exits_with_the_jobs_status(tmp_path):
    result = _shim(tmp_path, "submit", "--follow", "--class", "light", "--wait", "60", "--", PY, "-c", "print('job output'); raise SystemExit(3)")
    entry_id = int(result.stdout.strip())
    entry = Ledger.open().get(entry_id)
    assert result.returncode == 3
    assert (entry.state, entry.exit_status) == (EntryState.FAILED, 3)


def test_follow_exits_0_when_the_job_succeeds(tmp_path):
    result = _shim(tmp_path, "submit", "--follow", "--class", "light", "--wait", "60", "--", PY, "-c", "pass")
    assert result.returncode == 0
    assert Ledger.open().get(int(result.stdout.strip())).state is EntryState.DONE


def test_without_follow_submit_returns_before_the_job_runs(tmp_path):
    ran = tmp_path / "ran"
    result = _shim(tmp_path, "submit", "--class", "light", "--", PY, "-c", f"open({str(ran)!r}, 'w')")
    assert result.returncode == 0
    assert Ledger.open().get(int(result.stdout.strip())).state is EntryState.QUEUED
    assert not ran.exists()
