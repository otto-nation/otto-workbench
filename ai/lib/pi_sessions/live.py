"""Which pi sessions are running here: markers from session-brief and unmarkered process matching.

A marker is ``<state>/pi-sessions/live/<pid>.json`` holding a ``Marker``: the
pid, session id and file, cwd, herdr terminal, and when it started.
``record(pid, session_file, header, env)`` writes it and, in a herdr terminal
(``HC_TERMINAL_ID``), labels that terminal ``otto.session=<id>`` — the label the
herdr mods find a live session's terminal by. ``clear(pid)`` removes it;
``markers()`` lists them by pid. ``pi_processes()`` reads every running ``pi``
from one ``ps`` call; ``proc_cwds(pids)`` reads their working directories from
``/proc`` or one ``lsof`` call; ``match_unmarkered(procs, cwds, candidates)``
pairs an unmarkered ``pi`` (started before ``session-brief`` loaded) with a
session file in the same cwd whose header timestamp is within ``PROC_MATCH_S``
seconds after process start (and at most 1 s before, for ``ps`` truncation);
an ambiguous pair (two processes or two files in the same window) is left unmatched.
``running(now, root=)`` returns every live session keyed by session file as a
``Live`` — RSS in MB, idle seconds as *now* minus the session file's mtime, the
terminal, and ``marked`` (False when matched without a marker). A marked pid that
is still alive is excluded from that fallback even before its session file exists.
``Live.close_candidate`` is idle over ``CLOSE_IDLE_S`` (16 h) and RSS over
``CLOSE_RSS_MB`` (200 MB). ``close(pid)`` sends SIGTERM to a live pi after
re-checking its command name; the session file stays.
"""

# ceiling: a marker whose pi died without session_shutdown (SIGKILL, OOM) stays
# on disk and is only ignored, since ps no longer shows a pi at that pid; upgrade
# to pruning dead markers if the directory grows past a few hundred files.
# ceiling: a pi resumed (-c, /resume, --session) before session-brief loaded
# keeps its old header timestamp and is not matched; upgrade if the extension
# stops being loaded at start.

# doc-group: platform

from __future__ import annotations

import json
import os
import signal
import subprocess
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

import core.serde
import core.timeouts
import core.workbench_paths
from pi_sessions.session_file import Header, read_header, session_files

SESSION_LABEL = "otto.session"
CLOSE_IDLE_S = 16 * 3600
CLOSE_RSS_MB = 200
PROC_MATCH_S = 15


@dataclass(frozen=True)
class Proc:
    """One running pi process from ps."""

    pid: int
    rss_kb: int
    started: float


@dataclass(frozen=True)
class Marker:
    """What a running pi recorded about itself at session start."""

    pid: int
    session_id: str
    session_file: str
    cwd: str
    terminal: str
    started_at: str


@dataclass(frozen=True)
class Live:
    """A live session's process facts."""

    pid: int
    rss_mb: int
    idle_s: int
    terminal: str
    marked: bool = True

    @property
    def close_candidate(self) -> bool:
        return self.idle_s > CLOSE_IDLE_S and self.rss_mb > CLOSE_RSS_MB

    def to_json(self) -> dict:
        return {"pid": self.pid, "rss_mb": self.rss_mb, "idle_s": self.idle_s,
                "terminal": self.terminal, "close_candidate": self.close_candidate,
                "marked": self.marked}


def live_dir() -> Path:
    return core.workbench_paths.state_dir() / "pi-sessions" / "live"


