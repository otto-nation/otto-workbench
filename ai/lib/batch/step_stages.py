"""The stage each running batch step is in, read from the trail.

A step runs as an otto-queue job, and the worker exports the job's entry id to
every process in its tree. `core.trail` records that id on each event
(`origin.queue_entry`) and `Job.entry_id` holds it on the run, so the two meet
without a new protocol: the open stage span among the events carrying a running
job's entry id is the stage that step is in.

Only a job the queue says is RUNNING is asked about, so a queued step has no
stage and a finished one keeps none. The trail is read once, and only when
something is running.
"""

# doc-group: batch

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import datetime

import core.stages
import core.trail_query
from batch.model import Item, Run, Step
from otto_queue.model import EntryState


def _running_entries(run: Run, states: Mapping[int, EntryState]) -> dict[int, tuple[str, Step]]:
    """Entry id -> (item key, step) for each step's newest job that is RUNNING."""
    running: dict[int, tuple[str, Step]] = {}
    for item in run.items:
        running.update(_item_running(item, states))
    return running


def _item_running(item: Item, states: Mapping[int, EntryState]) -> dict[int, tuple[str, Step]]:
    newest = {step: item.newest_job(step) for step in {job.step for job in item.jobs}}
    return {job.entry_id: (item.key, step) for step, job in newest.items()
            if states.get(job.entry_id) is EntryState.RUNNING}


def _since(run: Run) -> datetime | None:
    try:
        return datetime.fromisoformat(run.started_at)
    except ValueError:
        return None


def _trail_events(run: Run) -> list[dict]:
    return core.trail_query.load_events(core.trail_query.discover_trails(_since(run)))


def current(
    run: Run, states: Mapping[int, EntryState], *,
    events: Callable[[Run], Iterable[dict]] = _trail_events,
) -> dict[str, dict[str, core.stages.OpenStage]]:
    """Item key -> step name -> open stage, for every running step that has one.

    *states* is the queue's state for each job's entry id. A step with no open
    stage, or one the trail no longer holds, is left out rather than guessed at.
    """
    running = _running_entries(run, states)
    if not running:
        return {}
    by_entry: dict[int, list[dict]] = {entry: [] for entry in running}
    for event in events(run):
        entry = (event.get("origin") or {}).get("queue_entry")
        if entry in by_entry:
            by_entry[entry].append(event)
    found: dict[str, dict[str, core.stages.OpenStage]] = {}
    for entry, (item_key, step) in running.items():
        stage = core.stages.open_stage(by_entry[entry])
        if stage is not None:
            found.setdefault(item_key, {})[step.value] = stage
    return found
