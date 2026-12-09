"""Removal of review artifacts, at every lifecycle that removes one.

Three sweeps, one module, so that nothing else in the review system deletes a
review's files: the sweep at the end of a successful run (`cleaned_on_success`),
the stale-intermediate sweep and orphan collection `pr gc` runs, and the prune
of reviews whose PR has been merged or closed.

They differ only in what makes a file collectable — the run being over, age, or
the PR being gone — and all of them read what a review directory holds from
`review.paths.phase_artifacts` rather than naming files themselves.

"The PR being gone" is two questions, because a self-review need not have a PR
at all and most do not. A review carrying a PR number is asked about by number;
one carrying only a head ref is asked whether every PR ever opened from that
branch has ended. A branch with no PR history is never collected on that second
answer — it is indistinguishable from a branch not yet pushed, which is the
ordinary state of a self-review run before its PR exists.

`pr gc` collects loose files at the reviews root once they are a week old and
prunes review directories and run-target directories for merged and closed PRs
(skipping its own target). The `state.json`, `run.lock`, and `trail.jsonl` the
pre-target layout left in a worktree's `.workbench/` are drained by
`bin/migrations/20260916-remove-legacy-worktree-state.sh` at sync, not here.
A flat `<name>.md` and its suffixed siblings are left alone: those are input to
the startup migration that folds the old flat layout into directories.

The scheduled maintenance job (`otto-workbench maintenance start`) runs `pr gc`
each cycle, alongside its sync and stale-worktree cleanup — so this sweep, and
the terminal `pr_outcome` event it fires, no longer depends on someone typing
`pr gc` by hand. The step is skipped on an install without the ai component,
which is what puts `pr` on the path.

Both prunes ask GitHub how a PR ended, so both stop when the account's hourly
quota is spent rather than walking the rest of their allowance against a
question nothing can answer. That is reported as `PruneOutcome.cut_short`
rather than folded into the count: a sweep that pruned nothing because every PR
is still open and one that pruned nothing because it could not ask are the same
number and different facts, and an unattended sweep is only ever read through
them.
"""

# doc-group: pipeline

from __future__ import annotations

import json
import shutil
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import fix.batches
import gh.budget
import gh.client
import core.log
import pr.state
import pr.target
import core.run_lock
import core.workbench_paths
from pr.domains import ReviewStatus
from pr.state import PRClosure, PRCloseState
from review.paths import (
    FILENAME_PIPELINE_STATE,
    FILENAME_PROMPT_STATS,
    REVIEW_EXT,
    ReviewEntry,
    ReviewEntryKind,
    iter_review_entries,
    phase_artifacts,
)
from review.state import read_pipeline_status
from review.types import ReviewMeta
from core.trail import Trail

GC_STALE_DAYS = 7
GC_FAILED_STALE_DAYS = 30
PRUNE_MAX_FILES = 10
# A self-review is kept far longer than one attached to a PR. Its branch may sit
# unpushed for weeks before a PR exists, and the age gate is the only thing
# standing between "not yet pushed" and "deleted" for the window before the
# branch has ever been seen by the remote. Thirty days is the same allowance a
# failed pipeline already gets, for the same reason: the cost of keeping a dead
# review is disk, and the cost of deleting a live one is the user's work.
GC_UNLINKED_STALE_DAYS = 30


@dataclass(frozen=True)
class PruneOutcome:
    """What a prune sweep did, and whether it got to finish.

    A sweep that pruned nothing because every PR is still open and a sweep that
    pruned nothing because it could not ask both used to return 0, and an
    unattended sweep is only ever read through that number — which is how a
    maintenance cycle came to report "nothing to clean" for a run in which it
    never managed to ask a single question.

    A type rather than a second return value: a pair cannot gain a field
    without every call site changing, and this one is read by the CLI, the
    trail record and the maintenance script.
    """

    pruned: int = 0
    cut_short: bool = False

    def __add__(self, other: "PruneOutcome") -> "PruneOutcome":
        return PruneOutcome(
            self.pruned + other.pruned, self.cut_short or other.cut_short,
        )


