"""Does the fix pass leave a file the repo's own nesting gate would refuse?

A fix pass edits files and then lands them. The agent that edits is told what a
review finding asked for, not what the repo's linters require, so a nit that
asks to inline a helper can put a file back over the nesting limit that the
helper existed to satisfy. The pass then reports the fix as made, the commit
lands, and the repo's gate refuses the push — found by running the linter by
hand. This runs `validate-nesting` over what the pass changed, before the
commit, and reports a violation the same way a red check is reported.

**Scope is the repo's to declare.** `lint.nesting_scope` is `diff` or `file`.
`diff`, the default, checks only lines the pass added: a repo that has not
adopted a nesting policy is never charged a cleanup of whole files it merely
touched. `file` checks every touched file whole, which is the right reading
for a repo that keeps its files under the limit and refuses a push that does
not; this repo declares it.

The command is `validate-nesting` on `PATH`, the one `pr create` already runs.
A guard that cannot start or exits with anything but 0 or 1 is reported as one
that could not tell, never as a pass.
"""

# doc-group: pipeline

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path

import core.log
import core.timeouts
from config.workbench_config import NestingScope
from core.exit_codes import ExitCode
from core.trail import Trail, twarn
import fix.suite

COMMAND = "validate-nesting"

# validate-nesting's exits: 0 clean, 1 violations, 2 could not run. Violations is
# the registry's generic failure, so it is aliased rather than spelled again.
_VIOLATIONS_EXIT = ExitCode.FAILURE


class LintStatus(StrEnum):
    """What the nesting check said about the tree the pass is about to commit."""

    # Nothing to check, or checked and clean.
    CLEAN = "clean"
    # The pass added, or in `file` scope left, a violation.
    VIOLATIONS = "violations"
    # Could not start, or exited with a status that is not a finding.
    COULD_NOT_RUN = "could_not_run"


@dataclass(frozen=True)
class LintResult:
    """The nesting check's verdict and the output that backs it."""

    status: LintStatus = LintStatus.CLEAN
    output: str = ""


def _argv(scope: NestingScope, base: str, files: list[str]) -> list[str]:
    if scope is NestingScope.FILE:
        return [COMMAND, "--quiet", *files]
    return [COMMAND, "--quiet", "--diff", base, "--worktree"]


def check(
    workdir: Path, *, base: str, paths: set[str] | frozenset[str],
    scope: NestingScope, trail: Trail | None = None,
) -> LintResult:
    """Run the nesting check over *paths*, the files the pass changed.

    *base* is the HEAD the pass started from; `diff` scope measures added lines
    against it, so edits not yet committed are in it. `file` scope names each of
    *paths* that still exists. Nothing changed, or nothing left to name, is
    clean: there is nothing for the check to read.
    """
    files = sorted(p for p in paths if os.path.isfile(workdir / p))
    if not files or (scope is NestingScope.DIFF and not base):
        return LintResult()
    argv = _argv(scope, base, files)
    try:
        # Unbounded: the check parses every file it is given, so its cost is the input's.
        r = subprocess.run(
            argv, cwd=workdir, capture_output=True, text=True,
            timeout=core.timeouts.UNBOUNDED,
        )
        status, output = r.returncode, (r.stdout or "") + (r.stderr or "")
    except OSError as exc:
        status, output = None, str(exc)
    if status == 0:
        return LintResult()
    if status == _VIOLATIONS_EXIT:
        result = LintResult(LintStatus.VIOLATIONS, output.strip())
        core.log.warn(
            f"The pass leaves nesting violations ({scope} scope); "
            "the repo's gate would refuse them.")
        twarn(trail, "fix_lint_violations", "fix pass leaves nesting violations",
              data={"scope": str(scope), "output": result.output})
        return result
    detail = output.strip() or f"exit {status}"
    core.log.warn(f"The nesting check could not run, so the pass is unchecked: {detail}")
    twarn(trail, "fix_lint_could_not_run", "nesting check could not run",
          data={"scope": str(scope), "detail": detail})
    return LintResult(LintStatus.COULD_NOT_RUN, detail)


def fold_into(result: fix.suite.SuiteResult, lint: LintResult) -> fix.suite.SuiteResult:
    """*result*, made RED when the nesting check found violations.

    A violation the repo's gate refuses is the same fact a red check states —
    the tree the pass is about to commit does not pass — so it rides the red
    path: claimed fixes are withdrawn as unverified, publishing is held, and the
    commit body carries the evidence. Folded into the one result rather than
    carried beside it so the pass's resume record and its summary need no
    second field. A red run keeps its own failures; the nesting output is
    appended to its tail.
    """
    if lint.status is not LintStatus.VIOLATIONS:
        return result
    if result.status is fix.suite.SuiteStatus.RED:
        tail = f"{result.output_tail}\n--- {COMMAND} ---\n{lint.output}"
        return replace(result, output_tail=fix.suite.clip_tail(tail))
    command = f"{result.command} + {COMMAND}" if result.command else COMMAND
    return replace(
        result, status=fix.suite.SuiteStatus.RED, command=command,
        output_tail=fix.suite.clip_tail(lint.output),
    )


__all__ = ["COMMAND", "LintResult", "LintStatus", "check", "fold_into"]
