"""Catch a branch up with its base: choose rebase vs merge-main, then run it.

`--plan` prints the decision and mutates nothing. UNKNOWN PR lookup never
means "no PR" — that holds (exit 4). `--fix` opts into AI conflict
resolution; the bare invocation rebuilds generated-class conflicts and
aborts clean on hand-written ones.
"""

# doc-group: cli

from __future__ import annotations

import json
import sys

import cli.boundary
import cli.needs
import core.command_contract
import core.publishing
import core.stages
from core.errors import OperatorError
from core.exit_codes import ExitCode
from core.trail import Trail
import pr.context
import rebase.commands
import rebase.inspect
import rebase.merge
import rebase.target
import rebase.types
import rebase.update
from rebase.types import RunMode
from rebase.update import Action, Strategy

from cli.pr_update_parser import (  # noqa: F401
    CONTRACT,
    SCRIPT,
    build_parser,
    next_state,
    parse_args as _parse_args,
)

_MERGE_ONLY = "--fork-point/--force-landed only apply to rebase"


# The most stages an update announces: plan, rebase or merge, and push.
_STAGES = 3


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    argv = list(sys.argv[1:] if argv is None else argv)
    ctx = pr.context.resolve(
        repo_dir=args.repo_dir, branch=args.branch, pr_ref=args.pr,
        worktree=cli.needs.update_need(argv).worktree,
    )
    cwd = str(ctx.require_worktree())

    trail = Trail.start(script=SCRIPT,
                        context={"repo": ctx.repo, "pr": ctx.pr_number,
                                 "branch": ctx.branch},
                        debug=args.debug)
    try:
        return _execute(args, ctx, cwd, trail)
    except Exception as exc:
        cli.boundary.reraise(trail, exc)
    finally:
        trail.finish()


def _execute(args, ctx: pr.context.ResolvedContext, cwd: str, trail: Trail) -> int:
    """Abort, push, resume, or gather+choose then rebase or merge."""
    # A stage the path never reaches is never started, so it takes no index: a
    # resumed rebase is one stage, a plan-and-rebase-and-push run is three.
    stages = core.stages.Stages(_STAGES, trail=trail)
    if args.abort:
        target_ref = rebase.types.recorded_target_base(ctx) or args.onto or (
            rebase.target.resolve_target_ref(cwd, ctx, args.onto, trail=trail)
        )
        return _finish(cmd_abort_rc(cwd, ctx, target_ref), cwd, ctx)
    if args.push_only:
        target_ref = rebase.types.recorded_target_base(ctx) or args.onto or (
            rebase.target.resolve_target_ref(cwd, ctx, args.onto, trail=trail)
        )
        with core.publishing.run(post=True), stages.stage("Push") as st:
            rc = st.result(rebase.commands.cmd_push(
                cwd, ctx, target_ref=target_ref, verify=not args.no_verify,
                expect=args.expect, trail=trail,
            ))
        return _finish(rc, cwd, ctx)

    rebasing = rebase.inspect.rebase_in_progress(cwd)
    merging = rebase.inspect.merge_in_progress(cwd)
    if (rebasing or merging) and not args.plan:
        kind = "rebase" if rebasing else "merge"
        if args.explicit_strategy and args.strategy not in ("auto", kind):
            print(f"{SCRIPT}: error: --strategy {args.strategy} contradicts "
                  f"an in-progress {kind}", file=sys.stderr, flush=True)
            return _finish(int(ExitCode.USAGE), cwd, ctx)
        target_ref = rebase.types.recorded_target_base(ctx) or args.onto or (
            rebase.target.resolve_target_ref(cwd, ctx, args.onto, trail=trail)
        )
        if rebasing:
            return _run_rebase(args, ctx, cwd, trail, stages, target_ref=target_ref)
        return _run_merge(args, ctx, cwd, trail, stages, target_ref=target_ref,
                          lease_expect=None)

    try:
        with stages.stage("Plan"):
            facts = rebase.update.gather(cwd, ctx, fetch=not args.plan, onto=args.onto)
    except OperatorError as exc:
        print(json.dumps({"status": "error", "detail": str(exc)}), flush=True)
        return _finish(int(ExitCode.FAILURE), cwd, ctx)
    plan = rebase.update.choose(facts, Strategy(args.strategy))
    if args.plan or plan.action is Action.HOLD:
        print(json.dumps(plan.as_json()), flush=True)
        rc = int(ExitCode.OK if args.plan else ExitCode.REFUSED)
        return _finish(rc, cwd, ctx)
    if plan.action is Action.MERGE and (args.fork_point or args.force):
        print(f"{SCRIPT}: error: {_MERGE_ONLY}", file=sys.stderr, flush=True)
        return _finish(int(ExitCode.USAGE), cwd, ctx)
    target_ref = plan.target_ref or f"origin/{plan.base}"
    if plan.action is Action.REBASE:
        return _run_rebase(args, ctx, cwd, trail, stages, target_ref=target_ref,
                           snapshot=facts.snapshot,
                           remembered_tip=plan.remembered_tip)
    return _run_merge(args, ctx, cwd, trail, stages, target_ref=target_ref,
                      lease_expect=plan.lease_expect, snapshot=facts.snapshot)


