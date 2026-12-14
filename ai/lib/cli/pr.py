"""`pr`'s parser, its dispatcher, and the two commands that shape argv.

The entry point, and only the entry point. Every subcommand's work lives
below this layer: three in `cli.pr_commands`, seven behind a `CommandSpec`
handler the registry names. What is here is the two-pass global parse, the
usage text, the ordering of lock/resolve/register/lock/fetch, and the routing.

`cmd_review` and `cmd_comments` are here rather than in `cli.pr_commands`
because neither is a command in its own right: both shape argv ahead of a
delegate the registry already names — `--self` injection, mode routing — and
`cli.pr_commands` holds the three that `pr` genuinely performs itself.

`bin_dir` is a parameter, not something this module derives. Under
`WORKBENCH_AI_LIB_DIR` this file resolves inside the pinned checkout while
the entry point's own directory does not, so a path built from `__file__`
here would name a different tree's `ai/bin` than the shim the operator ran.
`ai/bin/pr` passes its own, matching `cli.review_modes` and
`review.publish.post`.

`main` returns an int and does not exit, like every other `cli.<name>.main`.
The shim does the `sys.exit`. `--tool-schema` is answered before anything
else, because `pr ci --tool-schema` still has to resolve the flag ahead of
dispatch, and a reader running `ai/bin/pr --tool-schema` directly should not
pay for a context resolution to get it. The MCP server no longer spawns this
binary to discover the tool; it imports `cli.schema.tool_schema` directly.
"""

# doc-group: cli

import argparse
import contextlib
import io
import json
import os
import sys
from pathlib import Path

import agent.phases
import cli.boundary
import config.workbench_config
import cli.dispatch
import cli.locks
import cli.needs
import cli.queue_gate
import cli.review_modes
from cli.needs import Need
from cli.pr_batch import cmd_batch
from cli.pr_commands import (
    # Re-exported, not used here: the tests read `pr_cli.EXIT_BUDGET_EXHAUSTED`
    # to bind this module's exit code to the maintenance script's bash
    # comparison. See the constant's own comment in cli/pr_commands.py.
    EXIT_BUDGET_EXHAUSTED,  # noqa: F401
    FIX_CONTRACT,
    cmd_fix,
    cmd_gc,
    cmd_status,
)
from cli.registry import COMMANDS, CommandSpec, contract_for, need_for
from cli.schema import (
    EXIT_USAGE,
    checked_schema_version,
    schema_contracts,
    subcommand_schema,
    tool_schema,
)
import pr.context
import pr.sync
import pr.push_intent
import core.cli_reference
import core.command_contract
import core.errors
import core.log
import core.tool_parser
import core.proc
import core.publishing
import config.workbench_projects
import core.run_lock
import review.listing
from core.trail import Trail, add_trail_args

# `gitenv` is a workbench-wide module, not an `ai/lib` one; see `pr.push_intent`
# for the path arithmetic, which is the same here.
_WORKBENCH_LIB = Path(__file__).resolve().parent.parent.parent.parent / "lib"
if _WORKBENCH_LIB.is_dir() and str(_WORKBENCH_LIB) not in sys.path:
    sys.path.insert(0, str(_WORKBENCH_LIB))
import gitenv  # noqa: E402

# The command a user types. A literal, not `Path(__file__).name`: this module
# is `pr.py` and the two happen to agree, but an error or a trail naming the
# module rather than the command is the kind of thing nobody notices until a
# rename makes it wrong.
SCRIPT = "pr"


def _is_pr_target(target: str | None) -> bool:
    """Check if target looks like a PR URL or number (not a branch name)."""
    if not target:
        return False
    return pr.context.is_pr_ref(target)



# ── Subcommands ─────────────────────────────────────────────────────────────



# `cmd_review` and `cmd_comments` stay here; see `cli.pr_commands`'s module
# docstring for why (and for which three subcommands moved there instead).

