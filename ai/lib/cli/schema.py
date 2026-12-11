"""What `pr` tells a machine consumer about itself.

Three related documents, all of them derived rather than written down twice:

* the **tool schema** an MCP client reads to know what `pr` accepts;
* the **schema contracts** — which invocations serve a versioned document
  rather than a human table;
* the **per-subcommand schema**, which is a delegate's own parser answering
  for itself.

That last one is the part D2 specified and nothing built. `pr --tool-schema`
answers for the whole command and has no `output_schema`, because one
subcommand prints a `PRState` document and the rest print prose — declaring
one schema for every invocation made the MCP server reject the ones that
print no JSON object. So the honest per-command contract is the delegate's,
and `subcommand_schema` is how a consumer asks for it.

A consumer that wants the union asks `pr --tool-schema`; one that wants to
know what `pr ci` returns asks for that subcommand by name. Neither is a
second declaration: the enum comes from `cli.registry.COMMANDS`, the output
schema from the delegate's own `ToolParser`, and a subcommand that grows a
flag says so in both without anyone editing this module.

`SCRIPT` is the literal `"pr"` rather than anything derived from `__file__`.
This module is `schema.py`, and a tool name taken from its own filename would
advertise the wrong command.
"""

# doc-group: cli

from __future__ import annotations

import sys

import board.model
import core.command_contract
import core.exit_codes
import core.log
import cli.review_modes
from cli.dispatch import PARSER_FACTORIES, resolve
from cli.registry import COMMANDS, contract_for
from core.tool_parser import ToolParser

# The command this module describes. Not `Path(__file__).name`: the document
# names the binary a consumer runs, not the module that built it.
SCRIPT = "pr"

# argparse's own exit code for a usage error: the caller asked for something
# in terms this build cannot answer in. Distinct from 1, so a consumer can
# tell "we cannot answer that" from "the command ran and failed".
EXIT_USAGE = core.exit_codes.ExitCode.USAGE

# The worktree context every `pr` invocation resolves, as input properties. One
# owner for the union schema `pr --tool-schema` prints and for the per-subcommand
# MCP tools, so the two describe `repo_dir` in the same words.
CONTEXT_PROPERTIES = {
    "repo_dir": {"type": "string", "description": "Git worktree directory", "x-context": True},
    "branch": {"type": "string", "description": "Branch name", "x-context": True},
    "pr": {"type": "string", "description": "PR number or URL", "x-context": True},
}


def tool_schema() -> dict:
    """The MCP input schema for `pr` as a whole.

    No top-level ``output_schema``. One subcommand prints a ``PRState``
    document, and not even that one before a state file exists, so declaring a
    schema for every invocation made the MCP server reject the rest for
    printing no JSON object. `subcommand_schema` is where a consumer gets the
    honest per-command answer.

    The `command` enum is `COMMANDS` in declaration order, which is the same
    order `pr --help` lists and the registry's tuple fixes.

    The MCP server forwards only ``inputSchema``, so contract data rides
    there as an ``x-`` extension that validators ignore. ``command`` is
    ``x-positional``: the server emits it as the first argv token, not as
    ``--command``.
    """
    contracts = {}
    for name, spec in COMMANDS.items():
        contract = contract_for(spec)
        if contract is None:
            continue
        contracts[name] = contract
    return core.command_contract.union_schema(
        SCRIPT,
        "Unified PR lifecycle CLI — CI, review, comments, update",
        list(COMMANDS),
        contracts,
        context_properties=CONTEXT_PROPERTIES,
    )


def subcommand_schema(command: str) -> dict | None:
    """What `pr <command>` accepts and returns, or None if it cannot say.

    The delegate's own `ToolParser` answers, so `pr ci` reports `CIDomain`
    and `pr update` reports `RebaseSummary` with its two non-failing exit
    codes — the contracts those commands already declare and that
    `pr --tool-schema` cannot carry, because it answers for the whole
    command at once.

    None has two causes, and they are the same answer to a consumer. Three
    commands `pr` runs itself have no delegate parser at all. Two more —
    `review` and `batch` — have one, but it is a plain `ArgumentParser`, not a
    ToolParser document, so there is no output schema to report: `review`
    prints prose, `batch` emits JSON / NDJSON without a versioned output
    document. A `ToolParser` would advertise a contract they do not keep.
    `create` and `comments` are the third shape: a `ToolParser` with no output
    schema, so each reports the flags it accepts and promises no document.

    Renamed from the document's own `name` so it reads as the invocation a
    user types. A consumer reading `"pr ci"` can run that string; reading
    `"ci-check"` it would have to know that `ai/bin/ci-check` exists, which
    is the coupling the shims are being deleted to remove.
    """
    factory = PARSER_FACTORIES.get(command)
    if factory is None:
        return None
    parser = resolve(factory)()
    if not isinstance(parser, ToolParser):
        return None
    schema = parser.build_schema()
    schema["name"] = f"{SCRIPT} {command}"
    contract = contract_for(COMMANDS[command])
    if contract is not None:
        schema.update(core.command_contract.schema(contract))
    return schema


