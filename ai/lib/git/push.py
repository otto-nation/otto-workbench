"""The owner of every push this workbench issues, and the only thing that
checks one landed.

`git` opens the connection to the remote before running `pre-push` and sends the
packfile only once the hook returns, so the socket sits idle for the hook's whole
run. With gates taking minutes, a remote can close it and the push is lost — git
having already reported the parts it did do. An SSH keepalive removes that one
cause and not the class: a transient drop, a remote-side rejection buried in
output, or a hook exiting zero without pushing all end the same way, with a
branch that has no PR and no surviving reason why.

So a push is not finished when git exits. It is finished when the remote is asked
what it holds. That question is `git ls-remote`, it costs one round trip, and its
absence is the whole reason the failure was silent instead of loud.

Five outcomes, because "nothing was pushed" and "the push was lost" are different
problems and reporting both as a failed push is what made them indistinguishable:

| `PushStatus` | What happened |
|---|---|
| `PUSHED` | git exited zero and the remote holds the commit |
| `HELD` | the publishing gate was shut — nothing was attempted |
| `REFUSED` | git exited non-zero — nothing left the machine |
| `LOST` | git exited zero and the remote does not hold the commit |
| `UNVERIFIED` | the remote could not be asked |

`UNVERIFIED` is a warning rather than an error, and it is why `remote_head`
distinguishes "no such ref" from "could not ask": collapsing them would report an
unreachable remote as a branch that was never pushed.

A lost push is retried exactly once, and only when HEAD still holds the pushed
commit and the tree is clean. The retry passes `--no-verify`, so it costs the
transfer rather than the gates; that is not a gate bypass, because the gates
already passed for this exact commit, and the guard is what keeps that true.

A push git did not survive is verified rather than refused. When the connection
drops mid-transfer — `Connection reset by peer`, a broken pipe, or a git that
took a signal and said nothing at all — git cannot report what arrived, so the
remote is asked instead of the operator being told their checks failed. That is
`Refusal.DROPPED`, and it is the one refusal that does not end at `REFUSED`: the
commit turns out to be on the remote, it is `LOST` and takes the retry above, or
the remote could not be asked either and it is `UNVERIFIED` with neither account
of it left — which is the one `UNVERIFIED` that may not be reported as a push
git made.
The keepalive in the managed ssh config answers an *idle* connection; it cannot
answer a reset arriving from the far end, which is why this path exists at all.

`repairable` is the question the two callers that repair a failed push ask, and
a dropped connection answers no: the gates passed before git reached the
transfer, so there is nothing in the tree for a regeneration commit or an AI fix
pass to act on.

The `git push` subprocess is relayed to stderr as it runs — a pre-push hook that
prints for minutes is visible, not captured into silence until git exits — and
the same bytes are kept for classification and the failure artifact. Before git
runs, `plan_line` says what the push will do. A trail records it as a `push`
span (the wait) plus whether `--no-verify` skipped the hooks. There is no timeout
that would kill a legitimate long hook. A heartbeat (`WORKBENCH_PUSH_HEARTBEAT_SECS`,
default 60, 0 off) says the push is still waiting. Because the output has already been on
screen once, `report` labels its excerpt of it as a replay rather than printing
the hook's failure a second time unannounced.

This module pushes, verifies, retries, and reports. It does not commit, and it
does not perform the hook-regenerated-files recovery `land` owns — that sits
above it, which is what keeps this module's answer to "did it land" independent
of any caller's idea of how to fix it. `holds` is the same question asked of a
commit nobody is pushing right now: whether the remote already has it.

`gated` is required and has no default. Every caller in `ai/` but one passes
`True` and differs only in what opens the gate: `pr comments`, `pr ci --fix` and
the review fix pass open it under `--post`, and `pr update` opens it unless
`--no-push`, because there force-pushing is the command itself rather than a
side effect. The gate is where that difference belongs — expressed as an entry
point's decision rather than as an argument one caller passes differently,
`--no-push` gets the drafted command and the resume line every other held push
already gets. The one is `pr create`, which passes `False` through
`pr.branch_sync`, because creating the PR has already decided to publish and
there is no gate to open. A `False` default would let the next call site
inherit the ungated answer by omitting the argument, which is how three of
those four came to push without ever asking.

`owner_check` is required too, for the same reason. A callable that raises to refuse
is asked, with what is about to go (`Outgoing`: the remote, its push URL and the
pre-push stdin lines), after the gate and before git runs, so a push the
workbench makes is checked even where a repo's own `core.hooksPath` keeps the
global hooks from running and whether or not `--no-verify` is passed. The
`--no-verify` retry of a lost push is covered by the same check: it sends the
same commits. `None` is an explicit "no check", which only a test or a caller
with no owner configuration may pass.

Every outcome but `PUSHED` names the command that would finish it, and
`resume_command` is where that mapping lives — one place rather than a line of
prose per call site, and data rather than a log line, so `land` can carry it
into `pr status` and the MCP result.

Two outcomes change what the operator does. A `LOST` push is a hard stop and
nothing downstream may run: `pr comments` records it as `push_lost` rather than
`push_failed`, because the terminal showed a clean push, and the fixes exist only
in the worktree — nothing may cite the SHA. `UNVERIFIED` records as
`push_unverified` and is a warning: a remote that could not be asked has not said
no, so the push has very likely landed and simply cannot be confirmed.
"""

# doc-group: platform

from __future__ import annotations

import dataclasses
import os
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import git.client
import core.exit_codes
import core.heartbeat
import core.heavy_gate
import core.log
import core.proc
import core.publishing
import core.timeouts
from core.trail import Trail, tspan


ZERO_SHA = "0" * 40


@dataclass(frozen=True)
class Outgoing:
    """What a push is about to send: the remote, its push URL, and git's pre-push stdin lines."""

    remote: str
    url: str
    ref_lines: tuple[str, ...]


# Raises to refuse the push; receives the worktree and what is going out.
OwnerCheck = Callable[[str | Path, Outgoing], None]


class PushStatus(StrEnum):
    """What became of a push. See the module docstring for the full table."""

    PUSHED = "pushed"
    HELD = "held"
    REFUSED = "refused"
    LOST = "lost"
    UNVERIFIED = "unverified"


