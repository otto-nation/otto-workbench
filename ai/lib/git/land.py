"""The owner of every commit a fix pass makes, and of the push under it.

`push` answers whether a commit reached the remote. Nothing owned the step
before it, so each pass wrote its own: stage, build a message, run `commit`,
decide what an empty commit means, read HEAD back, push, and turn all of that
into a status. Four passes did it four ways, and the differences were not
choices — one forgot the empty-commit case, one never named a resume command,
one read HEAD and one did not, and only one of them consulted the publishing
gate.

Landing is one act with one result. `land` performs it and `LandResult` is what
it did, in the `CommitStatus` vocabulary land owns, so a pass records an
outcome rather than reconstructing one from a `CmdResult` and a `PushResult`
it has to reconcile itself.

`land_head` is the same act for a caller whose commits already exist — `pr
rebase` replays the branch's own, so it has nothing to stage and everything
after that in common. It is also the caller that reads `LandResult.held`: with
the gate shut, a held landing is `pr rebase --no-push` finishing exactly as
asked rather than a push that fell short, and `resume` is the line it prints.

Three rules the passes disagreed on, settled here:

1. **Every outcome has a status.** `_PUSH_STATUS` maps the push owner's five
   answers onto the commit vocabulary and a test asserts it covers the enum, so
   a new `PushStatus` cannot arrive as a silently missing key.
2. **Every unfinished outcome names its resume command.** `resume` is the exact
   thing to run, as data — `push.resume_command` renders it, and a caller
   passes it to a reviewer, a summary, or `pr status` without knowing which of
   five ways the push fell short.
3. **A SHA is citable only once it is on the remote.** `citable` is that rule as
   a property. A commit link that 404s for the reviewer reading it is worse than
   a reply deferred a round, and `PUSH_HELD`, `PUSH_LOST` and `PUSH_UNVERIFIED`
   all leave a SHA that only exists locally.

The commit takes a nested heavy hold (listed repos) and the push is gated,
which is the split every caller wants and only one of them implemented. A local commit asserts nothing to
anybody: it makes the pass's work reviewable and durable, and it keeps the next
round from reading its own dirty tree as a refused commit. The push is the
outward act, so it waits for the same permission every posted comment waits for.
`gated=True` is therefore the answer for a pass that runs on somebody's behalf,
and the entry point opens the gate under `--post`.

`paths` decides the commit's scope. `None` stages the whole tree, which is what
a pass owning the worktree wants. A list stages exactly those paths as literal
pathspecs, which is what a pass that computed a snapshot difference wants — it
is the only thing keeping a build artifact or unrelated work in progress out of
a commit the pass then pushes.

Two conditions raise rather than returning a status, because neither is an
outcome: a `git add` that fails, and a HEAD that will not read back after a
commit git said it made. Both mean the repository is not answering, and a pass
that treats them as "nothing to commit" reports success having lost the work.

Three recoveries sit around a landing. Two are options rather than defaults,
because a caller that does not ask for them wants the plain answer; the third
runs on every commit, because the hook that causes it is not the caller's to
name:

- `regen` — a pre-push hook that rewrites generated files leaves the tree dirty
  and the push refused, and the commit underneath it was fine. Naming a message
  commits what the hook wrote and pushes once more. The retry reports the
  original commit, which is the one the caller's entries are stamped with; the
  regeneration rides above it. The retry is abandoned rather than attempted when
  committing the regenerated files leaves the tree dirty anyway — a hook reads
  the worktree and not the commits under it, so pushing then sends a HEAD the
  green run never saw.
- `recover_from` — the agent a fix pass ran committed its own work, so the pass
  finds nothing to commit and has a commit it did not make to account for.
  Naming the HEAD from before the pass lets the owner attribute and push it.
  Recovery only ever *adds* information: it never overwrites what the caller's
  own commit attempt concluded, because reporting `no_changes` over a commit a
  hook rejected publishes "nothing needed doing" about work that was refused.
- A pre-commit hook that rewrites a staged file in the worktree and then
  refuses leaves the index holding the old bytes — porcelain `MM`, which
  `_modified` does not see. The files present in both `git diff --cached` and
  `git diff` (intersected with `paths` when the commit is scoped) are re-staged
  and `git commit` runs once more, hooks still on. Nothing is retried when that
  set is empty; a second refusal is `COMMIT_FAILED`. `--no-verify` is never
  used here: the rewrite is the hook's, but the commit is still the pass's.
- A commit that exits 75 (`EX_TEMPFAIL`, the queue's "no room, run again"), or
  whose heavy hold is refused as retryable, is asked again up to three times
  rather than reported as a failed commit. When it is still refused the status
  is `COMMIT_FAILED` and the error says the change is staged and uncommitted.
"""

