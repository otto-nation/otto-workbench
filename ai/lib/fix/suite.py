"""Running the repo's own checks against what a fix pass just edited.

The pipeline had two agents and no runner. One answers findings, the other
checks those answers — and `verify-fixes.md` says outright that a path nothing
named covers is *not verified*, not a reason to run everything. So nothing in
the pass ever asked the question a regression answers to: **did this break
something nobody named?**

Both of the regressions that motivated this module were that question. A fix
pass deleted an import its own file never used — correctly, as far as that file
went — and two tests in another file read it off the module. A second fix
reworded an error message to name a symbol's new home; the reword was right and
the test asserting the old wording was not carried with it. Neither is a false
claim, so neither was reachable by making the claim-checker stricter. One was
reported ``Fixed [N1]``, the other ``Fixed [N2]``, in a commit whose body said
``4 fixed, 0 skipped``.

**Why a declared command rather than a hardcoded runner.** `fix.engine` runs in
every repo the workbench drives, and `bin/local/select-pytest` exists in exactly
one of them. Hardcoding this repo's selector into the shared engine would invent
a definition of green for every other repo — the thing `testing.md` forbids. So
the repo names its own command in `fix.verify_command`, and a repo that names
nothing gets exactly the pass it got before this module existed, plus a line
saying nothing ran.

**What a red run does.** It marks every claimed fix unverified and holds
publishing for the whole run (`fix.engine_checks._verify_suite`), so nothing replies,
resolves or pushes off a failing tree. The hold is central rather than left to
a domain's `after_verify` because a demotion leaves the item at `FIXED` and
touches only `verified` — every per-item filter in the codebase selects on the
outcome first, so a suite-only failure is invisible to all of them.

**Why it only ever demotes.** A green run says the selected tests pass with the
agent's edits in the tree. It does not say any individual fix works — that is
the verify gate's question, and it is answered per item against a claim. This
runs once for the whole pass, so its verdict is the batch's and cannot be
attributed to one item: `ItemOutcome.verified` is set to False on a red run and
left alone on a green one. Promoting on green would credit every item in the
batch with evidence that belongs to none of them, which is the path-attribution
ceiling `fix.reconcile` already documents, walked from the other end.

**Why before the commit and not after.** The commit body is the artifact people
read, and a body that says ``4 fixed`` over a red suite is the whole defect. So
this runs between the agent and the landing, and the summary is rendered from
outcomes it has already touched. Selection is the repo's business — this repo's
selectors read the working tree, diffed from the `FIX_BASE_ENV` this module
exports — and execution is against the worktree, which is what makes that
ordering work: the
agent's edits are uncommitted but they are *in the tree the tests import*, and
the files it may touch are restricted to the branch's own (`fix.scope`), which
the committed diff already names.

**What a green run that rewrote tracked files means.** The suite runs in the
real worktree; containment restores anything it wrote so the commit stages
pre-suite bytes. A formatter that rewrites a tracked file can still exit 0,
and that green then describes a tree that was not committed — CI fails on
exactly that file. The pass does not fail: the status becomes `PARTIAL` (the
same unverified trailer a green run over left-out files already uses), the
tally names the restored files, and a `fix_suite_rewrote_files` trail event
records them. Untracked or ignored build outputs the suite writes are not
this case. A repo avoids the case by pointing `fix.verify_command` at the
check-only form of its tools (e.g. `--check`, `--diff`), never one that writes.

The command is argv, split with `shlex` and run without a shell. Not a security
boundary — the agent that just ran had unrestricted bash — but a repo's gate is
one command, and accepting a shell line would invite the `&&` chain that becomes
a second definition of green living in a YAML string.
"""

# doc-group: platform

from __future__ import annotations

import os
import re
import shlex
import signal
import subprocess
import time
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path

import core.children
import core.heavy_gate
import core.log
import core.trail
from core.trail import Trail, tinfo, twarn
import fix.blame
import fix.containment
from pr.fix import CHECKS_TRAILER, ItemOutcome

# What of a failing run's output is worth carrying into a commit body and a
# terminal. The tail rather than the head: pytest and bats both put the summary
# of what failed at the end, and a head-clip of a verbose runner is the banner.
OUTPUT_TAIL_CHARS = 2000

# How many paths (left out or rewritten) a note names before it settles for a count.
PATHS_SHOWN = 3


