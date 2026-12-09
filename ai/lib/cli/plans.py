"""``plans`` — the plans and specs in a repository's workspace, behind one command.

```
plans list | set | init | archive | check [flags]
```

`plans <command> --help` prints that command's own flags. Each command is the module named
`cli.plans_<command>`: it keeps its own parser, exit codes and output, and this module only
picks the one the first argument names and hands it the rest. A command's module is imported
when it is chosen, so `plans check` — which the edit guards run on every write into a plan or
spec — does not pay for the other four.

- `list` reads the plans and specs and their frontmatter (`workspace.listing`).
- `set` moves the documents naming a branch to a status and PR (`workspace.update`).
- `init` gives documents written before the contract a frontmatter block.
- `archive` moves finished documents into `archive/` (`workspace.archive`).
- `check` judges a document's frontmatter before it is written, for both write guards.

`core.workspace_docs` owns the frontmatter contract all five read. `reference_shape` assembles
the usage line and flag tables from each command's own parser, so a flag added to one reaches
the registry's rendering and `docs/tools.md` with no edit here.

Exit codes: 0 done; 2 no command or an unknown one; otherwise the chosen command's own.
"""

# doc-group: cli

from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass

import core.cli_reference
import core.version
from core.exit_codes import ExitCode

SCRIPT = "plans"


@dataclass(frozen=True)
class Subcommand:
    """One command of `plans`: its name, its one-line help, and the module that runs it."""

    name: str
    help: str
    module: str


COMMANDS = (
    Subcommand("list", "List the plans and specs in repository workspaces", "cli.plans_list"),
    Subcommand("set", "Set the status and PR of the plans and specs naming a branch", "cli.plans_set"),
    Subcommand("init", "Give plans and specs written before the contract a frontmatter block", "cli.plans_init"),
    Subcommand("archive", "Move finished plans and specs into archive/", "cli.plans_archive"),
    Subcommand("check", "Judge a plan or spec's frontmatter before it is written", "cli.plans_check"),
)

_BY_NAME = {command.name: command for command in COMMANDS}


def usage() -> str:
    """The text `plans -h` prints."""
    width = max(len(command.name) for command in COMMANDS)
    rows = "\n".join(f"  {command.name:<{width}}  {command.help}" for command in COMMANDS)
    return (
        "usage: plans <command> [flags]\n\n"
        "The plans and specs in a repository's workspace.\n\n"
        f"commands:\n{rows}\n\n"
        "`plans <command> --help` prints that command's flags.\n"
    )


def reference_shape() -> core.cli_reference.CLIShape:
    """Everything `plans` accepts, rendered from each command's own parser.

    Deliberately no `CommandContract`: the MCP server offers a tool only for a CLI whose shape
    carries one, and none of these commands is offered today.
    """
    return core.cli_reference.CLIShape(
        prog=SCRIPT,
        commands=tuple(
            core.cli_reference.Command(
                command.name, command.help,
                importlib.import_module(command.module).build_parser(),
            )
            for command in COMMANDS
        ),
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print(usage(), file=sys.stderr, end="")
        return ExitCode.USAGE
    first, rest = args[0], args[1:]
    if first in ("-h", "--help"):
        print(usage(), end="")
        return ExitCode.OK
    if first in ("-V", "--version"):
        print(core.version.version_string(SCRIPT))
        return ExitCode.OK
    command = _BY_NAME.get(first)
    if command is None:
        print(f"plans: unknown command {first!r}\n\n{usage()}", file=sys.stderr, end="")
        return ExitCode.USAGE
    return importlib.import_module(command.module).main(rest)