class Refusal(StrEnum):
    """Why git refused, when it did.

    The distinction that matters to a caller is whether the work is repairable
    where it stands: a hook rejection names something to fix in the tree, a
    divergence names something to reconcile with the remote, and a transport
    failure names nothing the caller did wrong.

    ``AUTH`` and ``UNREACHABLE`` are transport failures separated out because
    their remedies have nothing in common — one is a credential to fix, the
    other a network to wait on — and the generic wording sent a reader after
    the wrong one. ``TRANSPORT`` remains for the rest.

    A dropped connection names nothing at all. It is the one refusal where the
    remote still has to be asked what it kept, because git stopped being able to
    say — so it is the one that does not end at `REFUSED`.
    """

    HOOK = "hook"
    DIVERGED = "diverged"
    STALE_LEASE = "stale_lease"
    TRANSPORT = "transport"
    AUTH = "auth"
    UNREACHABLE = "unreachable"
    DROPPED = "dropped"
    QUEUE_TIMEOUT = "queue_timeout"
    QUEUE_UNAVAILABLE = "queue_unavailable"
    OTHER = "other"


class Retry(StrEnum):
    """Whether the one retry ran, and what stopped it when it did not."""

    NONE = "none"
    ATTEMPTED = "attempted"
    HEAD_MOVED = "head_moved"
    DIRTY = "dirty"


@dataclass(frozen=True)
class PushResult:
    """What a push did, and what the remote says about it.

    `remote_sha` is what `ls-remote` reported at verification time: the pushed
    commit on success, whatever the remote holds instead on `LOST`, and empty
    when the ref is absent or was never asked for.

    `args` is what the caller passed through to `git push`, kept so
    `resume_command` can name the same push rather than a plainer one the remote
    would refuse for a second reason.

    `log` is the artifact holding everything the push and its hooks printed,
    when there was a trail to write one. The result carries the excerpt's own
    source rather than making `report` go looking for it.

    `relayed` says `output` already reached the terminal live, as the push ran.
    `report` still reprints its tail — the verdict line is the last one, and a
    long hook has scrolled it away — but labels it as a replay, so the reader
    does not take one failure printed twice for two. False for a result whose
    output nobody has seen: a held push, a record `push_intent` rebuilt, and
    the signal account `_push_output` writes when git itself said nothing.
    """

    status: PushStatus
    sha: str
    branch: str
    remote_sha: str = ""
    refusal: Refusal | None = None
    output: str = ""
    retry: Retry = Retry.NONE
    remote: str = "origin"
    args: tuple[str, ...] = ()
    log: Path | None = None
    relayed: bool = False

    @property
    def ok(self) -> bool:
        """The commit is on the remote."""
        return self.status is PushStatus.PUSHED

    @property
    def tempfail(self) -> bool:
        """No otto-queue slot came in time; nothing reached git or the remote."""
        return (self.status is PushStatus.REFUSED
                and self.refusal is Refusal.QUEUE_TIMEOUT)

    @property
    def repairable(self) -> bool:
        """git refused, and named something in the tree to fix.

        A dropped connection and a queue timeout are refusals with nothing to
        repair: a drop happened after `pre-push` passed, and a queue timeout
        stopped before git or its hooks ever ran, so handing either to a fix
        or regen-retry pass acts on a complaint nobody made. The callers that
        gate repair or regen work on a refusal read this rather than the
        status, keeping that distinction in one place.
        """
        return (self.status is PushStatus.REFUSED
                and self.refusal not in (
                    Refusal.DROPPED, Refusal.QUEUE_TIMEOUT, Refusal.QUEUE_UNAVAILABLE))


_DIVERGED_MARKERS = (
    "! [rejected]",
    "non-fast-forward",
    "fetch first",
    "updates were rejected",
    "behind its remote",
)

# A --force-with-lease whose named commit is no longer the remote tip. Not
# divergence: origin moved, and the answer is to look again, not to force.
_STALE_LEASE_MARKER = "stale info"

# Only these two ever reach this check: `classify` tests `_AUTH_MARKERS` and
# `_UNREACHABLE_MARKERS` first, and between them those cover every other
# wording this set used to list ("could not resolve host", "connection
# refused", "connection timed out" moved to `_UNREACHABLE_MARKERS`;
# "authentication failed", "permission denied", "repository not found" moved
# to `_AUTH_MARKERS`). Adding a marker here that duplicates one of those sets
# would be dead on arrival.
_TRANSPORT_MARKERS = (
    "could not read from remote repository",
    "connection closed",
)

# The transport failures that are the operator's credentials rather than the
# network. Split out because the remedies share nothing: a key the remote will
# not take is fixed in a browser, and a host that will not resolve is fixed by
# waiting or reconnecting. Reported as one thing, the reader checks the wrong
# one first.
_AUTH_MARKERS = (
    "permission denied",
    "authentication failed",
    "repository not found",
)

# Reachability, as opposed to what happened once a connection was made.
_UNREACHABLE_MARKERS = (
    "could not resolve host",
    "connection refused",
    "connection timed out",
)

# The signatures of a connection that was established and then died mid-transfer.
# Their own set rather than more `_TRANSPORT_MARKERS`, because the two need
# opposite answers: nothing was ever sent through a refused key or an
# unresolvable host, so the remote has nothing to be asked about — and asking it
# with the credentials that just failed would report a push that never happened
# as one that could not be confirmed.
#
# "connection closed" stays on the transport side deliberately: it spells both a
# mid-transfer close and a pre-auth one ("kex_exchange_identification: Connection
# closed by remote host"), and an ambiguous marker here buys that regression
# back. Promoting it is a one-line change once a log shows it is worth making.
_DROPPED_MARKERS = (
    "connection reset",
    "broken pipe",
    "the remote end hung up unexpectedly",
    "unexpected disconnect",
)

_PUSH_REFUSED = "failed to push some refs"