def _named_paths(paths: tuple[str, ...]) -> str:
    """A short comma list of *paths*, with a remainder count when it overflows."""
    shown = ", ".join(paths[:PATHS_SHOWN])
    more = len(paths) - PATHS_SHOWN
    if more > 0:
        shown += f" and {more} more"
    return shown


# The hedge a red run puts on every fix the pass claimed. Phrased as the state
# of the tree rather than as an accusation about the item — one run cannot tell
# which of sixteen items broke it, and saying "this fix is wrong" sixteen times
# for one regression is a caveat readers learn to skip.
RED_DETAIL = "the repo's checks are red with this pass's changes in the tree"

# Said once in the summary when the repo declares no command, so the reader
# knows the difference between "checked and clean" and "nobody looked". Without
# this line those two render identically, which is the state that let a red
# suite ship under `4 fixed, 0 skipped`.
NOT_DECLARED_NOTE = (
    "No verification command declared (fix.verify_command) — "
    "nothing was run against these changes."
)

# What a fix pass exports to its verify command: the commit HEAD was at before
# the pass. A generic contract — any repo's command may read it to select what
# the pass's own edits reach instead of everything the branch reaches.
FIX_BASE_ENV = "WORKBENCH_FIX_BASE"

# Where a fix pass lists the paths it is checking, one per line, for a verify
# command that selects by path. Exported to both the pass run and its baseline
# re-run, so the two select the same tests over two trees.
FIX_PATHS_ENV = "WORKBENCH_FIX_PATHS_FILE"

# Set only on the baseline re-run (`fix.baseline`). A selecting command that
# reads it must not widen to its whole suite when it cannot select, and exits
# `NO_SELECTION_EXIT` instead; this repo's `bin/local/run-tests` does both.
FIX_BASELINE_ENV = "WORKBENCH_FIX_BASELINE"

# The exit a baseline re-run uses to say "I could not select", read as ERROR —
# no verdict about the code — so the baseline counts as missing rather than as
# a red run with no failures. 75 is EX_TEMPFAIL, clear of pytest's 0-5 and
# bats' 1. `tests/fix_baseline_test.py` fails if `bin/local/run-tests` drifts.
NO_SELECTION_EXIT = 75

# Said wherever a comparison of failures is reported: it is only about the
# suites that ran, and a runner may stop at its first red one.
_FIRST_SUITE_CAVEAT = (
    " (only the suites that ran are compared — a runner that stops at its first "
    "failing suite may not have reached the rest)"
)

# What a run of the repo's checks must not inherit from the pass that started
# it. The tests are not part of the pass: a test that opens a trail under this
# root files its records into the review's own command, and one reading the
# debug switch echoes into a run nobody is watching.
TRAIL_ENV = (core.trail.TRAIL_ROOT_ENV, "WORKBENCH_DEBUG")

# The lines a runner names a failing test on: pytest's short summary
# (`FAILED <nodeid>`, `ERROR <nodeid>`) and TAP's `not ok <n> <name>`, the
# number dropped because a narrower selection renumbers the same test.
# Pytest's nodeid is `.+?` up to ` - ` because a parametrized id can contain
# spaces (`test_p[a b]`); `\S+` would cut it at the first one. A bats
# `--timing` suffix (`in 18ms`) and a TAP directive (`# skip`) are stripped
# so two runs of the same test compare equal.
_FAILURE_LINE = re.compile(
    r"^(?:FAILED|ERROR) (.+?)(?: - .*)?$"
    r"|^not ok \d+ (.+?)(?: in \d+(?:\.\d+)?m?s(?:ec)?)?(?: # .*)?$",
    re.M,
)


