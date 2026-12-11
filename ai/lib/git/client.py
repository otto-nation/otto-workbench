"""One way to run git, and the reads every caller was hand-rolling.

`ai/` invoked `git` as a literal argv head in 131 places across 18 files, and
each one re-decided the same four things: whether to pass `-C` or `cwd=`,
whether to capture, whether a non-zero exit is a failure or an answer, and what
to do with stderr. The spread is why a fix applied to one call site — a
timeout, a retry, quoting non-ASCII paths — was never a fix for the other
hundred and thirty.

The runner is `run`, and `out`, `ok` and `lines` are the three shapes callers
actually wanted from it. Below them sit the reads that appeared at two or more
call sites — `head_sha`, `current_branch`, `is_dirty`, `commit_exists`; a read
used once belongs at its call site, spelled out with `run`.

| Call | What it gives you |
|---|---|
| `run(*args, cwd=, config=, input_text=)` | The full `CmdResult`. Never raises on a non-zero exit — `diff --quiet`, `cat-file -e` and `rev-parse --verify` all answer a question with theirs. `input_text` is the child's stdin (`git update-ref --stdin`). |
| `out(*args, default="")` | Stripped stdout, or `default` when git exited non-zero. |
| `ok(*args)` | Whether git exited zero. Callers that need a 3-way exit (`grep` 0/1 vs timeout/`>= 2`, `merge-base` 0/1 vs error) must use `run` and read `returncode` — `ok` collapses every non-zero into `False`. |
| `lines(*args)` | Stdout split into non-empty lines. |
| `same_commit(a, b, cwd=)` | Whether two strings name one commit (full vs abbrev included). |
| `worktree_blob(path, cwd=)` | The object id a working-tree path hashes to, or "" if absent. |

`abbrev` is the one call here that runs no git at all: it shortens a sha already
in hand for display, the way `head_sha(short=True)` shortens one it just asked
for. How much of a sha a reader is shown is a convention this module owns, and
before it did, thirty-one call sites each spelled the seven out for themselves.
`bin/local/validate-magic-values` keeps it that way: under `ai/`, slicing
anything named for a sha to a literal length is rejected whatever the length,
since a site free to pick eight is a site free to disagree with the rest.

There is no `timeout` parameter. The bound follows from the subcommand the same
way `core.quotePath` does — `fetch` takes `TRANSFER`, the subcommands that write
the tree, scan it (`grep`, `status`), or run somebody's hooks run `UNBOUNDED`,
and everything else is a flat-cost metadata read at `LOCAL` — so the knowledge
lives with the client that owns it rather than at every call site, one of which
used to pass a number of its own. Where a single subcommand spans both classes
the second argv word decides: `checkout --theirs <file>` and `stash drop` are
named exceptions to the tier their subcommand otherwise takes.

`config={"key": "value"}` becomes `-c key=value` ahead of the subcommand.
`diff`, `ls-files` and `status` get `core.quotePath=false` by default: git
escapes a non-ASCII path in that output unless told otherwise, and an escaped
name is not a pathspec a later `git add` can resolve — so a fix touching such a
file was staged as nothing and reported as applied. Applying the flag to the
subcommand rather than to each caller is what stops the next call site from
forgetting it.

`fetch` is the one subcommand `run` does more than build an argv for. Every
worktree of a repository shares one `.git`, and concurrent fetches into it race
on its ref locks: one fails with `cannot lock ref`, or — under a force-push — a
fetch whose advertisement went stale while it waited exits 0 having moved a
remote-tracking ref backwards. So `run("fetch", ...)` holds an `flock` on
`<git-common-dir>/workbench-fetch.mutex` for the fetch's duration, which
serializes every workbench fetch into that repository across processes. It
also retries once, still holding the mutex, on the failures a racing fetch
leaves behind — the cover for a `git fetch` outside the workbench that takes no
mutex — and passes `maintenance.auto=false` and `gc.auto=0`, so the detached
maintenance a fetch otherwise starts cannot take `packed-refs.lock` after the
mutex is released. Applying all three to the subcommand is what keeps a new
fetch call site from being the one that races.

Callers that still invoke git as literal argv are migrating across; a new one
should go through the client. The one difference to know before moving a call
site is that the client passes the worktree as `cwd` rather than as `git -C`, so
a root that does not exist raises `FileNotFoundError` out of Python before git is
reached rather than coming back as a non-zero exit that `out` and `ok` degrade
away. An absent worktree is a broken caller, not a question git declined to
answer — but a call site relying on the old degradation will start failing
loudly.

`out` returning `default` on a non-zero exit is the one place here that
discards a failure, and it is deliberate: it is what the wrappers it replaces
already did, because most of these reads are questions with a reasonable
"don't know" answer. `ok` is the same collapse on a boolean: a `grep` timeout
and a genuine no-match both read as `False`. When the exit code or stderr
matters — and for a write it always does — call `run` and read the `CmdResult`.
A yes/no read whose caller gates destructive or discarding work on the answer
belongs in that second group too: through `out` its "don't know" is spelled the
same way as its "no", which is how `is_dirty` used to report a killed `status`
as a clean tree.

Writes are not modelled beyond `run`. Committing and pushing gets an owner of
its own, with the publishing gate over it, rather than a convenience wrapper
here that would turn four gate-less push sites into five.

Depends on `proc`, and on `log` for the one read that has to announce a failure
it absorbs: `is_dirty` answering "dirty" because git never answered would
otherwise be indistinguishable from a genuinely dirty tree. Whether any other
failed read is worth logging stays the caller's decision, and most of them have
already decided it is not.
"""

