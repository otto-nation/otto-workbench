"""workbench-slack: the dispatcher that picks a command, and its shim."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "ai" / "lib"))

import cli.workbench_slack  # noqa: E402

SHIM = REPO_ROOT / "ai" / "bin" / "workbench-slack"


def test_no_command_prints_usage_and_exits_2(capsys):
    assert int(cli.workbench_slack.main([])) == 2
    assert "usage: workbench-slack" in capsys.readouterr().err


def test_an_unknown_command_names_it_and_exits_2(capsys):
    assert int(cli.workbench_slack.main(["nope"])) == 2
    assert "unknown command 'nope'" in capsys.readouterr().err


def test_help_lists_each_command_and_exits_0(capsys):
    assert int(cli.workbench_slack.main(["--help"])) == 0
    out = capsys.readouterr().out
    assert "usage: workbench-slack" in out
    assert "post " in out
    assert "standup " in out


def test_a_command_gets_the_arguments_after_its_name(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.workbench_slack.main(["post", "--help"])
    assert excinfo.value.code == 0
    assert "--channel" in capsys.readouterr().out


def test_standup_gets_the_arguments_after_its_name(capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.workbench_slack.main(["standup", "--help"])
    assert excinfo.value.code == 0
    assert "--days" in capsys.readouterr().out


def test_reference_shape_renders_each_command_from_its_own_parser():
    shape = cli.workbench_slack.reference_shape()
    assert shape.prog == "workbench-slack"
    assert [command.name for command in shape.commands] == ["post", "standup"]


def test_the_shim_runs_the_same_dispatcher():
    proc = subprocess.run([str(SHIM), "--help"], capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0
    assert "usage: workbench-slack" in proc.stdout


def test_the_shim_dry_runs_a_message_without_a_token():
    proc = subprocess.run(
        [str(SHIM), "post", "--channel", "C0123", "--text", "from the shim"],
        capture_output=True, text=True, timeout=120,
    )
    assert (proc.returncode, proc.stdout) == (0, "from the shim\n")