class SuiteStatus(StrEnum):
    """How the declared command ended, in the terms a summary reports.

    ``ERROR`` and ``TIMED_OUT`` are kept apart from ``RED`` because they are not
    findings about the code. A command that cannot be started is a broken
    declaration and a timeout is a budget, and reporting either as a red suite
    would send a reader looking for a regression that is not there — while
    reporting them as green would be the silence this module exists to end.
    """

    # The pass had nothing worth checking — it claimed no fixes, or changed no
    # files. Distinct from NOT_DECLARED, and the distinction is load-bearing:
    # this one is silent, because a note about checks nobody was going to run
    # would land on every pass that fixes nothing, and a caveat that appears
    # everywhere is read nowhere. NOT_DECLARED is the case that must speak.
    NOT_ATTEMPTED = "not_attempted"
    # There was work to check and the repo names no command for checking it.
    NOT_DECLARED = "not_declared"
    # Ran, exit 0.
    GREEN = "green"
    # Ran, exit 0, but over a tree holding files the commit leaves out — the
    # verdict is about a superset of what lands, so it establishes nothing
    # about the commit itself. A red run on that tree stays RED.
    PARTIAL = "partial"
    # Ran, non-zero exit.
    RED = "red"
    # Ran, non-zero exit, and every failing test it named fails at the tree the
    # pass started from too. Reported, never demoting: the pass did not make the
    # tree red, and withdrawing its fixes over an inherited failure is the
    # misattribution this exists to stop. Still unverified — nothing green
    # stands behind the fixes either.
    PREEXISTING = "preexisting"
    # Killed at `fix.verify_timeout`.
    TIMED_OUT = "timed_out"
    # Could not be started, or the declaration could not be parsed.
    ERROR = "error"


@dataclass(frozen=True)
class SuiteResult:
    """What the repo's checks said about the tree the pass is about to commit."""

    status: SuiteStatus = SuiteStatus.NOT_ATTEMPTED
    command: str = ""
    duration_s: float = 0.0
    # The tail of combined stdout/stderr, already clipped. Empty on every
    # status but RED and ERROR — a green run's output is noise in a commit body.
    output_tail: str = ""
    # Items the failure text appears to be about, from `fix.blame`. Attached by
    # the engine rather than computed here, because it takes the pass's items
    # and this module is handed only a command. Always empty on a green run,
    # and empty on a red one is the ordinary case — it means nothing could be
    # pointed at, never that nothing is wrong.
    pointers: tuple[fix.blame.Pointer, ...] = ()
    # Paths in the tree the checks ran over that the commit leaves out. Set on
    # PARTIAL, where they are the reason the green run does not count.
    left_out: tuple[str, ...] = ()
    # Tracked-in-HEAD paths the suite rewrote that containment then restored.
    # Set on PARTIAL when that is why the green run does not describe the commit.
    rewrote: tuple[str, ...] = ()
    # The failing tests a red run named, parsed from its whole output before
    # the tail was clipped. Empty when none could be read — and then nothing
    # can be called inherited.
    failures: tuple[str, ...] = ()
    # The subset of `failures` that also fails at the pre-pass tree.
    inherited: tuple[str, ...] = ()

    @property
    def ran(self) -> bool:
        """Whether the command started and reached a verdict about the code."""
        return self.status in (SuiteStatus.GREEN, SuiteStatus.RED, SuiteStatus.PREEXISTING)

    @property
    def demotes(self) -> bool:
        """Whether this result withdraws the pass's claim to have fixed anything.

        Only a red run does. A timeout and a failure to start leave the claims
        where the verify gate put them: neither is evidence about the code, and
        demoting on them would make a slow machine look like a broken branch.
        They are still reported — `note` says so — so the reader is told the
        checks timed out or could not run rather than told they passed.
        """
        return self.status is SuiteStatus.RED

    @property
    def reportable(self) -> bool:
        """Whether this result is worth a line in a summary a person reads."""
        return self.status is not SuiteStatus.NOT_ATTEMPTED

    @property
    def note(self) -> str:
        """The one line the commit body and the terminal carry for this result."""
        if self.status is SuiteStatus.NOT_ATTEMPTED:
            return ""
        if self.status is SuiteStatus.NOT_DECLARED:
            return NOT_DECLARED_NOTE
        if self.status is SuiteStatus.GREEN:
            return f"Checks green: {self.command} ({self.duration_s:.0f}s)"
        if self.status is SuiteStatus.RED:
            tail = (f"; {len(self.inherited)} of its failures also fail before this pass: "
                    f"{', '.join(self.inherited[:PATHS_SHOWN])}{_FIRST_SUITE_CAVEAT}"
                    ) if self.inherited else ""
            return f"Checks RED: {self.command} ({self.duration_s:.0f}s){tail}"
        if self.status is SuiteStatus.PREEXISTING:
            return (
                f"Checks red before this pass too: {self.command} — "
                f"{', '.join(self.inherited[:PATHS_SHOWN])} also fail at the pass's "
                f"base; not attributed to this pass{_FIRST_SUITE_CAVEAT}"
            )
        if self.status is SuiteStatus.PARTIAL and self.rewrote:
            return (
                f"Checks green but not on this commit: {self.command} rewrote "
                f"{_named_paths(self.rewrote)}, which were restored"
            )
        if self.status is SuiteStatus.PARTIAL:
            return (
                f"Checks green but not on this commit: {self.command} ran with "
                f"{_named_paths(self.left_out)} in the tree, which the commit leaves out"
            )
        if self.status is SuiteStatus.TIMED_OUT:
            return (
                f"Checks did not finish: {self.command} timed out after "
                f"{self.duration_s:.0f}s — nothing was established either way"
            )
        return (
            f"Checks could not run: {self.command} — {self.output_tail or 'no detail'}"
        )