# doc-group: platform

from __future__ import annotations

import contextlib
import fcntl
import os
import re
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import TextIO

import core.flock_wait
import core.log
import core.proc
import core.timeouts
from core.proc import CmdResult

# What git runs where an editor would otherwise open. `true` exits zero without
# touching the file, so whatever git wanted confirmed is taken as it stands.
NO_EDITOR = "true"

# Every variable that can name an editor, in the order git consults them:
# GIT_EDITOR > core.editor > VISUAL > EDITOR > vi. `-c core.editor=true` is not
# sufficient on its own, because the first of these outranks it — an operator
# with `export GIT_EDITOR=vim` in their profile hands an unattended run a full
# screen editor on a pipe with no terminal. It does not fail, it blocks, and
# the subcommands that open an editor are the unbounded ones, so nothing
# arrives to end it.
#
# VISUAL and EDITOR rank below `core.editor` and are pinned anyway, so that what
# a child sees is a property of this tuple rather than of the precedence table
# staying as it is — and so that a non-git tool reading $EDITOR gets the same
# no-op rather than the `vi` an unset variable would leave it to find.
EDITOR_VARS = ("GIT_EDITOR", "GIT_SEQUENCE_EDITOR", "VISUAL", "EDITOR")


def unattended_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """*base* (the parent environment by default) with every editor pinned to a no-op.

    See the `EDITOR_VARS` comment above for which variables are pinned, in
    what order git consults them, and why pinning rather than clearing is
    what closes off `vi` as a fallback.

    Built per call rather than once at import, so a test or a caller that sets
    one of these sees the current value overridden rather than a snapshot taken
    at interpreter start.

    For any child that may reach git without this process choosing the argv —
    an unattended rebase driving itself, and an AI agent holding a shell. The
    agent is the case `-c` cannot reach at all: it builds its own git commands,
    so the only place to say "no editor" is the environment it inherits.
    """
    source = os.environ if base is None else base
    return {**source, **{var: NO_EDITOR for var in EDITOR_VARS}}

