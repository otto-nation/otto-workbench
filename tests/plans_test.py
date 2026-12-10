"""Tests for the `plans` dispatcher (ai/lib/cli/plans.py + ai/bin/plans)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
BIN = REPO_ROOT / "ai" / "bin" / "plans"

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.plans  # noqa: E402
import config.workbench_config  # noqa: E402
import core.cli_reference  # noqa: E402

NAMES = ["list", "set", "init", "archive", "sync", "check"]


def run(*argv: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(BIN), *argv], input=stdin, capture_output=True, text=True, check=False)


def test_the_table_names_the_six_commands_in_order():
    assert [c.name for c in cli.plans.COMMANDS] == NAMES


def test_no_command_prints_the_commands_and_exits_2():
    done = run()
    assert done.returncode == 2
    assert all(f"  {name}" in done.stderr for name in NAMES)
    assert done.stdout == ""


def test_an_unknown_command_exits_2_and_names_it_and_the_real_ones():
    done = run("workspace-doc-set")
    assert done.returncode == 2
    assert "unknown command 'workspace-doc-set'" in done.stderr
    assert all(f"  {name}" in done.stderr for name in NAMES)


def test_help_lists_exactly_the_tables_commands_on_stdout_and_exits_0():
    done = run("-h")
    assert (done.returncode, done.stderr) == (0, "")
    listed = [line.split()[0] for line in done.stdout.split("commands:\n")[1].split("\n\n")[0].splitlines()]
    assert listed == NAMES


@pytest.mark.parametrize("name", NAMES)
def test_each_command_is_reached_and_prints_its_own_help_under_its_own_prog(name):
    done = run(name, "--help")
    assert done.returncode == 0
    assert done.stdout.startswith(f"usage: plans {name} ")


def test_version_names_plans():
    done = run("-V")
    assert done.returncode == 0
    assert done.stdout.startswith("plans ")


def test_a_command_receives_the_rest_of_the_arguments_and_its_own_exit_code():
    ok = run("check", "--workspace", "/repo/workspace", "--path", "/repo/workspace/plans/2026-01-01-x.md",
             stdin="---\nstatus: draft\nbranch: n/a\n---\n\n# T\n")
    refused = run("check", "--workspace", "/repo/workspace", "--path", "/repo/workspace/plans/2026-01-01-x.md",
                  stdin="# no frontmatter\n")
    assert (ok.returncode, ok.stderr) == (0, "")
    assert refused.returncode == 4
    assert "frontmatter:" in refused.stderr


def test_check_does_not_import_the_other_commands():
    code = (
        "import sys; sys.path.insert(0, %r)\n"
        "import cli.plans\n"
        "cli.plans.main(['check', '--workspace', '/w', '--path', '/elsewhere/x.md'])\n"
        "loaded = sorted(n for n in sys.modules if n.startswith('cli.plans_') and n != 'cli.plans_check')\n"
        "print(','.join(loaded))\n"
    ) % str(LIB_DIR)
    done = subprocess.run([sys.executable, "-c", code], input="", capture_output=True, text=True, check=False)
    assert done.stdout.strip() == "", done.stderr


def test_the_shape_has_all_six_commands_with_their_own_parsers():
    shape = core.cli_reference.load("cli.plans:reference_shape", "plans", REPO_ROOT)
    assert [c.name for c in shape.commands] == NAMES
    assert shape.contract is None
    usage = core.cli_reference.usage_line(shape)
    assert "plans set" in usage and "--branch" in usage


def test_a_flag_added_to_a_commands_parser_reaches_the_usage_line_with_no_edit_here(monkeypatch):
    import cli.plans_set

    real = cli.plans_set.build_parser

    def with_extra():
        parser = real()
        parser.add_argument("--only-in-this-test", help="x")
        return parser

    monkeypatch.setattr(cli.plans_set, "build_parser", with_extra)
    assert "--only-in-this-test" in core.cli_reference.usage_line(cli.plans.reference_shape())


def test_the_registry_entry_grants_list_set_and_sync_and_nothing_else():
    tools = config.workbench_config.read_yaml(REPO_ROOT / "ai" / "registry.yml")["tools"]
    (entry,) = [t for t in tools if t["name"] == "plans"]
    assert entry["permission"] == ["Bash(plans list:*)", "Bash(plans set:*)", "Bash(plans sync:*)"]
    assert entry["parser"] == "cli.plans:reference_shape"