# doc-group: platform

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import core.heavy_gate
import git.client
import core.log
import core.proc
import git.push
from core.proc import CmdResult
from git.push import PushResult, PushStatus
from core.trail import Trail

# git prints these on stdout, with exit 1, when a commit resolves to an empty
# change. `--allow-empty` is not the answer: an empty commit is noise on the
# branch, and the pass has nothing to say in it.
_EMPTY_COMMIT_MARKERS = (
    "nothing to commit",
    "nothing added to commit",
    "no changes added to commit",
)

# sysexits.h EX_TEMPFAIL: the queue's "no room, run again". The commit is asked
# again up to this many times before it is reported as uncommitted.
_EX_TEMPFAIL = 75
_COMMIT_TRIES = 3
_LEFT_STAGED = "the queue was busy; the change is staged and uncommitted"


def _pause(attempt: int) -> None:
    """Back off between commit tries; a seam so tests do not sleep."""
    time.sleep(5.0 * attempt)


class CommitStatus(StrEnum):
    """How the fix pass left the commit — the state everything downstream reads.

    A `StrEnum`, so the persisted values and the JSON payload are the same
    strings they have always been: a state file written before this existed
    still loads, and its plain strings still compare equal to these members.
    The enum is for the code: two of these values are easily confused for one
    another, which is the argument for naming them in one place.
    """

    # Committed and on the remote.
    PUSHED = "pushed"
    # Nothing to commit: the fix pass changed no files.
    NO_CHANGES = "no_changes"
    # A commit was attempted and refused — a hook, or a dirty tree left behind.
    COMMIT_FAILED = "commit_failed"
    # Committed locally; the push was attempted and failed.
    PUSH_FAILED = "push_failed"
    # Committed locally; the push was withheld.
    PUSH_HELD = "push_held"
    # Committed locally; git reported the push and the remote does not hold it.
    # Kept apart from `push_failed` because the operator sees a clean push and
    # would otherwise be told a push failed that, as far as their terminal went,
    # did not.
    PUSH_LOST = "push_lost"
    # Committed locally; the push was reported and the remote could not be asked
    # whether it arrived. Almost certainly on the remote, which is why it is not
    # `push_lost` — that names a remote that answered, and answered no. Treated
    # as unpushed everywhere it matters, because "probably" is not a SHA a
    # reviewer can be handed.
    PUSH_UNVERIFIED = "push_unverified"
    # Render-time only, never persisted: HEAD has moved past the snapshot, but
    # the commit that moved it is not one a reviewer can open, so the summary
    # says the work was handled without naming a SHA for it.
    RECONCILED = "reconciled"


# The push owner's answers in the commit vocabulary. Complete by construction —
# `land_test` asserts it covers `PushStatus`, because a status this map does not
# answer for is a `KeyError` in the middle of a pass that has already committed.
_PUSH_STATUS = {
    PushStatus.PUSHED: CommitStatus.PUSHED,
    PushStatus.HELD: CommitStatus.PUSH_HELD,
    PushStatus.REFUSED: CommitStatus.PUSH_FAILED,
    PushStatus.LOST: CommitStatus.PUSH_LOST,
    # Its own status rather than folded into `push_lost`: an unverified push has
    # almost certainly landed, and rendering it as a remote that does not hold
    # the commit is as unfounded as rendering it as pushed. The run cannot make
    # either claim, so it makes neither.
    PushStatus.UNVERIFIED: CommitStatus.PUSH_UNVERIFIED,
}


