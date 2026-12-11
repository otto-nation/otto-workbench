"""Tests for bin/local/validate-schema-version-calls and cli.schema.unserved_call."""

from pathlib import Path

import pytest

import cli.schema
from conftest import load_script

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "bin" / "local" / "validate-schema-version-calls"

vsc = load_script("validate_schema_version_calls", SCRIPT)

# The line herdr shipped before `batch cancel` stopped sending the flag.
OLD_CANCEL = "  return ['--schema-version', '2', 'batch', 'cancel', ...(kill ? ['--kill'] : []), runId];"


def test_the_repo_calls_are_served():
    assert vsc.main(["--quiet"]) == 0


def test_the_cancel_call_herdr_once_sent_is_refused():
    assert vsc.check_line(OLD_CANCEL) == "`pr batch cancel` serves no --schema-version"


@pytest.mark.parametrize("line", [
    "  return ['--schema-version', '2', 'batch', 'status', '--list'];",
    "  return ['--schema-version', '2', 'batch', 'report', '--format', 'json', runId];",
    "    'board', '--schema-version', '1', '--checkout', cwd, '--phase', phase,",
    '            "pr --schema-version 1 status",',
    "    pr review --list --schema-version 1",
])
def test_a_served_call_passes(line):
    assert vsc.check_line(line) is None


def test_a_version_the_command_does_not_serve_is_refused():
    line = "  return ['--schema-version', '3', 'batch', 'status', '--list'];"
    assert vsc.check_line(line) == "`pr batch status` serves --schema-version 2, not 3"


def test_a_review_mode_that_serves_no_version_is_refused():
    assert vsc.check_line("    pr review --summary --schema-version 1") == (
        "`pr review` serves no --schema-version")


@pytest.mark.parametrize("line", [
    "  const argv = ['--schema-version=2', 'batch', 'cancel'];",
    "`--schema-version 1` keeps working until this build stops serving 1, and",
    "  return ['--schema-version', 'N', 'batch', 'cancel'];",
    "  return ['--schema-version', '2'];",
    "with --schema-version a PRState document instead.",
])
def test_a_call_that_cannot_be_judged_is_skipped(line):
    assert vsc.check_line(line) is None


def test_unserved_call_reads_the_flag_in_any_position():
    assert cli.schema.unserved_call(["batch", "cancel", "--schema-version", "2"]) == (
        "`pr batch cancel` serves no --schema-version")
    assert cli.schema.unserved_call(["pr", "--schema-version", "2", "batch", "cancel"]) == (
        "`pr batch cancel` serves no --schema-version")


def test_the_batch_version_is_the_reports_own():
    assert cli.schema.unserved_call(["batch", "status", "--schema-version", "2"]) is None
    assert cli.schema.unserved_call(["batch", "status", "--schema-version", "3"]) == (
        "`pr batch status` serves --schema-version 2, not 3")


def test_a_zero_padded_version_is_refused_as_pr_refuses_it():
    assert cli.schema.unserved_call(["batch", "status", "--schema-version", "02"]) == (
        "`pr batch status` serves --schema-version 2, not 02")
    with pytest.raises(SystemExit):
        cli.schema.checked_schema_version("02", "batch", ["status"])


def test_a_violating_file_fails_with_its_line(tmp_path, capsys):
    page = tmp_path / "argv.js"
    page.write_text("export const a = 1;\n" + OLD_CANCEL + "\n")
    assert vsc.main([str(page)]) == 1
    assert f"{page}:2: `pr batch cancel` serves no --schema-version" in capsys.readouterr().err


def test_discover_reads_js_and_py_and_skips_node_modules(tmp_path):
    for rel in ("ai/herdr/a.js", "ai/herdr/web/node_modules/x/b.js", "ai/lib/c.py", "ai/lib/d.txt"):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    found = [p.relative_to(tmp_path).as_posix() for p in vsc.discover(tmp_path)]
    assert found == ["ai/herdr/a.js", "ai/lib/c.py"]
