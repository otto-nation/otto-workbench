"""Parser, contract, and next-state for `pr update`.

`cli.pr_update` owns `main` and the in-process dispatch; this module is the
flag surface and the `CommandContract` so the CLI file stays under the
line budget.
"""

# doc-group: cli

from __future__ import annotations

import sys

import cli.contract_notes
import cli.needs
import core.command_contract
from core.exit_codes import ExitCode
from core.tool_parser import ToolParser
from core.trail import add_trail_args
from pr.domains import RebaseSummary
import rebase.inspect
import rebase.lease
import rebase.types
import rebase.update

SCRIPT = "pr update"

_LEASE = rebase.lease.PushLease(branch="<branch>", expect="<expect>").args[0]
_HOOK = ("The git pre-push hook runs unless --no-verify; the workbench owner check "
         "(gh.owner_hooks.refuse_outgoing) runs either way.")
_STALE = ("origin moved since the lease was taken: git reports stale info, nothing is "
          "written, exit 1. Resume line: git ls-remote origin refs/heads/<branch>.")

CONTRACT = core.command_contract.CommandContract(
    summary="Catch the branch up with its base: rebase or merge-main, chosen "
            "mechanically. Never treats a failed GitHub read as no PR. Never "
            "edits the PR on GitHub.",
    groups=(
        core.command_contract.FlagGroup("Decide", ("--plan", "--strategy")),
        core.command_contract.FlagGroup("Target", ("--onto", "--fork-point")),
        core.command_contract.FlagGroup(
            "Conflicts", ("--fix", "--stop-on-conflict", "--abort")),
        core.command_contract.FlagGroup(
            "Push", ("--no-push", "--push-only", "--expect", "--no-verify")),
        core.command_contract.FlagGroup("Overrides", ("--force-landed",)),
    ),
    remote_effects=(
        core.command_contract.RemoteEffect(
            "", "refs/heads/<branch> := rebased or merged HEAD", "origin",
            f"rebase: git push [--no-verify] {_LEASE}, where <expect> is "
            "origin/<branch> as this checkout saw it before the run's own "
            "fetch (empty when origin has no such branch, which creates it). "
            "merge: cmd_push_head fast-forward of that same pre-fetch tip "
            "(verify=False). " + _HOOK,
            _STALE + " A refused pre-push hook leaves the update complete and "
                     "unpushed (JSON force_pushed false). UNKNOWN / MERGED / "
                     "CLOSED / ambiguous base: nothing written, exit 4"),
        core.command_contract.RemoteEffect(
            "--fix", "the same push, after AI conflict resolution", "origin",
            f"rebase: git push [--no-verify] {_LEASE} (same lease as the bare "
            "invocation). merge: cmd_push_head fast-forward after AI resolve",
            _STALE),
        core.command_contract.RemoteEffect(
            "--push-only", "refs/heads/<branch> := current HEAD; no update runs",
            "origin",
            f"rebase: git push [--no-verify] {_LEASE}, where <expect> is "
            "RebaseSummary.lease_expect that the last update saved in the "
            "target's state.json. merge: cmd_push_head fast-forward under "
            "that recorded lease",
            "No recorded update: exit 1. A recorded empty lease while origin "
            "has the branch: exit 1 ('recorded lease is stale'). " + _STALE),
        core.command_contract.RemoteEffect(
            "--push-only --expect",
            "refs/heads/<branch> := current HEAD; no update runs", "origin",
            f"git push [--no-verify] {_LEASE}, where <expect> is exactly the "
            "SHA given (use the full SHA); no recorded update is needed",
            _STALE),
        core.command_contract.RemoteEffect(
            "--no-verify", "nothing extra: changes how the push above runs",
            "origin",
            "adds --no-verify to git push, skipping the git pre-push hook; "
            "the owner check still runs. For a hook failure already understood "
            "— a flake, or a check the branch did not cause",
            "as for the push it modifies"),
        core.command_contract.RemoteEffect(
            "--plan", "nothing", "none",
            "prints the frozen plan as JSON; git fetch is skipped; gh pr view "
            "still runs",
            "none"),
        core.command_contract.RemoteEffect(
            "--no-push", "local rebase or merge only", "none",
            "skips the push after a clean replay or merge; saves the lease in "
            "state.json",
            "none"),
    ),
    exits=(
        core.command_contract.ExitOutcome(
            ExitCode.OK, "updated (and pushed unless --no-push or a one-sided "
                         "resolution held the push), or --plan printed"),
        core.command_contract.ExitOutcome(
            ExitCode.FAILURE, "pre-flight failure, git error, refused or lost "
                              "push, missing or stale recorded lease", (
            core.command_contract.NextStep("", (
                "read the ✗ line and the Resume line above",
                "if the JSON reads \"status\": \"completed\" with "
                "\"force_pushed\": false, commit the fix for what the hook "
                "named, then: pr update --push-only --branch {branch}",
                "if prepare-commit-msg refused a paused step, restore the "
                "conflict with git checkout -m -- <path>, or if each listed "
                "change is superseded: WORKBENCH_ALLOW_DROPPED_CHANGES=1 "
                "pr update --branch {branch}",
            )),
        )),
        core.command_contract.ExitOutcome(
            ExitCode.USAGE, "unknown flag, invalid combination, or a "
                            "rebase-only flag on a merge action"),
        core.command_contract.ExitOutcome(
            ExitCode.CONFLICTS, "conflicts need a person; ConflictReport on "
                                "stdout, its tree says paused or clean", (
            core.command_contract.NextStep("paused", (
                "resolve each file in files hunk by hunk (never take a side "
                "whole)",
                "git -C {worktree} add <file> for each resolved file",
                "git -C {worktree} rebase --continue or git -C {worktree} "
                "merge --continue (repeat until the update finishes)",
                "pr update --push-only --branch {branch} — pushes under the "
                "lease saved at the stop",
                "(or let pr finish instead: pr update --fix --branch {branch} "
                "resumes here)",
            )),
            core.command_contract.NextStep("clean", (
                "the update was aborted; HEAD is back at pre_rebase_head",
                "pr update --fix --branch {branch} to resolve with AI, or "
                "pr update --stop-on-conflict --branch {branch} to pause and "
                "resolve by hand",
            )),
        )),
        core.command_contract.ExitOutcome(
            ExitCode.REFUSED, "hold (unknown PR, merged/closed, ambiguous "
                              "base, rebase_with_merges) or rebase refusal "
                              "(already landed, unrelated history, conflict "
                              "budget); JSON on stdout", (
            core.command_contract.NextStep("", (
                "read reason or `signal` in the JSON",
                "unknown_pr: fix gh/auth/network and retry",
                "ambiguous_base: pr update --strategy rebase --branch {branch} "
                "or pr update --strategy merge --branch {branch}; with "
                "--strategy rebase, a stack whose parent was rewritten needs "
                "--fork-point <old parent tip>",
                "already_landed usually means delete the branch",
                "to rebase anyway: pr update --force-landed --branch {branch}",
            )),
        )),
        core.command_contract.ExitOutcome(
            ExitCode.TEMPFAIL, "another pr run holds this branch or checkout, "
                               "or no otto-queue slot came in time; retry once "
                               "it finishes"),
        core.command_contract.ExitOutcome(
            ExitCode.CANCELLED,
            "waiting for an otto-queue slot was cancelled"),
    ),
    examples=(
        core.command_contract.Example(
            "pr update --plan", "print the decision, change nothing"),
        core.command_contract.Example(
            "pr update --strategy merge --branch feat/x",
            "merge origin/<base> even on a draft"),
        core.command_contract.Example(
            "pr update --fix",
            "rebase or merge, AI-resolve conflicts, push under the lease"),
        core.command_contract.Example(
            "pr update --stop-on-conflict",
            "pause on conflicts to resolve by hand"),
        core.command_contract.Example(
            "pr update --push-only",
            "push what a --no-push run, or a run whose push failed, left"),
        core.command_contract.Example(
            "pr update --onto origin/release/1.2",
            "replay or merge a ref, used verbatim"),
        core.command_contract.Example(
            "pr update --abort", "abort an in-progress rebase or merge"),
    ),
    notes=(cli.contract_notes.QUEUED, cli.contract_notes.PUSH_WAIT),
    json_output=core.command_contract.JsonOutput(
        enums=(
            core.command_contract.EnumDoc("classes", tuple(
                core.command_contract.EnumValue(
                    s.value,
                    f"{s.doc.what}. Without --fix: {s.doc.without_fix}. "
                    f"With --fix: {s.doc.with_fix}.")
                for s in rebase.types.ConflictStrategy)),
            core.command_contract.EnumDoc("tree", (
                core.command_contract.EnumValue(
                    "paused", "a rebase or merge is still in the worktree; "
                              "what was resolved is staged; an auto-stash is "
                              "held"),
                core.command_contract.EnumValue(
                    "clean", "the update was aborted; HEAD is at "
                             "pre_rebase_head"),
            )),
            core.command_contract.EnumDoc("signal", tuple(
                core.command_contract.EnumValue(
                    s.value, f"status {s.doc.status}: {s.doc.found}")
                for s in rebase.types.RefusalSignal)),
        ),
        reports=(
            core.command_contract.JsonReport(
                "exit 0/1", rebase.types.RebaseOutcome,
                {"force_pushed": "only when the push ran"},
            ),
            core.command_contract.JsonReport("exit 3", rebase.types.ConflictReport),
            core.command_contract.JsonReport(
                "exit 4", rebase.types.RefusalReport,
                {
                    "commits_ahead": "a count on the git signals, null on "
                                     "pr_merged, which is asked before checkout",
                    "pr_number": "set on pr_merged only",
                },
            ),
            core.command_contract.JsonReport("exit 4 hold", rebase.update.UpdatePlan),
        ),
    ),
)