def commit_status(status: PushStatus) -> CommitStatus:
    """The push owner's answer, in the vocabulary a fix pass records.

    Public for the one caller that pushes a commit it did not just make —
    `review-threads` sending a held commit on a later run — which has a
    `PushResult` and no landing to read the status off. `land` uses this too, so
    the two cannot answer differently.
    """
    return _PUSH_STATUS[status]


def committed_nothing(result: CmdResult) -> bool:
    """Whether a failed `git commit` failed only because nothing was staged.

    The dirty check ahead of the commit answers "dirty" when git could not read
    the worktree at all, so reaching the commit does not prove there was work.
    git declining an empty commit is the expected end of that path rather than a
    failure to report or raise on, and this is the read that cannot be wrong
    about it.
    """
    text = f"{result.stdout}\n{result.stderr}".lower()
    return any(marker in text for marker in _EMPTY_COMMIT_MARKERS)


@dataclass(frozen=True)
class LandResult:
    """What became of a commit and its push, and what would finish the job.

    `sha` is empty for everything that never committed. `error` carries what git
    said when it refused, and `push` the owner's own result for a caller that
    needs the refusal kind or what the remote turned out to hold.
    """

    status: CommitStatus
    sha: str = ""
    error: str = ""
    # The exact command that completes what was held or refused, or "" when
    # nothing mechanical would — a commit a hook rejected needs the tree
    # repaired, which is not a command this can name.
    resume: str = ""
    push: PushResult | None = None

    @property
    def ok(self) -> bool:
        """Committed, and the remote holds it."""
        return self.status is CommitStatus.PUSHED

    @property
    def tempfail(self) -> bool:
        """The push timed out waiting for an otto-queue slot."""
        return self.push is not None and self.push.tempfail

    @property
    def held(self) -> bool:
        """Nothing was attempted, because the publishing gate was shut.

        Not a failure, and separate from `ok` because the two callers that
        matter act on it differently: a fix pass reports a held push as work
        still owed, and `pr rebase --no-push` reports it as the run finishing
        exactly as asked, with `resume` as the line it prints.
        """
        return self.status is CommitStatus.PUSH_HELD

    @property
    def citable(self) -> bool:
        """Whether the SHA may be named outward. Rule 3, as a property."""
        return self.ok


def _pathspecs(paths: Iterable[str] | None) -> list[str]:
    """The paths as pathspecs git will read as filenames.

    `:(literal)` because git reads these as pathspecs, not filenames. A file
    actually named `report[1].md` would otherwise match as a character class and
    stage whichever unrelated paths it happened to glob — the opposite of what
    staging by name is here to guarantee.
    """
    return [f":(literal){path}" for path in sorted(paths or ())]


def _stage(wt_path: str | Path, scope: list[str], whole_tree: bool) -> None:
    """Stage the commit's scope, raising when git could not.

    `-A` rather than `-u` for the whole tree: a fix that adds files — tests,
    fixtures — would otherwise be dropped from the commit while still counted as
    fixed.
    """
    args = ["-A"] if whole_tree else ["--", *scope]
    staged = git.client.run("add", *args, cwd=wt_path)
    if not staged.ok:
        raise RuntimeError(core.proc.failure_message("Failed to stage the commit", staged))


def _landed(wt_path: str | Path, sha: str, result: PushResult) -> LandResult:
    """One push's answer as a landing. The only place a `LandResult` is built."""
    return LandResult(
        commit_status(result.status),
        sha=sha,
        error="" if result.ok else result.output.strip(),
        resume=git.push.resume_command(result, wt_path),
        push=result,
    )


def _modified(wt_path: str | Path) -> set[str]:
    """The tracked files with unstaged modifications, from git's own status.

    `run` rather than `lines`: the marker this reads is in the first two columns,
    and stripping the output would take the leading space off the first line and
    leave it looking like anything but a modification.
    """
    status = git.client.run(
        "status", "--porcelain", "--untracked-files=no", cwd=wt_path,
    )
    return {line[3:] for line in status.stdout.splitlines() if line.startswith(" M ")}


