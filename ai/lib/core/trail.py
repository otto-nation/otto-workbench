"""Structured trail logging for otto-workbench AI scripts.

Every script appends to one root, ``workbench_paths.trail_dir()``, in a file
named for the emitting event's UTC month. Months past ``TRAIL_KEEP_MONTHS``
are dropped as runs start, so the root stays bounded whatever writes to it.
The --debug flag controls stderr echo only; whether a run is recorded at all
is the caller's ``record`` argument to ``Trail.start``.

One root for every script — ``~/.local/state/workbench/trail/YYYY-MM.jsonl``,
one file per month. ``otto-log recent --repo <org/repo>`` narrows it to one
repo; ``otto-log query --pr <n>`` finds every record for one PR, including the
terminal ``pr_outcome`` event ``pr gc`` writes when the PR merges or closes.

One user command is several runs: ``pr review`` calls ``review``,
which calls ``review-orchestrate``, and each opens its own trail with its own
``invocation``. They are tied together by ``root`` — the invocation of the
outermost recorded run, carried in ``TRAIL_ROOT_ENV`` and recorded on every
event a descendant writes. The variable is process environment, which is what
lets the correlation survive whether the descendant is a child process or an
in-process call: the root is published before a nested ``Trail.start`` reads
it either way. ``otto-log show <root>`` renders
the whole command as one timeline and ``otto-log query --root <id>`` selects it,
while ``--invocation`` still addresses one process on its own.

Every event also carries ``origin``: the pid, the parent pid, the parent's
program name, the terminal (``""`` when there is none), the harness the run
started under, the otto-queue entry it runs under (``queue_entry``, an integer,
when the worker exported one), and the run's own command line, bounded at
``ORIGIN_COMMAND_LIMIT``. It is read once per process in ``Trail.start`` and
copied onto each record, because a launcher can only be named while it is still
alive — a fix pass that wrote into an actively edited worktree could not be
attributed to anything after the fact, and the record it left said what it did
but never who asked. Each field is best-effort and an unanswerable probe is
omitted rather than blanked, so ``event.get("origin", {})`` reads the same for a
run that could not be asked and a record written before the field existed.
``origin`` is optional and so does not move ``schema_version``; ``context``
stays what the run was working on, which readers still compare whole.

The root keeps six months, counting the month in progress
(``TRAIL_KEEP_MONTHS``). Every trail drops what falls outside the horizon as it
opens, so growth is bounded whatever writes to the root, and
``otto-log prune --keep <n>`` sweeps at a horizon you name when a machine is
short of space. A file whose stem is not a month — ``legacy.jsonl``, where the
cutover migration parked the pre-cutover history — is never dropped: its name
cannot place it in time, and nothing appends to it, so it is a fixed size
rather than a source of growth.

Beside the month files, ``trail/artifacts/<YYYY-MM>/`` holds the whole of what a
failing command printed: a record written by ``Trail.failure`` carries only the
tail under ``error`` and points at the artifact under ``log``, so the JSONL stays
readable while nothing is lost. One artifact keeps at most ``ARTIFACT_LIMIT``
bytes (2 MiB) of its command's tail under a line saying what was dropped, and an
artifact month ages out on the same six-month cutoff the JSONL files take — a
record and the output it names go together.
"""

# doc-group: platform

from __future__ import annotations

import argparse
import fcntl
import itertools
import json
import os
import re
import shutil
import sys
import threading
import time
from contextlib import contextmanager, nullcontext
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from uuid import uuid4

import core.proc
import core.timeouts
import core.workbench_paths


# ── Enums ─────────────────────────────────────────────────────────────────

class Level(str, Enum):
    DEBUG = "debug"
    INFO = "info"
    WARN = "warn"
    ERROR = "error"


class EventType(str, Enum):
    ACTION = "action"
    DECISION = "decision"
    SPAN_START = "span_start"
    SPAN_END = "span_end"
    ERROR = "error"
    SUMMARY = "summary"


# ── Constants ─────────────────────────────────────────────────────────────

SCHEMA_VERSION = 1

# Hex characters of a uuid4 an invocation ID keeps. Every script on the machine
# writes into one root, and `otto-log show` loads every month of it that
# retention keeps — so an ID has to stay unique across all of them, not just one
# worktree's file. 8 characters put the birthday bound around 65k invocations,
# and one tool alone logged 9,134 in two months; 48 bits moves the bound to
# 16.7M. Readers match the field whole, so records minted at the old width keep
# resolving.
INVOCATION_HEX_WIDTH = 12

