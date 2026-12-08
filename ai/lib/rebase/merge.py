"""Merge-main lifecycle: conflict handling, abort, commit, and fast-forward push.

``cmd_merge`` is the merge counterpart of ``cmd_start``. It never force-pushes:
a completed merge is a fast-forward of origin/<branch>, issued through
``cmd_push_head``. Conflict reports are built from MERGE_HEAD, not REBASE_HEAD.
"""

# doc-group: platform

from __future__ import annotations

import agent.backend
import core.log
import core.proc
import core.publishing
import core.report
from core.trail import Trail, terr, tinfo
import git.client
import git.topology
import pr.context
from pr.domains import RebaseStatus

from . import conflict_stop
from . import inspect as rebase_inspect
from . import pr_snapshot as rebase_pr_snapshot
from . import regen_dispatch
from . import replay_audit
from . import resolve_ai as rebase_resolve
from . import stash as rebase_stash
from . import target as rebase_target
from . import types as rebase_types

ConflictOrientation = rebase_types.ConflictOrientation
ConflictReport = rebase_types.ConflictReport
RebaseOutcome = rebase_types.RebaseOutcome
ResolutionTally = rebase_types.ResolutionTally
RunMode = rebase_types.RunMode

_ORIENTATION = ConflictOrientation.MERGE


def cmd_merge(
    cwd: str,
    ctx: pr.context.ResolvedContext,
    mode: RunMode,
    *,
    target_ref: str,
    lease_expect: str | None,
    verify: bool = False,
    snapshot: rebase_pr_snapshot.PRSnapshot | None = None,
    trail: Trail | None = None,
    stop_on_conflict: bool = False,
) -> int:
    """Merge *target_ref* into HEAD, then fast-forward-push unless held."""
    if rebase_inspect.merge_in_progress(cwd):
        try:
            return _drive(
                cwd, ctx, mode, target_ref=target_ref,
                lease_expect=lease_expect, verify=verify, snapshot=snapshot,
                trail=trail, stop_on_conflict=stop_on_conflict, resume=True,
            )
        finally:
            rebase_stash.restore(cwd, mode, trail=trail)

    stashed = rebase_stash.auto_stash(cwd, trail=trail)
    if stashed is None:
        return 1
    try:
        return _drive(
            cwd, ctx, mode, target_ref=target_ref,
            lease_expect=lease_expect, verify=verify, snapshot=snapshot,
            trail=trail, stop_on_conflict=stop_on_conflict, resume=False,
        )
    finally:
        if stashed:
            rebase_stash.restore(cwd, mode, trail=trail)


def _preflight_checkout(
    cwd: str, ctx: pr.context.ResolvedContext, *, trail: Trail | None,
) -> int:
    """Refuse a protected branch, then sync/check out ``ctx.branch``.

    Same guards as ``lifecycle.fresh``: merge into whatever ``cwd`` currently
    holds would land on ``main`` or a sibling worktree's branch.
    """
    default = git.topology.default_branch(cwd)
    if ctx.branch == default:
        terr(trail, "preflight", f"on protected branch {ctx.branch}")
        core.log.error("Cannot merge — currently on protected branch.")
        return 1
    on_other = ctx.current_branch != ctx.branch
    if on_other and ctx.current_branch == default:
        display = ctx.current_branch or "detached HEAD"
        terr(
            trail, "preflight",
            f"refusing to check out {ctx.branch} into the {display} worktree",
        )
        core.log.error(
            f"Refusing to check out {ctx.branch} into the {display} worktree."
        )
        core.log.dim(
            f"Run 'wt switch {ctx.branch}' and retry with --repo-dir on that worktree."
        )
        return 1
    return rebase_target.checkout_target_branch(cwd, ctx, trail=trail)


def abort_merge(cwd: str):
    """``git merge --abort`` plus the log lines the abort paths share."""
    core.log.info("Aborting merge...")
    r = git.client.run("merge", "--abort", cwd=cwd)
    if r.ok:
        core.log.ok("Merge aborted.")
    return r