def _hook_rewrites(
    wt_path: str | Path, paths: Iterable[str] | None,
) -> list[str]:
    """Files a pre-commit hook rewrote in the worktree without restaging.

    After a refused commit the porcelain is `MM` — index and worktree both
    differ from HEAD, and from each other. `_modified` reads ` M `, the
    unstaged-only spelling, and misses this.
    """
    staged = set(git.client.lines("diff", "--cached", "--name-only", cwd=wt_path))
    unstaged = set(git.client.lines("diff", "--name-only", cwd=wt_path))
    rewritten = staged & unstaged
    if paths is not None:
        rewritten &= set(paths)
    return sorted(rewritten)


def _regenerated(wt_path: str | Path, before: set[str]) -> list[str]:
    """The tracked files the hook rewrote, and none the operator had edited.

    A hook runs against a worktree that may already be dirty — `pr rebase`
    stashes, but the stash is popped back before the push, and `pr ci --fix`
    never stashes at all. Status alone cannot tell a file the hook just
    regenerated from one the operator was midway through editing: both read
    ` M `. Committing the difference rather than the whole set is what keeps
    this commit to hook-authored content, which is the only content it claims
    to hold and the only content `--no-verify` is defensible for.

    A file the operator had already modified *and* the hook then rewrote is
    excluded, which loses the regeneration rather than committing an edit
    nobody offered. The push is refused either way, and the operator is left
    holding their own work — the outcome to prefer when the two cannot be told
    apart.
    """
    return sorted(_modified(wt_path) - before)


def _validated(wt_path: str | Path, trail: Trail | None,
               dirty_before: set[str] = frozenset()) -> bool:
    """Whether the tree the pre-push hooks read is the one about to be pushed.

    A hook validates the worktree, not the commits under it, so a recovery that
    leaves anything uncommitted lets the hooks pass on content no commit holds —
    and the green run then says nothing about the HEAD that reaches the remote.
    Two things reach here uncommitted: the operator's own edits, which
    `_regenerated` deliberately excludes, and a file the hook *created*, which
    its `" M "`-only filter never saw in the first place.

    Refusing is right for both, but they are not the same news, so
    *dirty_before* — what was already modified when the push began — sorts the
    leftovers into work that was the operator's and output that appeared during
    the push. Defaulting it to empty attributes nothing rather than
    misattributing it: a caller that did not snapshot cannot tell them apart.

    A `status` that cannot be read counts as dirty, for the reason `is_dirty`
    gives: this answer gates a push, and "don't know" must not be spelled the
    same way as "clean".
    """
    r = git.client.run("status", "--porcelain", cwd=wt_path)
    if not r.ok:
        core.log.error(core.proc.failure_message(
            "Cannot tell whether the recovery left the worktree dirty — not pushing", r,
        ))
        if trail:
            trail.error("push", "worktree state unreadable before retry")
        return False

    leftover = [line[3:] for line in r.stdout.splitlines() if line.strip()]
    if not leftover:
        return True
    yours = [p for p in leftover if p in dirty_before]
    if trail:
        trail.error("push", "recovery left the worktree dirty",
                    data={"files": leftover, "pre_existing": yours})
    core.log.error("Recovery left uncommitted changes — not pushing:")
    for path in leftover:
        # Marked per file rather than described in one line below the list:
        # the two kinds routinely appear together, and the operator's next move
        # differs per file.
        core.log.dim(f"  {path}{'  (yours, already modified)' if path in yours else ''}")
    # The usual case, and the one the operator can act on. Without saying so the
    # refusal reads as a fault in the recovery rather than as a decision it made
    # on their behalf.
    if yours:
        core.log.info("Marked files were already modified when the push started — "
                 "yours to commit or discard. The pre-push hooks read them, so "
                 "pushing without them would send a HEAD nothing checked.")
    return False