def _age_days(f: Path, now: float) -> float:
    """How long ago *f* was last written, in days, as of the *now* timestamp.

    Every staleness check here reads an mtime, which is seconds, against a
    threshold stated in days; this is the one place the two meet. `now` is the
    caller's because a sweep compares a whole directory against a single
    instant — reading the clock per file would let a slow walk age its own
    later entries past the threshold.
    """
    return (now - f.stat().st_mtime) / timedelta(days=1).total_seconds()


def cleanup_intermediates(review_dir: Path) -> None:
    """Leave a finished review directory holding only its deliverable.

    What to remove is read off the directory rather than named by the caller,
    so a phase the run happened to take — disprove, or one added later — is
    cleaned without the call site listing it.

    This also sweeps fix.jsonl: a `--fix` pass's log is diagnostic, not a
    finding, so it goes the same way as any other phase log rather than
    surviving the run that wrote it. The fix pass's checklist is named; the
    verify gate's is a glob of every chunk file, because two chunks must not
    share a path. Both belong to the fix engine rather than the phase registry.

    When this runs is not this function's decision — a review run sweeps
    through `cleaned_on_success`, which is what knows the run is over.
    """
    cleanup = phase_artifacts(review_dir)
    cleanup.append(review_dir / FILENAME_PIPELINE_STATE)
    cleanup.append(review_dir / fix.batches.TRACKING_FILENAME)
    cleanup.extend(sorted(review_dir.glob(fix.batches.VERIFY_TRACKING_GLOB)))
    # A run that started before chunked names may have left the unsuffixed file.
    cleanup.append(review_dir / "verify-tracking.md")
    # The staged fix pass's checklists and session logs, one file per chunk, and
    # the directories its plans and escalations are saved in.
    for pattern in (*fix.batches.STAGE_TRACKING_GLOBS, *fix.batches.STAGE_SESSION_GLOBS):
        cleanup.extend(sorted(review_dir.glob(pattern)))
    cleanup.extend(
        p for p in review_dir.glob("prompt-*") if p.name != FILENAME_PROMPT_STATS
    )

    for path in cleanup:
        path.unlink(missing_ok=True)
    for dirname in (fix.batches.PLANS_DIRNAME, fix.batches.ESCALATIONS_DIRNAME):
        shutil.rmtree(review_dir / dirname, ignore_errors=True)


@contextmanager
def cleaned_on_success(review_dir: Path):
    """Every phase of a review run, swept once all of them have succeeded.

    The sweep is scoped rather than tacked onto the last phase because which
    phase is last keeps changing. The pipeline used to clean up as it returned,
    and then the `--fix` pass — which the orchestrator runs after it — wrote
    fix.jsonl into a directory that had already been swept. A phase added
    inside this `with` is cleaned for free; one added after it leaks.

    A run that did not finish keeps everything, because its phase artifacts and
    session logs are the only record of what went wrong. Leaving the scope
    through an exception skips the sweep and does not swallow it — `sys.exit`
    included, which is how a phase reports that it produced no review — and so
    does a pipeline whose state records a failure, since `pr review --recover`
    resumes from exactly those artifacts.

    Failing to tidy up, on the other hand, does not undo a run that worked. The
    sweep is best-effort for that reason — see the comment on its guard.
    """
    yield
    if read_pipeline_status(review_dir) != ReviewStatus.COMPLETED.value:
        return
    # Best-effort: the deliverable is already written, and the orchestrator
    # prints the result JSON its caller parses only after this scope closes. An
    # OSError here — `unlink(missing_ok=True)` still raises on a permissions or
    # read-only-filesystem failure — would otherwise throw away a review that
    # succeeded to report leftover files nobody asked about. The warning is what
    # keeps that from being silent; the leftovers are the next `pr gc`'s work.
    try:
        cleanup_intermediates(review_dir)
    except OSError as exc:
        core.log.warn(f"could not sweep {review_dir} ({exc}) — leaving its intermediates in place")