def _drive(
    cwd: str, ctx: pr.context.ResolvedContext, mode: RunMode, *,
    target_ref: str, lease_expect: str | None, verify: bool,
    snapshot: rebase_pr_snapshot.PRSnapshot | None, trail: Trail | None,
    stop_on_conflict: bool, resume: bool,
) -> int:
    prior = rebase_types.load_or_init(ctx).rebase
    if resume:
        target_ref, lease_expect, tally = _resume_state(
            cwd, prior, target_ref, lease_expect,
        )
        regen_dispatch.rebuild_stale(
            cwd, tally, trail=trail, conventional=mode.resolves_conflicts,
        )
        files = rebase_inspect.detect_conflicts(cwd)
        if files:
            return _handle_conflicts(
                cwd, ctx, mode, files, tally, target_ref=target_ref,
                lease_expect=lease_expect, verify=verify, snapshot=snapshot,
                trail=trail, stop_on_conflict=stop_on_conflict,
                resume=True,
            )
        return _complete(
            cwd, ctx, mode, tally, target_ref=target_ref,
            lease_expect=lease_expect, verify=verify, snapshot=snapshot,
            trail=trail,
        )

    rc = _preflight_checkout(cwd, ctx, trail=trail)
    if rc != 0:
        return rc
    pre_head = git.client.out("rev-parse", "HEAD", cwd=cwd)
    tally = ResolutionTally(pre_rebase_head=pre_head)
    result = git.client.run(
        "merge", "--no-verify", "--no-edit", target_ref,
        cwd=cwd, env=git.client.unattended_env(),
    )
    files = rebase_inspect.detect_conflicts(cwd)
    if not result.ok and not files:
        core.report.emit_json({
            "status": "error",
            "strategy": "merge",
            "detail": core.proc.failure_message("git merge failed", result),
        })
        return 1
    if files:
        return _handle_conflicts(
            cwd, ctx, mode, files, tally, target_ref=target_ref,
            lease_expect=lease_expect, verify=verify, snapshot=snapshot,
            trail=trail, stop_on_conflict=stop_on_conflict,
        )
    return _complete(
        cwd, ctx, mode, tally, target_ref=target_ref,
        lease_expect=lease_expect, verify=verify, snapshot=snapshot,
        trail=trail,
    )


def _resume_state(
    cwd: str, prior, target_ref: str, lease_expect: str | None,
) -> tuple[str, str | None, ResolutionTally]:
    """Facts a resumed merge continues from, filled from the last stop."""
    if prior.target_base:
        target_ref = prior.target_base
    if lease_expect is None and prior.updated_at:
        lease_expect = prior.lease_expect
    tally = ResolutionTally(
        files=list(prior.files_resolved),
        stale=list(prior.files_stale),
        deferred=list(prior.files_stale),
        one_sided=list(prior.files_one_sided),
        one_sided_regions=list(prior.one_sided_regions),
        pre_rebase_head=prior.pre_rebase_head or git.client.out(
            "rev-parse", "HEAD", cwd=cwd,
        ),
    )
    return target_ref, lease_expect, tally


def _handle_conflicts(
    cwd: str, ctx: pr.context.ResolvedContext, mode: RunMode,
    files: list[str], tally: ResolutionTally, *,
    target_ref: str, lease_expect: str | None, verify: bool,
    snapshot: rebase_pr_snapshot.PRSnapshot | None, trail: Trail | None,
    stop_on_conflict: bool, resume: bool = False,
) -> int:
    if not mode.resolves_conflicts and not stop_on_conflict:
        if resume:
            return _pause(
                cwd, ctx, files, tally, target_ref=target_ref,
                lease_expect=lease_expect,
            )
        return _bare_conflicts(
            cwd, ctx, mode, files, tally, target_ref=target_ref,
            lease_expect=lease_expect, verify=verify, snapshot=snapshot,
            trail=trail,
        )
    if stop_on_conflict:
        return _pause(
            cwd, ctx, files, tally, target_ref=target_ref,
            lease_expect=lease_expect,
        )
    return _fix_conflicts(
        cwd, ctx, mode, files, tally, target_ref=target_ref,
        lease_expect=lease_expect, verify=verify, snapshot=snapshot,
        trail=trail,
    )