def next_state(cwd: str) -> str:
    """The `when` key for this run's next steps: is an update paused in *cwd*?

    Returns "" when *cwd* cannot be read, which selects no tree-specific steps.
    """
    try:
        if (rebase.inspect.rebase_in_progress(cwd)
                or rebase.inspect.merge_in_progress(cwd)):
            return "paused"
        return "clean"
    except OSError:
        return ""


def build_parser() -> ToolParser:
    """This command's parser; `pr` reads it for arity and for `pr update --help`."""
    parser = ToolParser(
        prog=SCRIPT,
        description="Catch the branch up with its base without treating a "
                    "failed GitHub read as no PR",
        output_schema=RebaseSummary,
        ok_exit_codes=[rebase.types.CONFLICTS_EXIT, rebase.types.REFUSAL_EXIT],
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
    parser.add_argument("--onto", "--base", dest="onto", metavar="REF",
                        help="Ref to rebase onto or merge — overrides the PR's "
                             "base branch and the repo's default branch")
    parser.add_argument("--fork-point", dest="fork_point", metavar="REF",
                        help="Replay only the commits after REF, overriding "
                             "the landed prefix pr update detects on its own "
                             "(rebase only)")
    parser.add_argument("--fix", action="store_true",
                        help="Resolve conflicts with AI (pushes unless --no-push)")
    parser.add_argument("--stop-on-conflict", action="store_true",
                        help="Pause on conflicts (stash held) instead of "
                             "aborting or calling AI; incompatible with --fix")
    parser.add_argument("--no-push", action="store_true", dest="no_push",
                        help="Update locally and do not push")
    parser.add_argument(
        "--push-only", action="store_true",
        help="Push HEAD with the lease an earlier --no-push run recorded; "
             "do not rebase or merge",
    )
    parser.add_argument(
        "--expect", metavar="SHA", default="",
        help="With --push-only: lease against SHA instead of the lease a "
             "recorded update saved; no recorded update is needed",
    )
    parser.add_argument(
        "--no-verify", action="store_true",
        help="Skip the pre-push hook on the push. For a hook failure already "
             "understood — a flake, or one the branch did not cause",
    )
    parser.add_argument("--force-landed", dest="force", action="store_true",
                        help="Rebase even when the branch's work already landed "
                             "on the target ref, and replay its landed prefix "
                             "too. Rebase only. Not a force push: every push "
                             "is leased")
    parser.add_argument("--abort", action="store_true",
                        help="Abort in-progress rebase or merge")
    add_trail_args(parser)
    return parser


def parse_args(argv: list[str] | None):
    """Parse *argv* and refuse combinations that cannot run."""
    parser = build_parser()
    args = parser.parse_args(argv)
    tokens = list(sys.argv[1:] if argv is None else argv)
    args.explicit_strategy = cli.needs.has_flag(tokens, "--strategy")
    if args.push_only and (
        args.fix or args.stop_on_conflict or args.abort or args.no_push
        or args.plan or args.onto or args.fork_point or args.force
        or args.explicit_strategy
    ):
        parser.error(
            "--push-only cannot be combined with --fix, --stop-on-conflict, "
            "--abort, --no-push, --plan, --onto, --fork-point, "
            "--force-landed, or --strategy")
    if args.expect and not args.push_only:
        parser.error("--expect only applies with --push-only")
    if args.fix and (args.stop_on_conflict or args.abort):
        parser.error("--fix cannot be combined with --stop-on-conflict or --abort")
    if args.abort and (
        args.plan or args.fix or args.stop_on_conflict or args.push_only
        or args.no_push or args.no_verify or args.fork_point or args.force
    ):
        parser.error(
            "--abort cannot be combined with --plan, --fix, "
            "--stop-on-conflict, --push-only, --no-push, --no-verify, "
            "--fork-point, or --force-landed")
    if args.plan and (
        args.fix or args.stop_on_conflict or args.abort or args.push_only
        or args.no_push or args.no_verify
    ):
        parser.error(
            "--plan cannot be combined with --fix, --stop-on-conflict, "
            "--abort, --push-only, --no-push, or --no-verify")
    if args.strategy == "merge" and (args.fork_point or args.force):
        parser.error(
            "--fork-point/--force-landed cannot be combined with --strategy merge")
    return args
