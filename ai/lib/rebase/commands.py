"""The commands behind `pr update` and `pr push`: start, abort, push, and the run that picks one.

Each command resolves the branch's target, takes the lease the update needs,
and records the outcome in the PR's state file. `cli.pr_update` is the command
over these — the parser, the run lock, the trail. The rebase mechanics are the
rest of this package (`rebase.lifecycle`, `rebase.land`, `rebase.lease`, …).
`push_head` is the one leased push. `cmd_push` (the rebase's force-push, or the
merge's fast-forward) records the update after it; `cmd_push_head` (`pr push`)
records `PushDomain` and no rebase.
"""

# doc-group: platform

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from core.exit_codes import ExitCode
import core.log
import core.publishing
import core.trail
from core.trail import Trail
import git.client
import pr.context
import pr.domains
import pr.state
from pr.domains import RebaseStatus
import rebase.conflict_stop
import rebase.hooks_chain
import rebase.inspect
import rebase.land
import rebase.lease
import rebase.lifecycle
import rebase.merge
import rebase.pr_snapshot
import rebase.stash
import rebase.target
import rebase.touched
import rebase.types


@dataclass(frozen=True)
class RebaseTarget:
    ctx: pr.context.ResolvedContext
    cwd: str
    target_ref: str


def _resolve(args) -> RebaseTarget:
    """Turn parsed args into the checkout and target the run acts on."""
    ctx = pr.context.resolve(
        repo_dir=args.repo_dir, branch=args.branch, pr_ref=args.pr,
    )
    cwd = str(ctx.require_worktree())
    snapshot = rebase.pr_snapshot.fetch(cwd, ctx)
    target_ref = rebase.target.resolve_target_ref(
        cwd, ctx, args.onto, snapshot=snapshot,
    )
    return RebaseTarget(ctx=ctx, cwd=cwd, target_ref=target_ref)


# ── Subcommands ─────────────────────────────────────────────────────────────


def cmd_abort(
    cwd: str, ctx: pr.context.ResolvedContext, *, target_ref: str,
) -> int:
    """Abort an in-progress rebase or merge and reset state."""
    if rebase.inspect.rebase_in_progress(cwd):
        r = rebase.conflict_stop.abort_in_progress(cwd)
        if r.ok:
            rebase.types.RebaseOutcome(
                status=RebaseStatus.ABORTED, strategy="rebase",
                target_base=target_ref,
            ).save(ctx)
        return r.returncode
    if rebase.inspect.merge_in_progress(cwd):
        r = rebase.merge.abort_merge(cwd)
        if r.ok:
            rebase.types.RebaseOutcome(
                status=RebaseStatus.ABORTED, strategy="merge",
                target_base=target_ref,
            ).save(ctx)
        return r.returncode
    core.log.error("No rebase or merge in progress.")
    return 1


def _mid_update(cwd: str, trail: Trail | None) -> bool:
    """Whether a rebase or merge is still in progress in *cwd*.

    HEAD is a half-finished update then, and pushing it would publish a branch
    nobody has seen whole.
    """
    if rebase.inspect.rebase_in_progress(cwd):
        kind = "rebase"
    elif rebase.inspect.merge_in_progress(cwd):
        kind = "merge"
    else:
        return False
    core.trail.terr(trail, "push", f"{kind} still in progress")
    core.log.error(f"Cannot push — {kind} still in progress.")
    return True


def _land(cwd: str, args: tuple[str, ...], *, verify: bool,
          trail: Trail | None, regen: str, base_ref: str = "") -> int:
    """Push HEAD with *args*; 0 when it landed, 75 on queue timeout, else 1.

    Shared by `push_head` (rebase force-push, lease on *expect*) and
    `cmd_push_head` (`pr push`, lease from :func:`rebase.lease.for_push`).
    """
    landed = rebase.land.land_rebased(
        cwd, args=args, verify=verify, trail=trail, regen=regen, base_ref=base_ref,
    )
    if landed.ok:
        return 0
    core.trail.terr(trail, "push", "push failed",
                    data={"status": str(landed.status), "resume": landed.resume})
    return int(ExitCode.TEMPFAIL) if landed.tempfail else 1


