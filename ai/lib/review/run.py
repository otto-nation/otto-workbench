"""The two review flows, and the tail they share.

A PR review and a self review are not one flow with a mode switch. They differ
in *order*, not only in values: the self flow refuses a superseded review as its
first statement, before it has paid for anything, while the PR flow refuses only
once it holds a worktree, so that a refusal still cleans up what it read. The
self flow releases its recover pin the moment the pipeline is done with it; the
PR flow holds both worktrees to the end because the pin's own failure path can
exit. Four more differences of that kind are listed against
`tests/review_flow_characterisation_test.py`, which exists to keep them honest.

A parameter cannot express where a statement runs. Trying to make one do it
produces a single flow whose reader must hold a dozen booleans to know what
happens next, and whose ordering tests all pass because every ordering is
reachable. So: two flows, stated plainly, over one shared tail —
`finish_review` — which is the part that genuinely does not differ.

Both return a `ReviewOutcome`. The caller needs the review file back: a self
review's lives under a branch-derived directory that `review_file_path` cannot
produce, so a CLI that recomputed it would emit an all-zero summary for a review
that ran.

`run_self_review` reviews the checkout at the path it is handed — unpushed
commits, dirty files, untracked files — not the remote branch. It resolves the
base once (`pr.context.base_branch`) and refuses an operator `--base` that names
nothing (`review.preflight.refuse_unresolvable_base`) before spending anything.
The collection that actually reads the tree is `review.collect`; this module is
the order those checks run in.
"""

# doc-group: pipeline

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import core.log
import core.prompt
import core.run_lock
from core.phases import Phase
from core.trail import Trail
import gh.client
import git.client
import pr.context
import pr.state
import pr.target
import review.convergence
import review.invoke
import review.issue
import review.preflight
import review.publish
import review.recover
import review.worktree
from review.completion import ReviewOutcome, finish_review, resolve_prior_review
from review.paths import FILENAME_PIPELINE_STATE, FILENAME_SESSION


@dataclass(frozen=True)
class ReviewFlags:
    """What the operator asked for, as a value rather than an argv namespace.

    The flows read these and nothing else off the command line, which is what
    lets them be called from a test without building a parser. `bin_dir` and
    `generator_version` are resolved by the entry point: both live under
    ``ai/bin``, which a module here must not reach.
    """

    bin_dir: Path
    generator_version: str
    command: str = ""
    # An operator's `--base`, empty when they did not pass one. The top rung of
    # `pr.context.base_branch`, not the resolved answer: the flows hand it to
    # that ladder rather than using it directly, so a run with no flag still
    # gets the PR's base or the derived stack parent.
    base: str = ""
    issue_link: str = ""
    # The operator's --focus texts and --focus-file contents, already validated.
    focus: tuple[str, ...] = ()
    expand_focus: bool = False
    max_parallel: int | None = None
    max_cost: float | None = None
    model: str | None = None
    effort: str | None = None
    max_groups: int | None = None
    skip_phases: frozenset[Phase] = frozenset()
    disprove: bool | None = None
    generated: bool = False
    recover: bool = False
    force: bool = False
    force_superseded: bool = False
    # Review the whole PR and ignore the prior round, which `--force` does not:
    # on a PR run `--force` stays incremental. A self-review reads `force` too.
    full_review: bool = False
    fix: bool = False
    may_publish: bool = False
    no_post: bool = False
    auto_post: bool = False
    repo_dir: str = ""