# What a report says about the retry. A message claiming an attempt that never
# ran is the same class of wrong reporting this module exists to remove, so
# every state names itself and a test asserts the map covers the enum.
#
# Retry state only: what the remote holds is the caller's line to print, because
# the two reports that read this know different things about it. A LOST report
# has just been told the remote's answer and prints it on its own `origin:` line
# above; an UNVERIFIED one was told nothing.
_RETRY_NOTE = {
    Retry.ATTEMPTED: "Retried once without the gates.",
    Retry.HEAD_MOVED: "HEAD moved since the push; not retried.",
    Retry.DIRTY: "The worktree is dirty; not retried.",
    Retry.NONE: "Not retried.",
}


def classify(output: str) -> Refusal:
    """Why a non-zero push failed, from what git said about it.

    A failing pre-push hook aborts the push locally, so git prints the generic
    "failed to push some refs" with no per-ref "! [rejected]" line and none of
    the transport or auth diagnostics a real network failure carries. That
    absence is the only signal separating a hook rejection from the rest, which
    is why the generic line is checked last: every other cause prints it too.

    A drop outranks the transport markers for the same reason. A connection reset
    mid-push prints the ssh diagnostic, then `Could not read from remote
    repository`, then the generic refusal line — so the least specific of the
    three would otherwise win and tell the operator their checks failed.
    """
    lowered = output.lower()
    if _STALE_LEASE_MARKER in lowered:
        return Refusal.STALE_LEASE
    if any(marker in lowered for marker in _DIVERGED_MARKERS):
        return Refusal.DIVERGED
    if any(marker in lowered for marker in _DROPPED_MARKERS):
        return Refusal.DROPPED
    # Before the generic transport check, and in this order: an auth failure
    # prints "Could not read from remote repository" underneath the denial, so
    # the generic marker matches every auth failure too and would win.
    if any(marker in lowered for marker in _AUTH_MARKERS):
        return Refusal.AUTH
    if any(marker in lowered for marker in _UNREACHABLE_MARKERS):
        return Refusal.UNREACHABLE
    if any(marker in lowered for marker in _TRANSPORT_MARKERS):
        return Refusal.TRANSPORT
    if _PUSH_REFUSED in lowered:
        return Refusal.HOOK
    return Refusal.OTHER


def _refusal_for(r: core.proc.CmdResult, output: str) -> Refusal:
    """Classify a failed push, preserving `EX_TEMPFAIL` as a queue timeout."""
    if r.returncode == int(core.exit_codes.ExitCode.TEMPFAIL):
        return Refusal.QUEUE_TIMEOUT
    return classify(output)


def _dropped(r: core.proc.CmdResult) -> bool:
    """The connection died mid-transfer, so only the remote knows what it kept.

    Two shapes of one failure. git usually says so, and the text is what tells
    this apart from the transport failures where nothing was established. But a
    git that took a signal on the way down writes nothing at all — `proc.run`
    reports that as a negative return code with both streams empty, so the exit
    code is the only evidence there is. A shell's 141 never arrives here.

    `signalled` rather than `proc.externally_killed`: the question is whether the
    transfer completed, not who is to blame for it stopping. A git killed by a
    fault signal leaves the remote in exactly the same doubt.
    """
    return r.signalled or classify(r.combined_output) is Refusal.DROPPED


def _push_output(r: core.proc.CmdResult) -> str:
    """What the push said, or what killed it when it said nothing.

    A killed git leaves an empty excerpt under the report's headline, which is
    the unreadable failure this path exists to remove. The signal is then the
    whole account, and `proc.signal_description` is the one place it is spelled.

    The signal is named and no cause is inferred from it. `_dropped` routes
    every signal here, not only the network ones, so the git a supervisor or an
    operator ended arrives by the same path as the one a reset killed — and
    "the connection died" is then a cause nothing established. What every signal
    death does establish is the narrower thing worth saying: git stopped before
    it could report what the remote received.

    `proc.failure_message` is deliberately not reused: it appends a contention
    note telling the reader to re-run rather than bisect, and the far end
    resetting the connection is not the machine running out of cores.
    """
    if r.combined_output.strip() or not r.signalled:
        return r.combined_output
    return (f"git was killed by {core.proc.signal_description(r.returncode)} — "
            "what the remote received is unconfirmed")


def remote_heads(
    wt_path: str | Path, branches: list[str], *, remote: str = "origin",
) -> dict[str, str] | None:
    """The commits *remote* holds for *branches*, in one `ls-remote`.

    A branch whose exact `refs/heads/<branch>` is on the remote maps to its
    SHA. A branch the remote lacks is omitted. `None` when the remote could
    not be asked. An empty *branches* is `{}` and does not talk to git.

    An `ls-remote` pattern matches any ref whose trailing path components
    spell it, so asking for `main` also answers with `refs/heads/topic/main`
    and with `refs/heads/x/refs/heads/main`. The full refname narrows the
    query and comparing it again keeps the one line that is actually an
    answer to the question.
    """
    wanted = list(dict.fromkeys(b for b in branches if b))
    if not wanted:
        return {}
    refs = [f"refs/heads/{b}" for b in wanted]
    r = git.client.run("ls-remote", "--heads", remote, *refs, cwd=wt_path)
    if not r.ok:
        return None
    found: dict[str, str] = {}
    exact = set(refs)
    prefix = "refs/heads/"
    for line in r.stdout.splitlines():
        sha, _, name = line.partition("\t")
        name = name.strip()
        if name in exact:
            found[name[len(prefix):]] = sha.strip()
    return found


def remote_head(
    wt_path: str | Path, branch: str, *, remote: str = "origin",
) -> str | None:
    """The commit *remote* holds for *branch*.

    Three answers, deliberately distinct: a SHA, `""` when the remote has no
    such ref, and `None` when the remote could not be asked at all. Collapsing
    the last two would report an unreachable remote as a branch that was never
    pushed, which is the opposite of what a caller should do about it.
    Delegates to `remote_heads` so one owner does the exact-refname match.

    This asks the remote. `git branch -r --contains` reads the local
    remote-tracking ref, which a lost push leaves pointing at the commit that
    never arrived — so it answers "landed" for exactly the failure being looked
    for.
    """
    heads = remote_heads(wt_path, [branch], remote=remote)
    if heads is None:
        return None
    return heads.get(branch, "")