def clip_tail(text: str, limit: int = OUTPUT_TAIL_CHARS) -> str:
    """The last `limit` characters of `text`, marked when it had to give.

    Clipped in Python on captured output rather than by piping the runner
    through `tail`, which would report the filter's exit status instead of the
    suite's — the masking `testing.md` names, and the one mistake this whole
    module exists to stop making.
    """
    marker = "[...]\n"
    stripped = text.strip()
    if len(stripped) <= limit:
        return stripped
    # The marker is inside the budget, not added to it: a caller that sized
    # `limit` against a commit body would find the clip overran the one number
    # it was given.
    return marker + stripped[-(limit - len(marker)):]


def failing_tests(output: str) -> tuple[str, ...]:
    """The tests a runner's *output* names as failing, sorted and de-duplicated."""
    return tuple(sorted({a or b for a, b in _FAILURE_LINE.findall(output)}))


def _suite_env(base: str, paths_file: str, baseline: bool) -> dict[str, str]:
    """The environment the repo's checks run in: this process's, minus `TRAIL_ENV`.

    `FIX_PATHS_ENV` and `FIX_BASELINE_ENV` are this run's to set, never to
    inherit: an exported value would select a stale path list, or make an
    ordinary run refuse to widen as if it were a baseline re-run.
    """
    dropped = (*TRAIL_ENV, FIX_PATHS_ENV, FIX_BASELINE_ENV)
    env = {k: v for k, v in os.environ.items() if k not in dropped}
    if base:
        env[FIX_BASE_ENV] = base
    if paths_file:
        env[FIX_PATHS_ENV] = paths_file
    if baseline:
        env[FIX_BASELINE_ENV] = "1"
    return env


def run(
    workdir: Path,
    command: str,
    timeout_s: int,
    trail: Trail | None = None,
    *,
    base: str = "",
    paths_file: str = "",
    baseline: bool = False,
    progress_s: int = 0,
) -> SuiteResult:
    """Run the repo's declared checks in `workdir` and report what they said.

    Never raises for the command's own behaviour. A pass whose verification
    blew up must still land its work — the edits are real whatever the runner
    did, and losing them to a broken declaration would be a worse failure than
    the one this module prevents.

    *base*, when given, is exported to the command as `FIX_BASE_ENV`.
    *paths_file*, when given, is exported as `FIX_PATHS_ENV`. *baseline* True
    marks the re-run at the pass's base: `FIX_BASELINE_ENV` is exported, an
    exit of `NO_SELECTION_EXIT` reads as ERROR, and the verdict is left off the
    terminal and the trail, because `fix.baseline` reports it in its own words.
    """
    if not command.strip():
        result = SuiteResult(status=SuiteStatus.NOT_DECLARED)
        _report(result, trail)
        return result

    try:
        argv = shlex.split(command)
    except ValueError as exc:
        return SuiteResult(
            status=SuiteStatus.ERROR, command=command,
            output_tail=f"could not parse fix.verify_command: {exc}",
        )
    # No empty-argv branch below. `command.strip()` is already non-empty here,
    # and `shlex.split` returns a token for every non-blank input — `#` is not
    # a comment marker unless `comments=True`, which this does not pass, so
    # even a lone `#` tokenizes to `['#']` and fails as a missing executable
    # through the OSError path. A guard for the empty case would be a branch
    # for a condition nothing reaches, which is the dead code the fix prompt's
    # own rules forbid — it was written here once and removed for that reason.

    if timeout_s <= 0:
        # `Popen.communicate(timeout=...)` treats a non-positive timeout as
        # already elapsed, so a misconfigured `fix.verify_timeout` (0, or
        # negative) would otherwise surface as `TIMED_OUT` almost instantly —
        # misreporting a bad config value as a slow suite. Refused here with
        # the same shape as the other broken-declaration cases above, rather
        # than left to be misread later.
        return SuiteResult(
            status=SuiteStatus.ERROR, command=command,
            output_tail=f"fix.verify_timeout must be positive, got {timeout_s}",
        )

    core.log.info(f"Verifying the pass against the repo's checks: {command}")
    core.log.dim(f"timeout {timeout_s}s (fix.verify_timeout)")
    try:
        result = _held_invoke(
            argv, workdir, command, timeout_s,
            base=base, paths_file=paths_file, baseline=baseline,
            progress_s=progress_s,
        )
    except core.heavy_gate.GateUnavailable as exc:
        result = SuiteResult(
            status=SuiteStatus.ERROR, command=command, output_tail=str(exc),
        )

    if not baseline:
        _report(result, trail)
    return result