# Subcommands whose output is a list of paths. git escapes a non-ASCII name in
# that output unless told otherwise, and an escaped name is not a pathspec a
# later `git add` can resolve — so a fix touching such a file is staged as
# nothing and reported as done. `review.fix` passed this flag by hand at one of
# the sites that needed it; applying it to the subcommand rather than to the
# caller is what stops the next one from forgetting.
_PATH_LISTING = frozenset({"diff", "ls-files", "status"})

# Subcommands whose cost is the input's rather than the operation's, where any
# fixed bound would report a large repository as a broken one.
#
# `worktree add` materializes every file in the tree — measured at roughly 6,300
# files a second, so a hundred-thousand-file repo needs longer than any tier
# here would give it, and it sits on the default review path rather than a
# fallback. `commit` and `push` run hooks belonging to whatever repository is
# being operated on, which is routinely a secret scan, a linter, or a full test
# suite; this repo's own pre-push runs three gates. Killing a push part-way is
# also the worst available outcome, since it leaves the remote's state in doubt.
#
# `rebase` is both at once: it replays commits — each one a `commit`, hooks
# included — and rewrites the tree between them. `checkout` and `stash` are the
# `worktree add` case without the clone, writing or restoring as much of the
# tree as the switch touches. `merge` is the same again: it rewrites every path
# the incoming side changed, so on a loaded machine a merge of `origin/main`
# into a large tree outran the 10s tier. Killing any of the four mid-run is the
# same bad outcome as a killed push, only locally: a half-replayed rebase, a
# half-merged tree, a detached index, or a stash entry holding work the tree no
# longer has.
#
# `add` reads and hashes everything in its scope, and its widest scope is the
# whole tree — `add -A` after a fix pass, `add -u` after a lockfile
# regeneration. Nothing about the argv says how much that is, so the bound would
# be a guess at the repository rather than at the operation.
#
# `status` stats every tracked file and walks the tree for untracked ones. On a
# warm cache that is fast enough to pass for a metadata read, which is how it
# came to sit at `LOCAL`; on a cold one it is disk-bound, and a 26,000-file
# worktree measured 31s against a 10s bound — refusing a rebase because its
# dirty-tree check could not finish, on a tree that was clean.
#
# `grep` decompresses and scans blobs across the named tree. On a 34,000-file
# monorepo a warm whole-tree `git grep -q` took 4–6s and a cold one exceeded
# LOCAL's 10s, so `pr.supersession` treated a timeout as "symbol absent".
_UNBOUNDED = frozenset({
    "worktree", "commit", "push", "rebase", "checkout", "stash", "add",
    "status", "merge", "grep",
})

# The forms of an `_UNBOUNDED` subcommand whose cost is not the tree's after
# all, keyed on two words because one is not enough to tell them apart.
#
# `checkout --ours|--theirs <paths>` rewrites exactly the paths it is given,
# which during a conflict resolution is one file. `stash drop` deletes a ref and
# writes no tree at all. Both were bounded before their call sites moved onto
# this client, and leaving them unbounded trades a hang that a caller could have
# reported for one it waits out — the failure the tiers above exist to catch,
# arriving on the two calls least able to be a large input.
_LOCAL_FORMS = frozenset({
    ("checkout", "--ours"),
    ("checkout", "--theirs"),
    ("stash", "drop"),
})

# Data-proportional like the above, but over a socket that can genuinely stall,
# so a generous bound still catches a failure that waiting will not fix.
#
# `ls-remote` is the smallest of these by payload and still belongs here: it is
# how `push` confirms a push landed, so a bound tight enough to expire on a slow
# remote would report a landed push as unverified.
_TRANSFER = frozenset({"fetch", "ls-remote"})