def holds(wt_path: str | Path, sha: str, *, remote: str = "origin") -> bool:
    """Whether *remote* already has *sha*, asked of the remote itself.

    The question a caller asks before pushing something again, and before citing
    a commit outward. Empty for a remote that could not be reached or whose tip
    this worktree does not have — every caller reads that as "still pending",
    which defers a citation rather than publishing a link that 404s.

    `git branch -r --contains` reads the local remote-tracking ref, which a push
    git reported and the remote dropped leaves pointing at the commit that never
    arrived — so it answers yes for exactly the failure this guards against.

    Ancestry, not equality: a commit from an earlier round is on the remote once
    a later one carrying it is, so the question is whether the remote's tip
    descends from *sha*.
    """
    tip = remote_head(wt_path, git.client.current_branch(cwd=wt_path), remote=remote)
    if not tip:
        return False
    return git.client.ok("merge-base", "--is-ancestor", sha, tip, cwd=wt_path)


def _verify(
    wt_path: str | Path, sha: str, branch: str, remote: str, output: str,
) -> PushResult:
    """Ask the remote what it holds, and turn that into an outcome."""
    held = remote_head(wt_path, branch, remote=remote)
    if held is None:
        return PushResult(PushStatus.UNVERIFIED, sha, branch,
                          output=output, remote=remote)
    if held == sha:
        return PushResult(PushStatus.PUSHED, sha, branch, remote_sha=held,
                          output=output, remote=remote)
    return PushResult(PushStatus.LOST, sha, branch, remote_sha=held,
                      output=output, remote=remote)


def _relayed(r: core.proc.CmdResult) -> bool:
    """Whether the output a result will carry is what `_run_push` relayed.

    Everything git wrote was relayed as it arrived, so this is true whenever it
    wrote anything. When it wrote nothing `_push_output` may stand in a sentence
    of its own, which the terminal has never shown.
    """
    return bool(r.combined_output.strip())


def _retry_block(wt_path: str | Path, sha: str) -> Retry | None:
    """Why a retry would be unsafe, or None when it is safe.

    `--no-verify` is what makes the retry cheap, and it is only defensible
    because the gates already passed for this exact commit. Both halves of that
    sentence have to still be true: HEAD must be the commit they approved, and
    the tree must be the one they validated. This repo's own pre-push
    regenerates files, so the dirty check is not hypothetical.
    """
    if git.client.head_sha(cwd=wt_path) != sha:
        return Retry.HEAD_MOVED
    if git.client.is_dirty(cwd=wt_path):
        return Retry.DIRTY
    return None


def _hooks_skipped(args: Sequence[str]) -> bool:
    """The push args ask git to skip hooks, which is spelled `--no-verify`.

    It has no short form — `-n` is `--dry-run`, not a hook skip.
    """
    return "--no-verify" in args


PUSH_HEARTBEAT_ENV = "WORKBENCH_PUSH_HEARTBEAT_SECS"
_PUSH_HEARTBEAT_DEFAULT = 60.0