# How a run tells the processes it spawns which invocation they descend from.
# The environment rather than an argument because the spawn sites are not the
# place that knows: `pr` hands its delegates a `--repo-dir` and a `--pr` from
# nine call sites across three files, and a tenth added later would silently
# orphan its child. A child inherits this by existing, so the correlation holds
# however deep the tree goes and whatever spawns what.
TRAIL_ROOT_ENV = "WORKBENCH_TRAIL_ROOT"

# What this module will accept as an inherited root. The variable is ordinary
# process environment, so it can arrive holding anything — an export left in a
# shell profile, a value mangled by a wrapper. A run that cannot trust what it
# read becomes its own root instead, which loses a correlation but never writes
# a `root` that resolves to nothing.
_ROOT_FORMAT = re.compile(r"[0-9a-f]{1,32}\Z")

# How much of a run's own argv is kept. A command line is the most direct answer
# to "what was this run asked to do", and it is also the field most able to grow
# without bound — a fix pass carries `--repo-dir` paths, and a prompt reaches
# some entry points as an argument. Enough to read the subcommand and its
# flags; a reader needing the rest has the pid to correlate on.
ORIGIN_COMMAND_LIMIT = 300

# The otto-queue entry a process runs under, exported by the worker to the job
# and inherited by every process in its tree. core cannot import otto_queue, so
# the name is restated here; `trail_queue_entry_test` fails if the two drift.
QUEUE_ENTRY_ENV = "OTTO_QUEUE_ENTRY"

# How the parent is named. `comm=` rather than `args=`: a parent's own argv can
# carry an agent prompt, and the question this answers is which program spawned
# the run, not how that program was configured. BSD `ps`, which is what this
# machine has; the same flags answer on a Linux runner.
_PARENT_PROBE = ("ps", "-o", "comm=", "-p")

# Which harness a run was started under, in the order a nested one should be
# read: an auto-task spawns a session, so a run inside one is an auto-task run
# before it is a session's.
#
# Names only, never values. Which harness is the question; what the operator
# exported into it is not, and copying a value here would put arbitrary
# environment into a file that other tooling reads back.
_HARNESS_MARKERS = (
    ("WORKBENCH_AUTO_TASK", "auto-task"),
    ("PI_SESSION_ID", "pi"),
    ("CLAUDECODE", "claude-code"),
    ("CLAUDE_CODE_ENTRYPOINT", "claude-code"),
    ("SSH_CONNECTION", "ssh"),
    ("CI", "ci"),
)

# Months of history the root keeps, counting the month in progress. Nothing
# used to drop anything, which was survivable while every writer was a human at
# a keyboard — but a query built to be polled writes on an interval rather than
# at human pace, and every `otto-log` query reads every file it finds. Six
# months covers what anyone actually traces, a run from this cycle or the last
# few; `otto-log prune --keep` overrides it for a one-off sweep.
TRAIL_KEEP_MONTHS = 6

# The stem the month naming produces, and the whole of what retention acts on.
# A stem that does not match — `legacy.jsonl`, where the cutover migration
# parked the pre-cutover history — cannot be placed in time by its name, so a
# reader always reads it and a sweep never drops it. Nothing appends to such a
# file, so it is a fixed size rather than a source of growth; removing one is a
# deliberate `rm`.
MONTH_STEM = re.compile(r"^\d{4}-\d{2}$")

# The action on the one summary event that reports a run's own duration.
# `pr gc` writes a second kind of summary with no duration, so readers select
# the run-end event by action rather than by type.
FINISH_ACTION = "finish"

# The stamp every event's `ts` carries, and the slices of it readers take. The
# offsets are only correct because of the format, so they are stated next to it
# rather than spelled as literals wherever a stamp is cut down.
TS_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
TS_MONTH = slice(0, 7)          # 2026-08 — names the file a record lands in
TS_TO_SECONDS = slice(0, 19)    # 2026-08-17T14:03:07 — a listing's stamp
TS_TIME_OF_DAY = slice(11, 19)  # 14:03:07 — what a rendered line leads with

