"""Recording an operator's hand-settled review threads (`pr comments --settle`).

`--settle <id>` is how the operator tells the CLI what they did by hand where
nothing the tool can read was left behind. It is repeatable, and `--as` picks
which of the three terminal outcomes to record — `fixed` (the default),
`dismissed`, or `addressed` (`already_addressed` is the same outcome, kept so
existing invocations still parse). From there the thread is indistinguishable
from one the pass settled: `--finish` replies on it, resolves it, and gives it
a summary row attributed to the commit that carries the change.

`--as dismissed` requires `--reason <text>`, which becomes the body of the
reply; the other two outcomes render no reason and refuse the flag rather than
swallowing it. `--as fixed` and `--as addressed` cite a commit when
`--commit <sha>` names one; without it, nothing is inferred from line history.
The closeout still names HEAD on an addressed row that stored no SHA, because
the Action cell is a commit, not a verdict word. A `--commit` the remote does
not hold is an error rather than a dropped citation — a link to a commit still
sitting on the machine 404s for the reviewer it was written for.

Naming an id no fix pass recorded is an error listing the threads that are
waiting on a person, unless that id is still open on the PR — then it is
recorded from the PR rather than refused. Recording the outcome a thread
already carries is a no-op that says so; recording a different terminal outcome
replaces it. Recording is its own step: `--settle` publishes nothing and
refuses `--post` and every other phase flag alongside it (`cli.review_threads`).

Split out of `pr.settlement`, which keeps the shared outcome vocabulary and the
GitHub reconciliation half.
"""

# doc-group: publishing

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import core.log
import git.client
import git.push
import pr.comments_fix
import pr.context
import pr.fix_checkpoint
import pr.settlement
import pr.state
import pr.summary_model
from pr.fix import (
    SETTLED_REASON, FixOutcome, FixRecord, ItemOutcome, SettledBy,
    decision_stamp,
)
from pr.thread_models import ReportThread


@dataclass(frozen=True)
class SettledCommit:
    """The commit a hand-settled fix may cite, or why it may cite none.

    Three answers, not two: a commit to name, no commit to name, and an operator
    to stop. Only the last is an error — a settlement whose commit cannot be
    resolved is still worth recording, it just renders without a link.
    """

    sha: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


def resolve_settled_commit(
    wt_path: Path, outcome: ItemOutcome, explicit: str,
) -> SettledCommit:
    """Which commit carries a fix the operator landed by hand.

    Resolved here rather than at render time, and the difference matters: this
    is the one moment the worktree, the remote and the operator are all
    available to ask. A SHA inferred while rendering the closeout could name a
    commit that never left the machine, and the reply citing it would 404 for
    the reviewer it was written for.

    Without an explicit `--commit`, nothing is inferred: line history is not
    the commit that carried the change. `explicit` is the operator naming one.
    It is held to a strict standard: they named that commit, so silently
    declining to cite it would leave them reading a row that says less than they
    asked it to.

    The answer comes back abbreviated, because that is the width every other SHA
    this command persists carries — see `attribution.pass_commit`. Git is asked in full
    first: `push.holds` compares ancestry, and an operator may well have typed a
    tag or a branch name rather than a SHA at all.
    """
    if explicit:
        sha = git.client.out(
            "rev-parse", "--verify", "--quiet", f"{explicit}^{{commit}}", cwd=wt_path,
        )
        if not sha:
            return SettledCommit(
                error=f"--commit names no commit in this worktree: {explicit}"
            )
        if not git.push.holds(wt_path, sha):
            return SettledCommit(error=(
                f"--commit {git.client.abbrev(sha)} is not on the remote — push it "
                f"first, or the reply citing it sends the reviewer to a 404"
            ))
        return SettledCommit(sha=git.client.abbrev(sha))
    return SettledCommit()


@dataclass(frozen=True)
class SettleTargets:
    """The snapshot rows `--settle` will write, plus ids taken from the PR."""

    picked: list[ItemOutcome]
    adopted: frozenset[str] = frozenset()


