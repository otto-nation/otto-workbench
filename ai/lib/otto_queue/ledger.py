"""The per-machine ledger: one SQLite file holding every entry the queue has accepted.

`state_dir()/queue/queue.db`, stdlib `sqlite3`, in WAL mode, so a reader
(`otto-queue status`) never blocks a writer. A connection is opened per
operation and closed after it, so no process holds the file between calls —
an idle holder blocks WAL checkpoints, and each retry needs a fresh connection.
A read-modify-write runs under `BEGIN IMMEDIATE`: two processes deciding
about the same key are serialized by SQLite's own write lock. SQLITE_BUSY,
SQLITE_LOCKED and SQLITE_PROTOCOL (including a `locking protocol` message
with no code) are `LedgerBusy`; every operation retries them with jittered
backoff for `TRANSIENT_RETRY_S` on a fresh connection, a write as a whole.
`reap_orphans` reads first and takes a write transaction only when it found
an orphan, so idle waiters do not hammer `BEGIN IMMEDIATE`.

Schema changes are additive only. `MIGRATIONS[n]` takes a ledger from version
n to n+1. Each statement creates something that did not exist or adds a
column — never renames, drops or repurposes one — and a test holds every
statement to that. The stored version is checked on every open:

| Stored version | What open does |
|---|---|
| older than this code | applies the missing migrations and records the new version |
| this code's | nothing |
| newer (newer code on this machine, mid-sync) | uses it as it is; never writes the version backwards |
| not a number | refuses with `LedgerError` |

A newer ledger is safe to use because every reader names its columns and
every new column is nullable or defaulted. A row whose kind, class or state
this code does not know was written by newer code, and readers skip it rather
than crash.

`resolve` is where idempotency lives. A keyed request matching a `done` entry
is REUSED (its recorded status is the answer, and nothing runs). One matching
a live entry is JOINED. Anything else, or any request with `force`, is a new
`queued` row: a ticket's row holds its lease from the same transaction. Only
`done` counts as already done; a failed, cancelled or tempfail entry is run
again. Orphans are reaped first, so a dead holder's row is not joined for
long: the joiner reaps it and resolves again. An orphaned ticket becomes
`failed` with no exit status, and an orphaned running job goes back to
`queued` for the worker, until it has run `MAX_JOB_ATTEMPTS` times, when it is
`failed`. A job that exits 75 is put back by `requeue` with `not_before` set;
`next_job` does not offer it before then. `label` is an optional display
string stored beside `not_before`; `resolve` never matches on it. Only the retry-rank
inheritance of an unkeyed ticket compares it, beside cwd and argv.
`subject`, `action` and `terminal` are optional structured facts about the work
(`owner/repo#N`, the `pr` subcommand, the herdr pane); they are never used to match.
`resolve(reuse=False)` joins a live entry but never answers from a `done` one.
`claim_as_ticket` converts a still-queued job into a ticket for the process
that holds its lease while `submit --queue-only` withdraws it.

Compaction (`compact`, run by the worker) prunes terminal rows past a
retention, keeping the newest `done` row of each key, and truncates the WAL
with `wal_checkpoint(TRUNCATE)`, so the WAL does not grow without bound under
readers that never let the last-close checkpoint run.
"""

# doc-group: queue

from __future__ import annotations

import contextlib
import itertools
import json
import random
import sqlite3
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import core.proc
import core.timeouts
import otto_queue.lease
import otto_queue.paths
from otto_queue.hogs import TrackedHeavy
from otto_queue.model import (
    LIVE_STATES,
    MAX_JOB_ATTEMPTS,
    PRIORITY_NORMAL,
    PRIORITY_STEP_S,
    Entry,
    EntryClass,
    EntryKind,
    EntryState,
    NewEntry,
    state_for_exit,
)

# Finished rows `entries()` returns beside the live ones: enough for `status` to
# show what just ended without reading the whole history.
RECENT_TERMINAL = 20

# How long after a ticket ends `tempfail` a retry of the same work inherits its
# original queue rank (`queued_at`) instead of re-entering at the tail.
RETRY_PLACE_WINDOW_S = 1800.0