def _review_argv(argv: list[str], ctx: pr.context.ResolvedContext,
                 original_pr: str | None) -> list[str]:
    """`pr review`'s argv as its delegate receives it: `--self` added when nothing names a PR.

    A bare `pr review` on a branch with no PR is a self-review of the working
    tree. That is decided by the resolved context — `ctx.pr_number` — so it is
    the one argv shaping that cannot happen before resolution. `cmd_review`,
    which forwards it, and the dispatcher, which reads the locks it declares,
    both ask here, so the locks held are the ones the run needs.

    A mode `pr` answers itself (`--post`, `--repair`, `--summary`, `--list`) is
    left alone: it never reaches the delegate, and `--post` forwards its argv.
    """
    given = cli.review_modes.flags_given(argv)
    if any(cli.review_modes.MODES[flag].handler for flag in given):
        return list(argv)
    if cli.needs.has_flag(argv, "--self"):
        return list(argv)
    if _is_pr_target(original_pr) or ctx.pr_number is not None:
        return list(argv)
    # Any positional is a target, PR or branch. Read with the same value-taking
    # options `pr review` itself accepts, so the value of `--focus "retry
    # handling"` (or `--publish approve`) is not one; asked only here, after the
    # context has had its say, so a named PR costs no parser build.
    value_flags = _accepted_value_flags(COMMANDS["review"])
    if cli.dispatch.positionals(argv, value_flags):
        return list(argv)
    return ["--self"] + list(argv)


def cmd_review(argv: list[str], ctx: pr.context.ResolvedContext, *,
               bin_dir: Path,
               original_pr: str | None = None,
               original_branch: str | None = None,
               original_repo_dir: str | None = None,
               schema_version: int | None = None,
               **_kw) -> int:
    """Run a review, or handle one of the mode flags in `review_modes.MODES`."""
    given = cli.review_modes.flags_given(argv)
    if len(given) > 1:
        core.log.error(f"{SCRIPT}: {cli.review_modes.flags_prose()} are mutually exclusive")
        return 1
    if cli.needs.has_flag(argv, "--track") and given:
        core.log.error(
            f"--track files an existing self-review and cannot run with {given[0]}"
        )
        return 1

    if given:
        flag = given[0]
        mode = cli.review_modes.MODES[flag]
        handler = mode.handler
        if handler and cli.needs.has_flag(argv, "--fix"):
            core.log.error(
                f"--fix runs a review and cannot run with {flag}"
            )
            return 1
        if handler:
            return handler(
                cli.needs.argv_without_mode(argv, flag, mode), ctx,
                bin_dir=bin_dir, schema_version=schema_version,
            )

    return core.publishing.call_entry_point(
        "cli.review_entry:main",
        cli.dispatch.delegate_argv(COMMANDS["review"], _review_argv(argv, ctx, original_pr),
                                   ctx, original_pr=original_pr,
                                   original_branch=original_branch,
                                   original_repo_dir=original_repo_dir),
        # `pr` installed the identical handler at its own entry point, and
        # `signal.signal` neither chains nor restores — a second install
        # would replace the one that reports the interrupt for the whole
        # invocation with one that reports it for the review alone.
        install_signal_handler=False,
    )


def _invocation(command: str, argv: list[str]) -> str:
    """This invocation as the user typed it, for an error that quotes it back.

    A mode flag is part of the invocation's identity — `review` and `review
    --list` are different commands to everyone but argparse — so an error about
    one has to name the flag or it reads as being about the other.
    """
    modes = cli.review_modes.flags_given(argv) if command == "review" else []
    return " ".join(filter(None, [SCRIPT, command, *modes[:1]]))


def cmd_comments(argv: list[str], ctx: pr.context.ResolvedContext, *,
                 original_pr: str | None = None,
                 original_branch: str | None = None,
                 original_repo_dir: str | None = None,
                 **_kw) -> int:
    """Delegate to review-threads, routing --triage, --fix, --settle and --finish flags."""
    return core.publishing.call_entry_point(
        "cli.review_threads:main",
        cli.dispatch.delegate_argv(COMMANDS["comments"], list(argv), ctx,
                               original_pr=original_pr,
                               original_branch=original_branch,
                               original_repo_dir=original_repo_dir),
    )


def cmd_create(argv: list[str], ctx: pr.context.ResolvedContext, **kw) -> int:
    """Run `pr create`'s handler, imported only when create is dispatched.

    A lazy hop rather than an import: `cli.pr_create` pulls in the content
    generator and the agent layer, and `pr --help` must load no delegate
    (test_pr_help_imports_no_delegate). The registry's handler string is the
    one name for it.
    """
    return cli.dispatch.resolve(COMMANDS["create"].handler)(argv, ctx, **kw)