def _retry_after_regen(
    wt_path: str | Path,
    message: str,
    *,
    gated: bool,
    owner_check: git.push.OwnerCheck | None,
    args: Sequence[str],
    trail: Trail | None,
    dirty_before: set[str],
    base_ref: str = "",
) -> PushResult | None:
    """Commit what a pre-push hook regenerated and push once more, or None.

    None whenever the recovery does not apply or never reaches a second push —
    nothing was regenerated, staging or committing it failed, or the commit left
    the tree dirty anyway. The caller then reports its original push, which is
    the honest answer: the commit it made is still the one its work is in. When
    the retry does run, its own result comes back whatever it says.

    `dirty_before` is what the worktree had modified before the push, so the
    hook's output can be told from the operator's own uncommitted work. See
    `_regenerated`.
    """
    modified = _regenerated(wt_path, dirty_before)
    if not modified:
        return None

    core.log.info("Committing regenerated files...")
    if trail:
        trail.info("push", "committing regenerated files before retry",
                   data={"files": modified})
    # Stage only the files `_regenerated()` found modified, not everything
    # `add -A`/`add -u` would sweep up.  The commit is hook-authored content
    # exclusively.
    if not git.client.ok("add", "--", *_pathspecs(modified), cwd=wt_path):
        core.log.error("Failed to stage regenerated files.")
        return None
    # --no-verify: the only content in this commit is what a pre-push hook
    # just produced.  Re-running the pre-commit chain re-checks work that
    # has already been checked, on the recovery path where a failure is
    # most expensive (the 2026-09-04 incident: 5m25s then a stranded
    # rebase).  The narrowed staging above ensures nothing else rides in.
    #
    # A pathspec commit for the same reason `_commit` uses one: staging is not
    # the whole of the scope, and a bare `commit` takes everything already in
    # the index — including content the operator staged before the push began,
    # which would then be force-pushed under a message describing a
    # regeneration.
    committed = git.client.run(
        "commit", "--no-verify", "-m", message, "--", *_pathspecs(modified),
        cwd=wt_path,
    )
    if not committed.ok:
        _record_commit_failure(trail, committed.combined_output)
        return None
    if not _validated(wt_path, trail, dirty_before):
        return None

    # Reported whichever way it went: a second push happened, and the operator
    # who watched the first one refused is owed the same line about this one —
    # including the resume command, when it fell short too.
    result = git.push.push(
        wt_path, gated=gated, owner_check=owner_check, args=args, trail=trail,
        base_ref=base_ref,
    )
    git.push.report(result, wt_path)
    return result


def _moved_head(wt_path: str | Path, before: str) -> str:
    """HEAD, when it is no longer the commit the caller recorded, else "".

    Both sides go through git, so an abbreviated `before` — which is what a
    caller that recorded a SHA for a reviewer has — still compares equal to the
    full HEAD it names.
    """
    head = git.client.head_sha(cwd=wt_path)
    if not head or git.client.same_commit(head, before, cwd=wt_path):
        return ""
    return head


def _unrecovered(wt_path: str | Path, prior: LandResult) -> LandResult:
    """What the caller knows when recovery found no commit it did not make.

    Recovery exists to add information. When it finds none, whatever the commit
    attempt already established stands — see the module docstring.

    With nothing but `NO_CHANGES` to preserve, the tree itself distinguishes the
    two remaining readings. Changes still sitting there after a commit was
    attempted mean something refused it, not that there was nothing to commit.
    """
    if prior.status is not CommitStatus.NO_CHANGES:
        return prior
    if git.client.is_dirty(wt_path):
        status = git.client.run("status", "--porcelain", cwd=wt_path)
        all_names = [line[3:] for line in status.stdout.splitlines() if len(line) > 3]
        names = all_names[:10]
        listed = f": {', '.join(names)}" if names else ""
        if len(all_names) > len(names):
            listed += f" … and {len(all_names) - len(names)} more"
        core.log.error(
            f"commit failed: changes remain uncommitted in the worktree{listed}"
        )
        return LandResult(
            CommitStatus.COMMIT_FAILED,
            error="changes remain uncommitted in the worktree",
        )
    return prior


