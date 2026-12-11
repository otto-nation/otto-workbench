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

A stage ends `failed` when its body raises, and also when a body that returned a
status instead of raising records it: `with stage(...) as st: rc = st.result(run())`.
The same verdict is on the span's end event, so `otto-log show <invocation>`
replays it. `Stages` numbers a command's stages in the order they start, so a
stage the run does not need takes no index and the last index can fall short of
`total`. `pr batch status` serves the stage each running step is in, read back
with `open_stage` (`batch.step_stages`). Colour is dropped off a TTY and when
`NO_COLOR` is set to a non-empty value.

ceiling: stdlib lines, no progress library. Upgrade trigger: live TTY redraw is
wanted, in which case adopt `rich` behind `stage` and keep `stage_line` for the
replay. The span fields (name, duration, `data`) are named so an OpenTelemetry
export would be a mapping.
"""

# doc-group: platform

from __future__ import annotations

import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum

import core.log
import core.suite_watch
from core.trail import NS_PER_MS, EventType, SpanOutcome, Trail, tspan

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
) -> Iterator[SpanOutcome]:
    """Announce a stage, run the body inside its span, then report the outcome.

    A body that raises is reported `failed` and re-raises: the stage never
    swallows an error, it only says which stage it happened in. A body that
    finishes with a non-zero status has not raised, so it takes the yielded
    outcome and wraps the call: `with stage(...) as st: rc = st.result(run())`
    reports `failed` for a non-zero `rc` and `done` for zero, and the trail's end
    event carries the same verdict.
    """
    core.log.info(stage_line(label, index, total, StageState.RUNNING))
    start_ns = time.monotonic_ns()
    data = {STAGE_KEY: {"index": index, "total": total}}
    outcome = SpanOutcome()
    try:
        with tspan(trail, label, data=data, outcome=outcome):
            yield outcome
    except BaseException:
        elapsed_ms = (time.monotonic_ns() - start_ns) // NS_PER_MS
        core.log.error(stage_line(label, index, total, StageState.FAILED, elapsed_ms))
        raise
    elapsed_ms = (time.monotonic_ns() - start_ns) // NS_PER_MS
    if outcome.failed:
        core.log.error(stage_line(label, index, total, StageState.FAILED, elapsed_ms))
        return
    core.log.ok(stage_line(label, index, total, StageState.DONE, elapsed_ms))


@dataclass(frozen=True)
class OpenStage:
    """A stage that has started and not ended."""

    name: str
    index: int
    total: int

    def to_dict(self) -> dict:
        return {"name": self.name, "index": self.index, "total": self.total}


def _stage_event(event: dict) -> tuple[bool, tuple, OpenStage] | None:
    """(is an end, pairing key, the stage) for a stage span event; None for any other."""
    info = (event.get("data") or {}).get(STAGE_KEY)
    kind = event.get("event_type")
    if not isinstance(info, dict) or kind not in (EventType.SPAN_START, EventType.SPAN_END):
        return None
    name = event.get("span") or event.get("action", "")
    found = OpenStage(name, info.get("index", 0), info.get("total", 0))
    key = (event.get("invocation"), name, found.index, found.total)
    return kind == EventType.SPAN_END, key, found


def open_stage(events: Iterable[dict]) -> OpenStage | None:
    """The most recently started stage in *events* that has no end yet.

    *events* are trail events in the order they were written. A stage's end
    closes the latest open start of the same invocation, name and position, so
    a repeated label never closes a different stage; a stage whose process died
    leaves its start open, which is why the caller picks the events of the run
    it is asking about rather than trusting the whole trail.
    """
    still_open: list[tuple[tuple, OpenStage]] = []
    for event in events:
        parsed = _stage_event(event)
        if parsed is None:
            continue
        ended, key, found = parsed
        if not ended:
            still_open.append((key, found))
            continue
        match = next((i for i in range(len(still_open) - 1, -1, -1)
                      if still_open[i][0] == key), None)
        if match is not None:
            del still_open[match]
    return still_open[-1][1] if still_open else None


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
        """The next stage, as a context manager yielding its `SpanOutcome`."""
        self._started += 1
        return stage(label, self._started, self._total, trail=self._trail)