def cmd_board(argv: list[str], ctx: pr.context.ResolvedContext, **kw) -> int:
    """Run `pr board`'s handler, imported only when board is dispatched.

    A lazy hop rather than an import: `cli.pr_board` pulls in the board
    document, and `pr --help` must load no delegate
    (test_pr_help_imports_no_delegate). The registry's handler string is the
    one name for it.
    """
    return cli.dispatch.resolve(COMMANDS["board"].handler)(argv, ctx, **kw)


def cmd_models(argv: list[str], ctx: pr.context.ResolvedContext, **kw) -> int:
    """Run `pr models`'s handler, imported only when models is dispatched.

    A lazy hop rather than an import: `cli.pr_models` pulls in the catalogue,
    and `pr --help` must load no delegate
    (test_pr_help_imports_no_delegate). The registry's handler string is the
    one name for it.
    """
    return cli.dispatch.resolve(COMMANDS["models"].handler)(argv, ctx, **kw)


def cmd_target(argv: list[str], ctx: pr.context.ResolvedContext, **kw) -> int:
    """Run `pr target`'s handler, imported only when target is dispatched.

    A lazy hop rather than an import: `cli.pr_target` pulls in the batch report
    stack, and `pr --help` must load no delegate
    (test_pr_help_imports_no_delegate). The registry's handler string is the
    one name for it.
    """
    return cli.dispatch.resolve(COMMANDS["target"].handler)(argv, ctx, **kw)


def cmd_focus(argv: list[str], ctx: pr.context.ResolvedContext, **kw) -> int:
    """Run `pr focus`'s handler, imported only when focus is dispatched.

    A lazy hop rather than an import: `cli.pr_focus` pulls in the review
    expander, and `pr --help` must load no delegate
    (test_pr_help_imports_no_delegate). The registry's handler string is the
    one name for it.
    """
    return cli.dispatch.resolve(COMMANDS["focus"].handler)(argv, ctx, **kw)


def cmd_explain(argv: list[str], ctx: pr.context.ResolvedContext, **kw) -> int:
    """Run `pr explain`'s handler, imported only when explain is dispatched."""
    return cli.dispatch.resolve(COMMANDS["explain"].handler)(argv, ctx, **kw)


# ── CLI ─────────────────────────────────────────────────────────────────────

# Custom handlers for commands that need more than passthrough.
#
# Each is called as ``handler(argv, ctx, **kw)``. A command not listed here is a
# delegate, called as ``handler(argv)``, so a handler that takes ``ctx`` and is
# missing from this table registers cleanly and fails with a TypeError only when
# run (tests/pr_cli_handlers_test.py holds the two tables to each other).
#
# ``ctx.worktree_root`` is None for a PR with no local checkout, whether or not
# ``--repo-dir`` was passed. A handler that needs only a directory — for config,
# backend preflight or a subprocess cwd — falls back to ``kw["original_repo_dir"]``
# rather than calling ``ctx.require_worktree()``, which exits.
_CUSTOM = {
    "create":   cmd_create,
    "status":   cmd_status,
    "review":   cmd_review,
    "comments": cmd_comments,
    "fix":      cmd_fix,
    "batch":    cmd_batch,
    "gc":       cmd_gc,
    "board":    cmd_board,
    "models":   cmd_models,
    "focus":    cmd_focus,
    "explain":  cmd_explain,
    "target":   cmd_target,
}

