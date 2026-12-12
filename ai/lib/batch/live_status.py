"""What a schema-3 run's items and steps are doing now, read from the queue.

A schema-3 run submits otto-queue jobs and exits (`batch.orchestrate`), so
nothing in the run's own state moves a step off `pending` or an item off
`queued`: the queue is where a job is waiting, running, done or failed, and
`batch.ready` already decides readiness from it. `current` applies the same
reading to what the report says, so a consumer sees a running step as running.

Nothing is written back. `state.json` keeps what the run recorded; this is a
view built from the run and the queue's states for its jobs, passed in as
`step_stages.current` takes them so one read of the ledger serves both.

A step maps from the state of its newest job: RUNNING and DONE and FAILED as
they read, CANCELLED and TEMPFAIL as `interrupted`, QUEUED or no job as the
status the run recorded. An item still queued or waiting on the run's record
is `running` while any of its steps is, and `done` once every step it wanted is
done and it holds no finding; any other item keeps its recorded status. A run
saved before schema 3 is left as recorded, since its own scheduler wrote those
statuses.
"""

# doc-group: batch

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from batch.model import BUSY_ITEM, Item, ItemStatus, Run, Step, StepStatus
from otto_queue.model import EntryState

_SCHEMA_WITH_QUEUE_STATUS = 3

_STEP_FOR_ENTRY = {
    EntryState.RUNNING: StepStatus.RUNNING,
    EntryState.DONE: StepStatus.DONE,
    EntryState.FAILED: StepStatus.FAILED,
    EntryState.CANCELLED: StepStatus.INTERRUPTED,
    EntryState.TEMPFAIL: StepStatus.INTERRUPTED,
}


@dataclass(frozen=True)
class LiveItem:
    """One item's status and each of its steps' status, as the queue reads."""

    status: ItemStatus
    steps: Mapping[Step, StepStatus]

    def to_dict(self) -> dict:
        return {"status": self.status.value,
                "steps": {step.value: status.value for step, status in self.steps.items()}}


def _newest_state(item: Item, step: Step, states: Mapping[int, EntryState]) -> EntryState | None:
    job = item.newest_job(step)
    return states.get(job.entry_id) if job else None


def _settled(item: Item, steps: Mapping[Step, StepStatus]) -> bool:
    """True when every step the run wanted is done and nothing is left to answer."""
    wanted = [status for status in steps.values() if status is not StepStatus.SKIPPED]
    return bool(wanted) and all(s is StepStatus.DONE for s in wanted) and not item.findings


def _item_status(item: Item, steps: Mapping[Step, StepStatus]) -> ItemStatus:
    if item.status not in BUSY_ITEM:
        return item.status
    if StepStatus.RUNNING in steps.values():
        return ItemStatus.RUNNING
    return ItemStatus.DONE if _settled(item, steps) else item.status


def _item_view(item: Item, states: Mapping[int, EntryState]) -> LiveItem:
    steps = {}
    for rec in item.steps:
        state = _newest_state(item, rec.step, states)
        steps[rec.step] = _STEP_FOR_ENTRY.get(state, rec.status)
    return LiveItem(_item_status(item, steps), steps)


def status_of(item: Item, live: Mapping[str, LiveItem] | None) -> ItemStatus:
    """*item*'s status as the queue reads it in *live*, else as the run recorded it."""
    seen = (live or {}).get(item.key)
    return seen.status if seen else item.status


def current(run: Run, states: Mapping[int, EntryState]) -> dict[str, LiveItem]:
    """Item key -> its status and step statuses as the queue reads, for every item of *run*.

    Empty for a run saved before schema 3, which leaves every status as recorded.
    """
    if run.schema_version < _SCHEMA_WITH_QUEUE_STATUS:
        return {}
    return {item.key: _item_view(item, states) for item in run.items}