def timeout_for(args: tuple[str, ...]) -> float | None:
    """The bound for this subcommand — see `timeouts` for the tiers.

    Two words where one subcommand spans both cost classes — `_LOCAL_FORMS` —
    and the subcommand alone everywhere else.

    Public for the few callers that must run git through `subprocess` rather
    than `run`, so their bound still follows the subcommand instead of being
    picked at the call site.

    ceiling: the two-word read is a fixed exception list rather than a general
    rule, so `remote get-url` (local) and a `remote update` (network) still
    share a tier. Only `get-url` is called today. Upgrade trigger: when a
    network-side `remote` or `submodule` subcommand is added, give those
    subcommands their own two-word tiers the way `_LOCAL_FORMS` does.
    """
    subcommand = args[0] if args else ""
    if args[:2] in _LOCAL_FORMS:
        return core.timeouts.LOCAL
    if subcommand in _UNBOUNDED:
        return core.timeouts.UNBOUNDED
    if subcommand in _TRANSFER:
        return core.timeouts.TRANSFER
    return core.timeouts.LOCAL


def _argv(args: tuple[str, ...], config: dict[str, str] | None) -> list[str]:
    """Build the full argv, including any `-c key=value` overrides."""
    settings = dict(config or {})
    if args and args[0] in _PATH_LISTING:
        settings.setdefault("core.quotePath", "false")
    prefix: list[str] = []
    for key, value in settings.items():
        prefix.extend(["-c", f"{key}={value}"])
    return ["git", *prefix, *args]


# The file every workbench fetch into one repository serializes on, in its
# common dir so all of its worktrees find the same one. Not named `*.lock`:
# that suffix is git's own lockfile convention, and a stale-lock sweep — by
# hand or by a tool — deletes such files, which would split the waiters across
# two inodes and let them fetch concurrently again.
FETCH_MUTEX = "workbench-fetch.mutex"

# What a fetch leaves behind when another fetch into the same repository raced
# it: a ref moved between read and lock, or objects the other fetch's pack was
# supposed to supply. Each clears on a second attempt once the racer is done.
# `git/bin/wt-fetch-default` retries on the same pattern; a test holds the two
# in agreement.
FETCH_RETRYABLE = re.compile(
    r"cannot lock ref .* but expected|did not send all necessary objects"
    r"|not our ref|fatal: bad object refs/"
)

# Settings every fetch runs with. A fetch otherwise spawns a detached `git
# maintenance run --auto`, which can pack refs and take `packed-refs.lock`
# after the fetch — and the mutex — are gone. Caller config wins on a clash.
_FETCH_CONFIG = {"maintenance.auto": "false", "gc.auto": "0"}

# How long a fetch waits for the mutex before giving up, and how often it
# looks. The wait gets the same bound the fetch itself does: a holder is
# itself bounded by `TRANSFER`, so a longer wait means a queue, not a fetch.
_FETCH_WAIT = core.timeouts.TRANSFER
_FETCH_POLL = 0.05
# Pause before the retry, so a racer still running has a chance to finish.
_FETCH_RETRY_DELAY = 0.2


def _run_once(
    args: tuple[str, ...], cwd: str | Path | None, config: dict[str, str] | None,
    env: dict[str, str] | None, relay: TextIO | None, input_text: str | None,
    wrap: Callable[[list[str]], list[str]] | None = None,
) -> CmdResult:
    """One git invocation, bounded by its subcommand's tier."""
    argv = _argv(args, config)
    if wrap is not None:
        argv = wrap(argv)
    return core.proc.run(
        argv, cwd=cwd, timeout=timeout_for(args), env=env,
        relay=relay, input_text=input_text,
    )


def _mutex_path(cwd: str | Path | None, env: dict[str, str] | None) -> Path | None:
    """Where *cwd*'s repository keeps its fetch mutex, or None outside one.

    `--git-common-dir` prints a path relative to *cwd* in a main checkout and
    an absolute one in a linked worktree; joining onto *cwd* handles both.
    *env* is the fetch's own, so a `GIT_DIR` the caller set picks the same
    repository the fetch will write to.
    """
    r = _run_once(("rev-parse", "--git-common-dir"), cwd, None, env, None, None)
    common = r.stdout.strip()
    if not r.ok or not common:
        return None
    return Path(cwd or os.getcwd()) / common / FETCH_MUTEX