def run_pr_review(
    ctx: pr.context.ResolvedContext,
    flags: ReviewFlags,
    review_file: Path,
    *,
    trail: Trail,
) -> ReviewOutcome:
    """Review the PR *ctx* names, in a worktree checked out for the purpose."""
    pr_number = str(ctx.pr_number)
    repo = ctx.repo
    review_dir = review_file.parent

    trail.info("resolve_context", f"resolved PR #{pr_number} in {repo}",
               data={"pr": pr_number, "repo": repo, "branch": ctx.branch})

    # Resolved before the issue lookup below, not with the worktree setup it
    # feeds further down: the repo's own .workbench.yml is what says which
    # tracker to read, and looking it up without one resolves to nothing.
    repo_root = review.worktree.find_repo_root(repo, flags.repo_dir)
    if not repo_root:
        # `find_repo_root` still takes the bare slug — only the message a
        # person reads names the instance, which is the difference between
        # "clone it" and "you cloned the other one".
        shown = pr.target.display_repo(repo, ctx.host)
        trail.error("setup_worktree", f"cannot find local clone of {shown}")
        core.log.error(f"Cannot find local clone of {shown}. Clone it first and re-run from within the repo.")
        raise SystemExit(1)

    pr_meta = gh.client.pr_view(pr_number, "headRefName", "body", repo=repo)
    pr_head = pr_meta.get("headRefName", "")
    pr_body = pr_meta.get("body", "")

    # Loaded here because detection needs `repo_root` above and `pr_head` from
    # the metadata just fetched, and because a given `--issue` link's body is
    # fetched through the same provider. Asking the operator for a link is a
    # separate step, deferred until after the gates below — see the prompt
    # further down.
    provider = review.issue.load_issue_provider(repo_root)
    issue = review.issue.resolve_issue_context(
        provider, link=flags.issue_link, repo=repo, branch=pr_head, pr_body=pr_body,
    )
    issue_link, issue_context = issue.link, issue.context

    pr_url = f"{pr.target.forge_base_url(ctx.host)}/{repo}/pull/{pr_number}"

    # --force absorbs the unattended flags for the prompts below, and only for
    # those: supersession reads --force-superseded and the raw --force — see
    # preflight.supersession_override.
    force_prompts = flags.force or flags.no_post or flags.auto_post

    if flags.recover:
        recover_sha = review.recover.resolve_recover_sha(
            review_dir, review.recover.get_pr_head_sha(repo, pr_number))
        has_pipeline_state = True
        force_prompts = True
    else:
        recover_sha = ""
        # A full review replaces the prior run rather than finishing it, so the
        # state it left is not resumed — `resolve_prior_review` drops it.
        has_pipeline_state = (
            not flags.full_review and (review_dir / FILENAME_PIPELINE_STATE).is_file())

    if has_pipeline_state and review_file.exists():
        review.recover.should_auto_recover(repo, pr_number, review_file)

    if not has_pipeline_state:
        review.preflight.check_stale_review(repo, pr_number, review_file, force_prompts)
    trail.decision(
        "review_freshness",
        "resume" if has_pipeline_state else "fresh review",
        reason="pipeline state found" if has_pipeline_state else "no pipeline state",
        data={"has_pipeline_state": has_pipeline_state},
    )

    review.preflight.check_pending_review(repo, pr_number, force_prompts)

    # Last, because it is the expensive step: the three checks above can all end
    # the run, and each of them is a `gh` call against an unshallowed clone and
    # a checkout.
    trail.info("setup_worktree", "setting up PR worktree",
               data={"repo_root": repo_root, "pr_head": pr_head})
    wt_result = review.worktree.setup_pr_worktree(repo, pr_number, repo_root)

    # Everything from here runs under the same finally as the review itself:
    # the checkout lock and pin_recover_worktree can both exit, and a fallback
    # PR worktree must not be left on disk when they do.
    pinned_wt = None
    try:
        # The checkout lock, taken here rather than beside the target lock in
        # `review`: this is the first point at which the tree this run
        # actually writes to is known. The one claimed at entry is where the
        # operator stood, and the two are routinely different —
        # `setup_pr_worktree` switches to the PR's own worktree. Taken before
        # the reset below, which is the first write to that tree: a second run
        # reaching the same tree under another target must be refused before
        # it moves HEAD, not after.
        #
        # The target lock already stops a second review of this PR. What this
        # adds is the case where the same tree is reached by two runs that do
        # not share a target.
        # Same command string as `review`'s entry claim, and through
        # `lock_checkout`, which refuses unless that claim already holds the
        # target — so the two locks report one holder rather than a different
        # command depending on which of the two a contender trips.
        lock_command = flags.command or f"review {pr_number}"
        core.run_lock.lock_checkout(
            ctx.target_dir, Path(wt_result.path),
            command=lock_command, started=pr.state.now_iso(),
        )
        review.worktree.reset_pr_worktree(wt_result, pr_head)

        wt_path, pinned_wt = review.recover.pin_recover_worktree(
            recover_sha, wt_result.path, repo_root, f"recover-pr-{pr_number}",
        )
        # A pinned tree is the one the review then writes to, so it is locked
        # too; re-claiming the tree above would be a no-op.
        if pinned_wt:
            core.run_lock.lock_checkout(
                ctx.target_dir, Path(wt_path),
                command=lock_command, started=pr.state.now_iso(),
            )

        # Resolved against the PR's own checkout rather than the operator's:
        # the ladder's derivation rung reads HEAD's ancestry, and the tree the
        # operator stood in is on another branch entirely. Normally rung 2
        # answers from GitHub's base and nothing local is consulted — the
        # derivation is what a PR whose base `gh` could not report falls to.
        review.preflight.refuse_unresolvable_base(wt_path, flags.base, trail=trail)
        base = pr.context.base_branch(ctx, override=flags.base, cwd=wt_path, trail=trail)

        # Inside the try, so a refusal still cleans up the worktree it read.
        # Its own flag rather than force_prompts, which has absorbed
        # --post/--no-post — see review.preflight.supersession_override.
        review.preflight.refuse_if_superseded(
            wt_path, repo, ctx.target_dir, ctx.branch,
            override=review.preflight.supersession_override(
                flags.force, flags.recover, flags.force_superseded),
            base=base,
            trail=trail,
        )

        # Below every gate that can end the run, and below the refusal above:
        # three of them exit, two by prompting, so an issue link asked for any
        # earlier is one the operator types and then watches be discarded.
        typed = ""
        if not issue_link and not issue_context and not flags.no_post and not flags.auto_post:
            typed = core.prompt.ask("Issue link (optional, Enter to skip): ")
            issue_link = typed
        if typed:
            issue_context = review.issue.context_for_link(
                provider, issue_link, repo,
            ).context

        if issue_link or issue_context:
            trail.info("issue_context", "issue context available",
                       data={"issue_link": issue_link, "has_context": bool(issue_context)})

        session_log = str(review_dir / FILENAME_SESSION)
        prior_review_path = resolve_prior_review(review_file, session_log, has_pipeline_state)

        trail.info("delegate_orchestrate", "delegating to review-orchestrate",
                   data={"wt_path": wt_path, "max_parallel": flags.max_parallel,
                         "skipped": sorted(str(p) for p in flags.skip_phases),
                         "max_cost": flags.max_cost, "model": flags.model})

        request = review.invoke.OrchestrateRequest(
            repo=repo, pr_number=pr_number, review_file=review_file,
            wt_path=wt_path, target_dir=ctx.target_dir, session_log=session_log,
            bin_dir=flags.bin_dir, generator_version=flags.generator_version,
            base=base,
            prior_review_path=prior_review_path, issue_link=issue_link,
            issue_context=issue_context, max_parallel=flags.max_parallel,
            max_cost=flags.max_cost, model=flags.model, effort=flags.effort,
            max_groups=flags.max_groups, skip_phases=flags.skip_phases,
            disprove=flags.disprove, generated=flags.generated,
            recover_sha=recover_sha, focus=flags.focus,
            expand_focus=flags.expand_focus,
            full_review=flags.full_review,
        )
        wall_ms = review.invoke.run(request)

        posting = review.publish.resolve(
            repo, pr_number, review_file,
            no_post=flags.no_post, auto_post=flags.auto_post,
            bin_dir=flags.bin_dir,
            branch=ctx.branch or "",
        )

        return finish_review(
            request, wall_ms, ctx=ctx, trail=trail, posting=posting,
            branch_name=ctx.branch or "", pr_url=pr_url,
        )
    finally:
        review.worktree.cleanup_worktree(pinned_wt, repo_root)
        review.worktree.cleanup_worktree(wt_result, repo_root)