def settle_targets(
    record: FixRecord,
    targets: list[str],
    threads: Mapping[str, ReportThread] | None = None,
) -> SettleTargets | None:
    """The recorded outcomes `--settle` named, or None once it has said what is missing.

    Every id is checked before any is written. A run that settled the first two
    of three and exited on a typo in the fourth would leave the operator to work
    out which half landed, which is the state surgery this command exists to
    replace.

    An unknown id is an error rather than a silent skip, for the reason
    `review.deferred_issue.validate_track` gives: "settled nothing" and "settled
    the thread you meant" are indistinguishable from the outside, so a typo
    would read as agreement. An id missing from the snapshot but present in
    `threads` is adopted instead: a new row is appended, then treated like any
    other named target. Callers put synthetic `rb-<review_id>-<idx>` items
    from `report.review_body_comments` in that map with the same ids
    `--triage` assigns, so a review-body item on the PR is adopted rather
    than refused.
    """
    by_id = {o.id: o for o in record.items if o.id}
    unknown = sorted({t for t in targets if t not in by_id})
    thread_map = threads or {}
    adoptable = [tid for tid in unknown if tid in thread_map]
    leftover = [tid for tid in unknown if tid not in set(adoptable)]
    if leftover:
        core.log.error(
            f"--settle named threads the fix pass never recorded: {leftover}"
        )
        settleable = sorted(
            (o for o in record.items
             if o.outcome in pr.settlement.UNSETTLED_OUTCOMES),
            key=lambda o: o.id,
        )
        if not settleable:
            core.log.info("No thread in the fix snapshot is waiting on a person.")
            return None
        core.log.info("Threads a person still owes an answer:")
        for item in settleable:
            core.log.info(pr.settlement.format_item_line(item))
        return None
    adopted: set[str] = set()
    for tid in adoptable:
        record.items.append(pr.settlement.thread_outcome(
            thread_map[tid], FixOutcome.NEEDS_HUMAN, SettledBy.OPERATOR, "",
        ))
        by_id[tid] = record.items[-1]
        adopted.add(tid)
    return SettleTargets(
        picked=[by_id[t] for t in targets],
        adopted=frozenset(adopted),
    )


def record_settlement(
    outcome: ItemOutcome, kind: FixOutcome, reason: str, sha: str,
) -> bool:
    """Write one settlement onto its recorded outcome. False when it said this already.

    The whole triple decides: an outcome re-settled the same way but with a
    commit that has since become resolvable has changed, and reporting it as a
    no-op would leave a row uncited that could now name its commit.

    A resolved SHA replaces nothing when there is none to replace — an earlier
    round's attribution outlives a re-settle that could not improve on it. Only
    within one ending, though: a row re-settled as dismissed drops the commit it
    was fixed in, because "dismissed, fixed in abc1234" is not a state the
    operator can have meant, and a reader of the raw snapshot has no way to tell
    which half of it is stale.
    """
    before = (outcome.outcome, outcome.reason, outcome.commit_sha)
    outcome.outcome = kind
    outcome.settled_by = SettledBy.OPERATOR
    outcome.decided_at = decision_stamp()
    # The operator's words for a dismissal, because that is the one settlement
    # whose reply is an argument the reviewer may answer. The other two render
    # from the summary, so their reason says what the provenance field records.
    outcome.reason = reason if kind is FixOutcome.DISMISSED else SETTLED_REASON
    outcome.commit_sha = (sha or outcome.commit_sha) if kind.may_cite_a_commit else ""
    return (outcome.outcome, outcome.reason, outcome.commit_sha) != before