class _Heartbeat:
    """A line on stderr every interval while git push waits. Never kills anything.

    git push stays unbounded on purpose (`git.client._UNBOUNDED`): a killed push
    leaves the remote's state in doubt. This only makes the wait visible, so a
    slow hook reads as slow rather than hung.
    """

    def __init__(self, branch: str, *, hooks_skipped: bool) -> None:
        try:
            self.interval = core.heartbeat.interval_from_env(PUSH_HEARTBEAT_ENV,
                                                             _PUSH_HEARTBEAT_DEFAULT)
        except ValueError as exc:
            # Advisory feature: a bad value must not abort (or follow) a push.
            print(f"warning: {exc}; using {_PUSH_HEARTBEAT_DEFAULT:g}s", file=sys.stderr)
            self.interval = _PUSH_HEARTBEAT_DEFAULT
        self.what = "the transfer" if hooks_skipped else "the pre-push hook or the transfer"
        self.branch = branch
        self.beats = 0
        self.elapsed = 0.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started = 0.0

    def __enter__(self) -> "_Heartbeat":
        self._started = time.monotonic()
        if self.interval > 0:
            self._thread = threading.Thread(target=self._beat, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
        self.elapsed = time.monotonic() - self._started

    def _beat(self) -> None:
        while not self._stop.wait(self.interval):
            self.beats += 1
            minutes, seconds = divmod(int(time.monotonic() - self._started), 60)
            # Dropped rather than raised: this thread must never take the push down.
            try:
                print(f"⏱ still pushing {self.branch}: waiting on {self.what}, "
                      f"{minutes}m{seconds:02d}s — git push is never killed; Ctrl-C stops it",
                      file=sys.stderr, flush=True)
            except (OSError, ValueError):
                return


def _held_push(
    wt_path: str | Path, argv: tuple[str, ...], branch: str, skipped: bool,
) -> core.proc.CmdResult:
    """`git push` under a nested heavy hold."""
    with core.heavy_gate.hold(
        core.heavy_gate.HeavyWork.PUSH, cwd=wt_path,
        label=f"git push ({branch})", hooks=not skipped,
    ) as slot:
        result = git.client.run(
            "push", *argv, cwd=wt_path, relay=sys.stderr,
            wrap=slot.wrap_argv,
            env={**os.environ, **slot.env} if slot.env else None,
        )
        slot.record(result.returncode)
        return result


@dataclasses.dataclass(frozen=True)
class _Attempt:
    """One `git push` attempt: its result, and whether git actually ran."""

    result: core.proc.CmdResult
    ran: bool = True
    refusal: Refusal | None = None

    @property
    def relayed(self) -> bool:
        return self.ran and _relayed(self.result)


def _gate_attempt(exc: core.heavy_gate.GateUnavailable) -> _Attempt:
    """Turn a refused nested hold into an unrun push attempt."""
    if exc.retryable:
        return _Attempt(
            core.proc.CmdResult(int(core.exit_codes.ExitCode.TEMPFAIL), "", str(exc)),
            ran=False, refusal=Refusal.QUEUE_TIMEOUT,
        )
    return _Attempt(
        core.proc.CmdResult(int(core.exit_codes.ExitCode.FAILURE), "", str(exc)),
        ran=False, refusal=Refusal.QUEUE_UNAVAILABLE,
    )


def _heartbeat_push(
    wt_path: str | Path, argv: tuple[str, ...], trail: Trail | None,
    branch: str, skipped: bool,
) -> _Attempt:
    """Run the push with a heartbeat, mapping a missing slot to TEMPFAIL or FAILURE."""
    with _Heartbeat(branch, hooks_skipped=skipped) as beat:
        try:
            result = _held_push(wt_path, argv, branch, skipped)
        except core.heavy_gate.GateUnavailable as exc:
            return _gate_attempt(exc)
    if trail and beat.beats:
        trail.info(
            "push",
            f"push waited {int(beat.elapsed)}s",
            data={"elapsed_s": int(beat.elapsed), "heartbeats": beat.beats},
        )
    if trail:
        trail.info(
            "push",
            "hooks skipped (--no-verify)" if skipped else "hooks ran",
            data={"no_verify": skipped},
        )
    return _Attempt(result)


def _attempt_push(
    wt_path: str | Path,
    args: Sequence[str],
    trail: Trail | None,
    *,
    branch: str,
) -> _Attempt:
    """`git push` with hook output on stderr live, and a timed trail span."""
    argv = tuple(args)
    skipped = _hooks_skipped(argv)
    with tspan(trail, "push"):
        return _heartbeat_push(wt_path, argv, trail, branch, skipped)


def _run_push(
    wt_path: str | Path,
    args: Sequence[str],
    trail: Trail | None,
    *,
    branch: str,
) -> core.proc.CmdResult:
    """`git push` with hook output on stderr live, and a timed trail span."""
    return _attempt_push(wt_path, args, trail, branch=branch).result


def _retry_lost(
    wt_path: str | Path,
    lost: PushResult,
    remote: str,
    args: Sequence[str],
    trail: Trail | None,
) -> PushResult:
    """One more attempt at a push that vanished, then the final answer.

    Bounded at a single retry on purpose: a second one answers no question the
    first did not, and the point of verifying was to stop spending minutes
    learning what one round trip already reported.
    """
    blocked = _retry_block(wt_path, lost.sha)
    if blocked:
        return dataclasses.replace(lost, retry=blocked)

    if trail:
        trail.warn("push", "push did not land — retrying without the gates",
                   data={"sha": lost.sha, "branch": lost.branch})
    core.log.warn("push did not land — retrying once without the gates")

    attempt = _attempt_push(
        wt_path, ("--no-verify", *args), trail, branch=lost.branch)
    r = attempt.result
    output = _push_output(r)
    if not r.ok and not _dropped(r):
        refusal = attempt.refusal or _refusal_for(r, output)
        artifact = trail.failure(
            "push", "the retry without the gates was refused too", output=output,
            data={"sha": lost.sha, "branch": lost.branch}) if trail else None
        return dataclasses.replace(
            lost, status=PushStatus.REFUSED, refusal=refusal,
            output=output, retry=Retry.ATTEMPTED, log=artifact, relayed=attempt.relayed,
        )

    # A retry the connection dropped is verified for the same reason the first
    # attempt was: git stopped being able to say what arrived, and reporting it
    # as refused without asking is the misreading this module exists to remove.
    verified = _verify(wt_path, lost.sha, lost.branch, remote, output)
    return dataclasses.replace(
        verified, retry=Retry.ATTEMPTED, args=lost.args,
        refusal=None if r.ok else Refusal.DROPPED, relayed=attempt.relayed)


def push(
    wt_path: str | Path,
    *,
    gated: bool,
    owner_check: OwnerCheck | None,
    sha: str = "",
    branch: str = "",
    remote: str = "origin",
    args: Sequence[str] = (),
    trail: Trail | None = None,
    base_ref: str = "",
) -> PushResult:
    """Push, then confirm the remote moved. See the module docstring.

    `sha` and `branch` default to the worktree's HEAD and current branch. `args`
    is passed through to `git push` — `--force-with-lease` for a rebase, or an
    explicit remote and refspec for a first push. `base_ref` is a local ref the
    branch sits on (the rebase target, the PR base); `plan_line` counts commits
    on top of it when it resolves, and callers that do not know one omit it.
    `gated` consults the publishing gate and is required of every caller, as is
    `owner_check`, which runs after the gate and raises to refuse a push whose
    commits may not go.

    The gate is asked before the two local reads, not after: it answers whether
    anything may happen at all, and a held run should leave the repository
    untouched rather than shell out twice to describe a push it will not make.
    That is why a held result carries only what the caller passed in — no caller
    reads a SHA off one, and the gate's own draft names the command instead.
    """
    argv = tuple(args)
    if gated and not core.publishing.enabled():
        core.publishing.draft("push", _push_command(wt_path, argv))
        return PushResult(PushStatus.HELD, sha, branch, remote=remote, args=argv)

    sha = sha or git.client.head_sha(cwd=wt_path)
    branch = branch or git.client.current_branch(cwd=wt_path)

    if owner_check is not None:
        owner_check(wt_path, _outgoing(wt_path, remote, sha, branch))

    # Said before git runs, so a reader sees what is about to move — which tip,
    # under which lease, with or without the hook — while it can still be stopped.
    # core.log.info always prints to stderr; it is not gated on a quiet flag.
    core.log.info(plan_line(
        wt_path, sha=sha, branch=branch, remote=remote, args=argv, base_ref=base_ref,
    ))

    attempt = _attempt_push(wt_path, argv, trail, branch=branch)
    r = attempt.result
    output = _push_output(r)
    if not r.ok and not _dropped(r):
        refusal = attempt.refusal or _refusal_for(r, output)
        if refusal is Refusal.QUEUE_TIMEOUT:
            detail = "push timed out waiting for an otto-queue slot"
        elif refusal is Refusal.QUEUE_UNAVAILABLE:
            detail = "push could not get an otto-queue slot"
        else:
            detail = "git refused the push"
        artifact = trail.failure(
            "push", detail, output=output,
            data={"sha": sha, "branch": branch}) if trail else None
        return PushResult(PushStatus.REFUSED, sha, branch, refusal=refusal,
                          output=output, remote=remote, args=argv, log=artifact,
                          relayed=attempt.relayed)

    # A drop is not yet a failure: the packfile may have arrived whole and only
    # the acknowledgement been lost, which `_verify` settles in one round trip.
    if not r.ok and trail:
        trail.warn("push", "the connection dropped mid-push — asking the remote "
                           "what it holds", data={"sha": sha, "branch": branch})

    verified = _verify(wt_path, sha, branch, remote, output)
    result = dataclasses.replace(
        verified, args=argv, refusal=None if r.ok else Refusal.DROPPED,
        relayed=attempt.relayed)
    if result.status is not PushStatus.LOST:
        return result
    return _retry_lost(wt_path, result, remote, argv, trail)


def _outgoing(wt_path: str | Path, remote: str, sha: str, branch: str) -> Outgoing:
    """What a push of *sha* to *remote*'s *branch* sends, as the pre-push hook sees it."""
    url = git.client.out("remote", "get-url", "--push", remote, cwd=wt_path)
    tracked = _tracked(wt_path, remote, branch) or ZERO_SHA
    ref = f"refs/heads/{branch}"
    return Outgoing(remote, url, (f"{ref} {sha} {ref} {tracked}",))


_LEASE_PREFIX = "--force-with-lease="


def _tracked(wt_path: str | Path, remote: str, branch: str) -> str:
    """What this checkout last saw *remote*'s *branch* at, or "" when it never did."""
    return git.client.out("rev-parse", "-q", "--verify",
                          f"refs/remotes/{remote}/{branch}", cwd=wt_path)


def _lease_on(args: Sequence[str]) -> str | None:
    """The SHA an explicit `--force-with-lease=<ref>:<sha>` names; None without one.

    "" is a real answer — a lease that the ref must not exist yet.
    """
    for arg in args:
        if arg.startswith(_LEASE_PREFIX) and ":" in arg:
            return arg.rsplit(":", 1)[1]
    return None


def plan_line(wt_path: str | Path, *, sha: str, branch: str, remote: str,
              args: Sequence[str], base_ref: str = "") -> str:
    """One line saying what the push about to run will do, for a reader to stop on.

    `base_ref` is counted with local refs only. After a rebase the remote-tracking
    tip is still the pre-rebase SHA, so counting that..local includes the base's
    newly arrived commits; when the caller names a base that resolves here, the
    count is what the branch adds on top of it. An unknown or empty base keeps
    the lease-or-tracked count.
    """
    tracked = _tracked(wt_path, remote, branch)
    lease = _lease_on(args)
    on_top = ""
    range_base = lease if lease else tracked
    # Local refs only: a fetch here would be a network round trip. With a
    # resolvable base the count is every commit on top of that base (a stale
    # local base overcounts); otherwise it is what the push sends past the
    # lease or tracked ref.
    if base_ref and git.client.ok(
        "rev-parse", "--verify", "--quiet", f"{base_ref}^{{commit}}", cwd=wt_path,
    ):
        count = git.client.out("rev-list", "--count", f"{base_ref}..{sha}", cwd=wt_path)
        on_top = base_ref
    elif range_base:
        count = git.client.out("rev-list", "--count", f"{range_base}..{sha}", cwd=wt_path)
    else:
        count = git.client.out("rev-list", "--count", sha, "--not",
                               f"--remotes={remote}", cwd=wt_path)
    n = (f"{count} commit{'' if count == '1' else 's'}" if count.isdigit()
         else "commit count unknown (rev-list could not count it; is the lease SHA known locally?)")
    if count.isdigit() and on_top:
        n = f"{n} on top of {on_top}"
    verb = "force-push" if _forced(args) else "push"
    remote_at = git.client.abbrev(tracked) or "(none)"
    parts = [f"Will {verb} {branch} to {remote}: remote {remote_at} -> local "
             f"{git.client.abbrev(sha)}"]
    if lease is not None:
        parts.append(f"lease on {git.client.abbrev(lease) or '(absent ref)'}")
    elif _forced(args):
        parts.append("no lease")
    parts.append(n)
    parts.append("pre-push hook skipped (--no-verify)" if _hooks_skipped(args)
                 else "pre-push hook runs")
    return ", ".join(parts)


def _push_command(wt_path: str | Path, args: Sequence[str]) -> str:
    """The `git push` the caller asked for, spelled out for a human to re-run."""
    return " ".join(["git", "-C", f"'{wt_path}'", "push", *args])


def _forced(args: Sequence[str]) -> bool:
    """Whether these push arguments already overwrite what the remote holds."""
    return any(arg == "-f" or arg.startswith("--force") for arg in args)


def resume_command(result: PushResult, wt_path: str | Path) -> str:
    """The command that finishes what this push held, refused, or lost.

    Data rather than a log line, so `land.LandResult` can carry it into
    `pr status` and the MCP result — the two readers that most need to know what
    would complete the job and could surface none of the six prose variants this
    replaces. Empty only for `PUSHED`, which needs nothing.

    The arguments the caller pushed with are replayed, because a resume that
    drops them is a second refusal waiting to happen: `pr update` pushes with
    `--force-with-lease`, and after its pre-push hook is fixed a plain `git push`
    is still non-fast-forward. A force is never suggested for a push that was
    not already forced: an un-forced divergence is `pull --rebase`, and a stale
    lease is `ls-remote` on the full ref.

    `UNVERIFIED` is the one answer that is a check rather than a retry — the push
    has very likely landed, so re-pushing it would be acting on a question
    `ls-remote` answers in one round trip.
    """
    if result.status is PushStatus.PUSHED:
        return ""
    if result.status is PushStatus.UNVERIFIED:
        return f"git -C '{wt_path}' ls-remote {result.remote} {result.branch}"
    if result.refusal is Refusal.STALE_LEASE:
        return (
            f"git -C '{wt_path}' ls-remote {result.remote} "
            f"refs/heads/{result.branch}"
        )
    if result.refusal is Refusal.DIVERGED and not _forced(result.args):
        return (
            f"git -C '{wt_path}' pull --rebase {result.remote} {result.branch}"
        )
    return _push_command(wt_path, list(result.args))


# What `ssh -v` prints once the server has taken the key. On its own it says the
# key is authorised and nothing about whether the session then succeeded.
_KEY_ACCEPTED = "server accepts key"

# How ssh says the authentication itself failed, whoever the host is. This is
# the signal the agent diagnosis turns on, and it is matched positively for a
# reason: the opposite test — listing the greetings that mean success — is a
# guess about wording every forge spells differently, and a greeting missing
# from such a list reads as a failure and earns a healthy agent the blame. A
# Gitea host answering "Welcome to Gitea" did exactly that while the list held
# GitHub's, GitLab's and Bitbucket's phrasings.
#
# ssh's exit code cannot stand in for it: a host that authenticates and then
# refuses a shell exits 1, which is what a refused key exits too.
_AUTH_DENIED = (
    "permission denied",
    "no more authentication methods",
    "authentication failed",
)

# Probe outcomes that answer nothing about credentials. Without them the "no
# denial found" branch below reads silence as success and tells the operator
# their credentials are fine — on a timeout, on a host key it will not verify,
# on a connection that never opened. Each is a different failure and none of
# them is evidence either way, so the probe says nothing at all.
_PROBE_INCONCLUSIVE = (
    "host key verification failed",
    "could not resolve hostname",
    "connection refused",
    "connection timed out",
    "operation timed out",
    "no route to host",
    "network is unreachable",
)


@dataclass(frozen=True)
class SshTarget:
    """Where an ssh probe should connect, split the way ssh's argv wants it.

    The port is separate because ssh takes it as `-p`, not as part of the
    destination: handed `host:2222` it resolves the whole string as a hostname
    and fails with "Could not resolve hostname host:2222". A probe that failed
    that way would report a DNS fault for every enterprise remote on a
    non-default port — which is precisely the wrong-diagnosis class this whole
    change exists to remove.
    """

    host: str = ""
    port: str = ""

    @property
    def probeable(self) -> bool:
        return bool(self.host)

    @property
    def args(self) -> list[str]:
        """The destination and port as ssh's own arguments.

        Empty for an unprobeable target rather than a bare `""` destination,
        so a caller that skipped `probeable` builds no argv at all instead of
        one ssh would read as a hostname of nothing.
        """
        if not self.probeable:
            return []
        return (["-p", self.port] if self.port else []) + [self.host]


def _ssh_host(wt_path: str | Path, remote: str) -> SshTarget:
    """Where to probe for *remote*, or an unprobeable target when it is not ssh.

    Only `git@host` scp-style and `ssh://` URLs answer. An https remote returns
    nothing, because its credentials are a helper's business and an ssh probe
    would say nothing true about them.

    The two forms spell a port differently, which is the whole reason this is
    parsed rather than passed through: `ssh://host:2222/path` carries it in the
    authority, while scp-style `host:path` uses the same colon for the path and
    cannot express one at all.
    """
    url = git.client.out("remote", "get-url", remote, cwd=wt_path)
    if not url:
        return SshTarget()
    if url.startswith("ssh://"):
        authority = url[len("ssh://"):].split("/", 1)[0]
        # An IPv6 literal authority such as `[::1]:2222` is not handled here:
        # rpartition(":") would split inside the brackets rather than at the
        # host/port boundary. Accepted gap rather than an oversight — an
        # internal tool's ssh remotes are host names in practice.
        host, _, port = authority.rpartition(":")
        # No colon at all leaves `host` empty and the whole authority in `port`.
        if not host:
            return SshTarget(authority)
        return SshTarget(host, port) if port.isdigit() else SshTarget(authority)
    if "@" in url and ":" in url and not url.startswith("http"):
        return SshTarget(url.split(":", 1)[0])
    return SshTarget()


def diagnose_ssh_auth(wt_path: str | Path, remote: str) -> str:
    """One line saying why ssh would not authenticate, or empty if it would.

    `Permission denied (publickey)` is the same sentence for causes with
    nothing in common: no key offered at all, a key the remote has never been
    told about, and — the one that is invisible without `ssh -v` — a key the
    remote *accepts* whose signature the local agent then refuses to produce.
    That last one happens whenever the private half is passphrase-protected and
    the agent holding it will not sign for this process: a sandboxed subprocess,
    a cron job, a detached shell. The push output shows none of it, so an
    operator reads "permission denied", assumes their key is wrong, and goes
    looking in the remote's settings for a fault that is on their own machine.

    Best-effort and never fatal: a probe that cannot run leaves the report as it
    was rather than replacing a true error with a speculative one. That covers
    a nonzero exit or empty output from ssh itself, and — for a container or a
    sandboxed subprocess with no `ssh` on `PATH` at all — the `FileNotFoundError`
    `proc.run` does not catch on the caller's behalf the way `gh.client.run`
    does; this is the one caller of `proc.run` in the module for which a
    missing binary is an expected, not exceptional, outcome.
    """
    target = _ssh_host(wt_path, remote)
    if not target.probeable:
        return ""
    try:
        probe = core.proc.run(
            ["ssh", "-v", "-o", "BatchMode=yes",
             # `no` rather than `accept-new`: this is a diagnostic, and
             # `accept-new` writes an unknown host into known_hosts. Pinning
             # trust as a side effect of explaining an error is a change the
             # operator never asked for, and it would make the probe's second
             # run behave differently from its first.
             "-o", "StrictHostKeyChecking=no",
             "-o", "UserKnownHostsFile=/dev/null",
             "-T", *target.args],
            # A round trip to a remote host, bounded by latency rather than by
            # payload — exactly what `timeouts.NETWORK` describes.
            timeout=core.timeouts.NETWORK,
        )
    except FileNotFoundError:
        return ""
    output = probe.combined_output.lower()
    if not output:
        return ""
    if probe.returncode == core.proc.TIMEOUT_RETURNCODE:
        return ""
    if any(marker in output for marker in _PROBE_INCONCLUSIVE):
        return ""
    if not any(marker in output for marker in _AUTH_DENIED):
        # ssh authenticated, so the credentials are not what the push tripped
        # over — a missing repository denies access with the same sentence git
        # printed. Naming the agent here would be a confident wrong answer, and
        # this is the branch an unrecognised greeting falls into.
        return ("ssh authenticates to this host, so the credentials are not the "
                "problem — check the remote path exists and you have write access")
    if _KEY_ACCEPTED not in output:
        # The remote never got as far as taking the key, so the key itself is
        # what to fix rather than anything holding it.
        return ""
    return ("the remote accepted your key and the signature failed after — "
            "the ssh agent would not sign for this process, not a key the "
            "remote rejected")


def _auth_hint(result: PushResult, wt_path: str | Path) -> list[str]:
    """The ssh diagnosis for *result*, as nothing or a single line.

    A list rather than a string so the caller loops instead of branching on
    emptiness — whether there is a hint at all is this function's question, not
    the reporter's, and asking it here keeps both the probe gate and the empty
    case out of the report's control flow.
    """
    if result.refusal is not Refusal.AUTH:
        return []
    hint = diagnose_ssh_auth(wt_path, result.remote)
    return [hint] if hint else []


def _refused_headline(result: PushResult) -> str:
    """What to lead a refused push with.

    A push that died on a dropped connection was not refused by anybody, and
    "nothing reached the remote" is a claim nothing has established — whether
    anything reached it is precisely what the drop left open.

    The two credential and reachability refusals name themselves rather than
    printing the enum: "push refused (auth)" is a category, and what the reader
    needs is the sentence that sends them to the right place.
    """
    if result.refusal is Refusal.DROPPED:
        return "push dropped mid-transfer — what the remote took is unconfirmed"
    if result.refusal is Refusal.AUTH:
        return "push refused — the remote would not accept your credentials"
    if result.refusal is Refusal.UNREACHABLE:
        return "push refused — the remote could not be reached"
    if result.refusal is Refusal.STALE_LEASE:
        return ("push refused — origin moved off the commit the lease named "
                "(stale lease); nothing reached the remote")
    if result.refusal is Refusal.QUEUE_TIMEOUT:
        return "push timed out waiting for an otto-queue slot — nothing reached the remote"
    if result.refusal is Refusal.QUEUE_UNAVAILABLE:
        return "push not attempted — otto-queue slot unavailable — nothing reached the remote"
    return f"push refused ({result.refusal}) — nothing reached the remote"


def _unverified_headline(result: PushResult) -> str:
    """What to lead a push the remote could not be asked about with.

    "pushed" is a claim about what git did, and it holds for the ordinary
    unverified push: git exited zero and only the confirming round trip failed.
    A drop makes it false. There the local `git push` errored and was routed to
    the remote rather than to `REFUSED` precisely because nobody could say what
    arrived — and the remote then could not say either, so both accounts of this
    push are missing and neither may be reported as the other. The commit is
    still named, because the reader's next move is to ask about that SHA.
    """
    if result.refusal is Refusal.DROPPED:
        return (f"the connection dropped and the remote could not be asked "
                f"whether it holds {git.client.abbrev(result.sha)}")
    return (f"pushed {git.client.abbrev(result.sha)} but could not reach the "
            f"remote to confirm it landed")


def _lost_headline(result: PushResult) -> str:
    """What to lead a lost push with.

    git reporting success is what makes the classic lost push so hard to notice,
    and it is the one thing that did not happen when the connection dropped.
    Saying it anyway sends the reader looking for a clean push in a scrollback
    that holds a screen of ssh diagnostics instead.
    """
    if result.refusal is Refusal.DROPPED:
        return "the connection dropped and the remote does not hold the commit"
    return "push reported success but the remote did not move"


def _print_output_tail(result: PushResult) -> None:
    """The last lines of what the push said, labelled when they are a replay.

    A relayed push has already printed every line once, live; the reprint is
    there for the verdict a long hook scrolled away, and the header says so. A
    result nobody watched is printed as it always was, with no header to claim
    otherwise.
    """
    lines = core.proc.tail(result.output).splitlines()
    if result.relayed and lines:
        noun = "line" if len(lines) == 1 else "lines"
        core.log.dim(f"Last {len(lines)} {noun} of the git push output "
                     f"(already shown above):")
    for line in lines:
        core.log.dim(line)


def report(result: PushResult, wt_path: str | Path) -> None:
    """Say what happened, in the terms the reader has to act on."""
    if result.status is PushStatus.PUSHED:
        core.log.ok(f"Pushed {git.client.abbrev(result.sha)} to {result.branch}")
        # The terminal is full of red ssh diagnostics at this point, and the one
        # thing the reader needs is that none of it cost them the push.
        if result.refusal is Refusal.DROPPED:
            core.log.dim("the connection dropped during the transfer — the remote "
                    "holds it anyway, nothing to do")
        return

    # A draft is not a failure, and `publishing.draft` has already said so.
    if result.status is PushStatus.HELD:
        return

    resume = resume_command(result, wt_path)

    if result.status is PushStatus.UNVERIFIED:
        core.log.warn(f"{_unverified_headline(result)} — check with: {resume}")
        # Only a push that was lost and then retried can reach here having made
        # two transfers, and the reader has to know that to read the check above:
        # what `ls-remote` answers is the fate of the retry, not of the push they
        # watched fail.
        if result.retry is not Retry.NONE:
            core.log.dim(_RETRY_NOTE[result.retry])
        return

    if result.status is PushStatus.REFUSED:
        core.log.error(_refused_headline(result))
        _print_output_tail(result)
        # After git's own words, not instead of them: the probe is a second
        # opinion about output the reader can still see for themselves.
        for line in _auth_hint(result, wt_path):
            core.log.dim(line)
        if result.log:
            core.log.dim(f"full output: {result.log}")
        core.log.dim(f"Resume: {resume}")
        return

    core.log.error(_lost_headline(result))
    # A lost push's output is a clean push's chatter and worth nothing to the
    # reader. A dropped one's is the only account of what killed it.
    if result.refusal is Refusal.DROPPED:
        _print_output_tail(result)
    # Named rather than left to the resume line below, because the reader is not
    # always standing in the repository this happened in: `push_intent` reports a
    # push made in another terminal, and a review fix pass pushes from a worktree
    # under the state root that nobody has seen.
    core.log.dim(f"repo:     {wt_path}")
    core.log.dim(f"branch:   {result.branch}")
    core.log.dim(f"expected: {git.client.abbrev(result.sha)}")
    core.log.dim(f"origin:   {git.client.abbrev(result.remote_sha) or 'no such ref'}")
    core.log.dim(_RETRY_NOTE[result.retry])
    core.log.dim(f"Resume: {resume}")
