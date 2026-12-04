"""Untracked heavy processes: the hog scan `QueuePolicy` refuses HEAVY on.

A hog is a live process matching `heavy_argv.heavy_name` that is not this
process (or an ancestor), not a descendant of a running HEAVY ledger row, and
not in an `otto-queue-<id>-` / `otto-queue-ticket-<id>-` cgroup whose id is a
running HEAVY entry. Linux reads `/proc`; macOS runs `ps`. A scan error is
empty, never a crash.
"""

# doc-group: queue

from __future__ import annotations

import os
import pwd
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import core.log
import core.proc
import core.timeouts
from otto_queue.heavy_argv import heavy_name

HOG_REASON_PREFIX = "untracked heavy process: "

_UNIT_RE = re.compile(r"otto-queue-(?:ticket-)?(\d+)-")
_PS_ARGV = ["ps", "-ww", "-axo", "pid=,ppid=,uid=,etime=,args="]


@dataclass(frozen=True)
class Hog:
    """One untracked heavy process."""

    pid: int
    name: str
    user: str
    age_s: int


@dataclass(frozen=True)
class TrackedHeavy:
    """Running HEAVY ledger rows: their PIDs and entry ids."""

    pids: frozenset[int]
    entry_ids: frozenset[int]


@dataclass(frozen=True)
class _Proc:
    pid: int
    ppid: int
    argv: tuple[str, ...]
    uid: int
    age_s: int
    cgroup: str


def format_hog_reason(hog: Hog) -> str:
    """Stable wait reason for *hog*; age is omitted so polls do not churn."""
    return f"{HOG_REASON_PREFIX}{hog.name} (pid {hog.pid}, user {hog.user})"


def format_hog_detail(hog: Hog) -> str:
    """Wait detail for *hog*, including elapsed age."""
    return f"{HOG_REASON_PREFIX}{hog.name} (pid {hog.pid}, user {hog.user}, {hog.age_s}s)"


def scan(tracked: TrackedHeavy = TrackedHeavy(frozenset(), frozenset()), *,
         proc_root: Path = Path("/proc"),
         platform: str = sys.platform) -> tuple[Hog, ...]:
    """Live untracked heavy processes on this host, oldest-pid first."""
    if platform.startswith("linux"):
        procs = _linux_procs(proc_root)
    elif platform == "darwin":
        procs = _darwin_procs()
    else:
        return ()
    return _hogs_from(procs, tracked)


def _hogs_from(procs: tuple[_Proc, ...], tracked: TrackedHeavy) -> tuple[Hog, ...]:
    parents = {proc.pid: proc.ppid for proc in procs}
    exempt = _ancestors(os.getpid(), parents) | _descendants(tracked.pids, parents)
    found: list[Hog] = []
    for proc in procs:
        if proc.pid in exempt:
            continue
        if _cgroup_tracked(proc.cgroup, tracked.entry_ids):
            continue
        name = heavy_name(proc.argv)
        if name is None:
            continue
        found.append(Hog(proc.pid, name, _user(proc.uid), proc.age_s))
    found.sort(key=lambda hog: hog.pid)
    return tuple(found)


def _ancestors(pid: int, parents: dict[int, int]) -> set[int]:
    seen: set[int] = set()
    while pid and pid not in seen:
        seen.add(pid)
        pid = parents.get(pid, 0)
    return seen


def _descendants(roots: frozenset[int], parents: dict[int, int]) -> set[int]:
    children: dict[int, list[int]] = {}
    for pid, ppid in parents.items():
        children.setdefault(ppid, []).append(pid)
    exempt: set[int] = set()
    stack = list(roots)
    while stack:
        pid = stack.pop()
        if pid in exempt:
            continue
        exempt.add(pid)
        stack.extend(children.get(pid, ()))
    return exempt