def _held_invoke(
    argv: list[str], workdir: Path, command: str, timeout_s: int, *,
    base: str, paths_file: str, baseline: bool, progress_s: int,
) -> SuiteResult:
    """Run the suite under a nested heavy hold, clock starting after the wait."""
    with core.heavy_gate.hold(
        core.heavy_gate.HeavyWork.VERIFY, cwd=workdir,
        label=f"verify ({workdir.name})",
    ) as slot:
        started = time.monotonic()
        try:
            return _invoke(
                argv, workdir, command, timeout_s, started,
                base=base, paths_file=paths_file, baseline=baseline,
                progress_s=progress_s,
                wrap=slot.wrap_argv, extra_env=slot.env, record=slot.record,
            )
        except OSError as exc:
            # The command could not be started at all — missing, not executable, a
            # bad interpreter line. A broken declaration, not a red branch.
            slot.record(1)
            return SuiteResult(
                status=SuiteStatus.ERROR, command=command,
                duration_s=time.monotonic() - started, output_tail=str(exc),
            )


# How long the runner gets to shut itself down after TERM before it is killed.
# Short: the verdict is already decided by the timeout, and this is only about
# not orphaning the tree.
_TERM_GRACE_S = 5


def _heartbeat(proc, timeout_s: int, started: float) -> None:
    """Log a progress line, or raise if the overall timeout has elapsed."""
    elapsed = time.monotonic() - started
    if elapsed >= timeout_s:
        raise subprocess.TimeoutExpired(proc.args, timeout_s)
    core.log.dim(
        f"checks still running — {int(elapsed)}s of {timeout_s}s "
        "(fix.verify_timeout)"
    )


def _communicate(proc, timeout_s: int, started: float, progress_s: int):
    """Drain *proc* until it exits, the timeout, or a progress heartbeat."""
    if progress_s <= 0:
        return proc.communicate(timeout=timeout_s)
    while True:
        remaining = timeout_s - (time.monotonic() - started)
        if remaining <= 0:
            raise subprocess.TimeoutExpired(proc.args, timeout_s)
        try:
            return proc.communicate(timeout=min(progress_s, remaining))
        except subprocess.TimeoutExpired:
            _heartbeat(proc, timeout_s, started)


