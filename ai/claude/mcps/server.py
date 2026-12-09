"""Dynamic MCP server for otto-workbench tools.

Tools are read from the component registries — see
``ai/lib/config/tool_registry.py``. An entry declares the tool, ``visibility``
decides whether a client sees it, and the schema is built by importing it.
A script is offered when its registry entry declares ``visibility: full`` or
``brief``; a ``hidden`` entry, or a script no registry names at all, is never
offered. Discovery is a registry read plus an import, not a scan. Scripts built
on ``core.tool_parser.ToolParser`` can still answer ``--tool-schema`` on the
command line, for a reader rather than for MCP.

There is no configuration file. The server hosts the workbench's own tools, so
what to offer is a fact about the checkout's registries. An earlier design read
``tool_dirs`` / ``plugin_dirs`` from ``~/.config/workbench/mcp-tools.json``; no
setup step ever wrote that file, and the keys were removed rather than carried
into ``config.yml``. Adding a tool means registering it in a component's
``registry.yml``; the schema comes from ``_tool_schema()``, which builds a
union from the entry's ``parser:`` shape when that shape carries a
``CommandContract``. ``pr`` is the one CLI whose contracts are per
subcommand, and it is offered as one tool per subcommand instead
(``_subcommand_tools``: ``pr_status``, ``pr_comments``, ...), each carrying
its own parser's flags and a required ``repo_dir``. The registry's
``commands:`` entries marked ``mcp: false`` are the subcommands left out.

A registered script is offered when it is ``full`` or ``brief`` *and* its
parser shape has a contract with at least one subcommand the flag-only
mapping can run. ``ci-check`` and ``pr-describe`` are registered hidden
because they are what ``pr ci`` and ``pr describe`` run, and offering them
beside ``pr`` asks a client to choose between a tool and its own internals. The description a client reads is the
registry's, not the script's: a ``full`` entry's ``when_to_use`` and ``usage``
lines are appended. A script's own ``--tool-schema`` description is written for
its ``--help`` and has already drifted shorter.

``bin/local/validate-registries`` holds the registries to shape statically:
required fields, no unknown fields, no two entries in one file sharing a name,
and — across the ``bindir`` registries — no two files claiming the same name
either. Only ``bindir`` registries are compared, because a brew stack and an env
alias describe different kinds of thing and legitimately share a name. It does
not confirm that a tool's schema imports cleanly; a schema that will not import
now fails the scan at startup and is logged.

Discovery keys on the name a schema answers with, not on a filename. At runtime
the first the scan reached in registry order wins and the other is logged at
error level naming both paths. It is not raised: discovery runs in the thread
that also serves re-discovery, so one ambiguity would either take the server
down or freeze the tool list for the session.

A call still spawns the script through ``_run_script``. Stdin is closed rather
than inherited: the server's own stdin *is* the stdio JSON-RPC stream. The child
also gets a session of its own, so an expired bound ``SIGKILL``s the whole
process group — a tool can spawn agents, and signalling only the direct
child leaves them running. There is no grace window before the kill.

Every couple of seconds the server fingerprints what discovery reads: every
``registry.yml``, plus ``ai/lib/cli/schema.py``, ``ai/lib/cli/registry.py`` and
``ai/lib/cli/mcp_tools.py``.
Nothing is executed and no other source is read. The baseline every poll
compares against is stamped *before* the startup scan, not after it. When the
fingerprint moves, discovery runs again. Only a change to the offered set is
announced, as ``notifications/tools/list_changed``, which the server advertises
as the ``tools.listChanged`` capability during initialization. Nothing is sent
before the client's first request. A tool that was working and now is not is
logged at error level with the reason it stopped answering.

Stdout that parses as JSON comes back as the text content of the result. A tool
whose schema declares ``output_schema`` returns that JSON as structured content
as well; such a tool that prints no JSON object is a contract breach (error
naming the tool and quoting the head of what it printed). Tools with no
``output_schema`` return text and nothing more. The ``pr_*`` tools declare
none: most subcommands print prose unless asked for ``--schema-version``, and
a declared schema would make every such call come back ``isError``.

The launcher is ``ai/bin/otto-mcp-server``, which runs ``uv run --no-project
--with mcp``. A client spawns the server with its own project as the working
directory, and without ``--no-project`` uv would resolve and install that
project first.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

# MCP SDK imports are deferred to create_server() / main() so that the
# discovery and extraction utilities can be tested without the SDK installed.

logger = logging.getLogger("otto-mcp")

# ai/claude/mcps/server.py — three levels down from the checkout root.
WORKBENCH_DIR = Path(__file__).resolve().parents[3]

# A client spawns this file by path, with no package around it and its own
# project as the working directory, so the workbench's Python has to be named
# before it can be imported.
sys.path.insert(0, str(WORKBENCH_DIR / "ai" / "lib"))
import core.cli_reference  # noqa: E402
import core.command_contract  # noqa: E402
import core.proc  # noqa: E402
import core.timeouts  # noqa: E402
import otto_queue.model  # noqa: E402
from config.tool_registry import RegistryEntry, load_registry_entries, registry_files  # noqa: E402

# Seconds a tool call gets before the client is told it timed out. Not a tier
# from `timeouts`: those bound a subprocess that should already have answered,
# while this is a budget for whichever tool the client asked for — `pr review`
# drives agents for minutes. Same carve-out as `eval.task.EVAL_CASE_BUDGET`.
TOOL_CALL_BUDGET = 300

# Seconds before the tool budget at which a queued `pr` call gives up waiting
# for a slot. The queue's own wait is an hour, so on a busy machine a call would
# otherwise sit in line until `_run_script` killed it, leaving the ticket reaped
# as failed with nothing telling the caller why. Giving up first returns exit 75
# with the queue's message instead. The margin is what the call keeps for work
# after admission; it is not a promise the command then fits in it.
QUEUE_WAIT_MARGIN_S = 30

QUEUE_WAIT_S = TOOL_CALL_BUDGET - QUEUE_WAIT_MARGIN_S

# How much of a tool's output an error message quotes back. Enough to recognise
# a usage line or a stack trace, short enough not to bury the sentence above it.
ERROR_EXCERPT_CHARS = 500

# Seconds between fingerprints of what discovery reads. A poll that finds
# nothing costs one stat per file in the scanned directories and nothing else,
# so this is a bound on how stale a client's tool list gets rather than a cost
# to trade against. Re-discovery only runs when the fingerprint moves.
POLL_INTERVAL = 2.0


# ── Spawning ──────────────────────────────────────────────────────────────


def _run_script(argv: list[str], timeout: float) -> core.proc.CmdResult:
    """Run *argv* to completion under *timeout*, isolated from this process.

    Every script this server executes goes through here — tool calls, not
    discovery: the offered set is a registry read and the schema is an import,
    so nothing is spawned to find out what exists.

    Its stdin is closed. This server's stdin *is* the stdio JSON-RPC stream the
    client writes requests into, so a script that reads a single byte takes
    that byte out of the transport and the session dies on a parse error naming
    no tool.

    ``kill_process_group`` is what an expired bound needs here. A tool spawns
    agents — ``pr review`` is the case — and signalling only the direct child
    leaves them running against the account with nothing holding a handle to
    them.

    A timeout comes back as ``proc.TIMEOUT_RETURNCODE`` rather than an
    exception, so both callers check for it before reading the exit code as the
    script's own. Nothing in the workbench exits 124 deliberately —
    ``bin/local/validate-magic-values`` holds that code's monopoly under
    ``ai/`` — so the two cannot be confused in practice.

    The child's queue wait (``OTTO_QUEUE_WAIT_S``) is set to ``QUEUE_WAIT_S``,
    below the tool budget, whatever the server's own environment holds: a
    larger inherited value would put the kill back ahead of the queue's answer.
    """
    return core.proc.run(argv, timeout=timeout, kill_process_group=True,
                    env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
                         otto_queue.model.WAIT_ENV: str(QUEUE_WAIT_S)})


# ── Tool Discovery ────────────────────────────────────────────────────────


def _tool_schema(script: Path, entry: RegistryEntry | None = None) -> dict | None:
    """The schema *script* declares, read in this process.

    A registry ``parser:`` whose shape carries a CLI-wide ``CommandContract``
    becomes a union schema: one ``command`` enum, that contract under every
    subcommand, ``mcp_exclude`` dropping the ones the flag-only mapping
    cannot run. A shape whose commands each carry a contract still uses
    ``cli.schema.tool_schema`` — those contracts are per-subcommand and the
    union also names worktree context properties this path does not invent.
    ``pr`` is the only such CLI today.

    None when there is no parser, no contract, or no subcommand left after
    exclusions. Returning None rather than raising keeps a component's
    registry free to list whatever it documents.
    """
    if entry is None or not entry.parser:
        return None
    try:
        shape = core.cli_reference.load(entry.parser, entry.name, WORKBENCH_DIR)
        schema = _schema_from_shape(entry, shape)
    except Exception as exc:  # noqa: BLE001 - one bad parser must not drop every tool
        logger.error("Skipping %s: its schema could not be read: %s", entry.name, exc)
        return None
    if schema is None:
        return None
    schema["_script"] = str(script)
    return schema


def _schema_from_shape(
    entry: RegistryEntry, shape: core.cli_reference.CLIShape,
) -> dict | None:
    """The union MCP document for *entry*, or None when it is not one.

    A shape whose commands each carry their own contract is not a union: it is
    offered as one tool per subcommand by `_subcommand_tools`.
    """
    if shape.contract is None:
        return None
    commands = [command.name for command in shape.commands]
    contracts = {name: shape.contract for name in commands}
    doc = core.command_contract.union_schema(
        entry.name, entry.description, commands, contracts)
    if not doc["input_schema"]["properties"]["command"]["enum"]:
        return None
    return doc


def _subcommand_tools(script: Path, entry: RegistryEntry) -> dict[str, dict]:
    """One tool per subcommand of *entry*, or {} when it is not that shape.

    The shape is a dispatcher whose commands each carry their own contract and
    that has no CLI-wide one. Each tool's schema is its subcommand's parser, so
    nothing here names a flag. Errors skip the entry rather than raise, for the
    reason `_tool_schema` does.
    """
    if not entry.parser:
        return {}
    try:
        shape = core.cli_reference.load(entry.parser, entry.name, WORKBENCH_DIR)
        if shape.contract is not None or not any(c.contract for c in shape.commands):
            return {}
        import cli.mcp_tools
        tools = cli.mcp_tools.subcommand_tools(entry.name, shape, entry.bash_only)
    except Exception as exc:  # noqa: BLE001 - one bad parser must not drop every tool
        logger.error("Skipping %s: its subcommand tools could not be built: %s",
                     entry.name, exc)
        return {}
    for schema in tools.values():
        schema["_script"] = str(script)
    return tools


def _described(schema: dict, entry: RegistryEntry) -> dict:
    """The schema a client sees, described in the registry's words.

    The registry is where a tool's description is maintained and where the
    `when_to_use` and `usage` a caller actually needs are written, so it wins
    over whatever description the schema carries. Everything else in the
    schema — `input_schema`, `output_schema`, `ok_exit_codes` — passes through
    unchanged; only the one key is registry-driven.
    """
    if entry.parser and not entry.usage:
        entry = dataclasses.replace(entry, usage=_rendered_usage(entry))
    return {**schema, "description": entry.tool_description}


def _rendered_usage(entry: RegistryEntry) -> str:
    """The usage line an entry's `parser:` renders, as `tools.generated.md` shows it.

    The registry's `parser:` replaces a hand-written `usage`, so the
    description a client reads is rendered from the same parser the CLI parses
    with — a flag the CLI gains reaches the tool description with no second
    edit. Imported here rather than by `config.tool_registry`, which sits below
    the layers a parser can live in.
    """
    # ceiling: the discovery fingerprint does not hash the modules parsers live
    # in, so a flag added to a delegate reaches a running server's description
    # only at its next restart or registry change. Upgrade trigger: once an MCP
    # client relies on a tool description to choose flags mid-session, hash the
    # files the entry's parser imports into `discovery_fingerprint`.
    import core.cli_reference
    return core.cli_reference.usage_line(
        core.cli_reference.load(entry.parser, entry.name, WORKBENCH_DIR))


def candidate_tools(
    registry: dict[Path, RegistryEntry] | None = None,
) -> list[tuple[str, dict]]:
    """Every (name, schema) discovery produces, in registry order, duplicates kept.

    `discover_tools` keeps the first of a name; `bin/local/validate-registries`
    asks for the whole list so it can fail on a name two entries produce.
    A per-subcommand tool is described by its own parser and contract; a union
    tool is described in the registry's words.
    """
    if registry is None:
        registry = load_registry_entries(WORKBENCH_DIR)

    found: list[tuple[str, dict]] = []
    for script, entry in sorted(registry.items()):
        if not entry.offered:
            continue
        generated = _subcommand_tools(script, entry)
        if generated:
            found.extend(generated.items())
            continue
        schema = _tool_schema(script, entry)
        if schema is not None:
            found.append((schema["name"], _described(schema, entry)))
    return found


def discover_tools(registry: dict[Path, RegistryEntry] | None = None) -> dict[str, dict]:
    """Every offered tool, as {tool_name: schema_dict}.

    Read from the registry rather than found by scanning: an entry declares
    the tool, `visibility` decides whether a client sees it, and the schema
    comes from an import. Nothing is globbed, byte-grepped or spawned.

    *registry* defaults to the running checkout's entries. Passing it is how
    a test points discovery at a fixture without writing into the checkout;
    an empty one offers nothing, which is what an unregistered tree amounts
    to.

    A name two entries both answer to keeps the first and logs the other.
    `bin/local/validate-registries` is where a collision is meant to be
    caught — raising here would run in the watcher thread as well as at
    startup, so one ambiguity would either take the server down or stop
    re-discovery for the session.
    """
    tools: dict[str, dict] = {}
    for name, schema in candidate_tools(registry):
        if name in tools:
            logger.error(
                "Duplicate tool name %s: keeping %s, ignoring %s — which one a "
                "client reaches is decided by registry order, so rename one",
                name, tools[name]["_script"], schema["_script"])
            continue
        tools[name] = schema
        logger.info("Discovered tool: %s (%s)", name, schema["_script"])

    return tools


def _stamp(path: Path) -> tuple | None:
    """What a file would have to change for discovery to answer differently."""
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size, st.st_mode)


def discovery_fingerprint(root: Path | None = None) -> tuple:
    """A comparable value over every input ``discover_tools`` reads.

    Two inputs now, where a scan of nine directories used to be the whole of
    it: the registry files, which decide what is offered and how it is
    described, and the modules the schema is built from.

    Narrowing this was not an optimisation. The old fingerprint stamped every
    file in every scanned directory because the marker-grep that decided
    candidacy was too expensive to re-run on a poll — a proxy for the answer
    rather than the inputs to it. Reading the registry has no such cost, so
    the fingerprint can name exactly what discovery reads, which is what
    closes the case it used to miss: a schema that changed without any file
    in a `bin/` directory being touched.
    """
    base = WORKBENCH_DIR if root is None else Path(root)
    lib = base / "ai" / "lib" / "cli"
    watched = [*registry_files(base), lib / "schema.py", lib / "registry.py",
               lib / "mcp_tools.py"]
    # Parser modules decide which tools and subcommands are served (mcp_exclude).
    for entry in load_registry_entries(base).values():
        module = entry.parser.partition(":")[0] if entry.parser else ""
        if module:
            watched.append(base / "ai" / "lib" / Path(*module.split(".")).with_suffix(".py"))
    return tuple(sorted((str(path), _stamp(path)) for path in watched))


@dataclass(frozen=True)
class Discovery:
    """A tool set and the fingerprint of the tree it was read from."""

    tools: dict[str, dict]
    fingerprint: tuple


def discover_with_baseline() -> Discovery:
    """Scan for tools and stamp the tree they came from.

    The stamp is taken before the scan, not after. A baseline has to describe a
    tree no newer than the tool set it is the baseline for: taken afterwards, a
    tool that landed while discovery was running is already in the fingerprint,
    so no poll ever sees that file appear and the client goes without the tool
    for the life of the session — the process is spawned by the client, so
    nothing outside can restart it either. Taken first, the same tool costs one
    re-scan on the first poll and is then offered.
    """
    fingerprint = discovery_fingerprint()
    return Discovery(tools=discover_tools(), fingerprint=fingerprint)


def _why_gone(script: Path) -> str:
    """Why a tool that used to answer no longer does.

    Two answers now, where the probe used to supply a third. A tool was
    withdrawn because its script went away or because its registry entry
    stopped offering it — those are the only inputs left, so the reason can
    be stated rather than re-derived by running the thing.

    The probe's third answer was "it still exists and is still offered but
    has stopped answering correctly", which a registry read cannot produce:
    a schema that fails to build raises out of `discover_tools` rather than
    quietly dropping one tool. That is the better failure — it happens once,
    at the scan, instead of once per tool at the point somebody notices.
    """
    if not script.exists():
        return "its script is gone"
    return "its registry entry no longer offers it"


def _log_lost_tools(before: dict[str, dict], after: dict[str, dict]) -> None:
    """Say what happened to a tool that was working and now is not.

    At error level, and named: the rest of discovery warns about a script that
    never worked, which a reader can dismiss as a tool somebody is still
    writing. One that answered until this scan is a regression in something
    already in use, and the client is about to stop offering it.
    """
    for name in sorted(before.keys() - after.keys()):
        script = Path(before[name]["_script"])
        logger.error("Tool %s is no longer offered: %s", name, _why_gone(script))


async def watch_for_tool_changes(tools: dict[str, dict], notify, ready: asyncio.Event,
                                 fingerprint: tuple,
                                 interval: float = POLL_INTERVAL) -> None:
    """Keep *tools* current and call *notify* whenever the set changes.

    *tools* is mutated in place because the request handlers close over it —
    rebinding here would leave them reading the snapshot taken at startup,
    which is the whole of what this fixes. It is updated before *notify* runs,
    so a ``tools/list`` racing the notification still answers with the new set.

    *fingerprint* is the baseline *tools* was read against, and is passed in
    rather than stamped here: this coroutine starts whenever the loop first
    schedules it, which is after the handshake on a busy runner, and a baseline
    taken then already holds every change since startup. ``discover_with_baseline``
    is what pairs the two.

    *ready* is set by the first request the server answers. A notification sent
    before then would reach a client that has not finished initialising, and
    the tool list it asks for afterwards is current anyway.

    Discovery runs in a thread: it re-reads the registries and imports the
    schema, and the event loop owns the client's connection while it does.
    A tool that vanished is named from the registry entry it had — its script
    is gone, or the entry no longer offers it — not by re-spawning it.
    """
    while True:
        await asyncio.sleep(interval)
        try:
            fingerprint = await _poll_once(tools, notify, ready, fingerprint)
        except asyncio.CancelledError:
            raise
        except Exception:
            # One failed round costs one round. Letting it out instead kills the
            # task, and nobody is holding it — the client would go on showing
            # the list it had at startup for the rest of the session, with the
            # traceback surfacing only if the interpreter got around to it.
            logger.exception("Re-discovery failed, trying again in %ss", interval)


async def _poll_once(tools: dict[str, dict], notify, ready: asyncio.Event,
                     fingerprint: tuple) -> tuple:
    """One turn of the poll, returning the fingerprint to compare next time."""
    current = await asyncio.to_thread(discovery_fingerprint)
    if current == fingerprint:
        return current
    rediscovered = await asyncio.to_thread(discover_tools)
    if rediscovered == tools:
        logger.debug("Something under the scanned directories changed, the tools did not")
        return current
    await asyncio.to_thread(_log_lost_tools, dict(tools), rediscovered)
    tools.clear()
    tools.update(rediscovered)
    logger.info("Tools changed, now offering %d: %s", len(tools), ", ".join(sorted(tools)))
    await ready.wait()
    await notify()
    return current


# ── Argument Mapping ──────────────────────────────────────────────────────


def _args_to_cli(arguments: dict, input_schema: dict) -> list[str]:
    """Convert MCP tool arguments to CLI argv.

    Properties marked ``x-positional`` are emitted first as bare values, in
    the schema's property order. A positional whose value is None is skipped.
    Every other argument keeps the flag mapping: ``--key value``, or a bare
    ``--key`` for a true boolean. The schema, not the tool name, decides
    which keys are positional.
    """
    cli_args = []
    props = input_schema.get("properties", {})

    for key, prop in props.items():
        if not prop.get("x-positional"):
            continue
        value = arguments.get(key)
        if value is None:
            continue
        cli_args.append(str(value))

    for key, value in arguments.items():
        if value is None:
            continue
        if props.get(key, {}).get("x-positional"):
            continue
        flag = f"--{key.replace('_', '-')}"
        prop_type = props.get(key, {}).get("type", "string")
        is_bool = prop_type == "boolean" or isinstance(value, bool)

        if is_bool and value:
            cli_args.append(flag)
        elif not is_bool:
            cli_args.extend([flag, str(value)])

    return cli_args


def _tool_argv(schema: dict, arguments: dict) -> list[str]:
    """The command line a call to the tool described by *schema* runs.

    A per-subcommand tool carries the subcommand it stands for as
    ``_argv_prefix``, ahead of its flags; a union tool carries it as the
    ``command`` argument, which `_args_to_cli` emits as a positional.
    """
    return [schema["_script"], *schema.get("_argv_prefix", []),
            *_args_to_cli(arguments, schema.get("input_schema", {}))]


# ── JSON Extraction ───────────────────────────────────────────────────────


def _extract_json(text: str) -> tuple[str, object] | None:
    """Extract JSON from mixed output (dashboard on stderr bleeds into stdout).

    Returns the matching substring paired with its already-parsed value, so a
    caller that needs both is not left re-parsing what this function just
    validated.
    """
    text = text.strip()
    if not text:
        return None

    # Try the whole thing first
    if text.startswith("{") or text.startswith("["):
        try:
            return text, json.loads(text)
        except json.JSONDecodeError:
            pass

    # Find the first line starting with { or [ that begins valid JSON
    lines = text.split("\n")
    candidates = [i for i, line in enumerate(lines) if line.strip()[:1] in ("{", "[")]
    for i in candidates:
        remainder = "\n".join(lines[i:])
        try:
            return remainder, json.loads(remainder)
        except json.JSONDecodeError:
            continue

    return None


def _first_chars(text: str) -> str:
    """The head of *text*, for quoting a tool's output back inside an error."""
    if not text:
        return "(no output)"
    if len(text) <= ERROR_EXCERPT_CHARS:
        return text
    return text[:ERROR_EXCERPT_CHARS] + "…"