def _dir_is_all_stale(d: Path, stale_days: int = GC_STALE_DAYS) -> bool:
    """Return True if every file in *d* is older than *stale_days*.

    An empty directory is judged on its own mtime rather than vacuously stale.
    A review run creates its directory and only then writes into it, so between
    the `mkdir` and the first write there is a window in which the directory
    holds no files at all — and a sweep that read "no files" as "nothing here is
    recent" deleted the directory a review was about to write its deliverable
    into. The run then died on the missing path. `pr gc` runs from scheduled
    maintenance, so it lands in that window on its own schedule rather than only
    under a concurrent operator.

    Reading the directory's mtime closes it without a lock: `mkdir` stamps the
    directory itself, so a just-created one is recent by the same clock every
    other entry here is measured against.
    """
    try:
        files = [f for f in d.rglob("*") if f.is_file()]
    except OSError:
        return False
    now = datetime.now().timestamp()
    if not files:
        try:
            return _age_days(d, now) > stale_days
        except OSError:
            return False
    return all(_age_days(f, now) > stale_days for f in files)


def _clean_stale_intermediates(review_dir: Path, stale_days: int = GC_STALE_DAYS) -> int:
    """Remove stale intermediate files from a completed review directory.

    The age filter is what separates this from `cleanup_intermediates`: this
    sweep runs over directories no run owns any more, where a recent file may
    still belong to a review in flight.
    """
    count = 0
    now = datetime.now().timestamp()
    for f in phase_artifacts(review_dir):
        if _age_days(f, now) > stale_days:
            f.unlink(missing_ok=True)
            count += 1
    return count


def _is_migration_input(f: Path, reviews_dir: Path) -> bool:
    """Whether the flat-layout migration would still fold this loose file into a dir.

    The migration keys off a flat `<name>.md` and moves its suffixed siblings along
    with it. A `.md` is always its own input; anything else is only claimable while
    that `.md` is still there. Once it is gone the sibling is stranded, not pending.
    """
    if f.suffix == REVIEW_EXT:
        return True
    stem = f.name.split(".", 1)[0]
    return (reviews_dir / f"{stem}{REVIEW_EXT}").is_file()


def _collect_stray(f: Path, stale_days: int = GC_STALE_DAYS) -> int:
    """Remove one stale loose file at the reviews root. Returns 1 if it went.

    Reviews live in per-review directories, so a loose file is either an unclaimable
    leftover of the flat layout or an agent's scratch file. Staleness is the guard:
    a run still in flight must not have its working files pulled out from under it.
    """
    if _is_migration_input(f, f.parent):
        return 0
    if _age_days(f, datetime.now().timestamp()) <= stale_days:
        return 0
    f.unlink(missing_ok=True)
    core.log.info(f"GC: removed stray {f.name}")
    return 1


def _gc_one_review_dir(entry: ReviewEntry, stale_days: int = GC_STALE_DAYS) -> int:
    """Collect what one review directory has to spare. Returns items cleaned.

    A directory with no deliverable is only worth its artifacts, so it goes
    whole once every one of them is stale. One that has a deliverable keeps it
    and loses its intermediates, but only once no pipeline state says a run
    might still resume from them.
    """
    if entry.kind is ReviewEntryKind.ORPHAN:
        if not _dir_is_all_stale(entry.path, stale_days):
            return 0
        shutil.rmtree(entry.path, ignore_errors=True)
        core.log.info(f"GC: removed orphaned {entry.path.name}")
        return 1
    if (entry.path / FILENAME_PIPELINE_STATE).is_file():
        return 0
    return _clean_stale_intermediates(entry.path, stale_days)


def gc_reviews(reviews_dir: Path | None = None) -> int:
    """Remove orphaned review dirs and stale intermediates. Returns items cleaned.

    Strays and directories are collected in the same pass over the shared walk:
    they were two walks with two notions of what an entry at the root is, and
    the classification now belongs to the walk rather than to either sweep.
    """
    reviews_dir = reviews_dir or core.workbench_paths.reviews_dir()
    if not reviews_dir.is_dir():
        return 0

    cleaned = 0
    for entry in iter_review_entries(reviews_dir):
        if entry.kind is ReviewEntryKind.STRAY:
            cleaned += _collect_stray(entry.path)
            continue
        cleaned += _gc_one_review_dir(entry)

    return cleaned


def _has_pipeline_failure(review_dir: Path) -> bool:
    return read_pipeline_status(review_dir) == ReviewStatus.ERROR.value


