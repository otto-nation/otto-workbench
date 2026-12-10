"""A PR's comment threads: read them, reconcile them with the state file, and triage, fix, or settle them.

`run_threads` is the flow `pr comments` runs over a resolved target: fetch the
PR's threads and conversation, carry the state file's records forward, flag
what an earlier triage already read, and hand off to triage, the fix pass, or
settlement as the arguments ask. A top-level comment is recorded as seen only
once a triage has succeeded over it — see `record_triaged_seen`.
`cli.review_threads` is the command over this — the parser, the run lock, the
trail. Thread state is `pr.comments_state`; triage is
`pr.triage`; the fix pass is `pr.comments_fix`. This is also where the
fix-engine and GitHub-read dependency moved: `fix.comments` and
`gh.pr_data` used to be pulled in by `cli.review_threads` directly, and now
live here instead.
"""

# doc-group: publishing

from __future__ import annotations

import dataclasses
import json
import sys

import core.log
import core.publishing
import core.run_lock
import core.stages
from core.phases import Phase
from agent.registry import PHASES
import fix.comments
import fix.comments_resume
import fix.comments_stages
from git.land import CommitStatus
from gh.pr_data import PRData, fetch_pr_data
import gh.owners
import pr.comments
import pr.comments_fix
import pr.comments_state
import pr.context
import pr.domains
import pr.owed_feedback
import pr.settlement
import pr.state
import pr.thread_replies
import pr.triage
import pr.triage_round
from pr.comments_state import ThreadRecord, ThreadState
from pr.thread_models import CommentItem, CommentSourceKind, PRReport, ReportThread
import review.closeout
from review.deferred_issue import TRACK_ALL


def resolve_verified_threads(threads_raw: list, threads: dict[str, ThreadRecord],
                             repo: str = "") -> int:
    """Resolve all verified threads on GitHub. Returns count resolved."""
    resolved = 0
    for thread_data in threads_raw:
        tid = thread_data["id"]
        record = threads.get(tid)
        if record is None or record.state != ThreadState.VERIFIED:
            continue
        if not pr.comments.resolve_thread(tid, repo=repo):
            continue
        threads[tid] = dataclasses.replace(record, state=ThreadState.RESOLVED)
        resolved += 1
    return resolved


def record_triaged_seen(ctx_args: dict, report: PRReport, trail, pr_data: PRData, *,
                       triaged=None) -> None:
    """Record the report's top-level comments as read, after triage succeeded.

    Only a triage that returned a usable answer reaches this, and under `--fix`
    only once the fix pass has returned and recorded the outcome of every item
    triage decomposed. Every comment in the report was either flagged seen from
    the prior record or sent to that triage, so the whole set is what has now
    been read.

    Recording before triage, as this once was, made a failed triage — an
    empty reply, a provider error — mark a review body read that no model had
    decomposed, and the next run dropped it from triage for good. Best-effort
    in the safe direction: a save that fails leaves the comments unseen, which
    re-reports them once.

    A resumed `--fix` pass passes the checkpoint as *triaged* so comments that
    arrived after it stay unseen rather than being stamped read from this
    report. Its owed count also leaves out review bodies *pr_data* shows
    answered, as `owed_feedback` does.
    """
    try:
        if triaged is None:
            seen_issue = pr.owed_feedback.seen_record(report.issue_comments)
            seen_review = pr.owed_feedback.seen_record(
                report.review_body_comments)
            owed_review_bodies = 0
            owed_issue_comments = 0
        else:
            seen_issue = dict(triaged.seen_issue_comments)
            seen_review = dict(triaged.seen_review_body_comments)
            answered = pr.owed_feedback.answered_review_body_ids(pr_data)
            owed_review_bodies = sum(
                1 for c in report.review_body_comments
                if not pr.owed_feedback.is_seen(c, seen_review) and c["id"] not in answered
            )
            owed_issue_comments = sum(
                1 for c in report.issue_comments
                if not pr.owed_feedback.is_seen(c, seen_issue)
            )
        st = pr.state.load_or_init(**ctx_args)
        st.comments = dataclasses.replace(
            st.comments,
            seen_issue_comments=seen_issue,
            seen_review_body_comments=seen_review,
            owed_review_bodies=owed_review_bodies,
            owed_issue_comments=owed_issue_comments,
            updated_at=pr.state.now_iso(),
        )
        pr.state.save_state(ctx_args["target_dir"], st)
    except Exception as exc:
        if trail is not None:
            trail.error("state_update", f"seen record update failed: {exc}")
        core.log.error(f"seen record update failed: {exc}")


