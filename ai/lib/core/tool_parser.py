"""ToolParser — drop-in argparse replacement with self-description.

Two hidden flags let one script read another's argparse parser rather than keep
a mirror of it. Both are answered here, and any script built on ``ToolParser``
supports both for free.

``--tool-schema`` emits a JSON document describing the tool's name, description,
input schema (derived from argparse actions), and output schema (explicitly
annotated). ``build_schema`` is the same document without the flag, which is
how a caller that already holds the parser asks — ``cli.schema`` reads it to
answer for a ``pr`` subcommand.

The flag is no longer how tools are *discovered*. MCP reads the registry and
imports the schema (see ``ai/claude/mcps/server.py``); it used to glob nine
``bin`` directories, byte-grep each executable for a marker, and spawn every
match. What the flag remains is the contract a skill's ``output_schema``
cites and the string a reader runs to see it — ``pr ci --tool-schema``.
``bin/local/validate-skills`` holds a skill to it: the tool it names must
publish a schema, or the skill cites a contract nothing answers for.

The output schema is generated from the tool's dataclass by ``schema_gen``,
which describes what ``serde`` will accept for each field rather than deciding
that for itself.

Argparse introspection that reaches past the public API is collected here —
``value_taking_options`` and ``subparsers`` — so a caller never has to.

``value_taking_options`` answers which of a parser's options consume a
following value. ``pr`` reads it off a delegate's parser before deciding
whether a bare token is the command's target or some other flag's argument;
without it, ``pr comments --reply 3777767789`` reads the reply ID as a PR
number and swallows it. It was once a ``--value-flags`` flag each delegate
answered in a subprocess, because the delegate's parser lived in another
process — at 85-152 ms a call, with three degradation paths for a child that
might be missing, hang, or exit non-zero. ``pr`` now imports the parser and
asks it directly, and a delegate that will not import is left to raise: it
cannot run either, so degrading would misclassify the target and then fail
dispatch anyway. ``--tool-schema`` is unaffected — it shares this module with
that protocol and nothing else.

One constraint comes with a flat list of option strings: every *option* the
parser declares must consume exactly one value. It cannot express ``nargs='?'``,
``'+'``, ``'*'``, or an int above 1, so the function refuses to answer rather
than report a wrong arity. Positionals are unconstrained (``review``
declares ``args`` with ``nargs='*'``).

``enum_arg`` is here for the same reason from the other side: it is the argparse
``type`` every enum-valued option in the workbench is declared with, so the
message a bad value gets is written once rather than per parser.
"""

# doc-group: platform

from __future__ import annotations

import dataclasses
import json
import sys
from argparse import SUPPRESS, Action, ArgumentParser, ArgumentTypeError, _SubParsersAction
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from typing import TypeVar

from core.exit_codes import ExitCode

_EnumT = TypeVar("_EnumT", bound=StrEnum)


# Args that are injected by the pr dispatcher / context system, not user-facing.
_CONTEXT_ARGS = frozenset({"repo_dir", "branch", "pr"})

# Args managed by the framework, not the tool.
# "debug" is registered by add_trail_args() in the pr dispatcher, not by ToolParser.
_FRAMEWORK_ARGS = frozenset({"help", "tool_schema", "debug"})

# The nargs values that mean "this option consumes exactly one token", which is
# the only arity a flat list of option strings can express.  argparse spells
# the default two ways: None (plain store) and a literal 1.
_SINGLE_VALUE_NARGS = (None, 1)