def build_global_parser() -> argparse.ArgumentParser:
    """The flags `pr` accepts around any command, parsed before the command is.

    One parser for both the first pass of `main` and the reference rendered
    from it, so the flags documented as global are the flags the first pass
    consumes — `--worktree` included, which no hand-written usage ever named.
    """
    # The global parser scans the whole argv, so an abbreviation would swallow a subcommand's own flag, e.g. `board --phase`.
    parser = argparse.ArgumentParser(prog=SCRIPT, add_help=False, allow_abbrev=False)
    parser.add_argument("--repo-dir", "--worktree", dest="repo_dir", metavar="path",
                        help="Git worktree to act on; detected from the current "
                             "directory when omitted")
    parser.add_argument("--branch", metavar="name",
                        help="Branch to act on, resolved to the worktree it is "
                             "checked out in")
    parser.add_argument("--pr", metavar="num|url", help="PR number or URL to act on")
    # Global rather than declared on the invocation that serves a contract,
    # for three reasons. It describes the caller ("what do you speak"), not the
    # subcommand ("what do you want"). It generalizes to `pr status`, which
    # stamps a version nobody reads and is the obvious next document. And it is
    # consumed by this first parse, so its value never reaches `extra`, where
    # the positional scan below would read a bare `1` as PR #1 — `pr` has no
    # arity source of truth for the flags it handles itself.
    parser.add_argument("--schema-version", dest="schema_version", metavar="n",
                        help="Serve a versioned JSON document on stdout instead of "
                             "a human table, where the command has a contract")
    parser.add_argument("--phase-model", dest="phase_model", action="append",
                        default=[], metavar="PHASE=MODEL",
                        help="Run one phase on MODEL for this invocation only "
                             "(repeatable); a tier name works too. Same layer as "
                             "WORKBENCH_AI_<PHASE>_MODEL, so `--model` outranks it "
                             "and a review phase still refuses a light model")
    parser.add_argument("--no-queue", action="store_true",
                        help="Run now instead of waiting for an otto-queue slot "
                             "(also WORKBENCH_PR_NO_QUEUE=1)")
    add_trail_args(parser)
    return parser


def reference_shape() -> core.cli_reference.CLIShape:
    """Everything `pr` accepts, for the rendered usage line and flag tables.

    A command with a parser factory is documented from that parser — its
    subparser here declares nothing and forwards argv whole. `fix` is
    documented from a parser of its own, because it forwards argv to other
    passes and has no factory to read it from. `status` and `gc` are declared
    to take no flags. A command in COMMANDS that is none of these is one this
    module cannot document, and fails here rather than rendering as a command
    with no flags.
    """
    subs = core.tool_parser.subparsers(_build_parser())
    commands = tuple(
        core.cli_reference.Command(
            name, spec.help, _reference_parser(name, subs),
            contract=contract_for(spec),
        )
        for name, spec in COMMANDS.items()
    )
    return core.cli_reference.CLIShape(
        prog=SCRIPT, globals=build_global_parser(), commands=commands,
    )


# Commands `pr` performs itself that accept no flags of their own. Listed, not
# inferred from an empty subparser: every command in COMMANDS has a subparser,
# so "has one" says nothing about whether its flags were written down.
_TAKES_NO_FLAGS = frozenset({"status", "gc"})


def _fix_reference_parser() -> argparse.ArgumentParser:
    """The flags `pr fix` accepts: its own `--post`, and what it forwards.

    `cmd_fix` hands its argv whole to the review and CI passes, so any flag
    those parsers accept is accepted here; only `--post` is also read by `fix`
    itself, which forwards it to the description pass.
    """
    parser = argparse.ArgumentParser(
        prog=f"{SCRIPT} fix", description=FIX_CONTRACT.summary, add_help=False)
    parser.add_argument("--post", action="store_true",
                        help="Publish what the passes produce, the revised PR "
                             "description included (default: print drafts and "
                             "post nothing)")
    parser.add_argument("--force-superseded", action="store_true",
                        help="Forwarded to the review pass: review even when "
                             "the branch looks superseded")
    parser.add_argument("pass_flags", nargs="*", metavar="review-or-ci-flag",
                        help="Any other flag is forwarded to the review pass and "
                             "the CI pass; see `pr review` and `pr ci`")
    return parser


def _reference_parser(name: str, subs: dict[str, argparse.ArgumentParser]) -> argparse.ArgumentParser:
    """The parser that documents `pr <name>`, per `reference_shape`."""
    if name == "fix":
        return _fix_reference_parser()
    if not cli.dispatch.has_parser_factory(name):
        if name not in _TAKES_NO_FLAGS:
            raise RuntimeError(
                f"pr: '{name}' has no parser factory and is not declared to take no flags")
        return subs[name]
    return _factory_reference_parser(name)


def _factory_reference_parser(name: str) -> argparse.ArgumentParser:
    """The reference parser of a command that has a parser factory.

    Shared by the CLI reference and `pr <command> --help`, so neither needs the
    entry point's subparsers, which a command with a factory never reads.
    """
    parser = cli.dispatch.resolve(cli.dispatch.PARSER_FACTORIES[name])()
    # `review`'s handler routes the mode flags before its parser runs, so `pr
    # review` accepts more than `review` does — the one command whose
    # dispatcher adds flags of its own.
    if name == "review":
        return cli.review_modes.reference_parser(parser)
    return parser