def build_report(
    repo: str, pr_number: int, pr_data: PRData,
    threads_raw: list[dict], threads: dict[str, ThreadRecord],
) -> PRReport:
    """The PR as one report, read off `pr_data` and the synced thread records.

    No side effects: nothing is fetched beyond `pr_data`, written, or printed.
    `run_threads` builds its report here, and so does a `--reply` answering a
    review body, which has to render the same summary without running the sync
    behind it. Every comment comes back unseen; `mark_report_seen` is the step
    that reads the last round's record into it.
    """
    my_login = pr_data.viewer_login
    report_threads = []
    for thread_data in threads_raw:
        t = threads.get(thread_data["id"]) or ThreadRecord()
        report_threads.append(ReportThread.from_node(
            thread_data, my_login,
            state=t.state,
            reviewer=t.reviewer,
        ))
    return PRReport(
        repo=repo,
        pr_number=pr_number,
        my_login=my_login,
        threads=report_threads,
        issue_comments=pr.comments.fetch_issue_comments(repo, pr_number, my_login, pr_data),
        review_body_comments=pr.comments.fetch_review_body_comments(
            repo, pr_number, my_login, pr_data,
        ),
        verdicts=pr.comments.fetch_reviewer_verdicts(repo, pr_number, pr_data),
    )


def mark_report_seen(
    report: PRReport, comments: pr.domains.CommentsSummary, pr_data: PRData,
) -> None:
    """Flag the report's top-level comments that need no triage, in place.

    A comment is seen when the last round read it, and a review body is also
    seen when GitHub shows it answered (`pr.owed_feedback.answered_review_body_ids`),
    the same test `owed_feedback` applies, so triage skips what the planner,
    the board and standup no longer count as owed.
    """
    pr.owed_feedback.mark_seen(report.issue_comments, comments.seen_issue_comments)
    pr.owed_feedback.mark_seen(report.review_body_comments, comments.seen_review_body_comments)
    answered = pr.owed_feedback.answered_review_body_ids(pr_data)
    for c in report.review_body_comments:
        c["seen"] = c["seen"] or c["id"] in answered


def read_report(ctx, pr_data: PRData) -> PRReport:
    """The report `run_threads` would build, with nothing written on the way.

    The thread records are synced in memory from the state file and the seen
    flags read from the PR state, neither saved: a `--reply` publishing one
    answer must not advance the record a later `--triage` reads, or a review
    body nobody has triaged would read as seen.
    """
    owner, repo_name = ctx.repo.split("/", 1)
    fetched = pr.comments.fetch_threads(owner, repo_name, ctx.pr_number, pr_data)
    prior = pr.comments_state.load_state(pr.comments.threads_state_path(ctx.target_dir))
    threads = pr.comments.sync_threads(
        fetched, prior.threads if prior else {}, pr_data.viewer_login)
    report = build_report(ctx.repo, ctx.pr_number, pr_data, fetched.threads, threads)
    state = pr.state.load_state(ctx.target_dir)
    mark_report_seen(
        report, state.comments if state is not None else pr.domains.CommentsSummary(),
        pr_data)
    return report