def _acquire(fd: int) -> bool:
    """Take `LOCK_EX` on *fd* within `_FETCH_WAIT`, polling rather than blocking.

    A blocking `flock` has no timeout, and `signal.alarm` would break a caller
    running fetches off the main thread.
    """
    return core.flock_wait.acquire(fd, _FETCH_WAIT, _FETCH_POLL)


@contextlib.contextmanager
def _fetch_mutex(cwd: str | Path | None, env: dict[str, str] | None) -> Iterator[bool]:
    """Hold *cwd*'s fetch mutex; yields False when the wait ran out.

    Outside a repository there is nothing to serialize and the fetch runs
    unlocked — git refuses it on its own terms. A mutex file that will not open
    (a read-only `.git`) also runs unlocked, with a warning: the fetch is still
    worth attempting, and the retry still covers most of a race.

    `os.open` with `O_CLOEXEC` keeps the descriptor out of the git child, so the
    lock dies with this process rather than with whatever the child left
    running. `flock` is per open file description, so two threads of one
    process each opening the file exclude each other as two processes would.
    """
    path = _mutex_path(cwd, env)
    if path is None:
        yield True
        return
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    except OSError as exc:
        core.log.warn(f"Fetching without the fetch mutex — {path} would not open: {exc}")
        yield True
        return
    try:
        if not _acquire(fd):
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def _fetch(
    args: tuple[str, ...], cwd: str | Path | None, config: dict[str, str] | None,
    env: dict[str, str] | None, relay: TextIO | None, input_text: str | None,
) -> CmdResult:
    """A fetch under the repository's mutex, retried once on a race's leftovers."""
    settings = {**_FETCH_CONFIG, **(config or {})}
    with _fetch_mutex(cwd, env) as held:
        if not held:
            return CmdResult(
                core.proc.TIMEOUT_RETURNCODE, "",
                f"timed out after {_FETCH_WAIT:.0f}s waiting for another fetch "
                f"into this repository to finish",
            )
        r = _run_once(args, cwd, settings, env, relay, input_text)
        if r.ok or not FETCH_RETRYABLE.search(r.combined_output):
            return r
        # Retried silently: these failures mean a fetch outside the mutex — a
        # bare `git fetch`, an editor's background fetch — touched the same
        # refs, and the second attempt is the answer the caller wanted. A second
        # failure is returned as it stands.
        time.sleep(_FETCH_RETRY_DELAY)
        return _run_once(args, cwd, settings, env, relay, input_text)


def run(
    *args: str,
    cwd: str | Path | None = None,
    config: dict[str, str] | None = None,
    env: dict[str, str] | None = None,
    relay: TextIO | None = None,
    input_text: str | None = None,
    wrap: Callable[[list[str]], list[str]] | None = None,
) -> CmdResult:
    """Run git with *args* in *cwd*, capturing both streams.

    Never raises on a non-zero exit — for git that is routine, since
    `diff --quiet`, `cat-file -e` and `rev-parse --verify` all answer a
    question with their exit code. A timeout arrives the same way, as a
    `CmdResult` carrying `proc.TIMEOUT_RETURNCODE`.

    There is no `timeout` parameter. The bound follows from the subcommand, the
    same way `core.quotePath` does, so that the knowledge lives with the client
    that owns it rather than at every call site.

    `env` replaces the child's environment outright, as `proc.run` documents.
    It exists for the settings `-c` cannot reach: `GIT_EDITOR` outranks
    `core.editor`, so a caller that must not be handed an editor has to reach
    the variable rather than configure around it. Pass `os.environ | {...}` to
    add rather than replace, or `unattended_env()` for that editor case — which
    pins rather than unsets, because an unset `GIT_EDITOR` leaves git to fall
    through its own precedence table to `vi`.

    `relay` is forwarded to `proc.run`: a live tee of both streams, used by
    `git.push` so a pre-push hook is visible while it runs.

    `input_text` is forwarded too: the child's stdin, closed when omitted.
    `update-ref --stdin` is the caller that needs it; a bound still follows
    the subcommand (`LOCAL` for `update-ref`).

    `fetch` runs under the repository's fetch mutex, retried once on a race's
    leftovers, with maintenance off — see the module docstring. A wait for the
    mutex that runs out comes back as `TIMEOUT_RETURNCODE`, like any other
    expired bound.
    """
    if args and args[0] == "fetch":
        return _fetch(args, cwd, config, env, relay, input_text)
    return _run_once(args, cwd, config, env, relay, input_text, wrap)