# Column widths for a rendered event line, each the widest value its field can
# hold. `otto-log` renders the same fields from the same records, so the widths
# live with the enums that bound them rather than being restated per reader. An
# unknown value is padded past, not truncated: a reader's line simply widens.
LEVEL_WIDTH = max(len(level.value) for level in Level)
EVENT_TYPE_WIDTH = max(len(event_type.value) for event_type in EventType)

# Durations are measured with `time.monotonic_ns` and reported in milliseconds.
NS_PER_MS = 1_000_000

# How much of a command's output an event's `data` carries inline. The excerpt
# is the *tail*: a gate that fails prints its banner first and the line naming
# what failed last, so the head is the end with none of the answer in it. It is
# no longer all a later reader gets — `Trail.failure` writes the whole output to
# an artifact and records the path beside this — but it is what a reader sees
# without opening a second file, so it stays generous. Wider than
# `proc.DETAIL_LIMIT`, which bounds what a *console* line quotes back to someone
# who still has the terminal in front of them.
EXCERPT_LIMIT = 500

# Where a failure's full output goes, under the trail root beside the month
# files, and the most of one that is kept. A hook that dumps a whole test suite
# is the case the artifact exists for; a generator looping on its own output is
# not, so the tail is kept and the rest is dropped with a line saying so.
ARTIFACT_DIRNAME = "artifacts"
ARTIFACT_LIMIT = 2 * 1024 * 1024

# ASCII only: the banner's own bytes are what a caller doing byte-budget math
# against the file has to add back on top of `ARTIFACT_LIMIT`, and a
# multi-byte ellipsis would make that arithmetic depend on the character set
# rather than the count `len()` gives you. The resulting ceiling is
# approximate, not exact — the tail is cut on a byte boundary and decoded with
# `errors="replace"`, so a cut landing inside a multi-byte sequence re-encodes
# a couple of bytes larger than the limit it was cut to.
_ARTIFACT_TRUNCATED = "... {dropped} earlier bytes dropped; the last {kept} follow ..."

# What an action may contribute to a filename. An action is free-form — `pr
# rebase` writes `push/force`, and a path separator there would put the artifact
# somewhere nobody looks for it.
_ARTIFACT_NAME = re.compile(r"[^A-Za-z0-9_-]+")

_ANSI_DIM = "\033[2m"
_ANSI_RESET = "\033[0m"
_ANSI_LEVELS = {
    Level.DEBUG: "\033[2m",
    Level.INFO: "\033[1;34m",
    Level.WARN: "\033[1;33m",
    Level.ERROR: "\033[1;31m",
}


# ── Retention ─────────────────────────────────────────────────────────────

def oldest_kept_month(now: datetime, keep_months: int) -> str:
    """The stem of the oldest month a *keep_months* horizon retains.

    Never later than the month *now* falls in, whatever is asked for: a run is
    appending to that file as this is computed, so a horizon that excluded it
    would delete the records of the invocation doing the deleting.
    """
    months = now.year * 12 + now.month - 1 - max(keep_months - 1, 0)
    return f"{months // 12:04d}-{months % 12 + 1:02d}"


def script_name() -> str:
    """The running script's file name, or "unknown" when argv carries none.

    What a record written on this process's behalf names as its ``script``.
    """
    return Path(sys.argv[0]).name if sys.argv and sys.argv[0] else "unknown"


def inherited_root() -> str | None:
    """The invocation this process descends from, or None when it is the root.

    None for the outermost run and for anything launched outside a trailed one
    — a delegate invoked by hand is its own root, which is the same answer.
    A value that is not shaped like an invocation ID is discarded rather than
    recorded: see ``_ROOT_FORMAT``.
    """
    value = os.environ.get(TRAIL_ROOT_ENV, "").strip()
    return value if _ROOT_FORMAT.match(value) else None


def _parent_command(ppid: int) -> str:
    """The parent's program name, or "" when it cannot be read.

    Through `proc.run` rather than `subprocess` directly, so the shared timeout
    bound applies: a `ps` that hangs must not hold up the run whose first record
    this is. `proc.run` only guards a timeout, not a missing binary, so a `ps`
    that is absent from PATH (a minimal container image, a sandboxed runner
    without procps) is caught here the same way a failing one already is —
    left out rather than bringing down the run whose first record this is.
    """
    try:
        r = core.proc.run([*_PARENT_PROBE, str(ppid)], timeout=core.timeouts.QUICK)
    except OSError:
        return ""
    return r.stdout.strip() if r.ok else ""