def settle_adoptable_map(report: PRReport) -> dict[str, ReportThread]:
    """Threads and synthetic review-body items `--settle` can adopt, keyed by id.

    Review-body ids use `pr.triage.assign_item_ids`, the same assignment
    `--triage` writes, so `rb-<review_id>-<idx>` on the PR is adoptable even
    when the fix snapshot never recorded it.
    """
    by_id = {t.id: t for t in report.threads if t.id}
    items = [
        CommentItem(
            source_id=str(comment["id"]),
            source_type=CommentSourceKind.REVIEW_BODY,
            reviewer=str(comment.get("user") or ""),
            body=str(comment.get("body") or ""),
        )
        for comment in report.review_body_comments
        if comment.get("id") is not None
    ]
    pr.triage.assign_item_ids(items)
    for item in items:
        by_id[item.id] = ReportThread(
            id=item.id,
            reviewer=item.reviewer,
            comments=[{"body": item.body, "author": {"login": item.reviewer}}],
        )
    return by_id


def _resume_decision(args, ctx, toplevel, report, trail) -> fix.comments_resume.ResumeDecision:
    """The checkpoint `--fix` resumes from, or a refusal/empty decision."""
    decision = fix.comments_resume.decide(
        ctx, toplevel,
        fix.comments_resume.mode_for(
            bool(getattr(args, "resume", False)),
            bool(getattr(args, "no_resume", False)),
        ),
        report,
    )
    if decision.refused:
        core.log.error(decision.refusal)
        return decision
    ckpt = decision.checkpoint
    if ckpt is None:
        return decision
    trail.decision(
        "fix_resume",
        f"resuming interrupted fix pass after {ckpt.phase.value}",
        reason="a checkpoint for this PR, branch and HEAD is resumable",
        data={"phase": ckpt.phase.value},
    )
    return decision


def _triage_stage(stages, report, toplevel, ctx_args, trail):
    """Triage announced as a stage; the label is the phase's own."""
    with stages.stage(PHASES[Phase.COMMENTS_TRIAGE].label):
        return pr.triage.run_triage(report, toplevel, ctx_args, trail=trail)


def _fix_stage(stages, triage_result, report, toplevel, ctx, trail, *, verify, resume):
    """The fix pass announced as a stage; the label is the phase's own."""
    with stages.stage(PHASES[Phase.COMMENTS_FIX].label):
        return fix.comments.run_pass(
            triage_result, report, toplevel, ctx, trail=trail,
            verify=verify, resume=resume)


class _FinishRefused(Exception):
    """The finish stage ran and refused; it reports its own reason."""


def _finish_stage(stages, ctx, report, trail, *, track, no_push_verify) -> bool:
    """Finish announced as a stage; a refusal ends it `failed`, not `done`."""
    try:
        with stages.stage("Finish"):
            _finish_or_refuse(ctx, report, trail, track, no_push_verify)
    except _FinishRefused:
        return False
    return True


def _finish_or_refuse(ctx, report, trail, track, no_push_verify) -> None:
    if not review.closeout.finish_deferred_work(
            ctx, report, trail=trail, track=track,
            no_push_verify=no_push_verify):
        raise _FinishRefused


