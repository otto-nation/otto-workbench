"""Catch a branch up with its base: choose rebase vs merge-main, then run it.

`--plan` prints the decision and mutates nothing. UNKNOWN PR lookup never
means "no PR" — that holds (exit 4).
"""

# doc-group: cli

from __future__ import annotations

import json

import cli.boundary
import cli.contract_notes
import cli.needs
import core.command_contract
import core.publishing
from core.errors import OperatorError
from core.exit_codes import ExitCode
import core.proc
from core.tool_parser import ToolParser
from core.trail import Trail, add_trail_args
import git.client
import pr.context
import rebase.commands
import rebase.update
from rebase.update import Action, Strategy

SCRIPT = "pr update"

CONTRACT = core.command_contract.CommandContract(
    summary="Catch the branch up with its base: rebase or merge-main, chosen "
            "mechanically. Never treats a failed GitHub read as no PR.",
    groups=(
        core.command_contract.FlagGroup("Decide", ("--plan", "--strategy")),
        core.command_contract.FlagGroup("Conflicts", ("--stop-on-conflict",)),
        core.command_contract.FlagGroup("Push", ("--no-push", "--no-verify")),
    ),
    remote_effects=(
        core.command_contract.RemoteEffect(
            "", "refs/heads/<branch> := rebased or merged HEAD", "origin",
            "rebase path: pr rebase --fix. merge path: git merge --no-verify "
            "origin/<base> then pr push --expect <pre-merge origin tip> --no-verify",
            "UNKNOWN / MERGED / CLOSED / ambiguous base: nothing written, exit 4"),
        core.command_contract.RemoteEffect(
            "--plan", "nothing", "none",
            "prints the frozen plan as JSON; git fetch is skipped; gh pr view still runs",
            "none"),
        core.command_contract.RemoteEffect(
            "--no-push", "local rebase or merge only", "none",
            "skips the push after a clean replay or merge",
            "none"),
    ),
    exits=(
        core.command_contract.ExitOutcome(
            ExitCode.OK, "updated and pushed, or --plan printed"),
        core.command_contract.ExitOutcome(
            ExitCode.FAILURE, "git error, or merge/rebase failed without conflicts"),
        core.command_contract.ExitOutcome(
            ExitCode.USAGE, "unknown flag or invalid --strategy"),
        core.command_contract.ExitOutcome(
            ExitCode.CONFLICTS, "merge or rebase conflicts; JSON names files", (
            core.command_contract.NextStep("merge", (
                "resolve each file in files hunk by hunk (never take a side whole)",
                "git -C {worktree} add <file> for each resolved file",
                "git -C {worktree} commit --no-verify (only while MERGE_HEAD exists)",
                "pure merge commit: pr push --expect {remote_sha} --no-verify "
                "--branch {branch}",
                "if extra non-merge commits were added: pr push --expect "
                "{remote_sha} --branch {branch}",
            )),
            core.command_contract.NextStep("merge_local", (
                "resolve each file in files hunk by hunk (never take a side whole)",
                "git -C {worktree} add <file> for each resolved file",
                "git -C {worktree} commit --no-verify (only while MERGE_HEAD exists)",
                "no origin/<branch> yet: pr create --draft --branch {branch} "
                "(pr push never creates a branch)",
            )),
            core.command_contract.NextStep("rebase", (
                "pr rebase prints the rebase Next: block; follow that",
            )),
        )),
        core.command_contract.ExitOutcome(
            ExitCode.REFUSED, "hold: unknown PR, merged/closed, or ambiguous base", (
            core.command_contract.NextStep("", (
                "read reason in the JSON",
                "unknown_pr: fix gh/auth/network and retry",
                "ambiguous_base: pr update --strategy rebase --branch {branch} "
                "or pr update --strategy merge --branch {branch}",
            )),
        )),
        core.command_contract.ExitOutcome(
            ExitCode.TEMPFAIL, "another pr run holds this branch or checkout"),
        core.command_contract.ExitOutcome(
            ExitCode.CANCELLED, "waiting for an otto-queue slot was cancelled"),
    ),
    examples=(
        core.command_contract.Example("pr update", "choose and run"),
        core.command_contract.Example("pr update --plan", "print the decision, change nothing"),
        core.command_contract.Example(
            "pr update --strategy merge --branch feat/x",
            "merge origin/<base> even on a draft"),
    ),
    notes=(cli.contract_notes.QUEUED, cli.contract_notes.PUSH_WAIT),
)