def _recover(
    wt_path: str | Path,
    prior: LandResult,
    before: str,
    *,
    gated: bool,
    owner_check: git.push.OwnerCheck | None,
    args: Sequence[str],
    trail: Trail | None,
    base_ref: str = "",
) -> LandResult:
    """Account for a commit made outside the caller's own attempt."""
    sha = _moved_head(wt_path, before)
    if not sha:
        return _unrecovered(wt_path, prior)

    if git.push.holds(wt_path, sha):
        return LandResult(CommitStatus.PUSHED, sha=sha)

    core.log.info(f"Recovered {git.client.abbrev(sha)} — committed outside the pass")
    result = git.push.push(
        wt_path, gated=gated, owner_check=owner_check, sha=sha, args=args, trail=trail,
        base_ref=base_ref,
    )
    git.push.report(result, wt_path)
    return _landed(wt_path, sha, result)


@dataclass(frozen=True)
class _Commit:
    """What the commit half produced: a SHA to push, or the outcome to report.

    Exactly one of the two is set. A commit that was made has no status yet —
    the push decides it — and the `CommitStatus` vocabulary has no spelling for
    "committed, not pushed" on purpose, so the two cases are separate fields
    rather than one `LandResult` carrying a status the next line overwrites.
    """

    sha: str = ""
    outcome: LandResult | None = None


def _record_commit_failure(trail: Trail | None, output: str) -> None:
    """Record a failed commit and say where the whole of its output went.

    Split out of `_commit` so the artifact check does not add a third nesting
    level to a function already branching on the commit's own outcome.
    """
    if not trail:
        return
    artifact = trail.failure("commit", "commit failed", output=output)
    if artifact:
        core.log.dim(f"full output: {artifact}")


def _retry_after_hook(
    wt_path: str | Path,
    committed: CmdResult,
    message: str,
    limit: list[str],
    paths: Iterable[str] | None,
    whole_tree: bool,
    wrap: Callable[[list[str]], list[str]] | None = None,
    env: dict[str, str] | None = None,
) -> CmdResult:
    """Re-stage a pre-commit rewrite and retry the commit once, or the original."""
    if committed_nothing(committed):
        return committed
    restage = _hook_rewrites(wt_path, None if whole_tree else paths)
    if not restage:
        return committed
    if not git.client.ok("add", "--", *_pathspecs(restage), cwd=wt_path):
        return committed
    return git.client.run(
        "commit", "-m", message, *limit, cwd=wt_path, wrap=wrap, env=env,
    )


def _held_commit(
    wt_path: str | Path, message: str, limit: list[str],
    paths: Iterable[str] | None, whole_tree: bool,
) -> CmdResult:
    """`git commit` plus one hook-rewrite retry, under a nested heavy hold."""
    with core.heavy_gate.hold(
        core.heavy_gate.HeavyWork.COMMIT, cwd=wt_path,
        label=f"git commit ({Path(wt_path).name})",
    ) as slot:
        env = {**os.environ, **slot.env} if slot.env else None
        committed = git.client.run(
            "commit", "-m", message, *limit, cwd=wt_path,
            wrap=slot.wrap_argv, env=env,
        )
        if not committed.ok:
            committed = _retry_after_hook(
                wt_path, committed, message, limit, paths, whole_tree,
                wrap=slot.wrap_argv, env=env,
            )
        slot.record(committed.returncode)
        return committed


def _reraise_unless_retry(exc: core.heavy_gate.GateUnavailable, *, last: bool) -> None:
    """Raise *exc* when it is final or not retryable; return when asking again."""
    if last or not exc.retryable:
        raise exc