def settled_commits(
    wt_path: Path, picked: list[ItemOutcome], kind: FixOutcome, commit: str,
) -> list[str] | None:
    """One citation per settlement, or None once one of them has failed to resolve.

    Every commit is resolved before any outcome is written, for the reason
    `settle_targets` checks every id before any is written: a run that settles
    two of three and stops on the third leaves the operator to work out which
    half landed. Nothing here mutates an outcome, so returning None discards the
    whole run rather than half of it.

    A fix or an addressed row cites a commit — dismissed does not — so the
    rest come back uncited without git being asked at all.
    """
    if not kind.may_cite_a_commit:
        return ["" for _ in picked]
    resolved = [resolve_settled_commit(wt_path, o, commit) for o in picked]
    failed = next((r for r in resolved if not r.ok), None)
    if failed:
        core.log.error(failed.error)
        return None
    return [r.sha for r in resolved]


def report_settlement(
    outcome: ItemOutcome, kind: FixOutcome, was: FixOutcome, sha: str,
    *, adopted: bool = False,
) -> None:
    """Say what was recorded, what it replaced, and how the closeout will render it.

    The uncited case earns its own line because the operator's next move depends
    on it: the row is settled either way, but it names no commit until they pass
    `--commit <sha>` for the one that carries it.
    """
    label = pr.settlement.settle_label(kind)
    replaced = f" (was {pr.settlement.settle_label(was)})" if not adopted and was != kind else ""
    cited = (
        f", addressed in {sha}" if kind is FixOutcome.ALREADY_ADDRESSED and sha
        else f", fixed in {sha}" if sha else ""
    )
    if adopted:
        suffix = " (not in the fix snapshot — taken from the PR)"
    else:
        finding = pr.settlement.quoted_finding(outcome.summary)
        suffix = f" — {finding}" if finding else ""
    core.log.info(f"{outcome.id}: recorded as {label}{replaced}{cited}{suffix}")
    if kind.may_cite_a_commit and not sha:
        if kind is FixOutcome.ALREADY_ADDRESSED:
            core.log.info(
                f"{outcome.id}: no commit cited — the summary row will cite HEAD. "
                f"Pass --commit <sha> to name a specific tree"
            )
        else:
            core.log.info(
                f"{outcome.id}: no commit cited — the summary row will read "
                f"\"{pr.summary_model.ActionCell.UNATTRIBUTED}\". Pass --commit <sha> "
                f"to cite one"
            )


def settle_flag_error(kind: FixOutcome, reason: str, commit: str) -> str:
    """What is wrong with this combination of --as, --reason and --commit, or "".

    A flag that does not apply is refused rather than ignored. An operator who
    typed a justification and watched the run succeed has every reason to
    believe the reviewer will read it.
    """
    if kind is FixOutcome.DISMISSED and not reason:
        return (
            "--as dismissed needs --reason: a dismissal that tells the reviewer "
            "their point does not apply, and gives them nothing to argue with, "
            "is worse than no reply at all"
        )
    if reason and kind is not FixOutcome.DISMISSED:
        return (
            f"--reason is only read for --as dismissed; "
            f"--as {pr.settlement.settle_label(kind)} renders none"
        )
    if commit and not kind.may_cite_a_commit:
        return (
            f"--commit is only read for --as fixed or --as addressed; "
            f"--as {pr.settlement.settle_label(kind)} cites no commit"
        )
    return ""


def _refuse_no_snapshot() -> int:
    core.log.error(
        "No fix snapshot to settle against — run "
        "`pr comments --fix` first"
    )
    return 1


def _state_from_open_threads(
    ctx: pr.context.ResolvedContext,
    wt_path: Path,
    targets: list[str],
    threads: Mapping[str, ReportThread] | None,
) -> pr.state.PRState | None:
    """A new snapshot when *targets* are still open on the PR, else None."""
    found = bool(threads) and any(tid in threads for tid in targets)
    if not found:
        return None
    return pr.state.load_or_init(
        target_dir=ctx.target_dir,
        repo=ctx.repo,
        branch=ctx.branch,
        pr_number=ctx.pr_number,
        head_sha=ctx.head_sha,
        worktree_root=str(wt_path),
    )