def build_parser() -> ToolParser:
    """This command's parser; `pr` reads it for arity and for `pr update --help`."""
    parser = ToolParser(
        prog=SCRIPT,
        description="Catch the branch up with its base without treating a failed "
                    "GitHub read as no PR",
    )
    parser.add_argument("--repo-dir", "--worktree", dest="repo_dir", metavar="PATH",
                        help="Git worktree directory")
    parser.add_argument("--branch", metavar="NAME",
                        help="Branch name (injected by pr dispatcher)")
    parser.add_argument("--pr", metavar="NUM|URL",
                        help="PR number or URL (injected by pr dispatcher)")
    parser.add_argument("--plan", action="store_true",
                        help="Print the decision as JSON and change nothing")
    parser.add_argument("--strategy", choices=("auto", "rebase", "merge"),
                        default="auto",
                        help="Override the chooser (default: auto)")
    parser.add_argument("--stop-on-conflict", action="store_true",
                        help="On the rebase path, pause on conflicts instead of AI-resolving")
    parser.add_argument("--no-push", action="store_true", dest="no_push",
                        help="Rebase or merge locally and do not push")
    parser.add_argument("--no-verify", action="store_true",
                        help="Skip the pre-push hook")
    add_trail_args(parser)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    argv = list(argv or [])
    ctx = pr.context.resolve(
        repo_dir=args.repo_dir, branch=args.branch, pr_ref=args.pr,
        worktree=cli.needs.update_need(argv).worktree,
    )
    cwd = str(ctx.require_worktree())

    trail = Trail.start(script=SCRIPT,
                        context={"repo": ctx.repo, "pr": ctx.pr_number, "branch": ctx.branch},
                        debug=args.debug)
    try:
        return _execute(args, ctx, cwd, trail)
    except Exception as exc:
        cli.boundary.reraise(trail, exc)
    finally:
        trail.finish()


def _execute(args, ctx: pr.context.ResolvedContext, cwd: str, trail: Trail) -> int:
    """Choose, then rebase, merge, hold, or print the plan."""
    try:
        facts = rebase.update.gather(cwd, ctx, fetch=not args.plan)
    except OperatorError as exc:
        print(json.dumps({"status": "error", "detail": str(exc)}), flush=True)
        return int(ExitCode.FAILURE)
    plan = rebase.update.choose(facts, Strategy(args.strategy))
    if args.plan or plan.action is Action.HOLD:
        print(json.dumps(plan.as_json()), flush=True)
        rc = int(ExitCode.OK if args.plan else ExitCode.REFUSED)
        core.command_contract.print_next(CONTRACT, rc, branch=ctx.branch, worktree=cwd)
        return rc
    if plan.action is Action.REBASE:
        return _rebase(cwd, ctx, no_push=args.no_push, no_verify=args.no_verify,
                       stop_on_conflict=args.stop_on_conflict)
    with core.publishing.run(post=True):
        rc = _merge(cwd, ctx, plan, no_push=args.no_push, trail=trail)
    when = "merge" if plan.remote_sha else "merge_local"
    core.command_contract.print_next(
        CONTRACT, rc, when=when, branch=ctx.branch, worktree=cwd,
        remote_sha=plan.remote_sha,
    )
    return rc


def _rebase(cwd: str, ctx: pr.context.ResolvedContext, *, no_push: bool,
            no_verify: bool, stop_on_conflict: bool) -> int:
    """Hand the rebase path to `pr rebase --fix` (or `--stop-on-conflict`)."""
    argv = ["--repo-dir", cwd, "--branch", ctx.branch]
    argv.append("--stop-on-conflict" if stop_on_conflict else "--fix")
    if no_push:
        argv.append("--no-push")
    if no_verify:
        argv.append("--no-verify")
    return core.publishing.call_entry_point("cli.pr_rebase:main", argv)


def _merge(cwd: str, ctx: pr.context.ResolvedContext, plan: rebase.update.UpdatePlan,
           *, no_push: bool, trail: Trail) -> int:
    """Merge origin/<base> and push under a lease on the pre-merge remote tip."""
    target = f"origin/{plan.base}"
    result = git.client.run(
        "merge", "--no-verify", "--no-edit", target,
        cwd=cwd, env=git.client.unattended_env(),
    )
    if not result.ok:
        files = git.client.lines(
            "diff", "--name-only", "--diff-filter=U", cwd=cwd,
        )
        if files:
            _print_merge(plan, files=files)
            return int(ExitCode.CONFLICTS)
        print(json.dumps({
            "status": "error", "strategy": "merge",
            "detail": core.proc.failure_message("git merge failed", result),
        }), flush=True)
        return int(ExitCode.FAILURE)
    if no_push or not plan.remote_sha:
        _print_merge(plan, pushed=False)
        return int(ExitCode.OK)
    rc = rebase.commands.cmd_push_head(
        cwd, ctx, expect=plan.remote_sha, verify=False, trail=trail,
    )
    if rc == int(ExitCode.OK):
        _print_merge(plan, pushed=True)
    return rc


def _print_merge(plan: rebase.update.UpdatePlan, *, files: list[str] | None = None,
                 pushed: bool = False) -> None:
    payload: dict[str, object] = {
        "status": "conflicts" if files else "merge",
        "strategy": "merge",
        "base": plan.base,
        "remote_sha": plan.remote_sha,
    }
    if files:
        payload["files"] = files
    else:
        payload["pushed"] = pushed
    print(json.dumps(payload), flush=True)
