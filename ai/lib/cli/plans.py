"""``plans`` — the plans and specs in a repository's workspace, behind one command.

```
plans list | set | init | archive | sync | check [flags]
```

`plans <command> --help` prints that command's own flags. Each command is the module named
`cli.plans_<command>`: it keeps its own parser, exit codes and output, and this module only
picks the one the first argument names and hands it the rest. A command's module is imported
when it is chosen, so `plans check` — which the edit guards run on every write into a plan or
spec — does not pay for the other five.

- `list` reads the plans and specs and their frontmatter (`workspace.listing`).
- `set` moves the documents naming a branch to a status and PR (`workspace.update`).
- `init` gives documents written before the contract a frontmatter block.
- `archive` moves finished documents into `archive/` (`workspace.archive`).
- `sync` sets `shipped` and `in-progress` from what GitHub says about each document's branch
  (`workspace.sync`).
- `check` judges a document's frontmatter before it is written, for both write guards.

`core.workspace_docs` owns the frontmatter contract all six read. `reference_shape` assembles
the usage line and flag tables from each command's own parser, so a flag added to one reaches
the registry's rendering and `docs/tools.md` with no edit here.

Exit codes: 0 done; 2 no command or an unknown one; otherwise the chosen command's own.
"""

# doc-group: cli

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from types import ModuleType
from typing import TYPE_CHECKING

import core.version
from core.exit_codes import ExitCode

if TYPE_CHECKING:
    import core.cli_reference

SCRIPT = "plans"


@dataclass(frozen=True)
class Subcommand:
    """One command of `plans`: its name, its one-line help, and how to load the module that runs it."""

    name: str
    help: str
    load: Callable[[], ModuleType]


# Each loader imports its module when called, not when this one is imported, and spells the import
# out rather than naming the module in a string: the tarball test follows static imports to decide
# which layers a packaged binary needs, and a string would hide `workspace` from it.
def _list() -> ModuleType:
    import cli.plans_list
    return cli.plans_list


def _set() -> ModuleType:
    import cli.plans_set
    return cli.plans_set


def _init() -> ModuleType:
    import cli.plans_init
    return cli.plans_init


def _archive() -> ModuleType:
    import cli.plans_archive
    return cli.plans_archive


def _sync() -> ModuleType:
    import cli.plans_sync
    return cli.plans_sync


def _check() -> ModuleType:
    import cli.plans_check
    return cli.plans_check


COMMANDS = (
    Subcommand("list", "List the plans and specs in repository workspaces", _list),
    Subcommand("set", "Set the status and PR of the plans and specs naming a branch", _set),
    Subcommand("init", "Give plans and specs written before the contract a frontmatter block", _init),
    Subcommand("archive", "Move finished plans and specs into archive/", _archive),
    Subcommand("sync", "Move plans and specs to the status their GitHub pull requests settle", _sync),
    Subcommand("check", "Judge a plan or spec's frontmatter before it is written", _check),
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
    import core.cli_reference

    return core.cli_reference.CLIShape(
        prog=SCRIPT,
        commands=tuple(
            core.cli_reference.Command(
                command.name, command.help,
                command.load().build_parser(),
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
    return command.load().main(rest)