def _commit_waiting(
    wt_path: str | Path, message: str, limit: list[str],
    paths: Iterable[str] | None, whole_tree: bool,
) -> CmdResult:
    """`_held_commit`, asked again while the queue only says "no room yet".

    Exit 75 (`EX_TEMPFAIL`) from the commit, or a hold refused as retryable,
    means wait and run again, not that the commit failed. After `_COMMIT_TRIES`
    the last answer is returned (or the refusal raised) for the caller to
    report as an uncommitted, still-staged change.
    """
    attempt = 0
    while True:
        attempt += 1
        last = attempt >= _COMMIT_TRIES
        try:
            committed = _held_commit(wt_path, message, limit, paths, whole_tree)
        except core.heavy_gate.GateUnavailable as exc:
            _reraise_unless_retry(exc, last=last)
            core.log.info(f"commit waiting for the queue (try {attempt}): {exc}")
            continue
        if last or committed.returncode != _EX_TEMPFAIL:
            return committed
        core.log.info(f"commit got exit {_EX_TEMPFAIL}; retrying (try {attempt})")
        _pause(attempt)


def _commit(
    wt_path: str | Path,
    *,
    message: str,
    paths: Iterable[str] | None,
    trail: Trail | None,
) -> _Commit:
    """Stage the scope and commit it, or say why there is nothing to push."""
    whole_tree = paths is None
    scope = _pathspecs(paths)
    if whole_tree and not git.client.is_dirty(wt_path):
        return _Commit(outcome=LandResult(CommitStatus.NO_CHANGES))
    if not whole_tree and not scope:
        return _Commit(outcome=LandResult(CommitStatus.NO_CHANGES))

    _stage(wt_path, scope, whole_tree)

    # A pathspec commit when the scope is explicit, so content the operator
    # staged before the pass started stays staged instead of riding along.
    limit = [] if whole_tree else ["--", *scope]
    try:
        committed = _commit_waiting(wt_path, message, limit, paths, whole_tree)
    except core.heavy_gate.GateUnavailable as exc:
        error = f"{exc} ({_LEFT_STAGED})" if exc.retryable else str(exc)
        return _Commit(outcome=LandResult(CommitStatus.COMMIT_FAILED, error=error))
    if not committed.ok:
        if committed_nothing(committed):
            return _Commit(outcome=LandResult(CommitStatus.NO_CHANGES))
        error = (
            committed.stderr.strip() or committed.stdout.strip()
            or f"git commit exited {committed.returncode} with no output"
        )
        if committed.returncode == _EX_TEMPFAIL:
            error = f"{error} ({_LEFT_STAGED})"
        core.log.error(f"commit failed: {error}")
        # combined, not `error`: a pre-commit chain prints its banner on
        # stdout and its verdict there too, so the stderr-first reading the
        # message takes is the wrong one for the record.
        _record_commit_failure(trail, committed.combined_output)
        return _Commit(outcome=LandResult(CommitStatus.COMMIT_FAILED, error=error))

    sha = git.client.head_sha(cwd=wt_path)
    if not sha:
        # The commit above succeeded, so HEAD not reading back is the repo
        # saying something is wrong with it — louder than reporting no sha.
        raise RuntimeError("Committed, but could not read the new HEAD")

    subject = message.splitlines()[0] if message.strip() else "(no subject)"
    core.log.info(f"Committed {git.client.abbrev(sha)} — {subject}")
    if trail:
        trail.info("commit", "committed the pass's work", data={"sha": sha})
    return _Commit(sha=sha)


def _push_and_retry(
    wt_path: str | Path,
    sha: str,
    *,
    gated: bool,
    owner_check: git.push.OwnerCheck | None,
    args: Sequence[str],
    trail: Trail | None,
    regen: str | None,
    base_ref: str = "",
) -> LandResult:
    """Push *sha*, recovering once from a pre-push hook that rewrote the tree.

    The half of a landing that does not depend on who made the commit, so
    `land` and `land_head` reach the remote the same way.

    A retry that ran is the answer reported, because its checks are what a
    caller repairing the tree has to satisfy and the first attempt's went stale
    the moment the regenerated files were committed. One exception: a retry that
    printed nothing leaves the original standing, so a report is never emptied
    out by a second attempt that failed silently. The SHA is the caller's
    either way — the regeneration rides above it.
    """
    # Read before the push, because the hook runs during it: afterwards there is
    # no way to tell a file the hook rewrote from one the operator had already
    # edited, and the regeneration commit would carry both.
    dirty_before = _modified(wt_path) if regen is not None else set()
    result = git.push.push(
        wt_path, gated=gated, owner_check=owner_check, sha=sha, args=args, trail=trail,
        base_ref=base_ref,
    )
    git.push.report(result, wt_path)
    # Only a repairable refusal can be a regenerating hook: a push the remote
    # dropped left nothing behind to commit, and `push` has already asked the
    # remote and retried that one itself.
    if not result.repairable or regen is None:
        return _landed(wt_path, sha, result)

    retried = _retry_after_regen(
        wt_path, regen, gated=gated, owner_check=owner_check, args=args,
        trail=trail, dirty_before=dirty_before, base_ref=base_ref,
    )
    if retried is not None and (retried.ok or retried.output.strip()):
        return _landed(wt_path, sha, retried)
    return _landed(wt_path, sha, result)