def push_head(cwd: str, branch: str, *, expect: str, verify: bool = True,
              trail: Trail | None = None,
              regen: str = rebase.land.REGEN_MESSAGE, base_ref: str = "") -> int:
    """Push HEAD to origin's *branch* with a lease on *expect*; 0 on success, 75 on queue timeout, else 1.

    The push `pr update`'s force-push (`cmd_push`) makes. `pr push`
    (`cmd_push_head`) plans its own lease first. A fast-forward satisfies the
    lease as well as a rewrite does. Whether it reaches the remote is the
    publishing gate's answer: the entry point opens it.
    """
    lease = rebase.lease.PushLease(branch=branch, expect=expect)
    return _land(cwd, lease.args, verify=verify, trail=trail, regen=regen,
                 base_ref=base_ref)


def _str_paths(value) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [p for p in value if isinstance(p, str)]


def _warn_remaining_findings(cwd: str, state) -> None:
    """Print recorded one-sided/stale files no later commit has touched.

    `--push-only` never refuses because findings remain; it only names them.
    """
    one_sided = _str_paths(state.rebase.files_one_sided)
    stale = _str_paths(state.rebase.files_stale)
    if not one_sided and not stale:
        return
    created_at = state.rebase.updated_at if isinstance(state.rebase.updated_at, str) else ""
    pre = state.rebase.pre_rebase_head if isinstance(state.rebase.pre_rebase_head, str) else ""
    head = git.client.head_sha(cwd) if Path(cwd).is_dir() else ""
    one_sided = rebase.touched.remaining(
        cwd, one_sided, head, created_at=created_at, pre_rebase_head=pre)
    stale = rebase.touched.remaining(
        cwd, stale, head, created_at=created_at, pre_rebase_head=pre)
    if one_sided:
        core.log.warn(f"Resolved to one side: {', '.join(one_sided)}")
    if stale:
        core.log.warn(f"Not regenerated: {', '.join(stale)}")


