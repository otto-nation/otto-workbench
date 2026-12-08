"""Tests for fix.lint_guard: a fix pass must not leave a file the repo's nesting
gate refuses, and the scope it is held to is the repo's to declare.

These run the real `validate-nesting` against a real git repo — a mocked
checker would agree with whatever the guard assumed about its flags.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import fix.engine_checks  # noqa: E402
import fix.lint_guard  # noqa: E402
import fix.suite  # noqa: E402
from config.workbench_config import LintConfig, NestingScope, WorkbenchConfig  # noqa: E402
from fix.lint_guard import LintStatus  # noqa: E402
from pr.fix import FixOutcome, ItemOutcome  # noqa: E402

from fix_engine_support import StubAdapter  # noqa: E402

DEEP = """\
bad_func() {
  if true; then
    if true; then
      if true; then
        echo deep
      fi
    fi
  fi
}
"""
CLEAN = 'clean_func() {\n  echo ok\n}\n'
HEADER = "#!/usr/bin/env bash\n"


def _git(wt, *args):
    subprocess.run(["git", "-C", str(wt), *args], check=True, capture_output=True)


@pytest.fixture
def on_path(monkeypatch):
    monkeypatch.setenv("PATH", f"{REPO_ROOT / 'bin'}:{os.environ['PATH']}")


def _repo(tmp_path, committed: str) -> tuple[Path, str]:
    """A repo whose one script holds *committed*; returns it and the base SHA."""
    wt = tmp_path / "wt"
    wt.mkdir()
    (wt / "s.sh").write_text(HEADER + committed)
    for args in (("init", "-q", "-b", "main"), ("config", "user.email", "t@e.com"),
                 ("config", "user.name", "T"), ("add", "-A"), ("commit", "-qm", "base")):
        _git(wt, *args)
    sha = subprocess.run(["git", "-C", str(wt), "rev-parse", "HEAD"],
                         check=True, capture_output=True, text=True).stdout.strip()
    return wt, sha


def _check(wt, base, scope, paths=("s.sh",)):
    return fix.lint_guard.check(wt, base=base, paths=set(paths), scope=scope)


def test_diff_scope_flags_a_violation_the_pass_added(tmp_path, on_path):
    wt, base = _repo(tmp_path, CLEAN)
    (wt / "s.sh").write_text(HEADER + CLEAN + DEEP)

    result = _check(wt, base, NestingScope.DIFF)

    assert result.status is LintStatus.VIOLATIONS
    assert "bad_func" in result.output


def test_diff_scope_ignores_a_violation_the_pass_did_not_add(tmp_path, on_path):
    wt, base = _repo(tmp_path, DEEP)
    (wt / "s.sh").write_text(HEADER + DEEP + CLEAN)

    assert _check(wt, base, NestingScope.DIFF).status is LintStatus.CLEAN


def test_file_scope_holds_a_touched_file_to_its_pre_existing_violation(tmp_path, on_path):
    wt, base = _repo(tmp_path, DEEP)
    (wt / "s.sh").write_text(HEADER + DEEP + CLEAN)

    result = _check(wt, base, NestingScope.FILE)

    assert result.status is LintStatus.VIOLATIONS
    assert "bad_func" in result.output


def test_file_scope_is_clean_for_a_clean_file(tmp_path, on_path):
    wt, base = _repo(tmp_path, CLEAN)
    (wt / "s.sh").write_text(HEADER + CLEAN + CLEAN.replace("clean", "other"))

    assert _check(wt, base, NestingScope.FILE).status is LintStatus.CLEAN


def test_diff_scope_checks_a_new_untracked_file(tmp_path, on_path):
    wt, base = _repo(tmp_path, CLEAN)
    (wt / "new.sh").write_text(HEADER + DEEP)

    result = _check(wt, base, NestingScope.DIFF, paths=("new.sh",))

    assert result.status is LintStatus.VIOLATIONS
    assert "new.sh" in result.output


def test_a_pass_that_changed_nothing_runs_no_check(tmp_path):
    # No `on_path`: were a check attempted it would report it could not run.
    wt, base = _repo(tmp_path, DEEP)

    assert _check(wt, base, NestingScope.FILE, paths=()).status is LintStatus.CLEAN
    assert _check(wt, base, NestingScope.FILE, paths=("gone.sh",)).status is LintStatus.CLEAN


def test_a_check_that_cannot_start_is_reported_not_passed(tmp_path, monkeypatch):
    wt, base = _repo(tmp_path, CLEAN)
    (wt / "s.sh").write_text(HEADER + CLEAN + DEEP)
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))

    assert _check(wt, base, NestingScope.DIFF).status is LintStatus.COULD_NOT_RUN


def test_an_unresolvable_base_is_could_not_run(tmp_path, on_path):
    wt, _ = _repo(tmp_path, CLEAN)

    result = _check(wt, "no-such-ref", NestingScope.DIFF)

    assert result.status is LintStatus.COULD_NOT_RUN


def _suite(status, **kw):
    return fix.suite.SuiteResult(status=status, **kw)


def test_fold_leaves_a_clean_result_alone():
    green = _suite(fix.suite.SuiteStatus.GREEN, command="checks")

    assert fix.lint_guard.fold_into(green, fix.lint_guard.LintResult()) == green
    unran = fix.lint_guard.LintResult(LintStatus.COULD_NOT_RUN, "x")
    assert fix.lint_guard.fold_into(green, unran) == green


def test_fold_turns_green_red_and_names_the_check():
    lint = fix.lint_guard.LintResult(LintStatus.VIOLATIONS, "s.sh: depth 4")

    folded = fix.lint_guard.fold_into(
        _suite(fix.suite.SuiteStatus.GREEN, command="checks"), lint)

    assert folded.status is fix.suite.SuiteStatus.RED
    assert folded.demotes
    assert folded.command == "checks + validate-nesting"
    assert "s.sh: depth 4" in folded.output_tail


def test_fold_keeps_a_red_runs_own_failures():
    lint = fix.lint_guard.LintResult(LintStatus.VIOLATIONS, "s.sh: depth 4")
    red = _suite(fix.suite.SuiteStatus.RED, command="checks",
                 output_tail="FAILED t.py::test_x", failures=("t.py::test_x",))

    folded = fix.lint_guard.fold_into(red, lint)

    assert folded.failures == ("t.py::test_x",)
    assert "FAILED t.py::test_x" in folded.output_tail
    assert "s.sh: depth 4" in folded.output_tail


def test_fold_reds_a_repo_that_declares_no_command():
    lint = fix.lint_guard.LintResult(LintStatus.VIOLATIONS, "s.sh: depth 4")

    folded = fix.lint_guard.fold_into(_suite(fix.suite.SuiteStatus.NOT_DECLARED), lint)

    assert folded.status is fix.suite.SuiteStatus.RED
    assert folded.command == "validate-nesting"


def _verify(wt, scope, changed, base):
    adapter = StubAdapter(wt)
    adapter.config = WorkbenchConfig(lint=LintConfig(nesting_scope=scope))
    outcomes = [ItemOutcome(id="i0", outcome=FixOutcome.FIXED)]
    result = fix.engine_checks._verify_suite(
        adapter, outcomes, changed, None, base=base)
    return result, outcomes


def test_the_engine_withdraws_a_claim_over_a_nesting_violation(tmp_path, on_path):
    """The regression: a nit that inlines a helper must not land as verified."""
    wt, base = _repo(tmp_path, CLEAN)
    (wt / "s.sh").write_text(HEADER + CLEAN + DEEP)

    result, outcomes = _verify(wt, NestingScope.DIFF, {"s.sh"}, base)

    assert result.status is fix.suite.SuiteStatus.RED
    assert outcomes[0].verified is False


def test_the_engine_keeps_the_claim_when_the_pass_adds_no_violation(tmp_path, on_path):
    wt, base = _repo(tmp_path, DEEP)
    (wt / "s.sh").write_text(HEADER + DEEP + CLEAN)

    result, outcomes = _verify(wt, NestingScope.DIFF, {"s.sh"}, base)

    assert result.status is fix.suite.SuiteStatus.NOT_DECLARED
    assert outcomes[0].verified is not False


def test_the_engine_reads_file_scope_from_the_repo_config(tmp_path, on_path):
    wt, base = _repo(tmp_path, DEEP)
    (wt / "s.sh").write_text(HEADER + DEEP + CLEAN)

    result, _ = _verify(wt, NestingScope.FILE, {"s.sh"}, base)

    assert result.status is fix.suite.SuiteStatus.RED