# Single owner for admission ordering across `_first_waiting_id` and `next_job`.
# Lower effective queue time runs first: +10 priority equals PRIORITY_AGING_S
# earlier arrival, so aged lower-priority entries overtake fresh high-priority
# ones and never starve. Ties break by oldest id.
_QUEUE_ORDER = "(COALESCE(queued_at, created_at) - priority * ?) ASC, id ASC"

MIGRATIONS: tuple[tuple[str, ...], ...] = (
    (
        "CREATE TABLE IF NOT EXISTS entries ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " kind TEXT NOT NULL,"
        " entry_class TEXT NOT NULL,"
        " idem_key TEXT,"
        " argv TEXT NOT NULL,"
        " cwd TEXT NOT NULL,"
        " env_allow TEXT NOT NULL DEFAULT '[]',"
        " state TEXT NOT NULL,"
        " attempts INTEGER NOT NULL DEFAULT 0,"
        " exit_status INTEGER,"
        " log_path TEXT,"
        " result TEXT,"
        " pid INTEGER,"
        " created_at REAL NOT NULL,"
        " started_at REAL,"
        " finished_at REAL)",
        "CREATE INDEX IF NOT EXISTS entries_by_key ON entries (idem_key, state)",
        "CREATE INDEX IF NOT EXISTS entries_by_state ON entries (state, entry_class)",
    ),
    ("ALTER TABLE entries ADD COLUMN not_before REAL",),
    ("ALTER TABLE entries ADD COLUMN label TEXT",),
    (
        "ALTER TABLE entries ADD COLUMN subject TEXT",
        "ALTER TABLE entries ADD COLUMN action TEXT",
        "ALTER TABLE entries ADD COLUMN terminal TEXT",
    ),
    (
        "ALTER TABLE entries ADD COLUMN priority INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE entries ADD COLUMN queued_at REAL",
    ),
)

_VERSION_KEY = "schema_version"

# The live states as SQL parameters, and the placeholder list that takes them.
_LIVE = tuple(sorted(state.value for state in LIVE_STATES))
_LIVE_IN = "(" + ", ".join("?" for _ in _LIVE) + ")"

# The terminal states as SQL parameters. Compaction prunes only these, never
# "anything not live": a state newer code adds may be live, and this code must
# not delete rows it does not understand.
_TERMINAL = tuple(sorted(state.value for state in EntryState if not state.live))
_TERMINAL_IN = "(" + ", ".join("?" for _ in _TERMINAL) + ")"

# Finished rows older than the cutoff, except the newest `done` row of each key:
# that row is what stops paid work running twice, and a key has no time window.
_PRUNABLE = (f"SELECT id FROM entries WHERE state IN {_TERMINAL_IN} "
             "AND COALESCE(finished_at, created_at) < ? AND id NOT IN ("
             "SELECT MAX(id) FROM entries WHERE state = ? AND idem_key IS NOT NULL GROUP BY idem_key) "
             "ORDER BY id")

_COMPACTED_KEY = "compacted_at"
_SET_META = ("INSERT INTO meta (name, value) VALUES (?, ?) "
             "ON CONFLICT(name) DO UPDATE SET value = excluded.value")


class LedgerError(RuntimeError):
    """Raised by any ledger operation (open or later): unwritable, not
    SQLite, or a version that is not a number."""


class LedgerBusy(LedgerError):
    """Raised by any ledger operation (open or later) that stayed
    SQLITE_BUSY, SQLITE_LOCKED or SQLITE_PROTOCOL past the deadline."""


# sqlite3 busy-handler wait on each connection attempt. Zero so the retry
# deadline (LOCAL on open, TRANSIENT_RETRY_S per operation), not each attempt,
# bounds the wait.
_OPEN_BUSY_TIMEOUT = 0.0

# Pause between SQLITE_BUSY retries while opening.
_OPEN_BUSY_POLL_S = 0.05

# How long a ledger operation retries SQLITE_BUSY / LOCKED / PROTOCOL before
# raising LedgerBusy. SQLite does not call the busy handler for PROTOCOL, so
# connect(timeout=) never waits those out; this loop is the wait.
TRANSIENT_RETRY_S = 60.0
_TRANSIENT_START_S = 0.025
_TRANSIENT_CAP_S = 1.0


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _backoff(delay: float) -> float:
    return delay * random.uniform(0.5, 1.5)