def cmd_abort_rc(cwd: str, ctx: pr.context.ResolvedContext, target_ref: str) -> int:
    """Abort without fetching; return cmd_abort's rc."""
    return rebase.commands.cmd_abort(cwd, ctx, target_ref=target_ref)


def _mode(args) -> RunMode:
    if args.fix and not args.no_push:
        return RunMode.FIX
    if args.fix:
        return RunMode.FIX_ONLY
    if not args.no_push:
        return RunMode.PUSH
    return RunMode.REBASE_ONLY


def _run_rebase(args, ctx, cwd, trail, stages, *, target_ref, snapshot=None,
                remembered_tip=None) -> int:
    mode = _mode(args)
    with core.publishing.run(post=mode.reaches_remote):
        with stages.stage("Rebase") as st:
            rc = st.result(rebase.commands.cmd_start(
                cwd, ctx, mode, force=args.force, target_ref=target_ref,
                fork_point=args.fork_point or "", verify=not args.no_verify,
                snapshot=snapshot, trail=trail,
                stop_on_conflict=args.stop_on_conflict,
                remembered_tip=remembered_tip,
            ))
        if (rc == 0 and mode is RunMode.PUSH and not core.publishing.held()):
            rc = _push_stage(args, ctx, cwd, trail, stages,
                             target_ref=target_ref, snapshot=snapshot)
    return _finish(rc, cwd, ctx)


def _push_stage(args, ctx, cwd, trail, stages, *, target_ref, snapshot) -> int:
    """The push that follows a rebase, announced as its own stage."""
    with stages.stage("Push") as st:
        return st.result(rebase.commands.cmd_push(
            cwd, ctx, target_ref=target_ref, verify=not args.no_verify,
            snapshot=snapshot, trail=trail,
        ))


def _run_merge(args, ctx, cwd, trail, stages, *, target_ref, lease_expect,
               snapshot=None) -> int:
    mode = _mode(args)
    with core.publishing.run(post=mode.reaches_remote):
        with stages.stage("Merge") as st:
            rc = st.result(rebase.merge.cmd_merge(
                cwd, ctx, mode, target_ref=target_ref, lease_expect=lease_expect,
                verify=not args.no_verify, snapshot=snapshot, trail=trail,
                stop_on_conflict=args.stop_on_conflict,
            ))
    return _finish(rc, cwd, ctx)


def _finish(rc: int, cwd: str, ctx: pr.context.ResolvedContext) -> int:
    when = next_state(cwd) if rc == int(ExitCode.CONFLICTS) else ""
    core.command_contract.print_next(
        CONTRACT, rc, when=when, branch=ctx.branch, worktree=cwd)
    return rc