class ToolParser(ArgumentParser):
    """ArgumentParser subclass that supports --tool-schema introspection.

    Usage::

        parser = ToolParser(
            prog="pr-rebase",
            description="Rebase branch onto origin/main",
            output_schema=RebaseSummary,  # dataclass or dict
        )
        parser.add_argument("--fix", action="store_true", help="Auto-resolve conflicts")
        args = parser.parse_args()
    """

    def __init__(self, *posargs, output_schema=None, ok_exit_codes=None, **kwargs):
        super().__init__(*posargs, **kwargs)
        self._output_schema = output_schema
        self._ok_exit_codes = ok_exit_codes or []
        self.add_argument("--tool-schema", action="store_true", help=SUPPRESS)

    def add_argument(self, *args, tool: bool = True, **kwargs):
        """`ArgumentParser.add_argument`, plus the ``tool`` opt-out.

        ``tool=False`` keeps the option out of the input schema (``--tool-schema``
        and every MCP tool built from it) and leaves it in ``--help`` and in
        parsing. It is the opt-out, not an opt-in, so a flag added to a parser
        reaches the tool surface with no second edit; the flags to hide are the
        operator's knobs (``--max-cost``, ``--model``), which an agent calling a
        tool should not set for itself.

        Only a parser-level call can carry it: an argparse group's own
        ``add_argument`` is argparse's and rejects the keyword.
        """
        action = super().add_argument(*args, **kwargs)
        if not tool:
            action.tool_hidden = True
        return action

    def parse_args(self, args=None, namespace=None):
        if args is None:
            args = sys.argv[1:]

        if "--tool-schema" in args:
            json.dump(self.build_schema(), sys.stdout, indent=2)
            sys.stdout.write("\n")
            sys.exit(0)

        return super().parse_args(args, namespace)

    def build_schema(self) -> dict:
        """This parser's tool-schema document.

        Public because the flag is not the only way to ask any more:
        `cli.schema.subcommand_schema` imports the delegate's parser and
        reads it in-process, which is how `pr ci` reports the `CIDomain`
        contract that `pr --tool-schema` cannot carry for all nine at once.
        """
        schema: dict = {
            "name": self.prog or "",
            "description": self.description or "",
            "input_schema": self._build_input_schema(),
        }
        if self._output_schema is not None:
            schema["output_schema"] = self._resolve_output_schema()
        if self._ok_exit_codes:
            schema["ok_exit_codes"] = self._ok_exit_codes
        return schema

    def _build_input_schema(self) -> dict:
        return input_schema(self)

    def _resolve_output_schema(self) -> dict:
        if isinstance(self._output_schema, dict):
            return self._output_schema

        if dataclasses.is_dataclass(self._output_schema):
            from core.schema_gen import dataclass_to_schema
            return dataclass_to_schema(self._output_schema)

        raise TypeError(
            f"output_schema must be a dict or dataclass, got {type(self._output_schema)}"
        )


def _schema_actions(parser: ArgumentParser) -> list[Action]:
    """The actions of *parser* a tool schema describes, in declaration order."""
    return [
        action for action in parser._actions
        if action.dest not in _FRAMEWORK_ARGS
        and action.help is not SUPPRESS
        and not getattr(action, "tool_hidden", False)
        and not isinstance(action, _SubParsersAction)
    ]


def flag_key(action: Action) -> str:
    """The key an MCP argument carries for *action*: the flag as spelled, with ``_``.

    The server turns a key back into ``--key`` by swapping ``_`` for ``-``, so
    the key has to come from the option string. ``dest`` cannot be that:
    ``--force-landed`` stores into ``force`` and ``--as`` into ``settle_as``,
    and a tool argument named for the dest would run a flag that does not
    exist. A positional has no flag, so its dest is its key.
    """
    if not action.option_strings:
        return action.dest
    longs = [s for s in action.option_strings if s.startswith("--")]
    return (longs[0] if longs else action.option_strings[0]).lstrip("-").replace("-", "_")


def input_schema(parser: ArgumentParser, *, by_flag: bool = False) -> dict:
    """The JSON-schema ``input_schema`` of *parser*'s tool-visible options.

    Keyed by ``dest`` by default, which is what ``--tool-schema`` has always
    printed. ``by_flag`` keys by `flag_key` instead and marks positionals
    ``x-positional``, which is the form the MCP server can turn back into argv.
    """
    properties = {}
    required = []
    for action in _schema_actions(parser):
        prop = _action_to_property(action)
        if prop is None:
            continue
        name = flag_key(action) if by_flag else action.dest
        is_context = action.dest in _CONTEXT_ARGS
        prop_entry = prop.copy()
        if is_context:
            prop_entry["x-context"] = True
        if by_flag and not action.option_strings:
            prop_entry["x-positional"] = True
        properties[name] = prop_entry
        if action.required and not is_context:
            required.append(name)
    schema: dict = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


def enum_arg(enum_cls: type[_EnumT]) -> Callable[[str], _EnumT]:
    """An argparse ``type`` that converts to ``enum_cls`` by value.

    Passing the enum class directly as ``type=`` drops the valid-value list from
    the error message, because a failed conversion never reaches argparse's own
    ``choices`` check — so the message is reproduced here.
    """
    def parse(value: str) -> _EnumT:
        try:
            return enum_cls(value)
        except ValueError:
            choices = ", ".join(repr(str(m)) for m in enum_cls)
            raise ArgumentTypeError(
                f"invalid choice: {value!r} (choose from {choices})"
            ) from None

    return parse