def _connect(root: Path, *, timeout: float) -> sqlite3.Connection:
    conn = sqlite3.connect(str(otto_queue.paths.db_path(root)),
                           timeout=timeout, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


# Primary-byte codes SQLite can raise under contention. SQLITE_PROTOCOL is not
# handed to the busy handler, so a timeout= on connect never waits it out.
_TRANSIENT_PRIMARY = frozenset({
    sqlite3.SQLITE_BUSY,
    sqlite3.SQLITE_LOCKED,
    sqlite3.SQLITE_PROTOCOL,
})


def _is_busy(exc: BaseException) -> bool:
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    code = getattr(exc, "sqlite_errorcode", None)
    if code is not None:
        # Extended codes (BUSY_SNAPSHOT, LOCKED_SHAREDCACHE) share the primary
        # byte; WAL open races raise those too.
        return (code & 0xFF) in _TRANSIENT_PRIMARY
    name = getattr(exc, "sqlite_errorname", None) or ""
    if name in {"SQLITE_BUSY", "SQLITE_LOCKED", "SQLITE_PROTOCOL"}:
        return True
    if name.startswith("SQLITE_BUSY_") or name.startswith("SQLITE_LOCKED_"):
        return True
    return "locking protocol" in str(exc).lower()


def _translate(root: Path, exc: sqlite3.Error) -> LedgerError:
    path = otto_queue.paths.db_path(root)
    if _is_busy(exc):
        return LedgerBusy(f"cannot use {path}: queue busy")
    return LedgerError(f"cannot use {path}: {exc}")


def _call(conn: sqlite3.Connection, fn: Callable[[sqlite3.Connection], object], *,
          write: bool) -> object:
    if not write:
        return fn(conn)
    with _transaction(conn):
        return fn(conn)


def _attempt(root: Path, fn: Callable[[sqlite3.Connection], object], *,
             write: bool) -> object:
    conn = _connect(root, timeout=_OPEN_BUSY_TIMEOUT)
    try:
        return _call(conn, fn, write=write)
    finally:
        conn.close()


def _continue_transient(root: Path, exc: sqlite3.Error, deadline: float,
                        delay: float) -> float:
    if not _is_busy(exc) or time.monotonic() >= deadline:
        raise _translate(root, exc) from exc
    remaining = deadline - time.monotonic()
    _sleep(min(_backoff(delay), remaining))
    return min(delay * 2, _TRANSIENT_CAP_S)


def _run(root: Path, fn: Callable[[sqlite3.Connection], object], *, write: bool = False):
    """Run *fn* on a fresh connection; retry a transient failure as a whole."""
    deadline = time.monotonic() + TRANSIENT_RETRY_S
    delay = _TRANSIENT_START_S
    while True:
        try:
            return _attempt(root, fn, write=write)
        except sqlite3.Error as exc:
            delay = _continue_transient(root, exc, deadline, delay)


@contextlib.contextmanager
def _transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def _stored_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT value FROM meta WHERE name = ?", (_VERSION_KEY,)).fetchone()
    if row is None:
        return 0
    try:
        return int(row["value"])
    except ValueError as exc:
        raise LedgerError(f"{_VERSION_KEY} is not a number: {row['value']!r}") from exc


def _apply_migrations(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
    stored = _stored_version(conn)
    for statement in itertools.chain.from_iterable(MIGRATIONS[stored:]):
        conn.execute(statement)
    if stored < len(MIGRATIONS):
        conn.execute(_SET_META, (_VERSION_KEY, str(len(MIGRATIONS))))


def _open_schema(conn: sqlite3.Connection) -> None:
    # WAL persists in the file. Setting it again is the open that races under
    # SQLITE_BUSY; skip it when a previous open already left the file in WAL.
    # A filesystem that refuses WAL answers its old mode, which still works,
    # only with readers blocking a writer.
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    if str(mode).lower() != "wal":
        conn.execute("PRAGMA journal_mode=WAL")
    with _transaction(conn):
        _apply_migrations(conn)


def _try_open(root: Path) -> sqlite3.OperationalError | None:
    """Open and migrate; return a SQLITE_BUSY error to retry, or None if ready."""
    try:
        with contextlib.closing(_connect(root, timeout=_OPEN_BUSY_TIMEOUT)) as conn:
            _open_schema(conn)
    except sqlite3.OperationalError as exc:
        if _is_busy(exc):
            return exc
        raise
    return None


def _wait_open(root: Path) -> None:
    deadline = time.monotonic() + core.timeouts.LOCAL
    while True:
        last = _try_open(root)
        if last is None:
            return
        if time.monotonic() >= deadline:
            path = otto_queue.paths.db_path(root)
            raise LedgerBusy(f"cannot open {path}: queue busy") from last
        time.sleep(_OPEN_BUSY_POLL_S)


def _row(conn: sqlite3.Connection, entry_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()


def _entry(row: sqlite3.Row | None) -> Entry | None:
    """*row* as an `Entry`; None for no row, or for a kind, class or state newer code wrote."""
    if row is None:
        return None
    try:
        kind = EntryKind(row["kind"])
        entry_class = EntryClass(row["entry_class"])
        state = EntryState(row["state"])
    except ValueError:
        return None
    return Entry(id=row["id"], kind=kind, entry_class=entry_class, idem_key=row["idem_key"],
                 argv=tuple(json.loads(row["argv"])), cwd=row["cwd"],
                 env_allow=tuple(json.loads(row["env_allow"])), state=state,
                 attempts=row["attempts"], exit_status=row["exit_status"],
                 log_path=row["log_path"], result=row["result"], pid=row["pid"],
                 created_at=row["created_at"], started_at=row["started_at"],
                 finished_at=row["finished_at"], not_before=row["not_before"],
                 label=row["label"], subject=row["subject"], action=row["action"],
                 terminal=row["terminal"],
                 priority=row["priority"] if row["priority"] is not None else PRIORITY_NORMAL,
                 queued_at=row["queued_at"])


def _first_waiting_id(conn: sqlite3.Connection, entry_class: EntryClass, jobs: bool,
                      moment: float) -> int | None:
    row = conn.execute(
        "SELECT id FROM entries WHERE state = ? AND entry_class = ? "
        "AND (kind = ? OR (? AND kind = ? AND (not_before IS NULL OR not_before <= ?))) "
        f"ORDER BY {_QUEUE_ORDER} LIMIT 1",
        (EntryState.QUEUED.value, entry_class.value, EntryKind.TICKET.value, int(jobs),
         EntryKind.JOB.value, moment, PRIORITY_STEP_S),
    ).fetchone()
    return None if row is None else row["id"]


class Outcome(StrEnum):
    """How `Ledger.resolve` answered a request."""

    NEW = "new"
    JOINED = "joined"
    REUSED = "reused"


@dataclass(frozen=True)
class Resolution:
    """`resolve`'s answer: the entry, and for a NEW ticket the lease it now holds."""

    outcome: Outcome
    entry: Entry
    lease: otto_queue.lease.Lease | None = None


def _match(conn: sqlite3.Connection, key: str, reuse: bool) -> Resolution | None:
    done = None if not reuse else conn.execute(
        "SELECT * FROM entries WHERE idem_key = ? AND state = ? ORDER BY id DESC LIMIT 1",
        (key, EntryState.DONE.value)).fetchone()
    if (entry := _entry(done)) is not None:
        return Resolution(Outcome.REUSED, entry)
    live = conn.execute(f"SELECT * FROM entries WHERE idem_key = ? AND state IN {_LIVE_IN} "
                        "ORDER BY id DESC LIMIT 1", (key, *_LIVE)).fetchone()
    if (entry := _entry(live)) is not None:
        return Resolution(Outcome.JOINED, entry)
    return None


def _inherited_queued_at(conn: sqlite3.Connection, new: NewEntry,
                         argv_json: str, now: float) -> float | None:
    """Carry forward rank from an immediately preceding `tempfail` ticket retry."""
    if new.kind is not EntryKind.TICKET or (not new.argv and not new.label):
        return None
    if new.idem_key is not None:
        # A keyed ticket is the same work only under the same key.
        match, params = "idem_key = ?", (new.idem_key,)
    else:
        match = "idem_key IS NULL AND argv = ? AND COALESCE(label, '') = ?"
        params = (argv_json, new.label or "")
    row = conn.execute(
        "SELECT state, created_at, queued_at, finished_at FROM entries "
        f"WHERE kind = ? AND entry_class = ? AND cwd = ? AND {match} "
        f"AND state IN {_TERMINAL_IN} ORDER BY id DESC LIMIT 1",
        (EntryKind.TICKET.value, new.entry_class.value, new.cwd, *params, *_TERMINAL),
    ).fetchone()
    if row is None or row["state"] != EntryState.TEMPFAIL.value:
        return None
    finished = row["finished_at"]
    if finished is None or now - finished > RETRY_PLACE_WINDOW_S:
        return None
    return row["queued_at"] if row["queued_at"] is not None else row["created_at"]


def _insert(conn: sqlite3.Connection, new: NewEntry, pid: int | None) -> int:
    now = time.time()
    argv_json = json.dumps(list(new.argv))
    queued_at = _inherited_queued_at(conn, new, argv_json, now)
    cur = conn.execute(
        "INSERT INTO entries (kind, entry_class, idem_key, argv, cwd, env_allow, state, pid, "
        "created_at, label, subject, action, terminal, priority, queued_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (new.kind.value, new.entry_class.value, new.idem_key, argv_json,
         new.cwd, json.dumps(list(new.env_allow)), EntryState.QUEUED.value, pid, now,
         new.label, new.subject, new.action, new.terminal, new.priority, queued_at))
    return cur.lastrowid


def _end_orphan(conn: sqlite3.Connection, entry: Entry) -> None:
    if entry.kind is EntryKind.JOB and entry.attempts < MAX_JOB_ATTEMPTS:
        conn.execute("UPDATE entries SET state = ?, pid = NULL, not_before = NULL WHERE id = ?",
                     (EntryState.QUEUED.value, entry.id))
        return
    conn.execute("UPDATE entries SET state = ?, finished_at = ? WHERE id = ?",
                 (EntryState.FAILED.value, time.time(), entry.id))


def _resolve_tx(
    root: Path,
    conn: sqlite3.Connection,
    new: NewEntry,
    force: bool,
    reuse: bool,
    pid: int | None,
    taken: list[otto_queue.lease.Lease],
) -> Resolution:
    match = None if force or not new.idem_key else _match(conn, new.idem_key, reuse)
    if match is not None:
        return match
    entry_id = _insert(conn, new, pid)
    lease = (otto_queue.lease.take(root, entry_id)
             if new.kind is EntryKind.TICKET else None)
    if lease is not None:
        taken.append(lease)
    return Resolution(Outcome.NEW, _entry(_row(conn, entry_id)), lease)


def _remove_files(root: Path, entry_id: int) -> None:
    """A pruned entry's lease, log and progress record; ids are never reused, so nothing else can own them."""
    for path in (otto_queue.paths.lease_path(root, entry_id), otto_queue.paths.log_path(root, entry_id),
                 otto_queue.paths.progress_path(root, entry_id)):
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)


def _claim_tx(root: Path, conn: sqlite3.Connection, entry_id: int, pid: int,
              taken: list[otto_queue.lease.Lease]) -> Resolution | None:
    cur = conn.execute("UPDATE entries SET kind = ?, pid = ? WHERE id = ? AND kind = ? AND state = ?",
                       (EntryKind.TICKET.value, pid, entry_id, EntryKind.JOB.value, EntryState.QUEUED.value))
    if cur.rowcount != 1:
        return None
    taken.append(otto_queue.lease.take(root, entry_id))
    return Resolution(Outcome.NEW, _entry(_row(conn, entry_id)), taken[0])


class Ledger:
    """The ledger under `root` — `otto_queue.paths.queue_root()` unless a caller names one."""

    def __init__(self, root: Path):
        self.root = root

    @classmethod
    def open(cls, root: Path | None = None) -> Ledger:
        """Create the ledger or bring it forward; `LedgerError` when that cannot be done.

        Raises `LedgerBusy` when the ledger stays busy past `core.timeouts.LOCAL`.
        """
        root = root or otto_queue.paths.queue_root()
        try:
            root.mkdir(parents=True, exist_ok=True)
            _wait_open(root)
        except (OSError, sqlite3.Error) as exc:
            raise LedgerError(f"cannot open {otto_queue.paths.db_path(root)}: {exc}") from exc
        return cls(root)

    def schema_version(self) -> int:
        return _run(self.root, _stored_version)

    def get(self, entry_id: int) -> Entry | None:
        return _run(self.root, lambda conn: _entry(_row(conn, entry_id)))

    def states(self, ids: Sequence[int]) -> dict[int, EntryState]:
        """Each known id's current state, one connection; missing ids are omitted."""
        wanted = tuple(ids)
        if not wanted:
            return {}
        placeholders = "(" + ", ".join("?" for _ in wanted) + ")"

        def read(conn):
            rows = conn.execute(
                f"SELECT id, state FROM entries WHERE id IN {placeholders}", wanted)
            found = {}
            for row in rows:
                try:
                    found[row["id"]] = EntryState(row["state"])
                except ValueError:
                    continue
            return found

        return _run(self.root, read)

    def entries(self, *, recent: int = RECENT_TERMINAL) -> list[Entry]:
        """Every live entry and the *recent* newest finished ones, oldest first."""
        def read(conn):
            live = conn.execute(f"SELECT * FROM entries WHERE state IN {_LIVE_IN}", _LIVE).fetchall()
            ended = conn.execute(f"SELECT * FROM entries WHERE state NOT IN {_LIVE_IN} "
                                 "ORDER BY id DESC LIMIT ?", (*_LIVE, recent)).fetchall()
            return live, ended
        live, ended = _run(self.root, read)
        rows = sorted([*live, *ended], key=lambda r: r["id"])
        return [e for e in map(_entry, rows) if e is not None]

    def count_failed_since(self, since: float) -> int:
        """How many entries ended `failed` with `finished_at` at or after *since*.

        Counts the whole ledger, not the capped recent list `entries()` returns.
        """
        def read(conn):
            return conn.execute(
                "SELECT COUNT(*) AS n FROM entries WHERE state = ? AND finished_at >= ?",
                (EntryState.FAILED.value, since),
            ).fetchone()["n"]
        return _run(self.root, read)

    def count_running(self, entry_class: EntryClass) -> int:
        """How many live rows of *entry_class* are `running`."""
        def read(conn):
            return conn.execute(
                "SELECT COUNT(*) AS n FROM entries WHERE state = ? AND entry_class = ?",
                (EntryState.RUNNING.value, entry_class.value),
            ).fetchone()["n"]
        return _run(self.root, read)

    def running_heavy(self) -> TrackedHeavy:
        """PIDs and ids of running HEAVY rows."""
        def read(conn):
            rows = conn.execute(
                "SELECT id, pid FROM entries WHERE state = ? AND entry_class = ?",
                (EntryState.RUNNING.value, EntryClass.HEAVY.value),
            ).fetchall()
            ids = frozenset(row["id"] for row in rows)
            pids = frozenset(row["pid"] for row in rows if row["pid"] is not None)
            return TrackedHeavy(pids, ids)
        return _run(self.root, read)

    def resolve(self, new: NewEntry, *, force: bool, pid: int | None, reuse: bool = True) -> Resolution:
        """Accept *new*, or answer it from an entry with the same key; see the module docstring.

        With *reuse* False a matching `done` entry is not an answer (a live one is
        still joined): for work that recurs, such as scheduled maintenance.
        """
        self.reap_orphans()
        # A ticket lease is taken inside the transaction. If anything after that
        # raises — including COMMIT — the row rolls back and sqlite reuses the
        # id; the flock must not stay held. A retried attempt releases the last
        # try's lease before taking another.
        taken: list[otto_queue.lease.Lease] = []

        def tx(conn):
            for lease in taken:
                lease.release()
            taken.clear()
            return _resolve_tx(self.root, conn, new, force, reuse, pid, taken)

        try:
            return _run(self.root, tx, write=True)
        except BaseException:
            for lease in taken:
                lease.release()
            raise

    def mark_running(self, entry_id: int, pid: int, *, log_path: str | None = None) -> bool:
        """Move a queued entry to running under *pid*; False if it is no longer queued."""
        def tx(conn):
            cur = conn.execute(
                "UPDATE entries SET state = ?, attempts = attempts + 1, started_at = ?, pid = ?, "
                "log_path = COALESCE(?, log_path) WHERE id = ? AND state = ?",
                (EntryState.RUNNING.value, time.time(), pid, log_path, entry_id, EntryState.QUEUED.value))
            return cur.rowcount == 1
        return _run(self.root, tx, write=True)

    def claim_as_ticket(self, entry_id: int, pid: int) -> Resolution | None:
        """Turn a queued job into a ticket *pid* holds the lease of; None once a worker has it.

        `submit --queue-only` uses it to withdraw a job no worker will run. The row
        keeps its id and key, so a request already joined to the job is joined to it.
        """
        taken: list[otto_queue.lease.Lease] = []

        def tx(conn):
            for lease in taken:
                lease.release()
            taken.clear()
            return _claim_tx(self.root, conn, entry_id, pid, taken)

        try:
            return _run(self.root, tx, write=True)
        except BaseException as exc:
            for lease in taken:
                lease.release()
            if isinstance(exc, otto_queue.lease.LeaseHeld):
                return None
            raise

    def finish(self, entry_id: int, exit_status: int) -> EntryState | None:
        """Record *exit_status* and the state it implies; a cancelled entry stays `cancelled`."""
        def tx(conn):
            cur = conn.execute(
                f"UPDATE entries SET state = ?, exit_status = ?, finished_at = ? "
                f"WHERE id = ? AND state IN {_LIVE_IN}",
                (state_for_exit(exit_status).value, exit_status, time.time(), entry_id, *_LIVE))
            if cur.rowcount == 0:
                # Fill a missing status, and replace the 130 `cancel` writes on a
                # queued row when a stop handler supplied a more specific code.
                conn.execute(
                    "UPDATE entries SET exit_status = ? "
                    "WHERE id = ? AND (exit_status IS NULL OR "
                    "(state = ? AND exit_status = ?))",
                    (exit_status, entry_id, EntryState.CANCELLED.value,
                     core.proc.INTERRUPT_RETURNCODE))
            entry = _entry(_row(conn, entry_id))
            return entry.state if entry is not None else None
        return _run(self.root, tx, write=True)

    def fail(self, entry_id: int) -> None:
        """Mark a live entry `failed` with no exit status; a terminal row is left as it is."""
        def tx(conn):
            conn.execute(
                "UPDATE entries SET state = ?, finished_at = ? "
                f"WHERE id = ? AND state IN {_LIVE_IN}",
                (EntryState.FAILED.value, time.time(), entry_id, *_LIVE))
        _run(self.root, tx, write=True)

    def requeue(self, entry_id: int, exit_status: int, not_before: float) -> bool:
        """Put a running job back in the queue to run again at *not_before*; False if it is no longer running."""
        def tx(conn):
            cur = conn.execute(
                "UPDATE entries SET state = ?, exit_status = ?, pid = NULL, not_before = ? "
                "WHERE id = ? AND kind = ? AND state = ?",
                (EntryState.QUEUED.value, exit_status, not_before, entry_id,
                 EntryKind.JOB.value, EntryState.RUNNING.value))
            return cur.rowcount == 1
        return _run(self.root, tx, write=True)

    def next_job(self, entry_class: EntryClass, now: float) -> Entry | None:
        """The highest-priority ready queued job of *entry_class*, or None."""
        def read(conn):
            return conn.execute(
                "SELECT * FROM entries WHERE kind = ? AND state = ? AND entry_class = ? "
                f"AND (not_before IS NULL OR not_before <= ?) ORDER BY {_QUEUE_ORDER} LIMIT 1",
                (EntryKind.JOB.value, EntryState.QUEUED.value, entry_class.value, now,
                 PRIORITY_STEP_S),
            ).fetchone()
        return _entry(_run(self.root, read))

    def live_jobs(self) -> int:
        """How many jobs are queued (retry pending included) or running."""
        def read(conn):
            return conn.execute(f"SELECT COUNT(*) AS n FROM entries WHERE kind = ? AND state IN {_LIVE_IN}",
                                (EntryKind.JOB.value, *_LIVE)).fetchone()
        return _run(self.root, read)["n"]

    def cancel(self, entry_id: int) -> Entry | None:
        """Mark a live entry `cancelled`; return it as it was before, or None if there is none.

        A queued entry gets the interrupt status (130) now, since nothing will run
        to report one. A running entry's status arrives when its process exits.
        """
        def tx(conn):
            before = _entry(_row(conn, entry_id))
            if before is None or not before.state.live:
                return before
            status = core.proc.INTERRUPT_RETURNCODE if before.state is EntryState.QUEUED else None
            conn.execute("UPDATE entries SET state = ?, exit_status = ?, finished_at = ? WHERE id = ?",
                         (EntryState.CANCELLED.value, status, time.time(), entry_id))
            return before
        return _run(self.root, tx, write=True)

    def reap_orphans(self) -> list[int]:
        """End every live entry whose lease nothing holds, and return their ids."""
        def holders(conn):
            rows = conn.execute(f"SELECT * FROM entries WHERE state IN {_LIVE_IN}", _LIVE).fetchall()
            return [e for e in map(_entry, rows) if e is not None and e.holds_lease]

        maybe = [e for e in _run(self.root, holders)
                 if otto_queue.lease.orphaned(self.root, e.id)]
        if not maybe:
            return []

        def end(conn):
            found = []
            for entry in maybe:
                row = _entry(_row(conn, entry.id))
                if row is None or not row.state.live or not row.holds_lease:
                    continue
                if not otto_queue.lease.orphaned(self.root, entry.id):
                    continue
                _end_orphan(conn, row)
                found.append(row)
            return found

        orphans = _run(self.root, end, write=True)
        # A job's lease file stays: the worker restarts that id and takes it again.
        for entry in orphans:
            if entry.kind is EntryKind.TICKET:
                otto_queue.lease.discard(self.root, entry.id)
        return [e.id for e in orphans]

    def first_waiting(self, entry_class: EntryClass, *, jobs: bool = False,
                      now: float | None = None) -> int | None:
        """The next entry of *entry_class* to run (highest priority, then oldest) waiting for a slot, or None.

        Tickets always count. With *jobs*, so do queued jobs whose retry time has
        come: pass it only while a worker is alive to start them, or a job nobody
        will start holds every ticket behind it.
        """
        moment = time.time() if now is None else now
        return _run(self.root, lambda conn: _first_waiting_id(conn, entry_class, jobs, moment))

    def wait_poll(self, entry_id: int, entry_class: EntryClass, *, jobs: bool = False,
                  now: float | None = None) -> tuple[Entry | None, int | None]:
        """*entry_id*'s row and the next waiter of *entry_class*, one connection.

        A waiting ticket's poll needs both; two `_run`s would open two connections.
        `get` and `first_waiting` keep their own contracts.
        """
        moment = time.time() if now is None else now

        def read(conn):
            return (_entry(_row(conn, entry_id)),
                    _first_waiting_id(conn, entry_class, jobs, moment))
        return _run(self.root, read)

    def compact(self, *, retention_s: float, now: float) -> list[int]:
        """Prune finished entries older than *retention_s*, truncate the WAL, and return the pruned ids.

        The newest `done` entry of each key stays whatever its age. The pruned
        entries' lease and log files go with them.

        Kept `done` rows grow with daily-keyed callers — about 4/day from
        auto-tasks — which is accepted.
        """
        # ceiling: kept done rows grow ~4/day from daily-keyed auto-tasks;
        # revisit if status or compaction slows once the kept set is in the thousands.
        def prune(conn):
            ids = [r["id"] for r in conn.execute(_PRUNABLE, (*_TERMINAL, now - retention_s,
                                                             EntryState.DONE.value))]
            conn.executemany("DELETE FROM entries WHERE id = ?", [(i,) for i in ids])
            conn.execute(_SET_META, (_COMPACTED_KEY, repr(now)))
            return ids
        ids = _run(self.root, prune, write=True)
        # Outside any transaction: a checkpoint cannot run inside one. A reader that
        # is mid-read makes it partial, which is not an error and is retried next time.
        _run(self.root, lambda conn: conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone())
        for entry_id in ids:
            _remove_files(self.root, entry_id)
        return ids

    def compacted_at(self) -> float | None:
        """When `compact` last ran, or None if never (or the record is unreadable)."""
        row = _run(self.root, lambda conn: conn.execute(
            "SELECT value FROM meta WHERE name = ?", (_COMPACTED_KEY,)).fetchone())
        try:
            return float(row["value"]) if row is not None else None
        except ValueError:
            return None