def help_parser(name: str) -> argparse.ArgumentParser:
    """The parser `pr <name> --help` prints: its reference parser, its contract attached.

    One path for every command, so `pr status --help` and `pr fix --help` say
    as much as `pr update --help`, and the epilog is the same text the docs
    and the schema render from.
    """
    parser = _reference_parser(name, core.tool_parser.subparsers(_build_parser()))
    core.command_contract.attach_help(parser, contract_for(COMMANDS[name]))
    return parser


def documented_flag_keys(name: str) -> list[str]:
    """The flag keys `pr <name>`'s contract must group: documented, globals excluded.

    A command with subparsers (batch) prefixes each key with the subcommand
    so groups can name ``run --auto-publish`` rather than a flag the parent
    does not declare.
    """
    hidden = frozenset(s for a in core.cli_reference.documented(build_global_parser())
                       for s in a.option_strings)
    parser = help_parser(name)
    nested = core.tool_parser.subparsers(parser)
    if not nested:
        return [core.command_contract.flag_key(a)
                for a in core.cli_reference.documented(parser, hidden)]
    keys: list[str] = []
    seen: set[int] = set()
    for sub, subparser in nested.items():
        if id(subparser) in seen:
            continue
        seen.add(id(subparser))
        keys.extend(
            f"{sub} {core.command_contract.flag_key(a)}"
            for a in core.cli_reference.documented(subparser, hidden)
        )
    return keys


def _accepted_value_flags(spec: CommandSpec) -> frozenset[str]:
    """Which options `pr <command>` reads a following value for.

    Its reference parser's, not the delegate's: `pr review` routes flags of its
    own (`--post --publish approve`), and reading the delegate alone would take
    the value of one of those for a PR or branch target.
    """
    if not cli.dispatch.has_parser_factory(spec.name):
        return cli.dispatch.delegate_value_flags(spec)
    return frozenset(core.tool_parser.value_taking_options(_factory_reference_parser(spec.name)))


def _build_parser() -> argparse.ArgumentParser:
    """Build the command parser.

    No subparser answers `-h` itself. `pr <command> --help` is answered by
    `help_parser`, which is the reference parser with the command's contract
    attached. A command that parses its own argv (`CommandSpec.parses_own_argv`)
    still skips the early help branch so its subcommands answer their own help.

    The subparsers are not returned alongside: what a command declares is read
    back off the built parser with tool_parser.subparsers, which is what keeps
    `takes_target` honest.
    """
    parser = argparse.ArgumentParser(
        prog=SCRIPT,
        description="PR lifecycle management",
        add_help=False,
    )
    parser.add_argument("-h", "--help", action="store_true", dest="help")

    sub = parser.add_subparsers(dest="command")
    for name, spec in COMMANDS.items():
        sub.add_parser(name, help=spec.help, description=spec.help, add_help=False)
    return parser


def _global_flags_block() -> str:
    """The global flags as `build_global_parser` declares them, for the usage text.

    Read off the parser's own help rather than written out, so `pr --help` and
    the first pass of `main` cannot disagree about what is global. The flags
    are formatted from the parser's actions inside a heading-less section, so
    the block does not depend on how argparse lays out its usage line or names
    its heading.
    """
    # Private argparse API (`_get_formatter`, `_actions`, a heading-less
    # `start_section(None)`), the same trade `core.cli_reference` makes; the case
    # in tests/cli_registry_test.py that renders this block is what fails first
    # when an upgrade changes any of them.
    parser = build_global_parser()
    formatter = parser._get_formatter()
    formatter.start_section(None)
    formatter.add_arguments(parser._actions)
    formatter.end_section()
    return formatter.format_help().rstrip()


def _build_usage() -> str:
    max_name = max(len(n) for n in COMMANDS)
    cmd_lines = "\n".join(
        f"  {name:<{max_name + 2}}{spec.help}"
        for name, spec in COMMANDS.items()
    )
    contracts = ", ".join(schema_contracts())
    versions = ", ".join(str(v) for v in review.listing.SCHEMA_VERSIONS)
    return f"""\
pr — PR lifecycle management

Usage: pr [global flags] <command> [flags]

Commands:
{cmd_lines}

Global flags (auto-detected from CWD when omitted):
{_global_flags_block()}

--schema-version is honored by {contracts}; serving {versions}.

Run 'pr <command> -h' for details on a specific command."""