def _tty_name() -> str | None:
    """The terminal on stdin, "" when there is none, or None when unaskable.

    Three answers rather than two, and the distinction carries the weight: ""
    is a run with no terminal, which is what an unattended one looks like, while
    None is a probe that could not be made and asserts nothing either way. A
    single blank string would spell both, and a reader could not tell the
    evidence from the absence of it.
    """
    try:
        return os.ttyname(sys.stdin.fileno())
    except OSError:
        # A real descriptor that is not a terminal — a pipe, a file, /dev/null.
        return ""
    except (AttributeError, ValueError):
        # stdin replaced by an object with no true descriptor, which pytest's
        # capture does on every test in this repo. Nothing was asked.
        return None


def _harness() -> str:
    """Which agent harness this run was started under, or "" for none known."""
    for var, name in _HARNESS_MARKERS:
        if os.environ.get(var):
            return name
    return ""


def process_origin() -> dict:
    """Who started this process, as far as it can be established from inside it.

    Read once per run rather than per event: none of it can change while the
    process lives, and a copy on every record would multiply one fact by the
    dozens a review writes.

    `parent` is captured here, at start, because that is the only moment the
    parent is guaranteed to still exist. A fix pass that wrote to an actively
    edited worktree was unattributable precisely because everything identifying
    its launcher was asked for after it had gone.

    Every field is best-effort, and one that cannot be read is left out rather
    than guessed at — attribution naming the wrong parent is worse than none.
    """
    origin: dict = {"pid": os.getpid(), "ppid": os.getppid()}
    parent = _parent_command(os.getppid())
    if parent:
        origin["parent"] = parent
    tty = _tty_name()
    if tty is not None:
        origin["tty"] = tty
    harness = _harness()
    if harness:
        origin["harness"] = harness
    # Only a well-formed id: a stray export must not put a non-integer on the wire.
    entry = os.environ.get(QUEUE_ENTRY_ENV, "")
    if entry.isascii() and entry.isdigit():
        origin["queue_entry"] = int(entry)
    if sys.argv:
        origin["command"] = " ".join(sys.argv)[:ORIGIN_COMMAND_LIMIT]
    return origin


def artifacts_dir() -> Path:
    """Where the full output of a failure is kept, by month.

    A function rather than a constant because every workbench root resolves per
    call — see `core.workbench_paths`. A module-level binding would freeze
    whichever root was live when the first importer loaded this module, and
    every test that re-points the state root would have to patch it by name.
    """
    return core.workbench_paths.trail_dir() / ARTIFACT_DIRNAME


def prune_trail(keep_months: int = TRAIL_KEEP_MONTHS) -> list[Path]:
    """Drop every month older than the horizon; return the files and artifact
    directories that went.

    Runs as each trail opens, so it costs one readdir per retained month — less
    than the records the run is about to write. A path that is already gone is
    not an error: two runs sweeping at once is the ordinary case, not a race
    worth reporting.
    """
    cutoff = oldest_kept_month(datetime.now(timezone.utc), keep_months)
    try:
        files = sorted(core.workbench_paths.trail_dir().glob("*.jsonl"))
    except OSError:
        # Same reading as `otto-log`'s discovery: a root that is not there yet
        # holds nothing to drop, and a root that cannot be read is not one to
        # start deleting from.
        return []
    removed = []
    for path in files:
        if not MONTH_STEM.match(path.stem) or path.stem >= cutoff:
            continue
        try:
            path.unlink()
        except OSError:
            continue
        removed.append(path)
    removed.extend(_prune_artifacts(cutoff))
    return removed


def _prune_artifacts(cutoff: str) -> list[Path]:
    """Drop every artifact month older than *cutoff*; return what went.

    The same horizon the month files take, computed once by the caller: an
    artifact outliving the record that points at it is a file nothing can name,
    and a record outliving its artifact is a pointer that resolves to nothing.
    """
    try:
        months = sorted(p for p in artifacts_dir().iterdir() if p.is_dir())
    except OSError:
        # Same reading as the month files above: a root that is not there yet
        # holds nothing to drop, and one that cannot be read is not one to start
        # deleting from.
        return []
    dropped = []
    for month in months:
        if not MONTH_STEM.match(month.name) or month.name >= cutoff:
            continue
        shutil.rmtree(month, ignore_errors=True)
        if not month.exists():
            dropped.append(month)
    return dropped