@dataclass(frozen=True)
class _ToolAnswer:
    """A script run, interpreted for the MCP client."""

    text: str
    is_error: bool
    structured: dict | None = None


def _ok_codes(schema: dict, arguments: dict) -> set[int]:
    """Exit codes this call treats as an answer, not a tool error.

    One schema with a ``command`` argument; each subcommand's codes live in
    ``input_schema["x-contracts"]``. A CLI-wide contract is stored under
    every subcommand name, so the same lookup works for those tools. A
    schema without that extension keeps the top-level ``ok_exit_codes``
    union.
    """
    contracts = (schema.get("input_schema") or {}).get("x-contracts") or {}
    sub = arguments.get("command")
    contract = contracts.get(sub) if isinstance(sub, str) else None
    listed = (contract.get("ok_exit_codes") if contract is not None
              else schema.get("ok_exit_codes")) or []
    return {0} | set(listed)


def _joined_streams(result: core.proc.CmdResult) -> str:
    parts = [result.stdout.strip(), result.stderr.strip()]
    return "\n".join(p for p in parts if p)


def _answer_tool_call(
    name: str, schema: dict, arguments: dict, result: core.proc.CmdResult,
) -> _ToolAnswer:
    """Map a script's streams and exit onto MCP content.

    The TIMEOUT check sits ahead of ok_exit_codes, so a schema listing 124
    among its own codes cannot turn an expired budget into a success.
    """
    if result.returncode == core.proc.TIMEOUT_RETURNCODE:
        return _ToolAnswer(
            text=f"Tool execution timed out ({TOOL_CALL_BUDGET}s)",
            is_error=True,
        )

    if result.returncode not in _ok_codes(schema, arguments):
        error_text = result.stderr.strip() or f"Exit code {result.returncode}"
        return _ToolAnswer(text=error_text, is_error=True)

    if result.returncode != 0 and schema.get("output_schema") is None:
        return _ToolAnswer(
            text=_joined_streams(result) or "(no output)", is_error=False)

    extracted = _extract_json(result.stdout)
    json_output, parsed = extracted if extracted else (None, None)

    if schema.get("output_schema") is not None:
        # A client validates the answer against the schema tools/list
        # advertised and raises before the caller sees any of it, so a tool
        # that declares one has to answer with structured content or with
        # an error that names itself.
        if not isinstance(parsed, dict):
            excerpt = _first_chars(
                result.stdout.strip() or result.stderr.strip())
            return _ToolAnswer(
                text=(f"{name} declares an output schema but printed no JSON "
                      f"object: {excerpt}"),
                is_error=True,
            )
        return _ToolAnswer(
            text=json_output, is_error=False, structured=parsed)

    if json_output:
        return _ToolAnswer(text=json_output, is_error=False)

    output = result.stdout.strip() or result.stderr.strip()
    return _ToolAnswer(text=output or "(no output)", is_error=False)