def _invoke(
    argv: list[str], workdir: Path, command: str,
    timeout_s: int, started: float, *,
    base: str = "", paths_file: str = "", baseline: bool = False,
    progress_s: int = 0,
    wrap=None, extra_env: dict[str, str] | None = None, record=None,
) -> SuiteResult:
    """Run `argv` to completion or to the timeout, and read its exit status.

    `Popen` with `start_new_session` rather than `subprocess.run(timeout=...)`,
    because a test runner is a process *tree*. `run`'s timeout kills the direct
    child only, and this repo's runner forks up to twelve parallel workers — a
    timeout there would leave them running against a worktree the pass is about
    to commit, competing with whatever the operator does next. The new session
    makes the child a group leader so the whole tree can be signalled.
    `core.children.spawn` records it, so a stop signal reaches the tree too.

    The tree is stopped here with `_terminate_tree` rather than
    `core.children.terminate`, because this thread still holds the pipes:
    `communicate` keeps draining them while the runner shuts down, where a bare
    `wait` could leave a runner flushing its output blocked on a full pipe for
    the whole grace period.

    A non-zero exit is the answer this exists to report, not an exception; the
    output is captured rather than piped to a filter, so the status read below
    is the runner's own and not some `tail`'s.
    """
    if wrap is not None:
        argv = wrap(argv)
    env = _suite_env(base, paths_file, baseline)
    if extra_env:
        env = {**env, **extra_env}
    proc = core.children.spawn(
        argv, cwd=workdir, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, start_new_session=True, env=env,
    )
    try:
        stdout, stderr = _communicate(proc, timeout_s, started, progress_s)
    except subprocess.TimeoutExpired:
        _terminate_tree(proc)
        return SuiteResult(
            status=SuiteStatus.TIMED_OUT, command=command,
            duration_s=time.monotonic() - started,
        )
    except BaseException:
        # The new session takes the runner out of reach of any signal aimed at
        # this process's group, so a stop that unwinds through here — the
        # `SystemExit` the entry point's stop handler raises — is the only
        # thing left that can end it.
        _terminate_tree(proc)
        raise
    finally:
        if record is not None:
            record(proc.returncode if proc.returncode is not None else 1)
        core.children.forget(proc)

    if baseline and proc.returncode == NO_SELECTION_EXIT:
        # The command could not select narrowly and refused to widen: no
        # verdict about the code, so no baseline to compare against.
        return SuiteResult(
            status=SuiteStatus.ERROR, command=command,
            duration_s=time.monotonic() - started,
            output_tail=clip_tail(_combine_streams(stdout, stderr)),
        )
    green = proc.returncode == 0
    combined = "" if green else _combine_streams(stdout, stderr)
    return SuiteResult(
        status=SuiteStatus.GREEN if green else SuiteStatus.RED,
        command=command,
        duration_s=time.monotonic() - started,
        output_tail=clip_tail(combined) if combined else "",
        failures=failing_tests(combined),
    )


def _combine_streams(stdout: str | None, stderr: str | None) -> str:
    """`stdout` and `stderr`, labeled where both have something to say.

    An interleaved failure — a traceback on stderr referencing output already
    flushed to stdout — reads as two unbroken blocks otherwise, with nothing
    saying which stream produced which text. A single-stream run gets its text
    back unchanged, so a runner that only ever writes to one stream sees no
    difference from before.
    """
    stdout = stdout or ""
    stderr = stderr or ""
    if stdout and stderr:
        return f"{stdout}\n--- stderr ---\n{stderr}"
    return stdout + stderr


def _terminate_tree(proc: subprocess.Popen) -> None:
    """Signal the whole process group, falling back to the child alone.

    TERM before KILL so a runner that handles it can stop its own workers
    tidily. The group may already be gone — the leader can exit while a worker
    holds the pipe open — so `ProcessLookupError` is an ordinary outcome here
    rather than a failure, and both passes tolerate it.

    Returns once the tree is reaped. A KILL that still leaves `communicate`
    blocked has nothing further to escalate to, so the second pass falls
    through rather than looping: a wedged uninterruptible child is a kernel
    state, not something another signal reaches.
    """
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(os.getpgid(proc.pid), sig)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        try:
            proc.communicate(timeout=_TERM_GRACE_S)
        except subprocess.TimeoutExpired:
            continue
        return


def _report(result: SuiteResult, trail: Trail | None) -> None:
    """Put the verdict on the terminal and the trail before anything acts on it."""
    data = {
        "status": str(result.status),
        "command": result.command,
        "duration_s": round(result.duration_s, 1),
    }
    if result.status is SuiteStatus.GREEN:
        core.log.info(result.note)
        tinfo(trail, "fix_verify_suite", result.note, data=data)
        return
    core.log.warn(result.note)
    twarn(trail, "fix_verify_suite", result.note,
          data={**data, "output_tail": result.output_tail})