def cmd_push(
    cwd: str, ctx: pr.context.ResolvedContext, *, target_ref: str,
    verify: bool = True,
    snapshot: rebase.pr_snapshot.PRSnapshot | None = None,
    trail: Trail | None = None,
    expect: str = "",
) -> int:
    """Force-push after a completed rebase.

    *expect* names the lease directly — the remote tip the caller planned from —
    instead of the one a `--no-push` run recorded, and a missing record is then
    no error. `pr batch` passes it, which also covers a branch rebased by hand.
    """
    if _mid_update(cwd, trail):
        return 1

    state = rebase.types.load_or_init(ctx)
    if not expect and not state.rebase.updated_at:
        core.trail.terr(trail, "push", "no recorded rebase to push")
        core.log.error("Cannot push — no rebase recorded for this branch.")
        core.log.dim("Run `pr update` first, pass --expect <sha>, or push by hand.")
        return 1

    _warn_remaining_findings(cwd, state)
    strategy = "merge" if state.rebase.strategy == "merge" else "rebase"
    # The lease the caller named, or the one the update recorded — never one
    # rebuilt here. By now HEAD is the rewritten or merged tip and origin/<branch>
    # is whatever the run's own fetch brought down, so neither reading can say
    # what the remote was at before the update.
    lease = rebase.lease.PushLease(
        branch=ctx.branch, expect=expect or state.rebase.lease_expect,
    )
    # An empty expect is a real value ("the remote must not have this ref
    # yet"), but it is also what a state file written before `lease_expect`
    # existed deserializes to. The two are indistinguishable in state.json, so
    # check the claim against the checkout's own view of the remote rather
    # than trusting it blindly — a branch this old cannot legitimately still
    # be unpushed.
    if lease.creates_the_ref and rebase.inspect.ref_exists(
        cwd, f"refs/remotes/origin/{ctx.branch}",
    ):
        core.trail.terr(
            trail, "push", "recorded lease is stale — origin already has this branch",
            data={"branch": ctx.branch},
        )
        core.log.error("Cannot push — the recorded rebase has no lease, but origin "
                  "already has this branch.")
        core.log.dim("Run `pr update` again (without --no-push) to record a fresh "
                "lease, or push by hand after checking what origin holds.")
        return 1

    rebase.pr_snapshot.name_the_open_pr(snapshot, trail=trail)
    if strategy == "merge":
        rc = cmd_push_head(
            cwd, ctx, expect=lease.expect, verify=verify, trail=trail,
        )
        if rc != 0:
            return rc
        rebase.types.RebaseOutcome(
            commits_replayed=state.rebase.commits_replayed,
            conflicts_resolved=state.rebase.conflicts_resolved,
            files_resolved=state.rebase.files_resolved,
            files_stale=state.rebase.files_stale,
            files_one_sided=state.rebase.files_one_sided,
            one_sided_regions=state.rebase.one_sided_regions,
            pre_rebase_head=state.rebase.pre_rebase_head,
            force_pushed=True,
            lease_expect=lease.expect,
            fork_point=state.rebase.fork_point,
            squashed_commits=state.rebase.squashed_commits or None,
            strategy="merge",
            target_base=target_ref,
        ).save(ctx)
        return 0

    core.log.info("Force-pushing...")
    rc = push_head(cwd, ctx.branch, expect=lease.expect, verify=verify, trail=trail,
                   base_ref=target_ref)
    if rc != 0:
        return rc

    rebase.types.RebaseOutcome(
        commits_replayed=(state.rebase.commits_replayed
                          or git.client.commits_ahead(cwd, target_ref=target_ref)),
        conflicts_resolved=state.rebase.conflicts_resolved,
        files_resolved=state.rebase.files_resolved,
        files_stale=state.rebase.files_stale,
        files_one_sided=state.rebase.files_one_sided,
        one_sided_regions=state.rebase.one_sided_regions,
        pre_rebase_head=state.rebase.pre_rebase_head,
        force_pushed=True,
        lease_expect=lease.expect,
        fork_point=state.rebase.fork_point,
        # Summary stores "no squash" as 0; the outcome reports that as null.
        squashed_commits=state.rebase.squashed_commits or None,
        strategy=strategy,
        target_base=target_ref,
    ).save(ctx)
    core.log.ok("Force-pushed successfully.")
    return 0


def cmd_push_head(
    cwd: str, ctx: pr.context.ResolvedContext, *, expect: str,
    verify: bool = True, trail: Trail | None = None,
) -> int:
    """`pr push`: HEAD to origin with a lease on *expect*, then where the branch stands.

    Records `PushDomain` once the push lands and records no rebase: a plain
    push that `pr status` described as a rebase would be the lie `pr update
    --push-only` told for a fast-forward.
    """
    if _mid_update(cwd, trail):
        return 1
    plan = rebase.lease.for_push(cwd, ctx.branch, expect)
    if not plan.ok:
        if not plan.remote_sha:
            core.log.error(
                f"Cannot push — origin has no branch {ctx.branch} "
                f"(never pushed, or deleted)"
            )
            core.log.dim(f"git -C '{cwd}' ls-remote origin refs/heads/{ctx.branch}")
            return 1
        core.log.error(
            f"Cannot push — origin/{ctx.branch} is at "
            f"{git.client.abbrev(plan.remote_sha)}, not "
            f"{git.client.abbrev(expect)} or an ancestor of it (stale --expect)"
        )
        core.log.dim(f"git -C '{cwd}' ls-remote origin refs/heads/{ctx.branch}")
        core.log.dim("if HEAD belongs on top of it, run `pr update` first")
        return 1
    if plan.kind is rebase.lease.PushPlanKind.FAST_FORWARD:
        origin_at = git.client.abbrev(plan.remote_sha)
        core.log.info(
            f"origin is at {origin_at}, behind --expect "
            f"{git.client.abbrev(expect)} — pushing a fast-forward under a "
            f"lease on {origin_at}"
        )
    lease_on = git.client.abbrev(plan.remote_sha or expect)
    core.log.info(f"Pushing {ctx.branch} (lease on {lease_on})...")
    rc = _land(cwd, plan.args, verify=verify, trail=trail,
               regen=rebase.types.PUSH_REGEN_MESSAGE,
               base_ref=f"origin/{ctx.base}" if ctx.base else "")
    if rc != 0:
        return rc
    state = rebase.types.load_or_init(ctx)
    pr.state.apply(state, pr.domains.PushDomain.observed(
        Path(cwd), ctx.branch, updated_at=pr.state.now_iso()))
    pr.state.save_state(ctx.target_dir, state)
    core.log.ok("Pushed.")
    return 0