def _bare_conflicts(
    cwd: str, ctx: pr.context.ResolvedContext, mode: RunMode,
    files: list[str], tally: ResolutionTally, *,
    target_ref: str, lease_expect: str | None, verify: bool,
    snapshot: rebase_pr_snapshot.PRSnapshot | None, trail: Trail | None,
) -> int:
    plans = conflict_stop.classify_stop(cwd, files, orientation=_ORIENTATION)
    if conflict_stop.try_generated(cwd, plans, tally, orientation=_ORIENTATION):
        return _complete(
            cwd, ctx, mode, tally, target_ref=target_ref,
            lease_expect=lease_expect, verify=verify, snapshot=snapshot,
            trail=trail,
        )
    classes = {path: plan.strategy.value for path, plan in plans.items()}
    return _abort_clean(
        cwd, ctx, files, tally, target_ref=target_ref,
        lease_expect=lease_expect, classes=classes,
    )


def _fix_conflicts(
    cwd: str, ctx: pr.context.ResolvedContext, mode: RunMode,
    files: list[str], tally: ResolutionTally, *,
    target_ref: str, lease_expect: str | None, verify: bool,
    snapshot: rebase_pr_snapshot.PRSnapshot | None, trail: Trail | None,
) -> int:
    if not agent.backend.is_available():
        core.log.error("Cannot resolve conflicts — AI backend unavailable.")
        return _pause(
            cwd, ctx, files, tally, target_ref=target_ref,
            lease_expect=lease_expect,
        )
    env_err = agent.backend.environment_error(cwd)
    if isinstance(env_err, str):
        core.log.error(f"Cannot resolve conflicts — {env_err}")
        _paused_outcome(tally, target_ref=target_ref, lease_expect=lease_expect).save(ctx)
        return 1
    sha, subject = _merge_head_info(cwd)
    core.log.info(
        f"Resolving {len(files)} conflict(s) in {sha} — {subject}..."
    )
    resolved = rebase_resolve.resolve_file_conflicts(
        files, cwd, sha, subject, target_ref=target_ref, trail=trail,
        orientation=_ORIENTATION,
    )
    tally.absorb(resolved)
    tally.resolution = "ai"
    if not resolved.ok:
        remaining = rebase_inspect.detect_conflicts(cwd) or list(resolved.failed)
        return _pause(
            cwd, ctx, remaining, tally, target_ref=target_ref,
            lease_expect=lease_expect,
        )
    if not _audit_one_sided(cwd, tally, list(resolved.files), trail=trail):
        remaining = rebase_inspect.detect_conflicts(cwd) or list(resolved.files)
        return _pause(
            cwd, ctx, remaining, tally, target_ref=target_ref,
            lease_expect=lease_expect,
        )
    return _complete(
        cwd, ctx, mode, tally, target_ref=target_ref,
        lease_expect=lease_expect, verify=verify, snapshot=snapshot,
        trail=trail,
    )


def _audit_one_sided(
    cwd: str, tally: ResolutionTally, paths: list[str],
    trail: Trail | None = None,
) -> bool:
    """True when the continue may go ahead. Fail-open if the audit cannot run."""
    if not paths or not rebase_inspect.merge_in_progress(cwd):
        return True
    try:
        merge_base = git.client.out("merge-base", "HEAD", "MERGE_HEAD", cwd=cwd)
        if not merge_base:
            return True
        files = replay_audit.audit_paths(
            cwd, paths, base=merge_base, target="MERGE_HEAD",
            replayed="HEAD", resolved="", stale=tally.stale,
        )
        sha, subject = _merge_head_info(cwd)
        audit = replay_audit.CommitAudit(sha, subject, files)
    except Exception as exc:
        core.log.warn(f"replay audit could not run: {exc}")
        return True
    if audit.flagged:
        flagged = [f.path for f in audit.flagged]
        tinfo(trail, "replay_audit",
              f"resolved to one side in {len(flagged)} file(s)",
              data={"commit": audit.commit, "files": flagged})
        core.log.warn(replay_audit.render_advisory(audit))
        tally.note_one_sided(flagged, replay_audit.advisory_block(audit))
    if audit.ok:
        return True
    core.log.error(replay_audit.render_refusal(audit, "pr update --fix"))
    if replay_audit.override_requested():
        core.log.warn(f"{replay_audit.ALLOW_ENV}=1 — continuing anyway.")
        return True
    refused = [f.path for f in audit.refused]
    git.client.run("checkout", "-m", "--", *refused, cwd=cwd)
    return False