def run_threads(trail, args, ctx) -> int:
    repo = ctx.repo
    pr_number = ctx.pr_number
    branch = ctx.branch
    toplevel = ctx.require_worktree()
    head_sha = ctx.head_sha

    owner, repo_name = repo.split("/", 1)

    # The most stages this run can announce: the fetch, then one for each of
    # triage, the fix pass and the finish that the flags ask for. A stage the run
    # does not reach (a resumed triage, an empty triage result) leaves a gap.
    stages = core.stages.Stages(
        1 + int(args.triage) + int(args.fix) + int(args.finish), trail=trail)

    # Fetch from GitHub (the threads are served from pr_data, no extra API calls)
    with stages.stage("Fetch threads"):
        pr_data = fetch_pr_data(repo, str(pr_number))
        fetched = pr.comments.fetch_threads(owner, repo_name, pr_number, pr_data)
    my_login = pr_data.viewer_login

    state_path = pr.comments.threads_state_path(ctx.target_dir)

    # Load prior state
    prior_state = pr.comments_state.load_state(state_path)
    prior_threads = prior_state.threads if prior_state else {}

    threads_raw = fetched.threads
    trail.info("fetch_threads", f"fetched {len(threads_raw)} threads",
               data={"count": len(threads_raw), "complete": fetched.complete})
    if not fetched.complete:
        core.log.warn(
            f"Only {len(threads_raw)} review threads could be read — the rest are "
            "unreachable right now, so their last-known records are being kept "
            "rather than treated as resolved")

    # Sync
    threads = pr.comments.sync_threads(fetched, prior_threads, my_login)
    synced_resolved = sum(1 for t in threads.values() if t.state == ThreadState.RESOLVED)
    synced_open = len(threads) - synced_resolved
    trail.info("sync_threads", f"{synced_resolved} resolved, {synced_open} open",
               data={"resolved": synced_resolved, "open": synced_open, "total": len(threads)})

    # Resolve verified threads before triage so the agent skips them.
    # Bare `--finish` resolves them inside `finish_deferred_work`, after the
    # unanswered-handback check and the push gate have both passed.
    if args.triage:
        resolved_count = resolve_verified_threads(
            threads_raw, threads, repo=gh.owners.boundary_repo(repo, ctx.host))
        if resolved_count:
            core.log.info(f"Resolved {resolved_count} verified threads")

    # Save state
    pr.comments_state.save_state(state_path, pr.comments_state.CommentsState(
        repo=repo, pr_number=pr_number, my_login=my_login, threads=threads,
    ))

    report = build_report(repo, pr_number, pr_data, threads_raw, threads)
    issue_comments = report.issue_comments
    review_body_comments = report.review_body_comments

    # Dashboard to stderr. Before `mark_report_seen`, as it always was.
    dashboard = pr.comments.render_dashboard(
        pr_number, threads, report.verdicts, issue_comments,
        review_body_comments=review_body_comments,
    )
    print(dashboard, file=sys.stderr)

    # Update unified PR state (best-effort)
    ctx_args = dict(
        target_dir=ctx.target_dir, worktree_root=str(toplevel), repo=repo, branch=branch,
        pr_number=pr_number, head_sha=head_sha,
    )
    try:
        thread_states: dict[str, int] = {}
        for t in report.threads:
            thread_states[t.state] = thread_states.get(t.state, 0) + 1
        blocking = [
            v.get("user", "unknown")
            for v in report.verdicts
            if v.get("state") == "CHANGES_REQUESTED"
        ]
        has_approvals = any(
            v.get("state") == "APPROVED" for v in report.verdicts
        )
        st = pr.state.load_or_init(**ctx_args)
        mark_report_seen(report, st.comments, pr_data)
        # Only the top-level owed_* counts are persisted; they do not depend
        # on the settled set, so it is left empty here.
        owed = pr.owed_feedback.owed_feedback(pr_data, set(), st.comments)
        # The seen record is carried forward, not advanced: nothing has read
        # these comments yet. `record_triaged_seen` advances it once a triage
        # has.
        pr.state.apply(st, pr.domains.CommentsSummary(
            total_threads=len(report.threads),
            by_state=thread_states,
            blocking_reviewers=blocking,
            has_approvals=has_approvals,
            seen_issue_comments=st.comments.seen_issue_comments,
            seen_review_body_comments=st.comments.seen_review_body_comments,
            owed_review_bodies=owed.review_bodies,
            owed_issue_comments=owed.issue_comments,
            complete=fetched.complete,
            updated_at=pr.state.now_iso(),
        ))

        pr.state.save_state(ctx.target_dir, st)
    except Exception as exc:
        trail.error("state_update", f"state update failed: {exc}")
        core.log.error(f"state update failed: {exc}")

    # Triage and/or fix mode
    rc = 0
    if args.triage:
        decision = fix.comments_resume.ResumeDecision()
        if args.fix:
            decision = _resume_decision(
                args, ctx, toplevel, report, trail)
        if decision.refused:
            return 1
        triage_mode = "fix" if args.fix else "triage"
        trail.decision("triage_mode", f"running {triage_mode}",
                       reason="--fix flag" if args.fix else "--triage flag",
                       data={"fix": args.fix, "triage": args.triage})
        resume_ckpt = decision.checkpoint
        if resume_ckpt is not None:
            triage_result, rc = resume_ckpt.triage, 0
        else:
            triage_result, rc = _triage_stage(
                stages, report, toplevel, ctx_args, trail)
        if rc != 0:
            return rc

        if args.fix and triage_result:
            plan_complex = fix.comments_stages.plan_complex_for(toplevel)
            fixable_count = len(
                pr.triage_round.classify_entries(
                    triage_result.threads, plan_complex=plan_complex).fixable)
            fixable_items_count = len(
                pr.triage_round.classify_entries(
                    triage_result.comment_items, plan_complex=plan_complex).fixable)
            trail.decision(
                "fix_classification",
                f"{fixable_count} fixable threads, {fixable_items_count} fixable items identified",
                reason="the entries triage_round.classify_entries routes to the fix agent",
                data={"fixable": fixable_count, "fixable_items": fixable_items_count,
                      "total": len(triage_result.threads),
                      "total_items": len(triage_result.comment_items)},
            )
            fix_pass = _fix_stage(
                stages, triage_result, report, toplevel, ctx, trail,
                verify=not args.no_verify, resume=resume_ckpt)
            trail.info("fix_result", "fix pass complete",
                       data={"fixable": fixable_count,
                             "deferred": len(fix_pass.deferred),
                             "dismissed": len(fix_pass.dismissed),
                             "already_addressed": len(fix_pass.already_addressed),
                             "batches": fix_pass.batches,
                             "max_turns": fix_pass.max_turns,
                             "max_budget": fix_pass.max_budget,
                             "commit_sha": fix_pass.commit_sha,
                             "commit_status": fix_pass.commit_status})
            output = dataclasses.asdict(triage_result)
            output["fix_pass"] = dataclasses.asdict(fix_pass)
            output["issue_comments"] = report.issue_comments
            output["review_body_comments"] = report.review_body_comments
            rc = 1 if fix_pass.commit_status == CommitStatus.COMMIT_FAILED else 0
        else:
            output = dataclasses.asdict(triage_result) if triage_result else {}
            output["issue_comments"] = report.issue_comments
            output["review_body_comments"] = report.review_body_comments
        # After the fix pass as well as triage: a fix pass that raises has
        # recorded none of the items triage decomposed, and they exist nowhere
        # else, so the comments they came from must be read again next run.
        record_triaged_seen(
            ctx_args, report, trail, pr_data,
            triaged=resume_ckpt if args.fix else None,
        )
    else:
        output = dataclasses.asdict(report)

    # After the fix pass, not before: a combined --fix --finish run would
    # otherwise close out the previous run's deferred set and leave this one's
    # untouched. Outside the state-update try/except, because a caller running
    # this to close the loop needs a failure to be an error, not a log line.
    if args.finish and not fetched.complete:
        # Closeout publishes a summary and replies asserting the round is
        # answered. Asserting that over a thread set we could not finish
        # reading is the same error as writing the ledger from it: the threads
        # we never saw are the ones most likely to be unanswered.
        core.log.error(
            "--finish needs the whole thread set and this fetch was short — "
            "nothing was published. Re-run once the threads are readable again "
            "(an exhausted GitHub API budget is the usual cause, and it refills "
            "on its own)")
        return 1

    if args.finish:
        track = TRACK_ALL if args.track_all else frozenset(args.track)
        if not _finish_stage(stages, ctx, report, trail, track=track,
                             no_push_verify=args.no_push_verify):
            return 1

    bare_finish = args.finish and not args.triage
    if not bare_finish:
        json.dump(output, sys.stdout, indent=2)
        print()
    return rc