def cmd_start(
    cwd: str, ctx: pr.context.ResolvedContext, mode: rebase.types.RunMode,
    force: bool = False, *, target_ref: str, fork_point: str = "",
    verify: bool = True,
    snapshot: rebase.pr_snapshot.PRSnapshot | None = None,
    trail: Trail | None = None,
    stop_on_conflict: bool = False,
    remembered_tip: str | None = None,
) -> int:
    """Start or resume a rebase onto the resolved target ref.

    ``force`` waives the already-landed preflight, which only a fresh rebase
    runs: a resumed one is already past the point the refusal protects.

    The conflict budget is waived on the resume path for the same reason, and
    for a sharper one — it refuses by aborting, and a resumed rebase is one an
    operator may have half-resolved by hand.

    ``fork_point`` likewise applies only to a fresh rebase: it selects which
    commits git replays, and a resumed rebase's todo list was written by the
    run that started it.
    """
    rebase.hooks_chain.warn_if_shadowed(cwd)
    in_progress = rebase.inspect.rebase_in_progress(cwd)
    pause_on_conflict = stop_on_conflict or in_progress
    if in_progress:
        target_ref = rebase.target.resume_target_ref(ctx, target_ref, trail=trail)
        core.trail.tdecision(
            trail, "rebase_state", "detected in-progress rebase",
            reason="rebase-merge or rebase-apply directory exists",
        )
        if fork_point:
            core.log.warn(f"Ignoring --fork-point {fork_point} — the in-progress "
                     "rebase already has its list of commits to replay.")
        core.log.info("Detected in-progress rebase — resuming...")
        try:
            return rebase.lifecycle.drive_to_completion(
                cwd, ctx, mode, target_ref=target_ref, force=True,
                tally=rebase.lifecycle.resumed_tally(cwd, ctx),
                verify=verify, snapshot=snapshot, trail=trail,
                pause_on_conflict=pause_on_conflict,
            )
        finally:
            # An earlier run may have stashed and then stopped with the rebase
            # still in progress, holding the entry rather than popping it into
            # a conflicted index. This run is the one that finishes the rebase,
            # so it is the one that owes the restore — `restore` is a no-op
            # when there is no auto-stash or the rebase is still unfinished.
            rebase.stash.restore(cwd, mode, trail=trail)

    stashed = rebase.stash.auto_stash(cwd, trail=trail)
    if stashed is None:
        return 1

    core.trail.tdecision(
        trail, "rebase_state", "starting fresh rebase",
        reason="no in-progress rebase detected",
    )
    try:
        return rebase.lifecycle.fresh(
            cwd, ctx, mode, force=force, target_ref=target_ref,
            fork_point=fork_point, verify=verify, snapshot=snapshot,
            trail=trail, pause_on_conflict=pause_on_conflict,
            remembered_tip=remembered_tip,
        )
    finally:
        # try/finally rather than a trailing call: the run lock gets this right
        # and the stash did not, so an exception — or the 90-minute kill the
        # skill itself warns about — left the user's uncommitted work sitting
        # on the stack with nothing on the console saying it was there.
        if stashed:
            rebase.stash.restore(cwd, mode, trail=trail)


# ── CLI ─────────────────────────────────────────────────────────────────────