def _complete(
    cwd: str, ctx: pr.context.ResolvedContext, mode: RunMode,
    tally: ResolutionTally, *, target_ref: str, lease_expect: str | None,
    verify: bool, snapshot: rebase_pr_snapshot.PRSnapshot | None,
    trail: Trail | None,
) -> int:
    rc = _commit_merge(cwd)
    if rc != 0:
        return rc
    one_sided = sorted(set(tally.one_sided))
    stale = sorted(set(tally.stale))
    origin_has = rebase_inspect.ref_exists(
        cwd, f"refs/remotes/origin/{ctx.branch}",
    )
    hold = "recorded" if not mode.reaches_remote else "push held"

    if not mode.reaches_remote:
        outcome = _completed_outcome(
            tally, target_ref=target_ref, lease_expect=lease_expect or "",
            force_pushed=None, one_sided=one_sided, stale=stale,
        )
        outcome.save(ctx)
        outcome.emit()
        if one_sided:
            core.log.warn(
                f"Resolved to one side: {', '.join(one_sided)} — {hold}. "
                "Review the regions above, then publish with `pr update --push-only`.",
            )
        if stale:
            core.log.warn(
                f"Not regenerated: {', '.join(stale)} — {hold}. "
                "Regenerate at the merged tip, commit, then publish with "
                "`pr update --push-only`.",
            )
        core.log.ok("Merge complete")
        return 0

    if lease_expect is None:
        core.log.error("Refusing to push — cannot tell what the remote was at.")
        core.log.dim("The merge is complete in the worktree. Push it by hand after "
                     "checking what origin holds.")
        outcome = _completed_outcome(
            tally, target_ref=target_ref, lease_expect="",
            force_pushed=False, one_sided=one_sided, stale=stale,
        )
        outcome.save(ctx)
        outcome.emit()
        return 1

    if lease_expect == "" and origin_has:
        core.log.error("Cannot push — the recorded merge has no lease, but origin "
                       "already has this branch.")
        core.log.dim("Run `pr update` again (without --no-push) to record a fresh "
                     "lease, or push by hand after checking what origin holds.")
        outcome = _completed_outcome(
            tally, target_ref=target_ref, lease_expect="",
            force_pushed=False, one_sided=one_sided, stale=stale,
        )
        outcome.save(ctx)
        outcome.emit()
        return 1

    hold_push = (
        bool(one_sided)
        or bool(stale)
        or lease_expect == ""
    )
    if one_sided and mode.reaches_remote:
        core.publishing.hold(
            f"the merge resolved {len(one_sided)} file(s) to one side",
        )
    if stale and mode.reaches_remote:
        core.publishing.hold(
            f"the merge left {len(stale)} generated file(s) unregenerated",
        )
    if hold_push:
        outcome = _completed_outcome(
            tally, target_ref=target_ref, lease_expect=lease_expect,
            force_pushed=None, one_sided=one_sided, stale=stale,
        )
        outcome.save(ctx)
        outcome.emit()
        if one_sided:
            core.log.warn(
                f"Resolved to one side: {', '.join(one_sided)} — {hold}. "
                "Review the regions above, then publish with `pr update --push-only`.",
            )
        if stale:
            core.log.warn(
                f"Not regenerated: {', '.join(stale)} — {hold}. "
                "Regenerate at the merged tip, commit, then publish with "
                "`pr update --push-only`.",
            )
        core.log.ok("Merge complete")
        return 0

    rebase_pr_snapshot.name_the_open_pr(snapshot, trail=trail)
    import rebase.commands
    rc = rebase.commands.cmd_push_head(
        cwd, ctx, expect=lease_expect, verify=verify, trail=trail,
    )
    outcome = _completed_outcome(
        tally, target_ref=target_ref, lease_expect=lease_expect,
        force_pushed=(rc == 0), one_sided=one_sided, stale=stale,
    )
    outcome.save(ctx)
    outcome.emit()
    return rc


def _commit_merge(cwd: str) -> int:
    if not rebase_inspect.merge_in_progress(cwd):
        return 0
    r = git.client.run(
        "commit", "--no-verify", "--no-edit",
        cwd=cwd, env=git.client.unattended_env(),
    )
    if r.ok:
        return 0
    core.report.emit_json({
        "status": "error",
        "strategy": "merge",
        "detail": core.proc.failure_message("git commit failed", r),
    })
    return 1


