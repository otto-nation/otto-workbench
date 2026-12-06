"""Tests for otto_queue.hogs: untracked heavy processes and QueuePolicy hog gates."""

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import core.proc  # noqa: E402
import core.timeouts  # noqa: E402
import otto_queue.admission  # noqa: E402
import otto_queue.hogs  # noqa: E402
from admission_support import CFG, HEALTHY  # noqa: E402
from otto_queue.hogs import (  # noqa: E402
    HOG_REASON_PREFIX, Hog, TrackedHeavy, format_hog_detail, format_hog_reason, scan)
from otto_queue.ledger import Ledger  # noqa: E402
from otto_queue.model import EntryClass, NewEntry  # noqa: E402

CLK = 100
UPTIME_S = 10.0
START_TICKS = 100
AGE_S = int(UPTIME_S - START_TICKS / CLK)


def _stat(pid: int, comm: str, ppid: int, starttime: int = START_TICKS) -> str:
    rest = ["S", str(ppid), *["0"] * 17, str(starttime)]
    return f"{pid} ({comm}) {' '.join(rest)}\n"


def _write_proc(proc_root: Path, pid: int, *, comm: str, ppid: int, argv: list[str],
                uid: int = 501, starttime: int = START_TICKS, cgroup: str = "0::/\n") -> None:
    d = proc_root / str(pid)
    d.mkdir(parents=True)
    (d / "stat").write_text(_stat(pid, comm, ppid, starttime))
    (d / "cmdline").write_bytes(b"\0".join(a.encode() for a in argv) + b"\0")
    (d / "status").write_text(f"Uid:\t{uid}\t{uid}\t{uid}\t{uid}\n")
    (d / "cgroup").write_text(cgroup)


def _linux_tree(proc_root: Path) -> None:
    (proc_root / "uptime").write_text(f"{UPTIME_S} 0.00\n")
    self_pid = os.getpid()
    _write_proc(proc_root, 1, comm="systemd", ppid=0, argv=["/sbin/init"])
    _write_proc(proc_root, 10, comm="go", ppid=1, argv=["go", "test", "./..."])
    _write_proc(proc_root, self_pid, comm="python3", ppid=10,
                argv=["golangci-lint", "run"])
    _write_proc(proc_root, 50, comm="Web Content", ppid=1,
                argv=["/usr/lib/firefox", "-contentproc"])
    _write_proc(proc_root, 60, comm="golangci-lint-v", ppid=1,
                argv=["/usr/local/bin/golangci-lint-v2", "run"])
    _write_proc(proc_root, 200, comm="go", ppid=1, argv=["go", "test", "./..."])
    _write_proc(proc_root, 201, comm="golangci-lint", ppid=200,
                argv=["golangci-lint", "run"])
    _write_proc(proc_root, 300, comm="golangci-lint", ppid=1,
                argv=["golangci-lint", "run"],
                cgroup="0::/workbench.slice/otto-queue-7-1.scope\n")
    _write_proc(proc_root, 301, comm="go", ppid=1, argv=["go", "test", "./..."],
                cgroup="0::/workbench.slice/otto-queue-ticket-8-2.scope\n")
    _write_proc(proc_root, 302, comm="golangci-lint", ppid=1,
                argv=["golangci-lint", "run"],
                cgroup="0::/workbench.slice/otto-queue-9-1.scope\n")
    _write_proc(proc_root, 400, comm="golangci-lint", ppid=1,
                argv=["golangci-lint", "run"])
    _write_proc(proc_root, 500, comm="golangci-lint", ppid=1, uid=0,
                argv=["golangci-lint", "run"])


@pytest.fixture
def pw_names(monkeypatch):
    def fake_pw(uid):
        if uid == 0:
            return SimpleNamespace(pw_name="root")
        return SimpleNamespace(pw_name="agent-maximum")

    monkeypatch.setattr(otto_queue.hogs.pwd, "getpwuid", fake_pw)
    monkeypatch.setattr(os, "sysconf", lambda name: CLK if name == "SC_CLK_TCK" else os.sysconf(name))


def test_format_hog_reason_is_stable_and_omits_age():
    hog = Hog(pid=99, name="golangci-lint", user="agent-maximum", age_s=12)
    reason = format_hog_reason(hog)
    assert reason == "untracked heavy process: golangci-lint (pid 99, user agent-maximum)"
    assert reason.startswith(HOG_REASON_PREFIX)
    assert "12" not in reason
    assert format_hog_detail(hog) == (
        "untracked heavy process: golangci-lint (pid 99, user agent-maximum, 12s)")