def prune_merged_reviews(
    reviews_dir: Path | None = None, max_files: int = PRUNE_MAX_FILES,
) -> PruneOutcome:
    """Remove review directories for merged/closed PRs.

    Stops early when the GitHub budget is spent rather than walking the rest of
    its allowance against a question nothing can answer. The bound is on PRs
    asked about, so without the break a latched sweep would spend all ten slots
    on entries it never asked about — and since the walk is ordered, the next
    sweep would re-walk the same ten and never reach the tail.

    ceiling: a review whose branch will never open a PR — a self-review of the
    default branch is the usual one — is past its age gate, is asked about, and
    is never collected, so it consumes one of the ten slots on every run for
    good. The walk is sorted, so the same ones are always the ones asked. That
    is a slow leak rather than a stall: the rest of the eligible entries are
    collected on later runs and the leak grows only as such branches do.
    Upgrade trigger: if the count of never-reclaimable entries approaches
    `max_files`, so a sweep can spend every slot without collecting anything,
    record the answer per directory and skip re-asking rather than raising the
    cap — raising it spends more quota on the same dead questions.
    """
    reviews_dir = reviews_dir or core.workbench_paths.reviews_dir()
    if not reviews_dir.is_dir():
        return PruneOutcome()

    pruned = 0
    checked = 0

    for entry in iter_review_entries(reviews_dir):
        if checked >= max_files:
            break
        if gh.budget.latched(gh.budget.Resource.GRAPHQL):
            return PruneOutcome(pruned, cut_short=True)

        # A stray file carries no meta, so this is also what keeps the loose
        # files at the root out of a sweep that only prunes whole directories.
        # A review with neither a PR number nor a head ref cannot be asked about
        # either way, and is kept.
        meta = entry.meta
        if not meta.repo or not (meta.pr_number or meta.head_ref):
            continue

        checked += 1

        review_dir = entry.path
        if not _dir_is_all_stale(review_dir, _stale_days_for(review_dir, meta)):
            continue

        ended = _review_work_ended(meta)
        if not ended:
            continue

        shutil.rmtree(review_dir, ignore_errors=True)
        core.log.info(f"Pruned {ended}")
        pruned += 1

    return PruneOutcome(pruned, cut_short=bool(gh.budget.latched(gh.budget.Resource.GRAPHQL)))


def _stale_days_for(review_dir: Path, meta: ReviewMeta) -> int:
    """How long *review_dir* is kept before its liveness is even asked about.

    A failed pipeline is kept longest, because it is the one a person comes back
    to read. A review with no PR number is kept next-longest: the gap between a
    self-review and the PR it precedes is however long the branch takes, and
    that window is the only thing separating "not pushed yet" from "deleted" for
    a branch the forge has never heard of.
    """
    if _has_pipeline_failure(review_dir):
        return GC_FAILED_STALE_DAYS
    return GC_STALE_DAYS if meta.pr_number else GC_UNLINKED_STALE_DAYS


def _gh_repo(meta: ReviewMeta) -> str:
    """The ``--repo`` argument for *meta*, host-qualified when the sidecar knows one.

    A bare ``OWNER/REPO`` resolves against gh's *default* host. On a machine
    authenticated to an enterprise instance and to github.com, that reads the
    wrong instance — a 404, or a same-named public repo, which is the answer
    that matters here because this sweep deletes on what it is told. The
    three-part ``HOST/OWNER/REPO`` form routes to the host named in it.

    Empty host is public github.com, where the bare form is already correct, and
    is what a sidecar written before the field existed means. A repo already
    carrying a host keeps it rather than being qualified twice.
    """
    host = meta.host.strip().strip("/")
    if not host or meta.repo.count("/") != 1:
        return meta.repo
    return f"{host}/{meta.repo}"


def _review_work_ended(meta: ReviewMeta) -> str:
    """Why this review's work is over, or "" while it may still be live.

    One question with two ways of answering it, because a review sidecar carries
    a PR number or it does not, and only the first can be asked about by number.
    The string is the log line's subject, so the caller neither re-derives which
    question was asked nor formats two messages.
    """
    repo = _gh_repo(meta)
    if meta.pr_number:
        closure = _pr_closure(repo, meta.pr_number)
        return f"{meta.repo}#{meta.pr_number} ({closure.state.value})" if closure else ""
    if _branch_is_finished(repo, meta.head_ref):
        return f"{meta.repo} {meta.head_ref} (no open PR remains)"
    return ""