def _pause(
    cwd: str, ctx: pr.context.ResolvedContext, files: list[str],
    tally: ResolutionTally, *, target_ref: str, lease_expect: str | None,
) -> int:
    classes = {
        path: plan.strategy.value
        for path, plan in conflict_stop.classify_stop(
            cwd, files, orientation=_ORIENTATION,
        ).items()
    }
    sha, subject = _merge_head_info(cwd)
    _paused_outcome(
        tally, target_ref=target_ref, lease_expect=lease_expect, classes=classes,
    ).save(ctx)
    _conflict_report(
        files, sha=sha, subject=subject, aborted=False, tree="paused",
        classes=classes, tally=tally,
    ).emit()
    return rebase_types.CONFLICTS_EXIT


def _abort_clean(
    cwd: str, ctx: pr.context.ResolvedContext, files: list[str],
    tally: ResolutionTally, *, target_ref: str, lease_expect: str | None,
    classes: dict[str, str],
) -> int:
    sha, subject = _merge_head_info(cwd)
    pre = tally.pre_rebase_head
    clean = _conflict_report(
        files, sha=sha, subject=subject, aborted=True, tree="clean",
        classes=classes, tally=tally,
    )
    r = abort_merge(cwd)
    if not r.ok:
        _paused_outcome(
            tally, target_ref=target_ref, lease_expect=lease_expect,
            classes=classes,
        ).save(ctx)
        _conflict_report(
            files, sha=sha, subject=subject, aborted=False, tree="paused",
            classes=classes, tally=tally,
        ).emit()
        return rebase_types.CONFLICTS_EXIT
    RebaseOutcome(
        status=RebaseStatus.ABORTED,
        strategy="merge",
        files_resolved=list(tally.files),
        files_stale=list(tally.stale),
        files_one_sided=list(tally.one_sided),
        one_sided_regions=list(tally.one_sided_regions),
        pre_rebase_head=pre,
        lease_expect=lease_expect or "",
        aborted=True,
        classes=dict(classes),
        target_base=target_ref,
    ).save(ctx)
    clean.emit()
    return rebase_types.CONFLICTS_EXIT


def _paused_outcome(
    tally: ResolutionTally, *, target_ref: str, lease_expect: str | None,
    classes: dict[str, str] | None = None,
) -> RebaseOutcome:
    return RebaseOutcome(
        status=RebaseStatus.CONFLICTS,
        strategy="merge",
        conflicts_resolved=len(tally.files),
        files_resolved=list(tally.files),
        files_stale=list(tally.stale),
        files_one_sided=list(tally.one_sided),
        one_sided_regions=list(tally.one_sided_regions),
        pre_rebase_head=tally.pre_rebase_head,
        lease_expect=lease_expect or "",
        aborted=False,
        classes=dict(classes or {}),
        target_base=target_ref,
    )


def _completed_outcome(
    tally: ResolutionTally, *, target_ref: str, lease_expect: str,
    force_pushed: bool | None, one_sided: list[str], stale: list[str],
) -> RebaseOutcome:
    return RebaseOutcome(
        status=RebaseStatus.COMPLETED,
        strategy="merge",
        conflicts_resolved=len(tally.files),
        files_resolved=list(tally.files),
        files_stale=list(stale),
        files_one_sided=list(one_sided),
        one_sided_regions=list(tally.one_sided_regions),
        pre_rebase_head=tally.pre_rebase_head,
        force_pushed=force_pushed,
        lease_expect=lease_expect,
        resolution=tally.resolution,
        target_base=target_ref,
    )


def _conflict_report(
    files: list[str], *, sha: str, subject: str, aborted: bool, tree: str,
    classes: dict[str, str], tally: ResolutionTally,
) -> ConflictReport:
    return ConflictReport(
        status=RebaseStatus.CONFLICTS.value,
        files=list(files),
        rebase_head=sha,
        rebase_head_subject=subject,
        remaining_commits=0,
        aborted=aborted,
        tree=tree,
        classes=dict(classes),
        files_stale=list(tally.stale),
        pre_rebase_head=tally.pre_rebase_head,
    )


def _merge_head_info(cwd: str) -> tuple[str, str]:
    """``(short_sha, subject)`` of MERGE_HEAD, or ``("", "")`` if absent."""
    sha = git.client.out("rev-parse", "--short", "MERGE_HEAD", cwd=cwd)
    if not sha:
        return "", ""
    subject = git.client.out("log", "-1", "--format=%s", "MERGE_HEAD", cwd=cwd)
    return sha, subject