def schema_contracts() -> list[str]:
    """Every invocation that serves a versioned document, as a user types it.

    Derived from the mode table so the error naming them cannot list an
    invocation that no longer serves one. `review` still contributes by mode;
    `batch` is listed by the subcommands that print a document (`plan` serves
    1, `status`/`report` serve the batch report's version). `run`/`resume` emit
    NDJSON events at version 1 (`served_schema_versions`); they are not this list.
    """
    review = [f"{SCRIPT} review {flag}" for flag, mode in cli.review_modes.MODES.items()
              if mode.schema_versions]
    # `batch plan` still serves version 1; status/report serve the report's version.
    batch = [f"{SCRIPT} batch {sub}" for sub in ("plan", "status", "report")]
    return review + batch + [f"{SCRIPT} status", f"{SCRIPT} stack", f"{SCRIPT} board"]


def served_schema_versions(command: str, argv: list[str]) -> tuple[int, ...]:
    """The row-schema versions *command* can serve for this argv, if any."""
    if command == "batch":
        sub = argv[0] if argv else ""
        if sub == "plan":
            return (1,)
        if sub in ("status", "report"):
            import batch.report
            return (batch.report.SCHEMA_VERSION,)
        if sub in ("run", "resume"):
            return (1,)
        if sub == "session":
            import batch.run_session
            return (batch.run_session.SCHEMA_VERSION,)
        return ()
    if command == "target":
        sub = argv[0] if argv else ""
        if sub == "report":
            import batch.target_report
            return (batch.target_report.SCHEMA_VERSION,)
        if sub == "session":
            import batch.run_session
            return (batch.run_session.SCHEMA_VERSION,)
        return ()
    if command == "board":
        return board.model.SCHEMA_VERSIONS
    if command in ("status", "stack"):
        return (1,)
    if command != "review":
        return ()
    modes = cli.review_modes.flags_given(argv)
    return cli.review_modes.MODES[modes[0]].schema_versions if modes else ()


_VERSION_FLAG = "--schema-version"


def _accepts(value: str, served: tuple[int, ...]) -> bool:
    """Whether *value*, as typed, names one of *served*: a string match, so `02` is not `2`.

    The one comparison `checked_schema_version` and `unserved_call` both make.
    """
    return value in {str(v) for v in served}


def unserved_call(words: list[str]) -> str | None:
    """Why a literal `pr` call naming `--schema-version N` is refused, or None.

    *words* are the tokens of one written-out call, with or without the leading
    `pr`, the flag in any position. This is the check `checked_schema_version`
    makes at run time, asked of text a consumer wrote down: herdr's argv
    builders, the examples in a help string, a command span in the docs. None
    means the call is served, and also that it cannot be judged: no numeric
    value after the flag (`--schema-version=2`, a placeholder), or no `pr`
    command as the first word left once the flag and its value are removed.
    """
    if _VERSION_FLAG not in words:
        return None
    at = words.index(_VERSION_FLAG)
    value = words[at + 1] if at + 1 < len(words) else ""
    if not value.isascii() or not value.isdigit():
        return None
    rest = words[:at] + words[at + 2:]
    if rest and rest[0] == SCRIPT:
        rest = rest[1:]
    if not rest or rest[0] not in COMMANDS:
        return None
    command, argv = rest[0], rest[1:]
    served = served_schema_versions(command, argv)
    name = " ".join([SCRIPT, command, *argv[:1]]) if command in ("batch", "target") else f"{SCRIPT} {command}"
    if not served:
        return f"`{name}` serves no --schema-version"
    if not _accepts(value, served):
        return f"`{name}` serves --schema-version {', '.join(str(v) for v in served)}, not {value}"
    return None


def checked_schema_version(value: str, command: str, argv: list[str]) -> int:
    """The declared schema version, or exit naming what this build does serve.

    Checked on every call, so a consumer whose vendored version this build
    has dropped fails at the handshake rather than on the first field that
    moved under it. Never ignored: silently serving a human table to a caller
    that asked for a contract is the failure the whole change exists to
    remove.

    Exits rather than raising, which is what it did in the binary and what
    every other refusal on this path does. A library that exits is the
    ordinary case here — `review.posting`, `pr.context` and `gh.pr_reads` all
    do — and `publishing.call_entry_point` turns it back into a returncode
    for an in-process caller.
    """
    served = served_schema_versions(command, argv)
    if not served:
        core.log.error(f"{SCRIPT}: --schema-version is served by "
                  f"{', '.join(schema_contracts())}, not by this command")
        sys.exit(EXIT_USAGE)
    if not _accepts(value, served):
        core.log.error(f"{SCRIPT}: unsupported --schema-version {value!r} — "
                  f"this build serves {', '.join(str(v) for v in served)}")
        sys.exit(EXIT_USAGE)
    return int(value)