# ── MCP Server ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class RunningServer:
    """The server, the tool set its handlers read, and its first-request signal.

    ``tools`` is the live dict, not a copy — the handlers close over it and
    ``watch_for_tool_changes`` writes into it. ``ready`` is what tells the
    watcher a client is listening, and ``fingerprint`` is the baseline it
    compares against, stamped with the scan that filled ``tools``.
    """

    server: Any
    tools: dict[str, dict]
    ready: asyncio.Event
    fingerprint: tuple


def create_server() -> RunningServer:
    """Create the MCP server and discover tools. Requires the ``mcp`` package."""
    from mcp.server.lowlevel import Server
    from mcp.types import (
        CallToolRequestParams,
        CallToolResult,
        ListToolsResult,
        PaginatedRequestParams,
        TextContent,
        Tool,
    )

    discovered = discover_with_baseline()
    tools = discovered.tools
    server = Server("otto-workbench")
    ready = asyncio.Event()

    # Both handlers take (ctx, params): the SDK calls them with the request
    # context first, and a handler that omits it raises TypeError inside the
    # runner, which reaches the client as an internal error with no tools and
    # no call ever succeeding.
    async def handle_list_tools(ctx, params):
        ready.set()
        tool_list = []
        for name, schema in tools.items():
            tool_list.append(Tool(
                name=name,
                description=schema.get("description", ""),
                inputSchema=schema.get("input_schema", {"type": "object", "properties": {}}),
                outputSchema=schema.get("output_schema"),
            ))
        return ListToolsResult(tools=tool_list)

    async def handle_call_tool(ctx, params):
        ready.set()
        name = params.name
        arguments = params.arguments or {}

        if name not in tools:
            return CallToolResult(
                content=[TextContent(type="text", text=f"Unknown tool: {name}")],
                isError=True,
            )

        schema = tools[name]

        result = await asyncio.to_thread(
            _run_script, _tool_argv(schema, arguments), TOOL_CALL_BUDGET,
        )
        answer = _answer_tool_call(name, schema, arguments, result)
        extra = {}
        if answer.is_error:
            extra["isError"] = True
        if answer.structured is not None:
            extra["structuredContent"] = answer.structured
        return CallToolResult(
            content=[TextContent(type="text", text=answer.text)],
            **extra,
        )

    server.add_request_handler("tools/list", PaginatedRequestParams, handle_list_tools)
    server.add_request_handler("tools/call", CallToolRequestParams, handle_call_tool)

    return RunningServer(server=server, tools=tools, ready=ready,
                         fingerprint=discovered.fingerprint)