def _interrupted_pass(review_dir: Path, wt_path: str, flags: ReviewFlags,
                      trail: Trail | None) -> bool:
    """Set aside a stopped fix pass's leftovers on this HEAD; True when this run resumes it.

    Whatever this run is, the leftovers would read as the author's edits and
    the next pass could never commit them, so they are stashed first. With
    `--fix` the run then picks up at the fix step rather than reviewing an
    unchanged commit again. Never under `--recover`, which finishes a review
    rather than starting a pass. A failed set-aside while leftovers remain
    falls through to a normal run. `--force` stashes but does not resume.
    """
    stopped = None if flags.recover else review.convergence.interrupted_fix(review_dir, wt_path)
    if stopped is None:
        return False
    set_aside = review.convergence.set_aside_leftovers(review_dir, wt_path, stopped, trail)
    if review.convergence.interrupted_fix(review_dir, wt_path) is not None:
        core.log.warn(
            "Could not set the interrupted pass's leftovers aside — "
            "not resuming; a normal review will run instead")
        return False
    # `--force` still stashes (the leftovers would otherwise look like author
    # edits) but runs a forced review rather than resuming the stopped pass;
    # a full review replaces the prior run in the same way.
    if flags.force or flags.full_review:
        return False
    return bool(flags.fix and (set_aside or not stopped.leftovers))