def out(
    *args: str,
    cwd: str | Path | None = None,
    default: str = "",
    config: dict[str, str] | None = None,
) -> str:
    """Stripped stdout, or *default* when git exited non-zero."""
    r = run(*args, cwd=cwd, config=config)
    return r.stdout.strip() if r.ok else default


def ok(*args: str, cwd: str | Path | None = None) -> bool:
    """Whether git exited zero. A 3-way exit (`grep` 0/1 vs error) needs `run`."""
    return run(*args, cwd=cwd).ok


def blob(rev: str, path: str, cwd: str | Path | None = None) -> str | None:
    """*path*'s exact content at *rev*, or None when it does not exist there.

    *rev* is a commit-ish, ``:N`` for index stage N of a conflicted path, or
    ``""`` for the index's resolved stage 0. Unstripped, unlike ``out``: a
    trailing newline is part of the file, and a caller comparing versions of
    it must see every byte.
    """
    r = run("cat-file", "blob", f"{rev}:{path}", cwd=cwd)
    return r.stdout if r.ok else None


def worktree_blob(path: str, *, cwd: str | Path | None) -> str:
    """The object id *path* has in the working tree at *cwd*, or "" when absent."""
    if not path or cwd is None or not (Path(cwd) / path).is_file():
        return ""
    return out("hash-object", "--", path, cwd=cwd)


def lines(
    *args: str, cwd: str | Path | None = None, config: dict[str, str] | None = None,
) -> list[str]:
    """Stdout split into non-empty lines, or empty when git exited non-zero."""
    return [line for line in out(*args, cwd=cwd, config=config).splitlines() if line]


# How much of a commit sha to show a reader. Seven is what git abbreviates to in
# a small repository and what every surface here had hand-sliced; the number is
# a display choice, not a property of the sha, so it belongs to one function
# rather than to the thirty-one places that were spelling it `sha[:7]`.
_ABBREV = 7

# Shortest prefix that still identifies a commit rather than a coincidence.
# Seven is git's own floor in a small repository. Display (`_ABBREV`) and
# identity share that floor; they are named apart because one is a rendering
# choice and the other is a comparison rule.
MIN_SHA_PREFIX = 7
# Invariant: display may lengthen, but never below the comparison floor, or
# the prefix fallback in same_commit stops matching abbreviations made here.
assert _ABBREV >= MIN_SHA_PREFIX


# ── Formatting ──────────────────────────────────────────────────────────────

def abbrev(sha: str) -> str:
    """`sha` abbreviated for display, and "" for a sha nobody recorded.

    Pure — this renders a sha already in hand, where `head_sha(short=True)` asks
    git for one. An empty input stays empty rather than becoming a stub, so a
    caller can still spell its own `or "unknown"` fallback and mean it.
    """
    return sha[:_ABBREV]


# ── Reads ───────────────────────────────────────────────────────────────────

def head_sha(cwd: str | Path | None = None, *, short: bool = False) -> str:
    """The commit HEAD points at, or "" in a repo with no commits."""
    args = ("rev-parse", "--short", "HEAD") if short else ("rev-parse", "HEAD")
    return out(*args, cwd=cwd)


