"""Classify an argv as one of the workbench's heavy compute commands.

Pure: no I/O. Shared by `otto_queue.hogs` and the Task 7 bash-guard matcher.
`gh` is in `lib/heavy_commands.sh` but is not compute, so it never matches.
"""

# doc-group: queue

from __future__ import annotations

import os
import re
from collections.abc import Sequence

_GO_HEAVY = frozenset({"test"})
_TASKS_HEAVY = frozenset({"lint", "test", "prepush", "check"})
_MISE_RUN_HEAVY = frozenset({"check", "precommit", "prepush", "lint", "test"})

_PYTHON_NAME = re.compile(r"^python[0-9.]*$")
_PYTHON_VALUE_FLAGS = frozenset({"-X", "-W"})
_MISE_BOOL = frozenset({
    "-c", "-q", "-v", "-f", "-y", "--force", "--quiet", "--verbose", "--yes",
})
_MISE_VALUE = frozenset({"-j", "-C", "--cd", "--jobs", "--config"})


def _basename(arg: str) -> str:
    return os.path.basename(arg)


def _skip_flag(argv: Sequence[str], i: int, *, value_flags: frozenset[str]) -> int | None:
    """Next index after a flag at *i*, or None if *argv[i]* is not a flag."""
    tok = argv[i]
    if not tok.startswith("-"):
        return None
    if tok in value_flags:
        return i + 2 if i + 1 < len(argv) else len(argv)
    if tok.startswith("--") and "=" in tok:
        return i + 1
    return i + 1


def _golangci(name: str) -> str | None:
    if name == "golangci-lint" or name.startswith("golangci-lint-"):
        return "golangci-lint"
    return None


def _go(argv: Sequence[str]) -> str | None:
    i = 1
    while i < len(argv):
        if argv[i] == "-C" and i + 1 < len(argv):
            i += 2
            continue
        return f"go {argv[i]}" if argv[i] in _GO_HEAVY else None
    return None


def _tasks_sub(argv: Sequence[str], start: int) -> str | None:
    i = start
    while i < len(argv):
        skipped = _skip_flag(argv, i, value_flags=frozenset())
        if skipped is not None:
            i = skipped
            continue
        return f"tasks {argv[i]}" if argv[i] in _TASKS_HEAVY else None
    return None


def _python_m_tasks(argv: Sequence[str], i: int) -> str | None:
    if i + 1 < len(argv) and argv[i + 1] == "tasks":
        return _tasks_sub(argv, i + 2)
    return None


def _python_tasks(argv: Sequence[str]) -> str | None:
    i = 1
    while i < len(argv):
        if argv[i] == "-m":
            return _python_m_tasks(argv, i)
        skipped = _skip_flag(argv, i, value_flags=_PYTHON_VALUE_FLAGS)
        if skipped is None:
            return None
        i = skipped
    return None


def _mise_run(argv: Sequence[str]) -> str | None:
    i = 1
    while i < len(argv):
        skipped = _skip_flag(argv, i, value_flags=_MISE_VALUE)
        if skipped is not None:
            i = skipped
            continue
        if argv[i] != "run":
            return None
        i += 1
        break
    else:
        return None
    while i < len(argv):
        tok = argv[i]
        if tok in _MISE_BOOL:
            i += 1
            continue
        skipped = _skip_flag(argv, i, value_flags=_MISE_VALUE)
        if skipped is not None:
            i = skipped
            continue
        return f"mise run {tok}" if tok in _MISE_RUN_HEAVY else None
    return None


def heavy_name(argv: Sequence[str]) -> str | None:
    """The heavy compute name for *argv*, or None if it is not a hog."""
    if not argv:
        return None
    name = _basename(argv[0])
    if found := _golangci(name):
        return found
    if name == "go":
        return _go(argv)
    if name == "tasks":
        return _tasks_sub(argv, 1)
    if _PYTHON_NAME.match(name):
        return _python_tasks(argv)
    if name == "mise":
        return _mise_run(argv)
    return None
