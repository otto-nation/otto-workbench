"""What happens to a review once the pipeline has produced it.

The sequence both flows share: drop the prior copy, show the review, summarise
it, record it. Order is the contract, and it is the same order whichever flow
got here, which is what makes this a module rather than a parameter.

Kept apart from `review.run` because the two answer different questions. That
module decides how a review is *reached* — which worktree, which checks, which
prompts — and the flows differ throughout. This one decides what a finished
review *means*, and nothing here differs at all.
"""

# doc-group: pipeline

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import core.log
import core.prompt
from core.trail import Trail
import gh.client
import pr.context
from pr.domains import ReviewStatus
from pr.review_sync import sync_review_domain
import review.invoke
import review.publish
from review.document import ReviewDocument
from review.paths import FILENAME_PIPELINE_STATE, FILENAME_PRIOR, archive_review
from review.store import archive_prior, clear_prior
from review.summary import build_review_summary, print_summary


@dataclass(frozen=True)
class ReviewOutcome:
    """Where the review landed, for a caller that has to report on it."""

    repo: str
    pr_number: str
    review_file: Path

    @property
    def nothing_ran(self) -> bool:
        """Whether the review's header says no group reported (`status: error`).

        Read from the file this run wrote rather than the pipeline sidecar, so
        the answer is about this review and not whatever state a prior run
        left in the directory. A missing file is not this case — the flow
        exits before returning an outcome for one.
        """
        doc = ReviewDocument.read(self.review_file)
        return bool(doc and doc.header.status is ReviewStatus.ERROR)


def _display(path: Path) -> None:
    core.log.blank()
    core.log.info("─── Review ───")
    print()
    print(path.read_text())
    print()


def resolve_prior_review(review_file: Path, session_log: str, resume: bool) -> str:
    """The prior review this run reconciles against.

    Destructive when it archives, and that is why `resume` exists: a resumed run
    is finishing the review already on disk, not replacing it. Two gates below
    every call site exit rather than return — a `--fix` refused for a drifted
    recover, and a pin whose commit is gone — and neither is reachable except
    under ``--recover``, which forces `resume` true. Archiving above a gate that
    can still abort would rotate a review the run never replaced.

    A run that is not resuming also drops the `pipeline.json` of the run it
    replaces: a state file left beside a fresh review at the same HEAD would be
    read by the pipeline as a run to resume, skipping groups it never ran.

    A retry after a re-review that died before writing a new `review.md` finds
    no review to archive but an already-archived `prior.*` from the attempt that
    failed. That prior is the last completed round and carries its persisted
    `--focus` areas, so it is kept and returned rather than rotated: calling
    `archive_prior` here would clear it and the retry would lose both. Only a
    round that had a `review.md` to archive rotates `review.json` into prior.
    """
    review_dir = review_file.parent
    if resume:
        prior = review_dir / FILENAME_PRIOR
        if prior.is_file():
            return str(prior)
        return ""
    path = archive_review(review_file, session_log)
    if path:
        archive_prior(review_dir)
    elif (review_dir / FILENAME_PRIOR).is_file():
        path = str(review_dir / FILENAME_PRIOR)
    (review_dir / FILENAME_PIPELINE_STATE).unlink(missing_ok=True)
    return path


def cleanup_prior_review(review_file: Path, prior_path: str) -> None:
    """Drop the prior copy once the run that needed it has finished with it."""
    if not prior_path:
        return
    pipeline_state = review_file.parent / FILENAME_PIPELINE_STATE
    if not pipeline_state.is_file():
        # Best-effort: a leftover prior.md is harmless, just a stale file.
        try:
            os.unlink(prior_path)
        except OSError:
            pass
        clear_prior(review_file.parent)


def summarise(
    repo: str, pr_number: str, review_file: Path, session_log: str,
    *, pr_url: str = "", post_session_log: str = "", branch_name: str = "",
    wall_clock_ms: int | None = None,
) -> None:
    report = build_review_summary(repo, pr_number, str(review_file))
    if report is None:
        return
    print_summary(
        report, session_log, pr_url, post_session_log, branch_name, wall_clock_ms,
    )


def record_domain(
    ctx: pr.context.ResolvedContext, review_file: Path, *, trail: Trail,
) -> None:
    """Record the review's outcome in the state of the target *ctx* names.

    ``ctx`` is the identity the entry point resolved for this run, threaded down
    rather than derived a second time here. Re-deriving read the *caller's*
    checkout, which on the ``--pr`` path is routinely a different branch than
    the PR's — so the verdict, finding counts, and cost landed with whatever the
    caller happened to be standing on. One identity per run, derived once.
    """
    if not review_file or not review_file.is_file():
        return
    report = build_review_summary(ctx.repo, str(ctx.pr_number or ""), str(review_file))
    if report is None:
        return
    sync_review_domain(ctx, report, trail=trail)


def verify_pr_ownership(pr_number: str, repo: str) -> None:
    """Confirm before self-reviewing a PR someone else owns.

    Only the self flow asks. A `--self --fix` pass commits to the branch it is
    reviewing, so running it against another author's PR writes to their work;
    a plain PR review reads and posts, which is what reviewing is for.
    """
    author = gh.client.pr_view(pr_number, "author", repo=repo).get("author") or {}
    pr_author = author.get("login", "")
    gh_user = gh.client.login()

    if not pr_author or not gh_user or pr_author == gh_user:
        return

    core.log.warn(f"PR #{pr_number} is owned by {pr_author}, not {gh_user}")
    if not core.prompt.confirm("Continue with self-review?"):
        raise SystemExit(0)


def finish_review(
    request: review.invoke.OrchestrateRequest,
    wall_ms: int,
    *,
    ctx: pr.context.ResolvedContext,
    trail: Trail,
    posting: review.publish.PostResult,
    branch_name: str = "",
    pr_url: str = "",
) -> ReviewOutcome:
    """Everything after the pipeline returns, for both flows.

    Order is the contract: clean up the prior copy, show the review, summarise
    it, then record it. The domain write comes last and only here, so a run that
    failed upstream — `invoke.run` exits rather than returning — records
    nothing, and a run that merely declined to post still does.
    """
    cleanup_prior_review(request.review_file, request.prior_review_path)
    _display(request.review_file)

    summarise(
        request.repo, request.pr_number, request.review_file, request.session_log,
        pr_url=pr_url, post_session_log=posting.post_session_log,
        branch_name=branch_name, wall_clock_ms=wall_ms,
    )
    for hint in posting.hints:
        core.log.dim(hint)

    record_domain(ctx, request.review_file, trail=trail)
    return ReviewOutcome(request.repo, request.pr_number, request.review_file)


