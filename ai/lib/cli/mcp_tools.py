"""One MCP tool per dispatcher subcommand, built from each subcommand's own parser.

A dispatcher offered as a single tool whose only input is a ``command`` enum
tells a client nothing about the flags behind it: `pr comments --triage` had no
schema saying `--triage` exists. Here each subcommand becomes a tool named
``<prog>_<command>`` (`pr_status`, `pr_comments`), carrying the flags its own
parser declares. Nothing is written down twice: a flag added to a delegate
reaches its tool with no edit to the dispatcher or to a registry file, and
`add_argument(..., tool=False)` is how a flag stays out of the schema while it
stays in ``--help``.

A subcommand is a tool unless the registry says it is Bash-only
(``commands: [{name, mcp: false, description}]``, the description being why).
That is opt-out on purpose, so a new subcommand needs no registry edit. The
ones left out run agents for minutes, and an MCP call has no streaming, no
partial output and no cancellation.

``repo_dir`` is required on every generated tool. The server's working
directory is fixed when the client spawns it, so a user who switches worktrees
mid-session would otherwise get a tool that silently acts on the previous one.

No ``output_schema`` is declared. A declared one makes the server treat a call
that prints no JSON object as a contract breach, and most subcommands print
prose unless asked for ``--schema-version``.
"""

# doc-group: cli

from __future__ import annotations

from collections.abc import Mapping

import core.cli_reference
import core.command_contract
import core.tool_parser
from cli.schema import CONTEXT_PROPERTIES

# The argument every generated tool must be given, whatever its own flags are.
REQUIRED_CONTEXT = "repo_dir"


def tool_name(prog: str, command: str) -> str:
    """The MCP tool name for ``<prog> <command>``."""
    return f"{prog}_{command}"


def subcommand_tools(
    prog: str,
    shape: core.cli_reference.CLIShape,
    bash_only: Mapping[str, str],
) -> dict[str, dict]:
    """Every subcommand of *shape* that is a tool, keyed by tool name.

    *bash_only* maps a subcommand name to why it is not offered. A name in it
    that *shape* does not declare raises: an opt-out for a subcommand that was
    renamed would otherwise leave the renamed one offered with nothing saying so.
    """
    declared = {command.name for command in shape.commands}
    unknown = sorted(set(bash_only) - declared)
    if unknown:
        raise ValueError(
            f"{prog}: registry marks unknown subcommands Bash-only: {', '.join(unknown)}")
    return {
        tool_name(prog, command.name): _tool(prog, command)
        for command in shape.commands
        if command.name not in bash_only
    }


def _tool(prog: str, command: core.cli_reference.Command) -> dict:
    """The tool document for one subcommand."""
    own = core.tool_parser.input_schema(command.parser, by_flag=True)
    properties = {key: dict(prop) for key, prop in CONTEXT_PROPERTIES.items()}
    # The context properties own repo_dir, branch and pr: a delegate declares
    # them too (as `--repo-dir`, `--branch`, `--pr`), and one description wins.
    properties.update({key: prop for key, prop in own["properties"].items()
                       if key not in CONTEXT_PROPERTIES})
    required = [REQUIRED_CONTEXT, *own.get("required", [])]
    summary = command.contract.summary if command.contract is not None else command.help
    document: dict = {
        "name": tool_name(prog, command.name),
        "description": f"{prog} {command.name}: {command.help}\n\n{summary}",
        "input_schema": {"type": "object", "properties": properties, "required": required},
        # What the server puts ahead of the flags: the subcommand itself.
        "_argv_prefix": [command.name],
    }
    if command.contract is not None:
        document.update(core.command_contract.schema(command.contract))
    return document