def _branch_is_finished(repo: str, head_ref: str) -> bool:
    """Whether every PR ever opened from *head_ref* has ended.

    The second liveness signal, for a review whose sidecar carries no PR number.
    `_pr_closure` cannot answer for those: there is no number to ask about, so
    the prune skips them and their directories are never reclaimed however long
    the branch has been gone.

    True only when the branch has PR history and all of it is terminal. Both
    other answers are False, and the difference between them is the whole reason
    this is not a remote-ref check:

    - *No PR has ever been opened from this branch.* Indistinguishable, from the
      outside, from a branch that has not been pushed yet — which is the normal
      state of a self-review, whose entire purpose is to run before the PR
      exists. Deleting on this answer would collect the reviews the feature is
      for. `git ls-remote` returns the same empty result for both, which is why
      the branch-no-longer-on-the-remote signal the target sweep's ceiling
      suggests is not the one used here.
    - *A PR is still open.* Live work.

    Asked by head ref rather than by looking for the branch, because a merged
    branch is usually deleted and a deleted branch has no ref to find, while its
    PR remains addressable by the ref it was opened from. `--state all` is what
    makes that true — the default lists open PRs only, and would report every
    merged branch as having no history at all.

    A failure to ask is False, matching `_pr_closure`: keeping a dead review
    costs disk, and gc that deletes on a network blip is worse than gc that runs
    again tomorrow.
    """
    r = gh.client.run(
        "pr", "list", "--repo", repo, "--head", head_ref,
        "--state", "all", "--json", "state",
    )
    if not r.ok:
        core.log.warn(f"GC: could not ask about {repo} {head_ref} — leaving its review in place")
        return False
    try:
        rows = json.loads(r.stdout or "[]")
    except json.JSONDecodeError:
        core.log.warn(f"GC: could not parse gh's response for {repo} {head_ref} — leaving its review in place")
        return False
    if not rows:
        return False
    states = [PRCloseState.parse(row.get("state")) for row in rows]
    return all(state is not None and state.is_terminal for state in states)


def _pr_closure(repo: str, pr_number: int) -> PRClosure | None:
    """How the PR ended, or None — still open, or a question we could not ask.

    Collapsing "open" and "could not ask" into the same absence is deliberate:
    both mean keep the artifacts. gc that deletes on a network blip is worse
    than gc that runs again tomorrow. The collapse is in the return value only —
    every way of failing to ask warns, so an unattended sweep that never prunes
    says why.

    A closure rather than a state alone because the timestamp rides along on a
    call we are making anyway, and it is the only record of when the PR actually
    ended — gc's own clock says when we noticed, which can be a week later.
    Which field carries it belongs to `PRCloseState`, so this reads the one the
    state names instead of choosing between `mergedAt` and `closedAt` itself.
    """
    r = gh.client.run(
        "pr", "view", str(pr_number), "--repo", repo,
        "--json", pr.state.GH_STATE_JSON_FIELDS,
    )
    if not r.ok:
        # The answer stays None — the artifacts are kept either way — but a gh
        # that cannot answer is not a PR that is still open, and the sweep now
        # runs unattended on a schedule. Unlogged, an expired token would read
        # as "nothing was ever ready to prune" for as long as it took anyone to
        # look.
        #
        # A latched call is not warned about here. It made no request, the
        # breaker has already said why once, and repeating it per PR is the
        # warning storm this sweep was the visible symptom of.
        if r.returncode == gh.budget.BUDGET_LATCHED_RETURNCODE:
            return None
        detail = r.detail or f"exit {r.returncode}"
        core.log.warn(f"GC: gh could not report {repo}#{pr_number} ({detail}) — leaving it in place")
        return None
    try:
        fields = json.loads(r.stdout or "{}")
    except json.JSONDecodeError:
        # Surfaced rather than swallowed: "gh said OPEN" and "gh's response was
        # unparseable" both keep the artifacts, and a bare except here would make
        # the second look exactly like the first — a response-format change would
        # then silently stop every future prune from asking a real question.
        core.log.warn(f"GC: could not parse gh's response for {repo}#{pr_number} — leaving it in place")
        return None
    state = PRCloseState.parse(fields.get("state"))
    if state is None:
        # A state the enum does not carry is the JSONDecodeError case wearing a
        # 0 exit: it parses cleanly and means nothing to us.
        detail = fields.get("state") or "no state field"
        core.log.warn(f"GC: gh reported an unrecognized state for {repo}#{pr_number} ({detail}) — leaving it in place")
        return None
    if not state.is_terminal:
        return None
    return PRClosure(state, fields.get(state.ended_at_field) or "")