def same_commit(a: str, b: str, *, cwd: str | Path | None) -> bool:
    """Whether *a* and *b* name the same commit.

    Empty on either side is not a commit, so False even when both are empty.
    Identical non-empty strings match without asking git. Otherwise both are
    resolved to a full SHA via `rev-parse --verify --quiet <rev>^{commit}`;
    if either does not resolve, a prefix match of at least `MIN_SHA_PREFIX`
    characters still counts — the shape of an abbreviated SHA compared
    against a full one when git cannot answer.
    """
    if not a or not b:
        return False
    if a == b:
        return True
    full_a = out("rev-parse", "--verify", "--quiet", f"{a}^{{commit}}", cwd=cwd)
    full_b = out("rev-parse", "--verify", "--quiet", f"{b}^{{commit}}", cwd=cwd)
    if full_a and full_b:
        return full_a == full_b
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    return len(shorter) >= MIN_SHA_PREFIX and longer.startswith(shorter)


def current_branch(cwd: str | Path | None = None) -> str:
    """The checked-out branch, "HEAD" when detached, or "" on failure.

    Detached is a real state here rather than an error: review worktrees are
    created that way on purpose, and `--abbrev-ref` reports it as "HEAD".
    """
    return out("rev-parse", "--abbrev-ref", "HEAD", cwd=cwd)


def is_dirty(cwd: str | Path | None = None) -> bool:
    """Whether the tree has staged, unstaged, or untracked changes, reading a
    `status` that failed as dirty.

    Porcelain rather than `diff --quiet`: an agent that only adds files —
    tests, fixtures — leaves the tracked diff empty, and a diff-only gate then
    skips the commit while the caller still reports the work as done.

    `run` rather than `out` so the exit code survives. Callers gate destructive
    or discarding work on this answer — one hard-resets the worktree when it
    reads clean, another concludes the fix pass has nothing to commit — so a
    `status` killed by a SIGPIPE, a timeout, or a locked index must not be
    spelled the same way as an empty one. Over-reporting costs a skipped reset
    or a commit git then declines as empty; under-reporting costs the work.
    """
    r = run("status", "--porcelain", cwd=cwd)
    if r.ok:
        return bool(r.stdout.strip())
    core.log.warn(core.proc.failure_message(
        f"Could not read the state of {cwd or '.'} — treating it as dirty", r,
    ))
    return True


def commit_exists(sha: str, cwd: str | Path | None = None) -> bool:
    """Whether *sha* resolves to a commit object in this repo."""
    return ok("cat-file", "-e", f"{sha}^{{commit}}", cwd=cwd)


def commits_ahead(
    cwd: str | Path | None = None, *, target_ref: str, rev: str = "HEAD",
) -> int:
    """How many commits *rev* has that *target_ref* does not, and 0 when git
    cannot say.

    *rev* defaults to HEAD for the callers measuring the checked-out branch, and
    is spelled out by the one measuring a commit recorded earlier — a count read
    off HEAD there would describe whatever the worktree moved on to.

    A ref git cannot resolve is 0 rather than an error, which reads as "nothing
    to answer for" at both call sites: `pr rebase` skips the landed signals that
    only mean something for a branch with commits of its own, and the summary
    reports no commits replayed.
    """
    out_ = out("rev-list", "--count", f"{target_ref}..{rev}", cwd=cwd)
    return int(out_) if out_.isdigit() else 0


def commits_behind(
    cwd: str | Path | None = None, *, head_ref: str, base_ref: str,
) -> int | None:
    """How many commits *base_ref* has that *head_ref* does not, or None when
    either ref does not resolve to a commit.

    None rather than zero is the whole contract: `commits_ahead` reads an
    unresolvable ref as 0, and 0 here means "current with the base", which is
    the one wrong answer a caller silently acts on by skipping a rebase.
    """
    for ref in (head_ref, base_ref):
        if not ok("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}", cwd=cwd):
            return None
    return commits_ahead(cwd, target_ref=head_ref, rev=base_ref)