def _reject_a_target_that_resolves_to_nothing(
    command: str, argv: list[str], need: Need,
    pr_arg: str | None, branch: str | None,
) -> None:
    """Exit if a command that resolves nothing was handed a target anyway.

    Depth NONE has nowhere to put a target, so honouring one is not an option —
    the choice is between ignoring it and refusing it. Ignoring is the worse
    answer by a distance: `pr review 123 --list` reads as "the reviews for
    #123" and would come back with every review on the machine, which is a
    wrong answer that looks exactly like a right one.
    """
    given = pr_arg or branch
    if need.depth is not pr.context.ContextDepth.NONE or not given:
        return
    core.log.error(f"{SCRIPT}: {_invocation(command, argv)} answers from your state "
              f"root and takes no PR or branch — drop {given!r}")
    sys.exit(EXIT_USAGE)


def checked_exit(spec: CommandSpec, code: int) -> int:
    """Return *code* if *spec*'s contract declared it.

    An undeclared code is an AssertionError under pytest, else a stderr
    warning and the same code. No contract means no check.
    """
    if not spec.contract:
        return code
    contract = contract_for(spec)
    if contract is None or contract.outcome(code) is not None:
        return code
    message = f"pr {spec.name} returned undeclared exit {code}"
    if os.environ.get("PYTEST_CURRENT_TEST"):
        raise AssertionError(message)
    print(message, file=sys.stderr)
    return code


def _dispatch(args, ctx: pr.context.ResolvedContext, extra: list[str], global_args, *,
              need: Need,
              bin_dir: Path,
              original_pr: str | None,
              original_branch: str | None,
              original_repo_dir: str | None) -> int:
    """Start the trail and route to the command's handler or backing script."""
    trail = Trail.start(
        script=SCRIPT,
        context={"repo": ctx.repo, "pr": ctx.pr_number, "branch": ctx.branch},
        debug=getattr(global_args, "debug", False),
        record=need.records_a_trail,
    )
    spec = COMMANDS[args.command]
    try:
        trail.decision(
            "dispatch",
            f"routing to {args.command}",
            reason="matched command registry",
            data={"subcommand": args.command},
        )

        local = _CUSTOM.get(args.command)
        if local:
            code = local(extra, ctx,
                         trail=trail,
                         bin_dir=bin_dir,
                         original_pr=original_pr,
                         original_branch=original_branch,
                         original_repo_dir=original_repo_dir,
                         schema_version=global_args.schema_version)
        else:
            assert spec.handler, \
                (f"pr: command {args.command!r} has no handler and no wrapper — "
                 f"register it in _CUSTOM or give its CommandSpec a handler")
            code = core.publishing.call_entry_point(
                spec.handler,
                cli.dispatch.delegate_argv(spec, extra, ctx,
                                       original_pr=original_pr,
                                       original_branch=original_branch,
                                       original_repo_dir=original_repo_dir),
                # `pr` installed the identical handler at its own entry point, and
                # `signal.signal` neither chains nor restores — a second install
                # would replace the one that reports the interrupt for the whole
                # invocation with one that reports it for the delegate alone.
                **({"install_signal_handler": False}
                   if spec.handler == "cli.ci_check:main" else {}),
            )
        return checked_exit(spec, code)
    except Exception as exc:
        cli.boundary.reraise(trail, exc)
    finally:
        trail.finish()


def _held_scopes(spec, extra: list[str], ctx: pr.context.ResolvedContext,
                 original_pr: str | None) -> frozenset:
    """The target and checkout scopes this invocation holds, read once the context is known."""
    argv = _review_argv(extra, ctx, original_pr) if spec.name == "review" else extra
    return need_for(spec, argv).locks


def _own_parser_printed_help(spec, extra: list[str]) -> bool:
    """Whether the command's own argparse printed help for *extra*.

    Token presence is not help: `--prs --help` leaves `--help` in extra while
    the parser consumes it as a value, or errors. Only SystemExit(0) from the
    declared parser skips locks. A parse that succeeds or exits 2 does not.
    """
    if spec.parser is None or not ({"-h", "--help"} & set(extra)):
        return False
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            help_parser(spec.name).parse_args(extra)
    except SystemExit as exc:
        if exc.code != 0:
            return False
        sys.stdout.write(buf.getvalue())
        return True
    return False