# ── Entry Point ───────────────────────────────────────────────────────────


def tool_list_changed_frame():
    """The ``notifications/tools/list_changed`` frame, ready to write.

    ceiling: built here and written straight to the transport, because the
    lowlevel ``Server`` keeps its ``ServerSession`` to itself — ``run()``
    returns nothing and the per-request context the SDK hands a handler is
    closed the moment that request finishes, so there is no session to ask.
    Upgrade to ``session.send_tool_list_changed()`` if the SDK ever exposes the
    session behind a connection.
    """
    from mcp.shared.message import SessionMessage
    from mcp.types import JSONRPCNotification

    return SessionMessage(message=JSONRPCNotification(
        jsonrpc="2.0", method="notifications/tools/list_changed"))


async def main():
    import anyio
    from mcp.server.stdio import stdio_server
    from mcp.types import ServerCapabilities, ToolsCapability

    running = create_server()
    logger.info("Starting otto-workbench MCP server with %d tools", len(running.tools))

    init_options = running.server.create_initialization_options(
        notification_options=None,
        experimental_capabilities=None,
    )
    if init_options.capabilities is None:
        init_options.capabilities = ServerCapabilities()
    # listChanged is a promise, not a description: a client that never sees it
    # has no reason to re-list, so the notification the watcher sends lands on
    # something that ignores it.
    init_options.capabilities.tools = ToolsCapability(listChanged=True)

    async with stdio_server() as (read_stream, write_stream):

        async def notify():
            # The serve loop closes the write stream when the client leaves,
            # and the watcher is cancelled a moment later — a notification
            # already in flight when that happens is not worth a traceback.
            try:
                await write_stream.send(tool_list_changed_frame())
            except (anyio.BrokenResourceError, anyio.ClosedResourceError) as exc:
                logger.debug("Could not announce the tool change: %s", exc)

        watcher = asyncio.create_task(
            watch_for_tool_changes(running.tools, notify, running.ready,
                                   running.fingerprint))
        try:
            await running.server.run(read_stream, write_stream, init_options)
        finally:
            watcher.cancel()
            # Awaited so the cancellation is retrieved rather than left for the
            # interpreter to complain about at exit, and so a poll already
            # inside a thread finishes before stdio goes away under it.
            with contextlib.suppress(asyncio.CancelledError):
                await watcher


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    asyncio.run(main())