def run_self_review(
    ctx: pr.context.ResolvedContext,
    flags: ReviewFlags,
    review_dir: Path,
    wt_path: str,
    *,
    recover_head_sha: str,
    trail: Trail,
) -> ReviewOutcome:
    """Review the checkout at *wt_path*, which the caller has already switched.

    The worktree arrives resolved because acquiring it is what the run lock
    protects: two `--self --fix` runs on one branch are two processes committing
    to it, so the lock is claimed by the entry point before the switch, and this
    function never switches anything.
    """
    repo = ctx.repo
    pr_number = str(ctx.pr_number) if ctx.pr_number else ""
    branch_name = ctx.branch or ""
    review_file = review_dir / "review.md"
    session_log = str(review_dir / FILENAME_SESSION)

    # Resolved once here and threaded through the run, so the supersession
    # check, the diff range and the commit log all name the same branch. A
    # stacked branch measured against the trunk by one of them and its parent
    # by another would be refused over the parent's commits and then reviewed
    # without them.
    review.preflight.refuse_unresolvable_base(wt_path, flags.base, trail=trail)
    base = pr.context.base_branch(ctx, override=flags.base, cwd=wt_path, trail=trail)

    trail.info("resolve_context", f"self-review in {repo}",
               data={"pr": pr_number, "repo": repo, "branch": branch_name,
                     "wt_path": wt_path, "base": base})

    # First, ahead of the issue fetch below: this is the cheapest point at which
    # the run can still cost nothing.
    review.preflight.refuse_if_superseded(
        wt_path, repo, ctx.target_dir, branch_name,
        override=review.preflight.supersession_override(
            flags.force, flags.recover, flags.force_superseded),
        base=base,
        trail=trail,
    )

    resume_fix = _interrupted_pass(review_dir, wt_path, flags, trail)
    # `--force` implies a full review on a self-review.
    full_review = flags.force or flags.full_review

    if flags.recover:
        recover_sha = review.recover.resolve_recover_sha(review_dir, recover_head_sha)
        has_pipeline_state = True
    else:
        recover_sha = ""
        # A resumed pass finishes the review already on disk, so it is not
        # archived as a prior (`resolve_prior_review`'s `resume`).
        has_pipeline_state = not full_review and (
            resume_fix or (review_dir / FILENAME_PIPELINE_STATE).is_file())
    prior_review_path = resolve_prior_review(review_file, session_log, has_pipeline_state)

    issue = review.issue.resolve_issue_context(
        review.issue.load_issue_provider(wt_path),
        link=flags.issue_link, repo=repo, branch=branch_name,
    )
    issue_link, issue_context = issue.link, issue.context

    if flags.fix and review.recover.recover_drifted(recover_sha, wt_path):
        core.log.error(
            f"--fix cannot run on a review recovered at {git.client.abbrev(recover_sha)} — HEAD has "
            f"moved, so the edits would land in a throwaway checkout. Recover without "
            f"--fix, then run `pr review --self --fix`."
        )
        raise SystemExit(1)

    review_wt_path, pinned_wt = review.recover.pin_recover_worktree(
        recover_sha, wt_path, wt_path, f"recover-{branch_name}",
    )

    request = review.invoke.OrchestrateRequest(
        repo=repo, pr_number=pr_number, review_file=review_file,
        wt_path=review_wt_path, target_dir=ctx.target_dir,
        session_log=session_log, bin_dir=flags.bin_dir,
        generator_version=flags.generator_version, mode="self", base=base,
        prior_review_path=prior_review_path, issue_link=issue_link,
        issue_context=issue_context, max_parallel=flags.max_parallel,
        max_cost=flags.max_cost, model=flags.model, effort=flags.effort,
        max_groups=flags.max_groups, skip_phases=flags.skip_phases,
        disprove=flags.disprove, generated=flags.generated,
        recover_sha=recover_sha, fix_pass=flags.fix, focus=flags.focus,
        expand_focus=flags.expand_focus,
        may_publish=flags.may_publish,
        full_review=full_review,
        resume_fix=resume_fix,
    )

    # The pin is released as soon as the pipeline is done with it, and before
    # the review is rendered — a throwaway checkout has no business outliving
    # the process that reads it. The PR flow holds its pin longer because the
    # same `finally` also owns a worktree that `pin_recover_worktree` can exit
    # out of; here there is nothing else in scope to lose.
    try:
        wall_ms = review.invoke.run(request)
    finally:
        review.worktree.cleanup_worktree(pinned_wt, wt_path)

    pr_url = (
        f"{pr.target.forge_base_url(ctx.host)}/{repo}/pull/{pr_number}"
        if pr_number else ""
    )

    # A self review files no GitHub review, so there is no posting decision to
    # make and no post log to aggregate.
    return finish_review(
        request, wall_ms, ctx=ctx, trail=trail,
        posting=review.publish.PostResult(False, False, ""),
        branch_name=branch_name, pr_url=pr_url,
    )