def _bounded(output: str) -> str:
    """*output*, or its last `ARTIFACT_LIMIT` bytes under a line saying so.

    The tail rather than the head, for the same reason the excerpt takes the
    tail: output this long is a gate that ran a suite, and the verdict is the
    last thing it said.
    """
    raw = output.encode()
    if len(raw) <= ARTIFACT_LIMIT:
        return output
    kept = raw[-ARTIFACT_LIMIT:].decode(errors="replace")
    banner = _ARTIFACT_TRUNCATED.format(dropped=len(raw) - ARTIFACT_LIMIT,
                                        kept=ARTIFACT_LIMIT)
    return f"{banner}\n{kept}"


# ── Event ─────────────────────────────────────────────────────────────────

@dataclass
class TrailEvent:
    ts: str
    schema_version: int
    invocation: str
    # The invocation of the outermost recorded run in this process tree, and
    # absent on that run's own events: it is its own root, so a reader takes
    # `root or invocation` and a record written before this field existed reads
    # correctly as a run that answers only for itself.
    root: str | None
    script: str
    level: Level
    event_type: EventType
    action: str
    detail: str
    context: dict
    reason: str | None = None
    span: str | None = None
    duration_ms: int | None = None
    data: dict | None = None
    # Who started the process that wrote this, captured once at `Trail.start`.
    # Absent on records written before this field existed, and only then:
    # `pid`/`ppid` are set unconditionally, so a recorded run always carries at
    # least those even when every best-effort sub-field (`parent`, `tty`,
    # `harness`, `command`) failed. `event.get("origin", {})` reads a pre-cutover
    # record the same as one that was never trailed.
    origin: dict | None = None

    def to_json(self) -> str:
        d = asdict(self)
        d["level"] = self.level.value
        d["event_type"] = self.event_type.value
        d = {k: v for k, v in d.items() if v is not None}
        return json.dumps(d, separators=(",", ":"))


# ── Trail ─────────────────────────────────────────────────────────────────

_emit_lock = threading.Lock()


class SpanOutcome:
    """A verdict a span's body records without raising.

    A span ends `failed` when its body raises. A body that finishes and returns
    a non-zero status has not raised, so it hands `Trail.span` one of these and
    marks it: `outcome.result(rc)` records the failure when *rc* is non-zero and
    gives *rc* back, so `rc = outcome.result(run())` reads as the call it wraps.
    """

    def __init__(self) -> None:
        self.failed = False

    def fail(self) -> None:
        self.failed = True

    def result(self, code: int) -> int:
        if code != 0:
            self.fail()
        return code