def _remove_target(target: Path) -> None:
    """Empty *target* and remove it, unlinking its lock file last.

    Raises OSError if anything is left — an entry that would not unlink, or a
    run that recreated one in the window below, which surfaces as ENOTEMPTY
    from the non-recursive rmdir.

    A target is not flat: `pr-rebase` keys its tracking file and session log to
    a directory under the target, so an entry here can be one. Recursing into
    it costs the lock nothing — run.lock sits at the top level, which no
    subtree walk reaches — and the guarantee that matters is the one below,
    where the lock goes last and the rmdir is non-recursive.
    """
    lock_path = target / core.run_lock.LOCK_FILE
    state_path = target / pr.state.STATE_FILE
    # state.json goes after this loop so a target we fail to empty keeps the
    # file the next sweep's glob finds it by.
    for entry in target.iterdir():
        if entry in (lock_path, state_path):
            continue
        # is_symlink first: `is_dir` follows the link, and `rmtree` refuses a
        # symlink outright — so a link to a directory would be reported as a
        # target we could not remove rather than unlinked like the entry it is.
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
            continue
        entry.unlink()
    state_path.unlink(missing_ok=True)
    lock_path.unlink(missing_ok=True)
    target.rmdir()


def _prune_one_target(target: Path) -> bool:
    """Remove a target directory, unless a live run holds it.

    The lock is what tells us no run is *already* in flight. It cannot tell us
    about one that arrives mid-removal: a flock only excludes processes that
    agree on one inode, so once run.lock is unlinked the next contender creates
    a fresh file and takes an uncontended lock on a new inode while we still
    hold the old one. `rmtree` unlinks it partway through its walk and then
    keeps deleting, which is how a target's state.json could be pulled out from
    under a run that had every right to it.

    So the lock file goes last and the directory goes with a non-recursive
    `os.rmdir`, which fails with ENOTEMPTY precisely when a run has recreated
    something in that window. That failure is the answer we want, not an error
    to paper over: we report the target as not pruned and leave it to its new
    owner.

    Returns whether the directory is actually gone, rather than whether the
    removal raised — a caller that logged and counted a target still on disk
    would also lose it from the next sweep, whose glob only finds targets that
    still have a state.json.
    """
    try:
        with core.run_lock.acquire(target, command="pr gc", started=pr.state.now_iso()):
            _remove_target(target)
    except core.run_lock.LockBusy:
        return False
    except OSError as exc:
        # Reported, not raised: one target we could not empty must not abort
        # the sweep, and `not target.exists()` below already says what happened.
        # The exception rides along because the name alone does not distinguish
        # a target a live run recreated from one gc cannot read at all, and a
        # sweep that runs unattended is only ever read through this line.
        core.log.warn(f"GC: could not remove {target.name} ({exc}) — leaving it in place")
    return not target.exists()


def _prune_and_count(target: Path, message: str) -> int:
    """Prune *target*, logging *message* after a successful prune. Returns 1 if it happened.

    A busy or partially-failed prune returns 0 and logs nothing.

    Factored out of prune_merged_targets's loop body so neither of its two
    call sites nests a second `if` inside the loop's `if`.
    """
    if not _prune_one_target(target):
        return 0
    core.log.info(message)
    return 1