def _cgroup_tracked(cgroup: str, entry_ids: frozenset[int]) -> bool:
    match = _UNIT_RE.search(cgroup)
    return match is not None and int(match.group(1)) in entry_ids


def _user(uid: int) -> str:
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return str(uid)


def _read(path: Path) -> str:
    try:
        return path.read_text()
    except OSError:
        return ""


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        return b""


def _clk_tck() -> int:
    try:
        clk = int(os.sysconf("SC_CLK_TCK"))
    except (ValueError, OSError, TypeError):
        return 100
    return clk if clk > 0 else 100


def _uptime_s(proc_root: Path) -> float:
    try:
        return float(_read(proc_root / "uptime").split()[0])
    except (IndexError, ValueError):
        return 0.0


def _parse_stat(raw: str) -> tuple[int, int] | None:
    close = raw.rfind(")")
    if close < 0:
        return None
    fields = raw[close + 1:].split()
    if len(fields) < 20:
        return None
    try:
        return int(fields[1]), int(fields[19])
    except ValueError:
        return None


def _uid_field(line: str) -> int:
    try:
        return int(line.split()[1])
    except (IndexError, ValueError):
        return 0


def _parse_uid(status: str) -> int:
    for line in status.splitlines():
        if line.startswith("Uid:"):
            return _uid_field(line)
    return 0


def _argv_of(raw: bytes) -> tuple[str, ...]:
    if not raw:
        return ()
    parts = raw.split(b"\0")
    if parts and parts[-1] == b"":
        parts = parts[:-1]
    return tuple(p.decode("utf-8", "replace") for p in parts)


def _linux_procs(proc_root: Path) -> tuple[_Proc, ...]:
    uptime = _uptime_s(proc_root)
    clk = _clk_tck()
    found: list[_Proc] = []
    try:
        names = os.listdir(proc_root)
    except OSError:
        return ()
    for name in names:
        if not name.isdigit():
            continue
        proc = _linux_one(proc_root / name, int(name), uptime, clk)
        if proc is not None:
            found.append(proc)
    return tuple(found)


def _linux_one(d: Path, pid: int, uptime: float, clk: int) -> _Proc | None:
    parsed = _parse_stat(_read(d / "stat"))
    if parsed is None:
        return None
    ppid, start_ticks = parsed
    age_s = max(0, int(uptime - start_ticks / clk))
    return _Proc(
        pid=pid, ppid=ppid, argv=_argv_of(_read_bytes(d / "cmdline")),
        uid=_parse_uid(_read(d / "status")), age_s=age_s,
        cgroup=_read(d / "cgroup"),
    )


def _parse_etime(text: str) -> int:
    days = 0
    rest = text
    if "-" in rest:
        day_s, rest = rest.split("-", 1)
        try:
            days = int(day_s)
        except ValueError:
            return 0
    parts = rest.split(":")
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return 0
    if len(nums) == 2:
        hours, minutes, seconds = 0, nums[0], nums[1]
    elif len(nums) == 3:
        hours, minutes, seconds = nums
    else:
        return 0
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def _darwin_procs() -> tuple[_Proc, ...]:
    try:
        result = core.proc.run(_PS_ARGV, timeout=core.timeouts.QUICK)
    except OSError as exc:
        core.log.warn(f"otto-queue: hog scan failed: {exc}")
        return ()
    if not result.ok:
        core.log.warn(f"otto-queue: hog scan failed: ps exited {result.returncode}")
        return ()
    found: list[_Proc] = []
    for line in result.stdout.splitlines():
        proc = _darwin_line(line)
        if proc is not None:
            found.append(proc)
    return tuple(found)


def _darwin_line(line: str) -> _Proc | None:
    parts = line.split(None, 4)
    if len(parts) < 5:
        return None
    try:
        pid, ppid, uid = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None
    return _Proc(
        pid=pid, ppid=ppid, argv=tuple(parts[4].split()),
        uid=uid, age_s=_parse_etime(parts[3]), cgroup="",
    )