def test_linux_scan_reports_untracked_hogs_and_exempts_the_rest(tmp_path, pw_names):
    proc_root = tmp_path / "proc"
    proc_root.mkdir()
    _linux_tree(proc_root)
    tracked = TrackedHeavy(pids=frozenset({200}), entry_ids=frozenset({7, 8}))
    found = scan(tracked, proc_root=proc_root, platform="linux")
    assert tuple(h.pid for h in found) == (60, 302, 400, 500)
    assert all(h.name == "golangci-lint" for h in found)
    assert all(h.age_s == AGE_S for h in found)
    by_pid = {h.pid: h for h in found}
    assert by_pid[60].user == "agent-maximum"
    assert by_pid[500].user == "root"


def test_macos_scan_parses_etime_formats(monkeypatch, pw_names):
    stdout = (
        f"  60   1  501     01:23 /usr/local/bin/golangci-lint run\n"
        f"  70   1  501   1:02:03 go test ./...\n"
        f"  80   1  501 2-03:04:05 tasks lint go\n"
        f"{os.getpid():>4}   1  501     00:01 golangci-lint run\n"
    )

    def fake_run(cmd, *, timeout, **_kw):
        assert timeout == core.timeouts.QUICK
        assert cmd[:3] == ["ps", "-ww", "-axo"]
        return core.proc.CmdResult(returncode=0, stdout=stdout)

    monkeypatch.setattr(core.proc, "run", fake_run)
    found = scan(platform="darwin")
    assert tuple((h.pid, h.name, h.age_s) for h in found) == (
        (60, "golangci-lint", 83),
        (70, "go test", 3723),
        (80, "tasks lint", 2 * 86400 + 3 * 3600 + 4 * 60 + 5),
    )


@pytest.mark.parametrize("result", [
    core.proc.CmdResult(returncode=1, stderr="ps: failed"),
    "raise",
])
def test_macos_scan_fails_open_on_ps_error(monkeypatch, result):
    warned = []
    monkeypatch.setattr("core.log.warn", warned.append)

    def fake_run(cmd, *, timeout, **_kw):
        if result == "raise":
            raise OSError("ps missing")
        return result

    monkeypatch.setattr(core.proc, "run", fake_run)
    assert scan(platform="darwin") == ()
    assert warned


def test_running_heavy_returns_running_heavy_pids_and_ids():
    ledger = Ledger.open()
    heavy = ledger.resolve(
        NewEntry(argv=("true",), cwd="/", entry_class=EntryClass.HEAVY),
        force=False, pid=None).entry
    agent = ledger.resolve(
        NewEntry(argv=("true",), cwd="/", entry_class=EntryClass.AGENT),
        force=False, pid=None).entry
    ledger.resolve(
        NewEntry(argv=("true",), cwd="/", entry_class=EntryClass.HEAVY),
        force=False, pid=None)
    ledger.mark_running(heavy.id, 4242)
    ledger.mark_running(agent.id, 4343)
    tracked = ledger.running_heavy()
    assert tracked.pids == frozenset({4242})
    assert tracked.entry_ids == frozenset({heavy.id})


def _hog_policy(hogs, **kw):
    return otto_queue.admission.QueuePolicy(
        CFG, host=lambda: HEALTHY, hogs=hogs, platform="linux", cores=4, **kw)


def test_queue_policy_refuses_heavy_on_a_hog_for_both_host_room_values():
    hog = Hog(99, "golangci-lint", "agent-maximum", 12)
    calls = []

    def fake_hogs(tracked):
        calls.append(tracked)
        return (hog,)

    policy = _hog_policy(fake_hogs)
    for host_room in (True, False):
        verdict = policy.verdict(EntryClass.HEAVY, 0, host_room=host_room)
        assert verdict.admit is False
        assert verdict.reason == format_hog_reason(hog)
        assert "12" not in verdict.reason
        assert verdict.reason.startswith(HOG_REASON_PREFIX)
    assert policy.last_hog() == hog


def test_queue_policy_does_not_scan_hogs_for_agent_or_light():
    calls = []

    def fake_hogs(tracked):
        calls.append(tracked)
        return (Hog(99, "golangci-lint", "agent-maximum", 12),)

    policy = _hog_policy(fake_hogs)
    assert policy.verdict(EntryClass.AGENT, 0).admit
    assert policy.verdict(EntryClass.LIGHT, 0).admit
    assert calls == []


def test_queue_policy_caches_hog_scans_within_ttl(monkeypatch):
    hog = Hog(99, "golangci-lint", "agent-maximum", 12)
    calls = []
    now = {"t": 0.0}

    def fake_hogs(tracked):
        calls.append(1)
        return (hog,)

    monkeypatch.setattr(otto_queue.admission.time, "monotonic", lambda: now["t"])
    policy = _hog_policy(fake_hogs, hog_ttl_s=1.5)
    assert not policy.verdict(EntryClass.HEAVY, 0).admit
    now["t"] = 1.4
    assert not policy.verdict(EntryClass.HEAVY, 0, host_room=False).admit
    assert len(calls) == 1
    now["t"] = 1.5
    assert not policy.verdict(EntryClass.HEAVY, 0).admit
    assert len(calls) == 2