def _lock_resolve_and_dispatch(held: contextlib.ExitStack, args, spec, extra: list[str],
                               global_args, need: Need, *, command: str, bin_dir: Path,
                               original_pr: str | None,
                               original_branch: str | None,
                               original_repo_dir: str | None) -> int:
    """Resolve, lock, fetch and dispatch — in that order, every lock held on *held*.

    The order is the guarantee. Target and checkout need the resolved context
    to name them, and are taken before `update_to_remote` fetches and
    fast-forwards the worktree — a write to the checkout — and before the
    handler runs. Target → checkout is the one order every `pr` process takes
    them in, so no two can deadlock.

    Real help is the command's own parser exiting 0, not a `--help` token in
    extra: help takes no lock, so it prints while another run holds the target.
    """
    if _own_parser_printed_help(spec, extra):
        return 0

    ctx = pr.context.resolve_at(
        need.depth,
        pr_ref=original_pr,
        branch=original_branch,
        repo_dir=getattr(args, "repo_dir", None),
        worktree=need.worktree,
    )

    # The CLI-only half of the project registry: a repo whose whole workbench
    # use is `pr` never opens a Claude session, so the SessionStart hook never
    # sees it. The root is already resolved, so this costs no subprocess.
    if ctx.worktree_root:
        config.workbench_projects.register(ctx.worktree_root)

    held.enter_context(cli.locks.hold_declared(
        _held_scopes(spec, extra, ctx, original_pr), ctx, command=command))

    if need.update:
        ctx = pr.sync.update_to_remote(ctx)

    return _dispatch(args, ctx, extra, global_args,
                     need=need,
                     bin_dir=bin_dir,
                     original_pr=original_pr,
                     original_branch=original_branch,
                     original_repo_dir=original_repo_dir)