def _emit_terminal_summary(
    trail: Trail, state: pr.state.PRState, closure: PRClosure,
) -> None:
    """Record a pruned target's outcome. Reported, not raised, on failure.

    Factored out of `prune_merged_targets`'s loop body so the try/except does
    not add a third level of nesting there — the target is already gone by the
    time this runs, so losing this one record must not also cost every
    remaining target its own prune, the same tradeoff `_prune_one_target` makes.
    """
    try:
        trail.summary(
            pr.state.TERMINAL_SUMMARY_ACTION,
            f"{state.identity.repo}#{state.identity.pr_number} "
            f"{closure.state.value.lower()}",
            data=pr.state.terminal_summary(state, closure),
            context={
                "repo": state.identity.repo,
                "pr": state.identity.pr_number,
                "branch": state.identity.branch,
            },
        )
    # OSError is the expected failure (an unwritable trail root). TypeError and
    # ValueError cover a payload json.dumps cannot serialize, which a later
    # change to terminal_summary could introduce: one unrecordable outcome must
    # not abort the sweep for every target behind it.
    except (OSError, TypeError, ValueError) as exc:
        core.log.warn(
            f"GC: could not record {state.identity.repo}#{state.identity.pr_number}'s "
            f"outcome ({exc}) — continuing the sweep")


def prune_merged_targets(targets_dir: Path | None = None,
                         max_files: int = PRUNE_MAX_FILES,
                         skip: Path | None = None,
                         *,
                         trail: Trail) -> PruneOutcome:
    """Remove target directories for merged/closed PRs.

    Like the reviews sweep, stops rather than spending the rest of its
    allowance once the GitHub budget is gone, and says so in the outcome.

    Replaces the free cleanup a worktree-local state file used to get from
    `wt remove` — target state outlives any single checkout by design, so
    nothing else deletes it.

    `skip` is the caller's own target. It cannot be detected by trying the lock:
    the caller already holds it, so LOCK_ENV would pass us straight through into
    deleting live state.

    `max_files` bounds how many PRs this call asks GitHub about, not how many
    targets it can recover. A corrupt state file is dropped for free, without
    touching the budget, because deleting it costs no network call — the
    budget exists to bound `gh` questions, not local unlinks.

    `trail` is required rather than optional: this sweep is the only code that
    learns a PR has ended, and it is about to delete the state that answers how
    it went. An optional trail is a summary that silently never fires.
    """
    targets_dir = targets_dir or pr.target.targets_root()
    if not targets_dir.is_dir():
        return PruneOutcome()

    pruned = 0
    checked = 0
    for state_file in sorted(targets_dir.glob(f"*/{pr.state.STATE_FILE}")):
        if checked >= max_files:
            break
        # Checked per iteration rather than once up front: the reviews sweep
        # runs first and may have armed the latch, and a budget can also run
        # out partway through this loop.
        if gh.budget.latched(gh.budget.Resource.GRAPHQL):
            return PruneOutcome(pruned, cut_short=True)
        target = state_file.parent
        if skip is not None and target == skip:
            continue
        state = pr.state.load_state(target)
        if state is None:
            # The glob found the file, so this is corrupt rather than absent.
            # Nothing here is authoritative, so dropping it is a clean recovery.
            pruned += _prune_and_count(target, f"Pruned unreadable target state at {target.name}")
            continue
        # ceiling: a target for a branch that never opens a PR is never
        # reclaimed, because the only liveness signal this sweep has is the
        # PR's close state. Upgrade trigger: if these accumulate enough to
        # matter, give this sweep the second signal the reviews sweep now has
        # — `_branch_is_finished`, which asks whether every PR opened from the
        # branch has ended — rather than an age cutoff.
        #
        # The follow-up ledger makes these targets worth slightly more than the
        # bookkeeping they used to hold: entries accrue from the first filing,
        # before a PR exists, so an abandoned branch keeps the record of what it
        # deferred. That is a reason to leave them rather than a new cost — the
        # issues are filed and open either way, and the tracker is where anyone
        # would look for them.
        #
        # Not the branch-no-longer-on-the-remote check this comment used to
        # suggest: a branch that was never pushed and a branch that was merged
        # and deleted both have no remote ref, and the first is live work.
        if not state.identity.pr_number or not state.identity.repo:
            continue
        checked += 1
        closure = _pr_closure(state.identity.repo, state.identity.pr_number)
        if closure is None:
            continue
        removed = _prune_and_count(
            target,
            f"Pruned {state.identity.repo}#{state.identity.pr_number} "
            f"({closure.state.value})")
        pruned += removed
        # After the prune, not before: a target that would not unlink is still
        # live, and its outcome is not history yet.
        if removed:
            _emit_terminal_summary(trail, state, closure)

    return PruneOutcome(pruned, cut_short=bool(gh.budget.latched(gh.budget.Resource.GRAPHQL)))