def apply_to(outcomes: list[ItemOutcome], result: SuiteResult) -> int:
    """Withdraw the pass's verification claims when the repo's checks are red.

    Returns how many outcomes were demoted, for the caller's log line.

    Demotion is to ``verified = False``, not out of ``FIXED``. The distinction
    is the one `ItemOutcome.verified` already draws: a falsified fix is demoted
    out of FIXED by the verify gate, which was told what to check and found it
    wrong. This ran one command over the whole pass and knows only that the tree
    is red — the edit may well be the right one, with a stale test beside it, as
    it was for the message reword this module was written for. Claiming to know
    which would be inventing an attribution the run cannot support.

    A detail the gate already wrote is kept and this reason is appended, because
    the gate's is about the item and this one is about the tree; a reader
    chasing a red suite needs both and neither replaces the other.
    """
    if not result.demotes:
        return 0
    demoted = 0
    for outcome in outcomes:
        if not outcome.outcome.counts_as_fixed:
            continue
        outcome.verified = False
        outcome.verify_detail = (
            f"{outcome.verify_detail}; {RED_DETAIL}"
            if outcome.verify_detail else RED_DETAIL
        )
        demoted += 1
    if demoted:
        core.log.warn(
            f"The repo's checks are red — {demoted} claimed "
            f"fix{'es' if demoted != 1 else ''} recorded as unverified. "
            "At least one of them is wrong, or a test beside one is stale."
        )
    return demoted


def qualify_tally(tally: str, result: SuiteResult) -> str:
    """A pass's `N fixed, M skipped` line, qualified by what actually ran.

    The tally is a claim, and for most of this pipeline's life every domain
    made it on the strength of a ticked checkbox. It survived a pass that
    deleted a re-export two tests read and reworded a message a third
    asserted on — "4 fixed, 0 skipped", over a suite that never ran.

    Shared rather than written per domain because all three passes render the
    same sentence and a fourth will too. The caller supplies the rendered
    tally so it keeps its own nouns — the comments pass counts `deferred`
    where the others count `skipped` — and this only adds the qualifier.

    A red run says so in the tally itself rather than only in the block below
    it, because this is the line that gets quoted: into a terminal, a PR body,
    a summary somebody writes from memory. A caveat one line further down does
    not travel with it.

    A green run adds nothing. It means the selected checks pass with these
    edits in the tree, which is not the same as each fix being right, and
    spending the tally's words on the weaker claim is how the stronger one
    stops being read.
    """
    if result.demotes:
        return f"{tally} — but the repo's checks are RED with these changes"
    if result.status is SuiteStatus.NOT_DECLARED:
        return f"{tally} (unverified: no fix.verify_command declared)"
    if result.status is SuiteStatus.TIMED_OUT:
        return (
            f"{tally} (unverified: the repo's checks timed out after "
            f"{result.duration_s:.0f}s)"
        )
    if result.status is SuiteStatus.ERROR:
        return f"{tally} (unverified: the repo's checks could not run)"
    if result.rewrote and result.status is SuiteStatus.PARTIAL:
        return (
            f"{tally} (unverified: the checks rewrote {len(result.rewrote)} "
            "tracked file(s), which were restored)"
        )
    if result.status is SuiteStatus.PARTIAL:
        return (
            f"{tally} (unverified: the checks ran with {len(result.left_out)} "
            "file(s) this commit leaves out)"
        )
    if result.status is SuiteStatus.PREEXISTING:
        return f"{tally} (unverified: the repo's checks were already red before this pass)"
    return tally


def detail_lines(result: SuiteResult) -> list[str]:
    """What the commit body carries about the run, beneath the tally.

    Empty for a pass that had no reason to run the checks — a note about a
    command nobody was going to run is noise on the many passes that fix
    nothing, and a caveat printed everywhere is read nowhere.

    A red run's failing output goes in the body because the commit is the
    artifact a reader reaches for weeks later, and a verdict with no evidence
    under it sends them back to re-run what the pass already ran.
    """
    if not result.reportable:
        return []
    lines = [result.note]
    # Before the output rather than after it. The tail can run to two thousand
    # characters and the pointer is the one line worth reading first; printed
    # underneath, it is the line a reader scrolls past.
    lines.extend(fix.blame.describe(result.pointers))
    if result.output_tail:
        lines.append(result.output_tail)
    return lines