class Trail:
    def __init__(
        self,
        script: str,
        context: dict,
        invocation: str,
        debug: bool,
        start_ns: int,
        record: bool = True,
        root: str | None = None,
        origin: dict | None = None,
    ):
        self._origin = origin
        self._script = script
        self._context = context
        self.invocation = invocation
        self._root = root
        self._debug = debug
        self._start_ns = start_ns
        self._record = record
        self._finished = False
        # Named per artifact rather than per action: one invocation fails more
        # than once — a refused push, the commit that tries to fix it, the retry
        # — and the action alone would have them overwrite each other. `next` on
        # a count is atomic, so this needs no lock; it must not take `_emit_lock`,
        # which `_emit` holds and which is not reentrant.
        self._artifacts = itertools.count(1)

    @classmethod
    def start(cls, script: str, context: dict, debug: bool = False, *,
              record: bool = True) -> Trail:
        """Open a trail for one invocation.

        ``record=False`` opens one that writes nothing. An invocation that
        resolves no subject and takes no lock reads the state root, prints, and
        returns — there is no action for an audit trail to hold, and a query
        built to be polled would otherwise write two records a tick into the
        file every `otto-log` query then reads. Such a run sweeps nothing and
        creates nothing either: it leaves the root exactly as it found it.

        ``--debug`` echoes either way, because the flag is about watching what a
        run decided rather than about what is worth keeping.

        The root is published process-wide, which is what lets a spawned child
        inherit it without every spawn site knowing to pass it. The cost is that
        two *unrelated* top-level runs in one process would nest the second
        under the first: nothing distinguishes "a child inherited this" from "a
        sibling set it a moment ago". Every entry point opens exactly one trail
        in ``main()``, so this is a constraint on how to call it rather than a
        live bug — a caller that genuinely needs two independent roots in one
        process has to clear ``TRAIL_ROOT_ENV`` between them.
        """
        debug = debug or os.environ.get("WORKBENCH_DEBUG", "") == "1"
        if record:
            core.workbench_paths.trail_dir().mkdir(parents=True, exist_ok=True)
            prune_trail()
        invocation = uuid4().hex[:INVOCATION_HEX_WIDTH]
        root = inherited_root()
        if record:
            # Published after the root is read, so this run's own children
            # descend from it while it still descends from whatever spawned it.
            # Only a recorded run publishes: an unrecorded one writes nothing to
            # be the root of, and adopting its ID would point every child at a
            # parent no query can resolve.
            os.environ[TRAIL_ROOT_ENV] = root or invocation
        return cls(
            script=script,
            context=context,
            invocation=invocation,
            debug=debug,
            start_ns=time.monotonic_ns(),
            record=record,
            root=root,
            # Only a recorded run is probed. An unrecorded one writes nothing to
            # carry the answer, so asking would spend a subprocess on a field
            # that reaches no file.
            origin=process_origin() if record else None,
        )

    def _append(self, event: TrailEvent) -> None:
        # The month comes from the event, not from the run: a run crossing a
        # month boundary writes each record to the file its timestamp names.
        path = core.workbench_paths.trail_dir() / f"{event.ts[TS_MONTH]}.jsonl"
        # The flock covers the other processes appending to the same file —
        # `pr` and the script it spawned. A short write — NFS, a signal, an
        # rlimit — splits a record across two write() calls, and without the
        # flock the other process's append can land in the gap between them.
        with open(path, "a") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            f.write(event.to_json() + "\n")

    def _emit(self, event: TrailEvent) -> None:
        # _emit_lock covers this process's worker threads, for both halves: a
        # record is written and echoed before another thread's is.
        with _emit_lock:
            if self._record:
                self._append(event)
            if self._debug:
                self._echo_stderr(event)

    def _echo_stderr(self, event: TrailEvent) -> None:
        ts_short = event.ts[TS_TIME_OF_DAY]
        level_color = _ANSI_LEVELS.get(event.level, "")
        level_str = event.level.value.upper().ljust(LEVEL_WIDTH)
        etype = event.event_type.value.ljust(EVENT_TYPE_WIDTH)
        parts = [f"{_ANSI_DIM}[trail]{_ANSI_RESET} {ts_short} {level_color}{level_str}{_ANSI_RESET} {etype} {event.action}"]
        if event.detail:
            parts.append(f" — {event.detail}")
        if event.reason:
            parts.append(f" (reason: {event.reason})")
        if event.duration_ms is not None:
            parts.append(f" ({event.duration_ms}ms)")
        print("".join(parts), file=sys.stderr, flush=True)

    def _make_event(
        self,
        level: Level,
        event_type: EventType,
        action: str,
        detail: str,
        reason: str | None = None,
        span: str | None = None,
        duration_ms: int | None = None,
        data: dict | None = None,
        context: dict | None = None,
    ) -> TrailEvent:
        return TrailEvent(
            ts=datetime.now(timezone.utc).strftime(TS_FORMAT),
            schema_version=SCHEMA_VERSION,
            invocation=self.invocation,
            root=self._root,
            script=self._script,
            level=level,
            event_type=event_type,
            action=action,
            detail=detail,
            # Merged into a new dict rather than updated in place: the run's own
            # context has to survive an event that names a different subject.
            context={**self._context, **context} if context is not None else self._context,
            reason=reason,
            span=span,
            duration_ms=duration_ms,
            data=data,
            origin=self._origin,
        )

    @property
    def root(self) -> str:
        """The invocation identifying the whole user command this run is part of.

        Its own when it is the outermost run, so a caller correlating work
        across the tree — the ID a console line prints for `otto-log show` —
        gets an answer that resolves either way, rather than the None the
        recorded field holds on a root's own events.
        """
        return self._root or self.invocation

    @property
    def context(self) -> dict:
        """A copy of the subject this run opened against — repo, PR, branch.

        Every record already carries it, so a caller that needs the same
        attribution for something the trail does not write — a usage ledger
        entry, say — reads it here rather than keeping a second copy of what
        ``start`` was handed.
        """
        return dict(self._context)

    def info(self, action: str, detail: str, data: dict | None = None) -> None:
        self._emit(self._make_event(Level.INFO, EventType.ACTION, action, detail, data=data))

    def decision(self, action: str, detail: str, *, reason: str, data: dict | None = None) -> None:
        self._emit(self._make_event(Level.INFO, EventType.DECISION, action, detail, reason=reason, data=data))

    def error(self, action: str, detail: str, data: dict | None = None) -> None:
        self._emit(self._make_event(Level.ERROR, EventType.ERROR, action, detail, data=data))

    def failure(self, action: str, detail: str, *, output: str,
                data: dict | None = None) -> Path | None:
        """Record a failure, keeping the whole of what the command printed.

        The event carries the tail of *output* under `error`, its line count
        under `output_lines`, and the path to all of it under `log`, relative to
        the trail root. Those three keys are reserved: they are merged over
        *data*, so a caller passing one of them loses it. Returns the artifact
        path so the caller can name it on the console, or None when nothing was
        written — an unrecorded trail, a root that could not be written to, or
        an *output* that is empty or whitespace only, which has no `log` key
        either.

        This is the one owner of the excerpt: a call site that slices the output
        itself picks its own end and its own bound, which is how a refused push
        came to record the banner of a hook and not its verdict.
        """
        path = self._write_artifact(action, output)
        recorded = {
            "error": core.proc.tail(output, limit=EXCERPT_LIMIT),
            "output_lines": len(output.splitlines()),
        }
        if path is not None:
            recorded["log"] = str(path.relative_to(core.workbench_paths.trail_dir()))
        self.error(action, detail, data={**(data or {}), **recorded})
        return path

    def _write_artifact(self, action: str, output: str) -> Path | None:
        """Write *output* whole under the artifacts root; None if nothing was."""
        if not output.strip():
            # A blank AI response reaches here often enough to carry its own
            # retry hint. A recorded path to an empty file reads as output that
            # was kept, and both `otto-log show` and the console advertise it as
            # the whole of what the command said.
            return None
        if not self._record:
            # `start` promises an unrecorded run leaves the root exactly as it
            # found it, which has to include the artifacts under it.
            return None
        month = datetime.now(timezone.utc).strftime(TS_FORMAT)[TS_MONTH]
        name = _ARTIFACT_NAME.sub("-", action).strip("-") or "failure"
        path = (artifacts_dir() / month /
                f"{self.invocation}-{next(self._artifacts)}-{name}.log")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(_bounded(output))
        except OSError:
            # A full disk must not turn a refused push into a crash. The event
            # still carries the tail, which is everything a record held before
            # artifacts existed.
            return None
        return path

    def warn(self, action: str, detail: str, data: dict | None = None) -> None:
        self._emit(self._make_event(Level.WARN, EventType.ACTION, action, detail, data=data))

    def debug(self, action: str, detail: str, data: dict | None = None) -> None:
        self._emit(self._make_event(Level.DEBUG, EventType.ACTION, action, detail, data=data))

    @contextmanager
    def span(self, name: str, *, data: dict | None = None,
             outcome: SpanOutcome | None = None):
        """Record the start and end of *name*, with its duration on the end.

        *data* rides on both events, so a reader holding only the end can say
        what the span was. A body that raises marks the end event
        ``failed: true`` and re-raises: the end is written either way, and
        without the mark a failed span reads like one that finished. A body that
        finishes but did not succeed marks the *outcome* it passed in, and the
        end carries the same ``failed: true``.
        """
        start_ns = time.monotonic_ns()
        self._emit(self._make_event(Level.INFO, EventType.SPAN_START, name, "", span=name, data=data))
        failed = False
        try:
            yield
        except BaseException:
            failed = True
            raise
        finally:
            elapsed_ms = (time.monotonic_ns() - start_ns) // NS_PER_MS
            failed = failed or (outcome is not None and outcome.failed)
            end_data = {**(data or {}), "failed": True} if failed else data
            self._emit(self._make_event(
                Level.INFO, EventType.SPAN_END, name, "",
                span=name, duration_ms=elapsed_ms, data=end_data,
            ))

    def summary(self, action: str, detail: str, *, data: dict | None = None,
                context: dict | None = None) -> None:
        """A terminal record about something other than this run's own duration.

        `context` names the event's subject when it is not the run's — `pr gc`
        writes one of these per pruned PR, and `otto-log query --pr N` has to
        find the record for N rather than for the gc run.
        """
        self._emit(self._make_event(
            Level.INFO, EventType.SUMMARY, action, detail, data=data, context=context))

    def finish(self) -> None:
        """Record the invocation's summary, once.

        A second call is a no-op: a caller that finishes the trail before an exec that never
        returns still has its own finally run when the exec fails.
        """
        if self._finished:
            return
        self._finished = True
        elapsed_ms = (time.monotonic_ns() - self._start_ns) // NS_PER_MS
        self._emit(self._make_event(
            Level.INFO, EventType.SUMMARY, FINISH_ACTION, "", duration_ms=elapsed_ms))


