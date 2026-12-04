"""Locate a repository's architecture.md or compute its write path.

An ``architecture.md`` lives in one of two places, chosen by the user on first
run: committed in the working tree (``<worktree>/.agents/architecture.md``) or
private at the bare-repo container (``<container>/architecture.md``).

```
resolve-architecture [DIR]
resolve-architecture --target committed|private [DIR]
resolve-architecture --json [DIR]
```

Exit codes:
  0  resolved; path (or JSON with ``--json``) is on stdout
  1  DIR is not a directory, or the requested ``--target`` mode is unavailable
     (for example ``--target private`` in an ordinary clone with no container)
  2  no existing ``architecture.md`` found (default discovery mode), or usage
     error
"""

# doc-group: cli

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import core.project_context
import core.version
from core.exit_codes import ExitCode
from core.project_context import ArchitectureMode

SCRIPT = "resolve-architecture"

# CLI contract names; the numbers are ExitCode's. EXIT_UNAVAILABLE is 1
# (FAILURE), not ExitCode.UNAVAILABLE (69). EXIT_NOT_FOUND is 2 (USAGE),
# matching argparse and the documented not-found exit.
EXIT_FOUND = ExitCode.OK
EXIT_UNAVAILABLE = ExitCode.FAILURE
EXIT_NOT_FOUND = ExitCode.USAGE


def build_parser() -> argparse.ArgumentParser:
    """The resolve-architecture parser, for `main` and prose-ref validation."""
    parser = argparse.ArgumentParser(
        prog=SCRIPT,
        description=(
            "Locate a repository's architecture.md (committed .agents/architecture.md "
            "or private <container>/architecture.md), or print the target write path "
            "for a chosen mode."
        ),
    )
    parser.add_argument(
        "-V", "--version", action="store_true", help="print version and exit",
    )
    parser.add_argument(
        "--target",
        choices=(ArchitectureMode.COMMITTED.value, ArchitectureMode.PRIVATE.value),
        help="print the write path for this mode instead of searching for an existing file",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit structured JSON on stdout",
    )
    parser.add_argument(
        "directory",
        nargs="?",
        default=".",
        help="directory inside the repository (default: current directory)",
    )
    return parser


def _run_target(start: Path, target_mode: str, as_json: bool) -> int:
    mode = ArchitectureMode(target_mode)
    result = core.project_context.architecture_target(start, mode)
    if as_json:
        print(json.dumps({
            "ok": result.ok,
            "mode": result.mode.value,
            "path": str(result.path) if result.path is not None else None,
            "error": result.error,
        }))
        return EXIT_FOUND if result.ok else EXIT_UNAVAILABLE
    if not result.ok:
        print(f"{SCRIPT}: {result.error}", file=sys.stderr)
        return EXIT_UNAVAILABLE
    print(result.path)
    return EXIT_FOUND


def _run_discover(start: Path, as_json: bool) -> int:
    ctx = core.project_context.resolve_architecture(start)
    if as_json:
        print(json.dumps({
            "found": ctx.found,
            "mode": ctx.mode.value,
            "path": str(ctx.path) if ctx.path is not None else None,
            "label": ctx.label,
            "conflict": ctx.conflict,
            "others": [str(p) for p in ctx.others],
            "worktree": str(ctx.worktree) if ctx.worktree is not None else None,
            "container": str(ctx.container) if ctx.container is not None else None,
        }))
        return EXIT_FOUND if ctx.found else EXIT_NOT_FOUND

    if not ctx.found:
        print(f"{SCRIPT}: no architecture.md found for {start}", file=sys.stderr)
        return EXIT_NOT_FOUND

    if ctx.conflict:
        other = ", ".join(str(p) for p in ctx.others)
        print(
            f"{SCRIPT}: both {ctx.path} and {other} exist — using {ctx.path}",
            file=sys.stderr,
        )
    print(ctx.path)
    return EXIT_FOUND


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.version:
        print(core.version.version_string(SCRIPT))
        return EXIT_FOUND

    start = Path(args.directory)
    if not start.is_dir():
        print(f"{SCRIPT}: not a directory: {start}", file=sys.stderr)
        return EXIT_UNAVAILABLE

    if args.target is not None:
        return _run_target(start, args.target, args.json)
    return _run_discover(start, args.json)