def checks_trailer(result: SuiteResult) -> str:
    """The `Fix-Checks: <status>` trailer for a pass's commit, or "" when the
    pass had nothing to check.

    A trailer rather than a body line: it is tied to the commit it describes,
    so a reader of `head_before..HEAD` is never handed a verdict some earlier
    run left in a state file.
    """
    if not result.reportable:
        return ""
    return f"{CHECKS_TRAILER}: {result.status.value}"


def with_trailer(message: str, result: SuiteResult) -> str:
    """*message* with the checks trailer as its final paragraph, when there is one."""
    trailer = checks_trailer(result)
    return f"{message.rstrip()}\n\n{trailer}" if trailer else message


def with_rewrites(
    result: SuiteResult,
    paths: tuple[str, ...] | list[str],
    workdir: str | Path,
    trail: Trail | None = None,
) -> SuiteResult:
    """*result*, demoted to PARTIAL when the suite rewrote tracked files.

    Containment has already put the pre-suite bytes back. A green verdict then
    describes a tree the commit is not — the same shape as `scoped_to`, with
    restored tracked files in place of files the commit leaves out. Untracked
    or ignored outputs are not this case. Red is left alone: it already
    withdraws the claims, and the pass does not fail a second time for the
    rewrite.
    """
    tracked = _tracked_in_head(workdir, tuple(paths))
    if not tracked:
        return result
    named = ", ".join(tracked)
    message = (
        f"The repo's checks rewrote {len(tracked)} tracked file(s) that were "
        f"restored: {named}."
    )
    if result.status is SuiteStatus.GREEN:
        message += (
            " The checks passed against the rewritten content; "
            "the commit holds the restored bytes."
        )
    core.log.warn(message)
    twarn(
        trail, "fix_suite_rewrote_files", message,
        data={"paths": list(tracked), "workdir": str(workdir)},
    )
    updated = replace(result, rewrote=tracked)
    if updated.status is SuiteStatus.GREEN:
        return replace(updated, status=SuiteStatus.PARTIAL)
    return updated


def _tracked_in_head(
    workdir: str | Path, paths: tuple[str, ...],
) -> tuple[str, ...]:
    """The subset of *paths* that ``HEAD`` itself carries.

    Unknown is not "these are tracked": a snapshot that could not be read
    returns nothing, so a failed read cannot invent a rewrite qualifier.
    """
    if not paths:
        return ()
    head = fix.containment.read_tree(workdir, "HEAD")
    if not head.ok:
        return ()
    known = head.by_path()
    return tuple(path for path in paths if path in known)


def scoped_to(result: SuiteResult, left_out: set[str]) -> SuiteResult:
    """*result*, demoted to PARTIAL when it is green over files the commit drops.

    The checks run in the worktree, so a file a domain keeps out of the commit
    is still on disk and importable while they run. A green verdict then
    describes a tree the commit is not, and a commit missing a module its own
    suite imports reads as checked. Red is left alone: it withdraws the claims
    either way, and the commit may well be red too.
    """
    if result.status is not SuiteStatus.GREEN or not left_out:
        return result
    return replace(
        result, status=SuiteStatus.PARTIAL, left_out=tuple(sorted(left_out)),
    )


def should_run(outcomes: list[ItemOutcome], changed: set[str] | None) -> bool:
    """Whether this pass produced anything worth running the repo's checks over.

    Two ways to have nothing to verify, and they are not the same: a pass that
    claimed no fixes has made no assertion to withdraw, and a pass that changed
    no files has left the tree exactly as the last run of these checks found it.
    Either way the run would cost minutes to restate what is already known.

    ``changed is None`` is the unreadable-worktree case, where the pass commits
    nothing — there is no tree state to attribute a result to, so this declines
    rather than running the checks over somebody else's edits.
    """
    if not changed:
        return False
    return any(o.outcome.counts_as_fixed for o in outcomes)


__all__ = [
    "FIX_BASE_ENV",
    "FIX_PATHS_ENV",
    "FIX_BASELINE_ENV",
    "NO_SELECTION_EXIT",
    "TRAIL_ENV",
    "NOT_DECLARED_NOTE",
    "RED_DETAIL",
    "SuiteResult",
    "SuiteStatus",
    "apply_to",
    "checks_trailer",
    "clip_tail",
    "detail_lines",
    "failing_tests",
    "qualify_tally",
    "run",
    "scoped_to",
    "should_run",
    "with_rewrites",
    "with_trailer",
]
