"""The compact document `pr batch status` and a run's last line print.

One builder: `build` is the whole report.

| Section | Content |
|---|---|
| `run` | `id`, `status`, `active` (an indexed job is RUNNING in otto-queue, not a driver lock), `exit_hint`, `hint`, `pending_requests` (requests waiting in its inbox), `failed_requests` (`name` and `error` of each request a drain rejected) |
| `counts` | items by status |
| `items` | non-terminal items only: worktree, branch, `remote_sha`, `pre_rebase_head`, `stacked_on`, `base_ref`, step statuses, `wait_reason`; `pr batch status` adds `stages` |
| `github` | `pr batch status` only: what GitHub says about the run's repos now (see `batch.live`) |
| `sessions` | `pr batch report` only: per-PR findings and session commands (`batch.session_report`) |

On a schema-3 run `pr batch status` reports `counts`, `items[].status` and `items[].steps` as
the queue reads them (`batch.live_status`): a step whose newest job is RUNNING is `running`, a
finished one `done` or `failed`, and an item with a running step is `running`. The run's own
state records none of that. `--full` stays the raw run and carries the same reading as `live`.
It is built from the queue, not from `state.json`, so a consumer watching that file sees no
change for it; poll.

`items[].stages` is `{step: {name, index, total}}`, the stage each *running* step is in
(`batch.step_stages`). It is optional and additive, so `schema_version` does not move:
a consumer that does not know it ignores it, a step with no open stage has no entry, and
a run whose trail was pruned has none. `status --full --stages` carries the same reading as a
top-level `stages` (item key -> step -> stage), opt-in because it parses the trail on every call.

`exit_hint` is what `run`/`--continue` exit with for the run as it stands: 0 once
it is `done` or `cancelled`, 1 when it stopped without settling (interrupted —
`pr batch run --continue` it) or when a stored waiting v1 run has not been
continued, and null while an indexed job is RUNNING.
"""

# doc-group: batch

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence

import batch.live
from batch.live_status import LiveItem
from batch.model import Item, ItemStatus, Run, RunStatus
from batch.store import FailedRequest
import core.exit_codes
from core.stages import OpenStage

SCHEMA_VERSION = 2
EXIT_OK = core.exit_codes.ExitCode.OK
EXIT_FAILED = core.exit_codes.ExitCode.FAILURE
_STATUS_EXIT = {RunStatus.DONE: EXIT_OK, RunStatus.CANCELLED: EXIT_OK}


def exit_code(status: RunStatus) -> int:
    """What `run`/`--continue` exit with for a run that stopped at *status*."""
    return _STATUS_EXIT.get(status, EXIT_FAILED)


def _github_hint(github: dict) -> str:
    counts = [(len(github["owed"]), "with work owed"),
              (len(github["untracked"]), "this run never saw"),
              (len(github["moved"]), "pushed since it ran")]
    said = "; ".join(f"{n} open PR{'' if n == 1 else 's'} {what}" for n, what in counts if n)
    return f"GitHub shows {said} — see `github`, and start a new `pr batch run`"


def _waiting_hint(run: Run, n: int) -> str:
    if n:
        return (f"the run is {run.status.value}; {n} PR{'' if n == 1 else 's'} "
                f"need a session — `pr batch report`")
    return f"the run is {run.status.value}; nothing is left to answer"


def _hint(run: Run, active: bool, github: dict | None = None,
          sessions: list | None = None) -> str:
    if active:
        return "a batch job is running"
    if run.status not in (RunStatus.DONE, RunStatus.CANCELLED):
        return (f"continue with `pr batch run --continue {run.id}` "
                f"(`pr batch report`)")
    if batch.live.owes(github):
        return f"the run is {run.status.value}; {_github_hint(github)}"
    if sessions is not None:
        return _waiting_hint(run, len(sessions))
    n = sum(1 for i in run.items if i.status is ItemStatus.NEEDS_SESSION)
    if n:
        return _waiting_hint(run, n)
    if any(i.findings for i in run.items):
        return f"the run is {run.status.value}; findings remain — `pr batch report`"
    return f"the run is {run.status.value}; nothing is left to answer"


def _status_of(item: Item, live: Mapping[str, LiveItem] | None) -> ItemStatus:
    seen = (live or {}).get(item.key)
    return seen.status if seen else item.status


def _item_view(item: Item, stages: Mapping[str, Mapping[str, OpenStage]] | None = None,
               live: Mapping[str, LiveItem] | None = None) -> dict:
    seen = (live or {}).get(item.key)
    view = {"pr": item.key, "status": _status_of(item, live).value, "worktree": item.worktree,
            "branch": item.branch, "remote_sha": item.remote_sha,
            "pre_rebase_head": item.pre_rebase_head, "stacked_on": item.stacked_on,
            "base_ref": item.base_ref, "wait_reason": item.wait_reason,
            "steps": {r.step.value: (seen.steps[r.step] if seen else r.status).value
                      for r in item.steps}}
    if stages is not None and stages.get(item.key):
        view["stages"] = stages_view(stages)[item.key]
    return view


def stages_view(stages: Mapping[str, Mapping[str, OpenStage]]) -> dict[str, dict[str, dict]]:
    """*stages* (`batch.step_stages.current`) as JSON: item key -> step -> `{name, index, total}`."""
    return {key: {step: found.to_dict() for step, found in steps.items()}
            for key, steps in stages.items()}


def build(run: Run, *, active: bool,
          pending_requests: int = 0,
          failed_requests: Sequence[FailedRequest] = (),
          github: dict | None = None,
          sessions: list | None = None,
          stages: Mapping[str, Mapping[str, OpenStage]] | None = None,
          live: Mapping[str, LiveItem] | None = None) -> dict:
    """The whole report. *active* is whether an indexed job is RUNNING, not a driver.

    *live* is item key -> status and step statuses as the queue reads
    (`batch.live_status.current`); None, or an item with no entry, reports what
    the run recorded. `counts` and `items[].status` and `items[].steps` use it.

    *github* is the `batch.live` section; None leaves the key out, which is
    what a `run_summary` event carries.
    *sessions* is the per-PR session list; None leaves the key out.
    *stages* is item key -> step -> open stage (`batch.step_stages.current`);
    None, or an item with no entry, leaves `stages` out of that item.

    *pending_requests* is how many requests wait in the run's inbox, and
    *failed_requests* lists the ones a drain rejected. Both are reported under
    `run`.
    """
    report = {
        "schema_version": SCHEMA_VERSION,
        "run": {"id": run.id, "status": run.status.value, "active": active,
                "exit_hint": None if active else exit_code(run.status),
                "hint": _hint(run, active, github, sessions),
                "pending_requests": pending_requests,
                "failed_requests": [{"name": f.name, "error": f.error}
                                    for f in failed_requests]},
        "counts": {"items": dict(Counter(_status_of(i, live).value for i in run.items))},
        "items": [_item_view(i, stages, live) for i in run.items if not i.terminal],
    }
    if github is not None:
        report["github"] = github
    if sessions is not None:
        report["sessions"] = sessions
    return report
