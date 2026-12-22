"""``workbench-slack`` — post messages to Slack from the workbench.

```
workbench-slack post --channel C0123 (--text TEXT | --file PATH) [--post]
workbench-slack standup [--org ORG] [--days N] --channel C0123 [--post]
```

`post` sends text you wrote. `standup` gathers your open and recently merged PRs in one org, as
`standup` does, renders them as Slack mrkdwn — failing checks named on each row — and sends that.
For example, `workbench-slack standup --channel C0123` prints the message, and the same command
with `--post` posts it.

`workbench-slack <command> --help` prints that command's own flags. Each command is the module
named `cli.workbench_slack_<command>`: it keeps its own parser, exit codes and output, and this
module only picks the one the first argument names and hands it the rest.

**Dry run by default.** Without `--post` a command prints the message it would send and makes no
request, so the preview is the same command with one flag fewer. `--post` sends.

**Setup.** Create a Slack app with the `chat:write` bot scope, install it to the workspace, invite
the bot to each channel it posts to, and put its bot token (`xoxb-…`) in `~/.env.local` as
`SLACK_BOT_TOKEN`. `--channel` takes a channel ID (`C0123…`), which Slack's channel details show.
The token is read from the environment only; it is never an argument, never printed and never
written to a log.

**Permission.** `workbench-slack` is held to a prompt in a Claude Code session by an `ask` rule, and
a dispatched subagent or one-shot session is refused a `--post` by the publish guards. An interactive
Pi session has no such gate, so the dry run is the only protection there.

**Nothing is retried.** A post makes one request. After `no_answer` (exit 1) the message may have
landed, so look at the channel before running it again.

Exit codes:

| Code | Meaning |
|---|---|
| 0 | Posted, or the dry run printed the message |
| 1 | `--post` with `SLACK_BOT_TOKEN` unset or empty; Slack refused the message (`rejected`); or the request went out and no readable answer came back (`no_answer`) |
| 2 | Bad arguments; an empty message; an unreadable `--file`; a message over Slack's length cap |
| 69 | Slack could not be reached or answered with a server error (`unreachable`, `server_error`); or, for `standup`, GitHub failed while gathering; nothing was posted |
| 75 | Slack rate-limited the request; stderr names its `Retry-After`; nothing was posted |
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

SCRIPT = "workbench-slack"


@dataclass(frozen=True)
class Subcommand:
    """One command of `workbench-slack`: its name, its one-line help, and how to load the module that runs it."""

    name: str
    help: str
    load: Callable[[], ModuleType]


# Each loader spells its import out rather than naming the module in a string: the tarball test
# follows static imports to decide which layers a packaged binary needs, and a string would hide
# `slack` from it.
def _post() -> ModuleType:
    import cli.workbench_slack_post
    return cli.workbench_slack_post


def _standup() -> ModuleType:
    import cli.workbench_slack_standup
    return cli.workbench_slack_standup


COMMANDS = (
    Subcommand("post", "Post a message to a Slack channel (a dry run unless --post)", _post),
    Subcommand("standup", "Post your PR standup to a Slack channel (a dry run unless --post)", _standup),
)

_BY_NAME = {command.name: command for command in COMMANDS}


def usage() -> str:
    """The text `workbench-slack -h` prints."""
    width = max(len(command.name) for command in COMMANDS)
    rows = "\n".join(f"  {command.name:<{width}}  {command.help}" for command in COMMANDS)
    return (
        "usage: workbench-slack <command> [flags]\n\n"
        "Post messages to Slack. Every command is a dry run unless --post is given.\n\n"
        f"commands:\n{rows}\n\n"
        "`workbench-slack <command> --help` prints that command's flags.\n"
    )


def reference_shape() -> core.cli_reference.CLIShape:
    """Everything `workbench-slack` accepts, rendered from each command's own parser.

    Deliberately no `CommandContract`: the MCP server offers a tool only for a CLI whose shape
    carries one, and posting to Slack is not offered to it.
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
        print(f"workbench-slack: unknown command {first!r}\n\n{usage()}", file=sys.stderr, end="")
        return ExitCode.USAGE
    return command.load().main(rest)