# ── Optional-trail helpers ────────────────────────────────────────────────

# A library function several frames below an entry point takes its trail as a
# parameter, and the entry point may not have opened one. These say "record
# this if anything is recording" so each such module does not carry its own
# copy of the same None check.


def terr(trail: Trail | None, action: str, detail: str, **kwargs) -> None:
    if trail:
        trail.error(action, detail, **kwargs)


def tfail(trail: Trail | None, action: str, detail: str, **kwargs) -> Path | None:
    return trail.failure(action, detail, **kwargs) if trail else None


def tinfo(trail: Trail | None, action: str, detail: str, **kwargs) -> None:
    if trail:
        trail.info(action, detail, **kwargs)


def twarn(trail: Trail | None, action: str, detail: str, **kwargs) -> None:
    if trail:
        trail.warn(action, detail, **kwargs)


def tdecision(trail: Trail | None, action: str, detail: str, **kwargs) -> None:
    if trail:
        trail.decision(action, detail, **kwargs)


def tspan(trail: Trail | None, name: str, *, data: dict | None = None,
          outcome: SpanOutcome | None = None):
    """The trail's span, or a no-op context manager when there is no trail."""
    return trail.span(name, data=data, outcome=outcome) if trail else nullcontext()


def billed_to(trail: Trail | None) -> dict[str, str | None]:
    """The repo and PR an AI call bills to in the usage ledger.

    Read from the trail rather than passed down beside it: the call sites sit
    several frames below the resolved context and the trail already holds the
    same subject, so the signatures between them do not each grow two
    parameters that only get forwarded.
    """
    context = trail.context if trail else {}
    pr = context.get("pr")
    return {"repo": context.get("repo"), "pr": str(pr) if pr else None}


