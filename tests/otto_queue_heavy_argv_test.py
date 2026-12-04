"""Tests for otto_queue.heavy_argv: the shared heavy-command matcher."""

import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from otto_queue.heavy_argv import heavy_name  # noqa: E402

MATCHES = (
    (["golangci-lint", "run", "./..."], "golangci-lint"),
    (["/usr/local/bin/golangci-lint-v2", "run"], "golangci-lint"),
    (["go", "test", "./..."], "go test"),
    (["go", "-C", "svc", "test", "./..."], "go test"),
    (["tasks", "lint", "go"], "tasks lint"),
    (["python3", "-m", "tasks", "prepush"], "tasks prepush"),
    (["python3.12", "-u", "-m", "tasks", "check"], "tasks check"),
    (["mise", "run", "-c", "precommit"], "mise run precommit"),
    (["mise", "run", "check"], "mise run check"),
)

EXCLUDES = (
    ["gh", "pr", "view"],
    ["gopls"],
    ["go", "build", "./..."],
    ["go", "vet", "./..."],
    ["go", "version"],
    ["tasks", "build"],
    ["tasks", "--help"],
    ["mise", "tasks", "ls"],
)

_HEAVY_COMPUTE = {
    "golangci-lint": ["golangci-lint", "run"],
    "go": ["go", "test"],
    "tasks": ["tasks", "lint"],
}


def _heavy_commands() -> list[str]:
    text = (REPO_ROOT / "lib" / "heavy_commands.sh").read_text()
    match = re.search(r"^HEAVY_COMMANDS=\((.*)\)\s*$", text, re.M)
    assert match is not None, "HEAVY_COMMANDS array missing from lib/heavy_commands.sh"
    return match.group(1).split()


@pytest.mark.parametrize("argv,name", MATCHES)
def test_heavy_name_matches_compute_invocations(argv, name):
    assert heavy_name(argv) == name


@pytest.mark.parametrize("argv", EXCLUDES)
def test_heavy_name_excludes_non_compute(argv):
    assert heavy_name(argv) is None


def test_heavy_name_recognises_every_heavy_command_except_gh():
    for name in _heavy_commands():
        if name == "gh":
            assert heavy_name(["gh", "pr", "view"]) is None
            continue
        argv = _HEAVY_COMPUTE[name]
        assert heavy_name(argv) is not None, name