def record(pid: int, session_file: Path, header: Header, env: Mapping[str, str], *,
           run: Callable = subprocess.run) -> Marker:
    terminal = env.get("HC_TERMINAL_ID", "")
    marker = Marker(pid=pid, session_id=header.id, session_file=str(session_file), cwd=header.cwd,
                    terminal=terminal, started_at=datetime.now(timezone.utc).isoformat())
    core.serde.write_json(live_dir() / f"{pid}.json", asdict(marker))
    if terminal:
        # Best-effort: an unlabelled terminal only means Open starts nothing new
        # for a live session and says it runs outside herdr.
        try:
            run(["hc", "label", terminal, f"{SESSION_LABEL}={header.id}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=core.timeouts.LOCAL, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return marker


def clear(pid: int) -> None:
    try:
        (live_dir() / f"{pid}.json").unlink(missing_ok=True)
    except OSError:
        return


def _read_marker(path: Path) -> Marker | None:
    try:
        data = json.loads(path.read_text())
        return Marker(pid=int(data["pid"]), session_id=str(data["session_id"]),
                      session_file=str(data["session_file"]), cwd=str(data.get("cwd", "")),
                      terminal=str(data.get("terminal", "")), started_at=str(data.get("started_at", "")))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def markers() -> list[Marker]:
    found = [_read_marker(p) for p in sorted(live_dir().glob("*.json"))]
    return sorted((m for m in found if m is not None), key=lambda m: m.pid)


def _rss_kb_if_pi(pid: int, run: Callable) -> int | None:
    """The pid's RSS in KB when it is running and is `pi`, else None (guards pid reuse)."""
    return rss_kb_if_command(pid, "pi", run)


def rss_kb_if_command(pid: int, command: str, run: Callable) -> int | None:
    """The pid's RSS in KB when it is running and its command name is *command*, else None."""
    try:
        done = run(["ps", "-o", "rss=", "-o", "comm=", "-p", str(pid)], capture_output=True,
                   text=True, timeout=core.timeouts.LOCAL, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    fields = (done.stdout or "").split()
    if done.returncode != 0 or len(fields) < 2 or not fields[0].isdigit():
        return None
    return int(fields[0]) if os.path.basename(fields[1]) == command else None


def _parse_proc(line: str, uid: int) -> Proc | None:
    f = line.split()
    if len(f) < 9 or not f[0].isdigit() or not f[1].isdigit() or not f[2].isdigit():
        return None
    if int(f[1]) != uid:
        return None
    if os.path.basename(f[-1]) != "pi":
        return None
    try:
        started = datetime.strptime(" ".join(f[3:8]), "%a %b %d %H:%M:%S %Y").timestamp()
    except ValueError:
        return None
    return Proc(pid=int(f[0]), rss_kb=int(f[2]), started=started)


def pi_processes(*, run: Callable = subprocess.run, uid: int | None = None) -> dict[int, Proc]:
    if uid is None:
        uid = os.getuid()
    try:
        done = run(["ps", "-A", "-ww", "-o", "pid=,uid=,rss=,lstart=,comm="], capture_output=True,
                   text=True, timeout=core.timeouts.LOCAL, check=False,
                   env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if done.returncode != 0:
        return {}
    procs = (_parse_proc(line, uid) for line in (done.stdout or "").splitlines())
    return {p.pid: p for p in procs if p is not None}


def _procfs_cwds(pids: Iterable[int], proc_root: Path) -> dict[int, str]:
    out: dict[int, str] = {}
    for pid in pids:
        try:
            out[pid] = os.readlink(proc_root / str(pid) / "cwd")
        except OSError:
            continue
    return out


def _parse_lsof_cwds(stdout: str) -> dict[int, str]:
    out: dict[int, str] = {}
    pid: int | None = None
    for line in stdout.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith("n") and pid is not None and line[1:]:
            out[pid] = line[1:]
    return out


def proc_cwds(pids: Iterable[int], *, run: Callable = subprocess.run,
              proc_root: Path = Path("/proc")) -> dict[int, str]:
    wanted = list(pids)
    if not wanted:
        return {}
    if proc_root.is_dir():
        return _procfs_cwds(wanted, proc_root)
    try:
        done = run(["lsof", "-a", "-d", "cwd", "-Fn", "-p", ",".join(map(str, wanted))],
                   capture_output=True, text=True, timeout=core.timeouts.LOCAL, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return _parse_lsof_cwds(done.stdout or "")


def _epoch(ts: str) -> float | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _within_start_window(started: float, header_ts: float) -> float | None:
    # ps lstart truncates to whole seconds, so header_ts can precede started by
    # up to 1 s; a header later than started is bounded by PROC_MATCH_S.
    delta = header_ts - started
    return abs(delta) if -1.0 <= delta <= PROC_MATCH_S else None


def _candidate_pairs(procs: Mapping[int, Proc], cwds: Mapping[int, str],
                     candidates: Iterable[tuple[str, Header]]) -> list[tuple[float, int, str]]:
    proc_real = {pid: os.path.realpath(cwd) for pid, cwd in cwds.items() if pid in procs}
    timed = [(path, os.path.realpath(h.cwd), ts) for path, h in candidates
             if (ts := _epoch(h.timestamp)) is not None]
    pairs = [
        (delta, pid, path)
        for path, want_cwd, header_ts in timed
        for pid, cwd in proc_real.items()
        if cwd == want_cwd and (delta := _within_start_window(procs[pid].started, header_ts)) is not None
    ]
    pairs.sort()
    return pairs


def match_unmarkered(procs: Mapping[int, Proc], cwds: Mapping[int, str],
                     candidates: Iterable[tuple[str, Header]]) -> dict[str, int]:
    pairs = _candidate_pairs(procs, cwds, candidates)
    by_pid: dict[int, int] = {}
    by_path: dict[str, int] = {}
    for _, pid, path in pairs:
        by_pid[pid] = by_pid.get(pid, 0) + 1
        by_path[path] = by_path.get(path, 0) + 1
    # Refuse ambiguous matches: two loose processes in the same cwd and window
    # would risk attaching Close (SIGTERM) to the wrong pi.
    return {path: pid for _, pid, path in pairs if by_pid[pid] == 1 and by_path[path] == 1}


def _mtime(path: str | Path) -> float | None:
    try:
        return os.stat(path).st_mtime
    except OSError:
        return None


def _marked_live(marks: Iterable[Marker], procs: Mapping[int, Proc], now: float) -> dict[str, Live]:
    out: dict[str, Live] = {}
    for marker in marks:
        proc = procs.get(marker.pid)
        mtime = _mtime(marker.session_file) if proc is not None else None
        if proc is None or mtime is None:
            continue
        out[marker.session_file] = Live(
            pid=marker.pid, rss_mb=proc.rss_kb // 1024,
            idle_s=max(0, int(now - mtime)), terminal=marker.terminal, marked=True,
        )
    return out


def _loose_candidates(root: Path, exclude: Mapping[str, Live],
                      min_mtime: float) -> list[tuple[str, Header]]:
    candidates: list[tuple[str, Header]] = []
    for path in session_files(root):
        key = str(path)
        mtime = None if key in exclude else _mtime(path)
        if mtime is None or mtime < min_mtime:
            continue
        header = read_header(path)
        if header is not None:
            candidates.append((key, header))
    return candidates


def running(now: float, *, root: Path | None = None,
            run: Callable = subprocess.run) -> dict[str, Live]:
    procs = pi_processes(run=run)
    marks = markers()
    out = _marked_live(marks, procs, now)
    # Exclude every alive marked pid, even before its session file flushes to
    # disk, so an idle fresh pi cannot be heuristic-matched to another file.
    used = {m.pid for m in marks if m.pid in procs}
    loose = {pid: proc for pid, proc in procs.items() if pid not in used}
    if root is None or not loose:
        return out
    min_mtime = min(p.started for p in loose.values()) - PROC_MATCH_S
    candidates = _loose_candidates(root, out, min_mtime)
    if not candidates:
        return out
    cwds = proc_cwds(loose, run=run)
    for path, pid in match_unmarkered(loose, cwds, candidates).items():
        mtime = _mtime(path)
        if mtime is not None:
            out[path] = Live(
                pid=pid, rss_mb=loose[pid].rss_kb // 1024,
                idle_s=max(0, int(now - mtime)), terminal="", marked=False,
            )
    return out


def close(pid: int, *, run: Callable = subprocess.run, kill: Callable | None = None) -> bool:
    if _rss_kb_if_pi(pid, run) is None:
        return False
    try:
        (kill or os.kill)(pid, signal.SIGTERM)
    except OSError:
        return False
    return True