def _select_mode(args) -> tuple[rebase.types.RunMode, str]:
    """Resolve --fix and --no-push into the single mode the run is driven by.

    --fix and --no-push are independent: the first says the AI may resolve
    conflicts, the second says nothing reaches the remote. Collapsing them into
    one flag is what made `--fix --no-push` force-push.
    """
    if args.fix and args.push:
        return rebase.types.RunMode.FIX, "--fix flag set"
    if args.fix:
        return rebase.types.RunMode.FIX_ONLY, "--fix with --no-push"
    if args.push:
        return rebase.types.RunMode.PUSH, "default mode"
    return rebase.types.RunMode.REBASE_ONLY, "--no-push flag set"


def _verify(args, trail: Trail) -> bool:
    """Whether the force-push runs the pre-push hook, recorded when it does not.

    `--no-verify` is the operator's call and never inferred: the trail is the
    only record that a branch reached the remote without its gate.
    """
    if args.no_verify:
        trail.decision("verify", "skipping the pre-push hook",
                       reason="--no-verify flag set")
    return not args.no_verify


def _run(args, ctx: pr.context.ResolvedContext, cwd: str, trail: Trail) -> int:
    if args.push_only:
        target = _resolve(args)
        # cmd_push lands through the publishing gate; without opening it the
        # force-push is held rather than issued — the same path --no-push uses.
        with core.publishing.run(post=True):
            return cmd_push(
                target.cwd, target.ctx, target_ref=target.target_ref,
                verify=_verify(args, trail), trail=trail,
                expect=args.expect,
            )

    if args.abort:
        trail.decision("mode", "selected abort", reason="--abort flag set")
        # Abort is the escape hatch for a broken or hung rebase — it should
        # not depend on a network call. The target ref only needs recording
        # in the aborted outcome, so prefer what the run that started the
        # rebase already resolved and fall back to a fresh resolution only
        # when no prior state exists to read.
        target_ref = rebase.types.recorded_target_base(ctx) or (
            rebase.target.resolve_target_ref(cwd, ctx, args.onto, trail=trail)
        )
        return cmd_abort(cwd, ctx, target_ref=target_ref)

    # One read of the PR for the whole run: the base to replay onto, whether it
    # already merged, and whether anyone is reviewing it were three questions
    # and are now one round trip. Harmless when gh cannot answer — an
    # unanswered snapshot refuses nothing and reports nothing.
    #
    # Still read under --onto, which needs no base from GitHub: the other two
    # questions are about the branch rather than the base, and a run that names
    # its own target is no less able to land on a merged PR or to rewrite one
    # somebody is reviewing.
    snapshot = rebase.pr_snapshot.fetch(cwd, ctx)
    target_ref = rebase.target.resolve_target_ref(
        cwd, ctx, args.onto, snapshot=snapshot, trail=trail,
    )

    mode, reason = _select_mode(args)
    trail.decision("mode", f"selected {mode}", reason=reason)
    # The one entry point where force-pushing is the command rather than a
    # side effect of it, so it is the one that opens the gate. `--no-push`
    # leaves it shut, and every push below then drafts its command instead
    # of running it — which is where the resume line comes from.
    #
    # Push is the default, so a bare `pr update` opens the gate. `run` scopes
    # that to this invocation: an in-process describe that was not given
    # `--post` must not inherit it.
    with core.publishing.run(post=mode.reaches_remote):
        if args.force:
            trail.decision(
                "preflight",
                "waiving the already-landed check and the landed-prefix skip",
                reason=f"{rebase.types.REFUSAL_OVERRIDE_FLAG} flag set",
            )
        verify = _verify(args, trail)
        rc = cmd_start(cwd, ctx, mode, force=args.force, target_ref=target_ref,
                       fork_point=args.fork_point or "", verify=verify,
                       snapshot=snapshot, trail=trail,
                       stop_on_conflict=args.stop_on_conflict)

        # A hold here is the rebase's own: it resolved a region to one side,
        # and cmd_push would report the held landing as a failed force-push.
        if (rc == 0 and mode is rebase.types.RunMode.PUSH
                and not core.publishing.held()):
            rc = cmd_push(cwd, ctx, target_ref=target_ref, verify=verify,
                          snapshot=snapshot, trail=trail)
        return rc