# argparse's own usage-error status, which an unreadable file argument shares.
EXIT_USAGE = ExitCode.USAGE


def read_file_arg(flag: str, path: str) -> str | None:
    """The text of the file a ``flag PATH`` option names, or None when unreadable.

    An unreadable file is a usage error like any other bad argument, so the
    refusal is printed here as ``✗ <flag> <path>: <reason>`` and the caller
    exits :data:`EXIT_USAGE`. Read after parsing rather than as an argparse
    ``type``, so `--help` and `--tool-schema` never touch the filesystem.
    """
    try:
        return Path(path).read_text()
    except (OSError, UnicodeDecodeError) as exc:
        reason = getattr(exc, "strerror", None) or str(exc)
        print(f"✗ {flag} {path}: {reason}", file=sys.stderr, flush=True)
        return None


def value_taking_options(parser: ArgumentParser) -> list[str]:
    """Every option string of *parser* that consumes a following value.

    Aliases are listed individually — ``--repo-dir`` and ``--worktree`` are
    two answers to the same question, and a caller matching raw argv tokens
    needs both.  Store-true/count/help actions declare ``nargs=0`` and are
    excluded; everything else (``store``, ``append``, typed options) takes one.

    The answer is a flat set of option strings, so it can only say "this option
    eats the next token" — it has no way to say how many.  An option declared
    ``nargs='?'``, ``'+'``, ``'*'``, ``REMAINDER`` or an int above 1 therefore
    raises ``ValueError`` instead of being reported as single-valued, which
    would make the caller skip the wrong number of tokens and silently
    misclassify the one after them.  Positionals are exempt because they never
    appear in the answer — ``review`` declares ``args`` with ``nargs='*'``.
    """
    options = set()
    for action in parser._actions:
        if not action.option_strings or action.nargs == 0:
            continue
        if action.nargs not in _SINGLE_VALUE_NARGS:
            raise ValueError(
                f"{'/'.join(action.option_strings)} declares nargs={action.nargs!r}, "
                "but a flat list of option strings can only describe options that "
                "consume exactly one value (nargs=None or 1). Callers skip a fixed "
                "one token after such an option, so answering for this one would "
                "misclassify the next. Give the option a single value, or teach both "
                "this function and positional_index in cli.dispatch to carry a count."
            )
        options.update(action.option_strings)
    return sorted(options)


def subparsers(parser: ArgumentParser) -> dict[str, ArgumentParser]:
    """Every subcommand of *parser*, keyed by the name it is invoked as.

    A dispatcher that wants to introspect what one of its subcommands declares
    (``ai/bin/pr`` asking whether a command takes a value-consuming
    option) needs the subparser that declares it, and ``add_subparsers`` hands
    that back only at construction time.  Reading it off the built parser
    instead means the answer cannot drift from the parser that is actually
    parsing argv, and spares every caller a bespoke return type.

    Aliases appear under each name they answer to, because that is how argparse
    stores them and a caller matching a raw argv token needs all of them.
    Returns empty for a parser with no subcommands.

    ``_SubParsersAction`` is private, as is the ``_actions`` list this walks —
    the same list ``value_taking_options`` above reads.  Both are stable across
    every Python argparse has shipped with, and keeping the two reads in one
    module is why this lives here rather than at its call site.
    """
    for action in parser._actions:
        if isinstance(action, _SubParsersAction):
            return dict(action.choices)
    return {}


def _action_to_property(action) -> dict | None:
    """Convert an argparse action to a JSON Schema property."""
    # Skip positional args that are just subcommand names
    if not action.option_strings:
        if action.dest == "args":
            return None
        return {"type": "string", "description": action.help or ""}

    if action.const is True and action.default is False:
        prop: dict = {"type": "boolean", "default": False}
    elif action.const is False and action.default is True:
        prop = {"type": "boolean", "default": True}
    elif action.type is int:
        prop = {"type": "integer"}
        if action.default is not None:
            prop["default"] = action.default
    elif action.type is float:
        prop = {"type": "number"}
        if action.default is not None:
            prop["default"] = action.default
    elif action.choices:
        prop = {"type": "string", "enum": list(action.choices)}
        if action.default is not None:
            prop["default"] = action.default
    else:
        prop = {"type": "string"}
        if action.default is not None:
            prop["default"] = action.default

    if action.help and action.help != SUPPRESS:
        prop["description"] = action.help

    return prop