@cli.boundary.reports_owner_boundary
def main(argv: list[str] | None = None, *, bin_dir: Path) -> int:
    """Run the invocation *argv* describes, and return its exit code.

    `bin_dir` is the entry point's own `ai/bin`; see the module docstring for
    why this is given rather than derived.
    """
    argv = list(sys.argv[1:] if argv is None else argv)

    # Before the interrupt handler and before any parse: `ai/bin/pr
    # --tool-schema` answers a question about syntax, and that must not
    # resolve a context or take a lock to do it. The MCP server no longer
    # runs this to discover the tool — it imports `cli.schema.tool_schema`
    # directly — but a reader invoking the binary directly still needs this
    # answered up front.
    #
    # A subcommand named ahead of the flag answers for itself. `pr ci
    # --tool-schema` reports `CIDomain` where `pr --tool-schema` reports the
    # union, which declares no output schema at all because eight of the nine
    # print prose. Without this the two documents are reachable by one string
    # and the narrower one by none, so a skill cannot cite the contract it
    # depends on.
    if "--tool-schema" in argv:
        named = next((a for a in argv if not a.startswith("-")), "")
        doc = subcommand_schema(named) if named else None
        json.dump(doc or tool_schema(), sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    core.proc.install_stop_handler(core.log.interrupted)

    # Two-pass parse: extract global flags first, then route the subcommand.
    # Argparse subparsers swallow flags after the subcommand name, so
    # `pr update --repo-dir /path` would lose --repo-dir without this.
    global_args, remaining = build_global_parser().parse_known_args(argv)

    parser = _build_parser()

    args, extra = parser.parse_known_args(remaining)
    args.repo_dir = global_args.repo_dir
    args.branch = global_args.branch
    args.pr = global_args.pr
    if global_args.phase_model and not args.help:
        try:
            os.environ.update(agent.phases.phase_model_overrides(
                global_args.phase_model, config.workbench_config.load_config(args.repo_dir)))
        except (core.errors.OperatorError, config.workbench_config.ConfigError) as exc:
            print(f"{SCRIPT}: {exc}", file=sys.stderr)
            return 2

    usage = _build_usage()

    if args.help:
        print(usage)
        return 0

    if not args.command:
        print(usage, file=sys.stderr)
        return 0

    # `pr create` is a one-command process: an inherited GIT_DIR (it is
    # exported when a hook invokes us) would make every git call from here on
    # answer for another repository — context resolution, and helpers that
    # take no env, like git_remote.remote_branch_ref_exists and git.push.
    # Clearing it here, ahead of the first git call, is the single owner; it is
    # safe because nothing else runs in this process after the command.
    if args.command == "create":
        for name in gitenv.GIT_ENV_OVERRIDES:
            os.environ.pop(name, None)

    # The one place a push nobody verified is asked about. Every push on this
    # machine passes the global pre-push hook, which records what it is about to
    # send; `pr` is the workbench's git surface and is always somewhere that can
    # print, so this is where the remote is asked whether those pushes landed.
    # Here rather than inside a subcommand: it belongs to no one command, and it
    # runs before the context is resolved so a report about an earlier push is
    # not withheld by a command that goes on to fail for reasons of its own. It
    # costs one failed `stat` when nothing is pending, which is nearly always.
    #
    # Caught because every subcommand passes through here on its way to work
    # that has nothing to do with pushing: an exception escaping a side-feature
    # would take `pr` down whole, and leave it down until the state file was
    # cleared by hand. The warning names the exception, so a bug is still said
    # out loud rather than swallowed.
    try:
        pr.push_intent.reconcile()
    except Exception as exc:
        core.log.warn(f"could not reconcile recorded pushes: {exc}")

    spec = COMMANDS[args.command]
    # Every command is answered here, the commands without a factory included.
    # Asked for the parser rather than run with `--help`, because a delegate
    # `main` does more than parse before argparse ever sees the flag. A command
    # that parses its own argv is skipped: its subcommands answer their own
    # help, which the top-level parser printed here would not name. It is the
    # same parser the CLI reference documents, so `pr review --help` shows the
    # mode flags `cmd_review` routes (`--post` publishes an existing review
    # there) rather than the bare `review` binary's reading of them.
    if {"-h", "--help"} & set(extra) and not spec.parses_own_argv:
        help_parser(spec.name).print_help()
        return 0

    original_pr = getattr(args, "pr", None)
    original_branch = getattr(args, "branch", None)
    original_repo_dir = getattr(args, "repo_dir", None)

    # Classify the first positional (if any) as PR or branch when no explicit
    # --pr/--branch flag was given and the command takes a target at all. The
    # command's accepted value flags are only asked once a bare token exists to
    # be ambiguous about, so the common case (`pr review`, `pr comments --triage`)
    # builds no parser.
    ambiguous = (original_pr is None and original_branch is None
                 and spec.takes_target)
    if ambiguous and any(not a.startswith("-") for a in extra):
        idx = cli.dispatch.positional_index(extra, _accepted_value_flags(spec))
        if idx >= 0:
            original_pr, original_branch = pr.context.classify_target(extra[idx])
            extra.pop(idx)

    if global_args.schema_version is not None:
        global_args.schema_version = checked_schema_version(
            global_args.schema_version, args.command, extra,
        )

    # The command's declaration drives all four axes from here. Read after the
    # positional scan above, because that scan is what turns a bare token into
    # the --pr that can escalate the declared depth.
    need = need_for(spec, extra)
    _reject_a_target_that_resolves_to_nothing(
        args.command, extra, need, original_pr, original_branch,
    )

    queued = cli.queue_gate.gate(
        args.command, extra,
        reexec=(sys.executable, str(bin_dir / SCRIPT), *argv),
        entry_class=cli.queue_gate.class_for(args.command, extra),
        label=cli.queue_gate.label_for(
            args.command, extra, pr_ref=original_pr,
            branch=original_branch, repo_dir=original_repo_dir),
        no_queue=global_args.no_queue,
        pr_ref=original_pr, repo_dir=original_repo_dir,
    )
    if queued is not None:
        return queued

    # Every lock is held before anything reads or writes state, and before the
    # trail starts, so contention costs no trail artifacts.
    try:
        with contextlib.ExitStack() as held:
            return _lock_resolve_and_dispatch(
                held, args, spec, extra, global_args, need,
                command=" ".join([SCRIPT] + argv),
                bin_dir=bin_dir,
                original_pr=original_pr,
                original_branch=original_branch,
                original_repo_dir=original_repo_dir,
            )
    except core.run_lock.LockBusy as exc:
        core.run_lock.report_busy(exc)
        return core.run_lock.EXIT_BUSY