# ── One-shot record ─────────────────────────────────────────────────────

# What `record` will write, which is a subset of what `Trail` can. A debug
# event is for watching a run that is already instrumented, and the callers
# here have no run to watch; a span needs two events around work this process
# is not doing.
RECORD_LEVELS = ("info", "warn", "error")


def record_event(
    script: str,
    action: str,
    *,
    detail: str = "",
    level: str = "info",
    data: dict | None = None,
    repo: str | None = None,
    pr: int | None = None,
    debug: bool = False,
) -> str:
    """Write one event to the trail on behalf of a caller that cannot.

    Every Python entry point opens its own `Trail`. The callers this is for
    cannot: the shell scripts that close out a dream or a retro, and the agent
    running the phases between the scan and the close, which has a terminal and
    no process of its own to instrument. Without it the trail holds what the
    scan found and nothing about what was done with it.

    The run inherits `WORKBENCH_TRAIL_ROOT` like any other, so a record written
    from inside a larger command is filed under that command rather than as an
    orphan of its own.

    No `finish` event follows: this process's duration measures the write, not
    the work being recorded, and a 4ms figure beside a consolidation that took
    an hour is worse than no figure at all.
    """
    context = {}
    if repo:
        context["repo"] = repo
    if pr is not None:
        context["pr"] = pr
    trail = Trail.start(script=script, context=context, debug=debug)
    writers = {
        "info": lambda: trail.summary(action, detail, data=data),
        "warn": lambda: trail.warn(action, detail, data=data),
        "error": lambda: trail.error(action, detail, data=data),
    }
    writers[level]()
    return trail.invocation


# ── Argparse helper ───────────────────────────────────────────────────────

def add_trail_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--debug", action="store_true", help="Echo trail events to stderr")
