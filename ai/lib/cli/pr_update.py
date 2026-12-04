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
from core.exit_codes import ExitCode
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
            "prints the frozen plan as JSON; no fetch-side effect beyond git fetch "
            "and gh pr view",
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
            ExitCode.CONFLICTS, "merge or rebase conflicts; JSON names files"),
        core.command_contract.ExitOutcome(
            ExitCode.REFUSED, "hold: unknown PR, merged/closed, or ambiguous base", (
            core.command_contract.NextStep("", (
                "read reason in the JSON",
                "unknown_pr: fix gh/auth/network and retry",
                "ambiguous_base: pr update --strategy rebase|merge --branch {branch}",
            )),
        )),
        core.command_contract.ExitOutcome(
            ExitCode.TEMPFAIL, "another pr run holds this branch or checkout"),
    ),
    examples=(
        core.command_contract.Example("pr update", "choose and run"),
        core.command_contract.Example("pr update --plan", "print the decision, change nothing"),
        core.command_contract.Example(
            "pr update --strategy merge --branch feat/x",
            "merge origin/<base> even on a draft"),
    ),
    notes=(cli.contract_notes.PUSH_WAIT,),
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
        facts = rebase.update.gather(cwd, ctx)
        plan = rebase.update.choose(facts, Strategy(args.strategy))
        if args.plan or plan.action is Action.HOLD:
            print(json.dumps(plan.as_json()), flush=True)
            rc = int(ExitCode.OK if args.plan else ExitCode.REFUSED)
            core.command_contract.print_next(CONTRACT, rc, branch=ctx.branch, worktree=cwd)
            return rc
        if plan.action is Action.REBASE:
            rc = _rebase(cwd, ctx, no_push=args.no_push, no_verify=args.no_verify,
                         stop_on_conflict=args.stop_on_conflict)
        else:
            with core.publishing.run(post=True):
                rc = _merge(cwd, ctx, plan, no_push=args.no_push,
                            no_verify=args.no_verify, trail=trail)
        core.command_contract.print_next(CONTRACT, rc, branch=ctx.branch, worktree=cwd)
        return rc
    except Exception as exc:
        cli.boundary.reraise(trail, exc)
    finally:
        trail.finish()


def _rebase(cwd: str, ctx: pr.context.ResolvedContext, *, no_push: bool,
            no_verify: bool, stop_on_conflict: bool) -> int:
    """Hand the rebase path to `pr rebase --fix` (or `--stop-on-conflict`)."""
    import cli.pr_rebase
    argv = ["--repo-dir", cwd, "--branch", ctx.branch]
    argv.append("--stop-on-conflict" if stop_on_conflict else "--fix")
    if no_push:
        argv.append("--no-push")
    if no_verify:
        argv.append("--no-verify")
    return cli.pr_rebase.main(argv)


def _merge(cwd: str, ctx: pr.context.ResolvedContext, plan: rebase.update.UpdatePlan,
           *, no_push: bool, no_verify: bool, trail: Trail) -> int:
    """Merge origin/<base> and push under a lease on the pre-merge remote tip."""
    target = f"origin/{plan.base}"
    result = git.client.run("merge", "--no-verify", target, cwd=cwd)
    if not result.ok:
        files = git.client.lines(
            "diff", "--name-only", "--diff-filter=U", cwd=cwd,
        )
        if files:
            print(json.dumps({"status": "conflicts", "strategy": "merge",
                              "files": files, "expected_sha": plan.remote_sha}),
                  flush=True)
            return int(ExitCode.CONFLICTS)
        return int(ExitCode.FAILURE)
    if no_push:
        return int(ExitCode.OK)
    if not plan.remote_sha:
        return int(ExitCode.FAILURE)
    return rebase.commands.cmd_push_head(
        cwd, ctx, expect=plan.remote_sha, verify=not no_verify, trail=trail,
    )
