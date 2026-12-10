"""One stage of a run: announced to the person watching and recorded in the trail.

`stage(label, index, total, trail=)` is the only way a command narrates a
stage. It prints `[2/5] Triage…` through `core.log` when the stage begins and
`[2/5] Triage done (14s)` (or `failed`) when it ends, and opens a `trail.span`
carrying the stage's index and total, so `otto-log show` replays the run the way
it looked live. `stage_line` is the one formatter: the live display and
`core.trail_view` both call it, so a stage reads the same in both.

Progress goes to stderr only, so a command's JSON on stdout is untouched. It is
plain lines rather than a redrawing bar on purpose: these runs are mostly
background jobs, agent captures and CI, where one line per stage is the right
form, and `core.log` already drops colour off a TTY and under `NO_COLOR`.

`label` is the phase's own (`PHASES[phase].label`) so a stage has one name
wherever it is scheduled, logged or reported.

ceiling: stdlib lines, no progress library. Upgrade trigger: live TTY redraw is
wanted, in which case adopt `rich` behind `stage` and keep `stage_line` for the
replay. The span fields (name, duration, `data`) are named so an OpenTelemetry
export would be a mapping.
"""

# doc-group: platform

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from enum import StrEnum

import core.log
import core.suite_watch
from core.trail import NS_PER_MS, Trail, tspan

# The key a stage's index and total ride under in a span's `data`.
STAGE_KEY = "stage"

_MS_PER_SECOND = 1000


class StageState(StrEnum):
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


def stage_line(
    label: str, index: int, total: int, state: StageState,
    duration_ms: int | None = None,
) -> str:
    """The line for one stage in *state*.

    A running stage ends in an ellipsis; a finished one names its outcome and,
    when *duration_ms* is known, how long it took.
    """
    head = f"[{index}/{total}] {label}"
    if state is StageState.RUNNING:
        return f"{head}…"
    took = (
        f" ({core.suite_watch.format_duration(duration_ms // _MS_PER_SECOND)})"
        if duration_ms is not None else ""
    )
    return f"{head} {state.value}{took}"


@contextmanager
def stage(
    label: str, index: int, total: int, *, trail: Trail | None = None,
) -> Iterator[None]:
    """Announce a stage, run the body inside its span, then report the outcome.

    A body that raises is reported `failed` and re-raises: the stage never
    swallows an error, it only says which stage it happened in.
    """
    core.log.info(stage_line(label, index, total, StageState.RUNNING))
    start_ns = time.monotonic_ns()
    data = {STAGE_KEY: {"index": index, "total": total}}
    try:
        with tspan(trail, label, data=data):
            yield
    except BaseException:
        elapsed_ms = (time.monotonic_ns() - start_ns) // NS_PER_MS
        core.log.error(stage_line(label, index, total, StageState.FAILED, elapsed_ms))
        raise
    elapsed_ms = (time.monotonic_ns() - start_ns) // NS_PER_MS
    core.log.ok(stage_line(label, index, total, StageState.DONE, elapsed_ms))


class Stages:
    """A run whose stages are numbered in the order they start.

    For a command whose stage count depends on its flags: `total` is the most
    stages the run can announce, and each `stage(label)` takes the next index. A
    stage the run turns out not to need is never started and is not counted, so
    the last index a run announces can fall short of `total`.
    """

    def __init__(self, total: int, *, trail: Trail | None = None) -> None:
        self._total = total
        self._trail = trail
        self._started = 0

    def stage(self, label: str):
        self._started += 1
        return stage(label, self._started, self._total, trail=self._trail)