def land(
    wt_path: str | Path,
    *,
    message: str,
    gated: bool,
    owner_check: git.push.OwnerCheck | None,
    paths: Iterable[str] | None = None,
    args: Sequence[str] = (),
    trail: Trail | None = None,
    regen: str | None = None,
    recover_from: str | None = None,
    base_ref: str = "",
) -> LandResult:
    """Commit the work in *wt_path* and push it, and say what became of both.

    `message` is the full commit message, subject and body. `gated` decides
    whether the push consults the publishing gate and is required, the same way
    `push.push` requires it, and `owner_check` likewise (see there). `paths` scopes the commit — `None` for the whole
    tree, a list for exactly those files. `args` is passed through to `git push`.
    `base_ref` is the local ref `push.plan_line` counts on top of, when the caller
    knows one. `regen` is the commit message for files a pre-push hook rewrote, and asks for
    the retry that recovers from one; `recover_from` is HEAD before the caller's
    work began, and asks for a commit made outside the caller to be accounted
    for. Both are described in the module docstring, and both are off by default.

    Nothing to commit is `NO_CHANGES`, not a failure: a pass whose agent changed
    nothing has an outcome, and it is the same outcome whether the emptiness was
    visible before the commit or only to git.
    """
    made = _commit(wt_path, message=message, paths=paths, trail=trail)
    if made.outcome is not None:
        if recover_from is None:
            return made.outcome
        return _recover(
            wt_path, made.outcome, recover_from,
            gated=gated, owner_check=owner_check, args=args, trail=trail,
            base_ref=base_ref,
        )

    return _push_and_retry(
        wt_path, made.sha, gated=gated, owner_check=owner_check, args=args,
        trail=trail, regen=regen, base_ref=base_ref,
    )


def commit_only(
    wt_path: str | Path,
    *,
    message: str,
    paths: Iterable[str] | None = None,
    trail: Trail | None = None,
) -> LandResult:
    """Stage and commit locally without pushing (`NO_CHANGES`, `COMMIT_FAILED`, or `PUSH_HELD`)."""
    made = _commit(wt_path, message=message, paths=paths, trail=trail)
    if made.outcome is not None:
        return made.outcome
    return LandResult(CommitStatus.PUSH_HELD, sha=made.sha)


def land_head(
    wt_path: str | Path,
    *,
    gated: bool,
    owner_check: git.push.OwnerCheck | None,
    args: Sequence[str] = (),
    trail: Trail | None = None,
    regen: str | None = None,
    base_ref: str = "",
) -> LandResult:
    """Push the commit HEAD already points at, and say what became of it.

    `land` for a caller whose work is already committed. `pr rebase` replays the
    branch's own commits, so there is nothing left to stage and a commit of its
    own would be an empty one — but everything after the commit is the same act,
    with the same `regen` recovery and the same result. Sharing it is what keeps
    the rebase path from reconstructing a `CommitStatus` and a resume command out
    of a `PushResult` itself, which is how it came to have neither.

    `gated`, `owner_check`, `args`, `trail` and `regen` mean what they mean in `land`.
    """
    return _push_and_retry(
        wt_path, git.client.head_sha(cwd=wt_path),
        gated=gated, owner_check=owner_check, args=args, trail=trail, regen=regen,
        base_ref=base_ref,
    )