def run_settle(
    ctx: pr.context.ResolvedContext,
    targets: list[str],
    as_name: str,
    reason: str,
    commit: str,
    answers: Sequence[ItemOutcome] = (),
    *,
    fetch_threads: Callable[[], Mapping[str, ReportThread]] | None = None,
) -> int:
    """Record that the operator settled these threads by hand.

    The ending the fix pass cannot see. A thread it routed to a person is
    settled off the tool's surface — the operator writes the fix, commits it,
    pushes — and nothing in that sequence reaches the snapshot, so the closeout
    goes on reporting a thread that has been dealt with as awaiting discussion.

    Local state only, and deliberately so: `--post` gates every other write, and
    a command that recorded *and* published in one step would leave the operator
    no way to read the closeout back before it left the machine. What this leaves
    behind is a snapshot `--finish` treats like any other settled thread.

    `fetch_threads` is lazy: it is only called when an id is missing from the
    snapshot. A thread it returns can be recorded even when no fix pass ran.
    """
    try:
        kind = pr.settlement.SETTLE_AS[as_name]
    except KeyError:
        core.log.error(f"--as {as_name} is not a settlement outcome")
        return 1
    flag_error = settle_flag_error(kind, reason, commit)
    if flag_error:
        core.log.error(flag_error)
        return 1

    wt_path = ctx.require_worktree()
    state = pr.state.load_state(ctx.target_dir)
    prepared = pr.fix_checkpoint.prepared_partial(ctx, state, answers=answers)
    record = (
        prepared[0].fix.fix if prepared is not None
        else (state.fix.fix if state is not None else None)
    )
    known = {
        o.id for o in (record.items if record is not None else []) if o.id
    }
    missing = [tid for tid in targets if tid not in known]
    threads: Mapping[str, ReportThread] | None = None
    if missing and fetch_threads is not None:
        threads = fetch_threads()

    if record is None or not record.items:
        opened = _state_from_open_threads(ctx, wt_path, targets, threads)
        if opened is not None:
            state = opened
        elif fetch_threads is None:
            return _refuse_no_snapshot()
        else:
            # Nothing is recorded here: the throwaway record exists only so
            # settle_targets reports the targets it never recorded.
            settle_targets(FixRecord(), targets, threads=threads or {})
            return 1
    else:
        # Adopting a partial snapshot is irreversible; validate on a copy.
        probe = settle_targets(
            copy.deepcopy(record), targets, threads=threads,
        )
        if probe is None:
            return 1
        # Adopting marks the checkpoint ADOPTED; a bad --commit must fail
        # first so --fix can still resume.
        if settled_commits(wt_path, probe.picked, kind, commit) is None:
            return 1
        try:
            state = pr.fix_checkpoint.adopt_partial(
                ctx, state, answers=answers,
            )
        except pr.fix_checkpoint.CheckpointAdoptError as exc:
            core.log.error(str(exc))
            return 1
        empty = state is None or not state.fix.fix.items
        if empty:
            state = _state_from_open_threads(ctx, wt_path, targets, threads)
        if empty and state is None:
            return _refuse_no_snapshot()

    result = settle_targets(state.fix.fix, targets, threads=threads)
    if result is None:
        return 1

    shas = settled_commits(wt_path, result.picked, kind, commit)
    if shas is None:
        return 1

    settled = 0
    for outcome, sha in zip(result.picked, shas):
        was = outcome.outcome
        if not record_settlement(outcome, kind, reason, sha):
            core.log.info(
                f"{outcome.id}: already recorded as "
                f"{pr.settlement.settle_label(kind)} — nothing to do"
            )
            continue
        settled += 1
        adopted = outcome.id in result.adopted
        report_settlement(outcome, kind, was, sha, adopted=adopted)
        if not adopted:
            continue
        thread = (threads or {}).get(outcome.id)
        reviewer = thread.reviewer if thread else ""
        if reviewer:
            state.fix.reviewers[outcome.id] = reviewer

    if not settled:
        return 0

    state.fix.rearm_closeout()
    pr.state.save_state(ctx.target_dir, state)
    core.log.info(
        f"Recorded {settled} settled thread(s) — next: "
        f"{pr.comments_fix.CLOSEOUT_COMMAND}"
    )
    return 0
