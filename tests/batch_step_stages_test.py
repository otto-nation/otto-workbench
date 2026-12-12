"""`pr batch status` names the stage each running step is in."""

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import batch.queue_entries  # noqa: E402
import batch.report  # noqa: E402
import batch.scheduler  # noqa: E402
import batch.step_stages  # noqa: E402
import cli.pr  # noqa: E402
import core.trail_query  # noqa: E402
from batch.model import (STEP_ORDER, Item, ItemStatus, Job, Run,  # noqa: E402
                         RunStatus, Step, StepRecord)
from batch.plan import PlanRow, StepNeed  # noqa: E402
from batch_session_support import seed  # noqa: E402
from core.stages import OpenStage  # noqa: E402
from otto_queue.model import EntryState  # noqa: E402


def _item(n, jobs):
    return Item(key=f"o/r#{n}", repo="o/r", repo_dir="/r", pr=n, branch=f"b{n}", head_sha="s",
                worktree=f"/wt/b{n}", status=ItemStatus.RUNNING,
                steps=[StepRecord(s) for s in STEP_ORDER], jobs=jobs)


def _run(*items):
    return Run(id="r1", started_at="2026-12-10T10:00:00+00:00", steps=list(STEP_ORDER), pool=1,
               auto_publish=[], status=RunStatus.RUNNING, items=list(items))


def _stage_events(entry, name="Triage", index=2, total=4, *, ended=False):
    origin = {"queue_entry": entry}
    base = {"span": name, "action": name, "invocation": f"inv{entry}", "origin": origin,
            "data": {"stage": {"index": index, "total": total}}}
    events = [{**base, "event_type": "span_start"}]
    return events + [{**base, "event_type": "span_end"}] if ended else events


def _current(run, states, events):
    return batch.step_stages.current(run, states, events=lambda _run: events)


def test_a_running_step_reports_its_open_stage():
    run = _run(_item(1, [Job(Step.COMMENTS, 11)]))
    found = _current(run, {11: EntryState.RUNNING}, _stage_events(11))
    assert found == {"o/r#1": {"comments": OpenStage("Triage", 2, 4)}}


def test_a_queued_step_has_no_stage_even_if_the_trail_has_events_for_it():
    run = _run(_item(1, [Job(Step.COMMENTS, 11)]))
    assert _current(run, {11: EntryState.QUEUED}, _stage_events(11)) == {}


def test_events_from_another_entry_do_not_leak_into_the_step():
    run = _run(_item(1, [Job(Step.COMMENTS, 11)]), _item(2, [Job(Step.REVIEW, 12)]))
    found = _current(run, {11: EntryState.RUNNING, 12: EntryState.RUNNING},
                     _stage_events(12, "Scan", 1, 5))
    assert found == {"o/r#2": {"review": OpenStage("Scan", 1, 5)}}


def test_only_the_newest_job_of_a_step_is_asked_about():
    run = _run(_item(1, [Job(Step.CI, 5), Job(Step.CI, 6)]))
    states = {5: EntryState.RUNNING, 6: EntryState.FAILED}
    assert _current(run, states, _stage_events(5)) == {}


def test_a_running_step_whose_stages_have_all_ended_has_no_entry():
    run = _run(_item(1, [Job(Step.CI, 5)]))
    assert _current(run, {5: EntryState.RUNNING}, _stage_events(5, ended=True)) == {}


def test_the_trail_is_not_read_when_nothing_is_running():
    run = _run(_item(1, [Job(Step.CI, 5)]))

    def boom(_run):
        raise AssertionError("trail read with nothing running")

    assert batch.step_stages.current(run, {5: EntryState.DONE}, events=boom) == {}


def test_the_report_lists_a_running_steps_stage_beside_its_status():
    run = _run(_item(1, [Job(Step.COMMENTS, 11)]))
    stages = _current(run, {11: EntryState.RUNNING}, _stage_events(11))
    doc = batch.report.build(run, active=True, stages=stages)
    assert doc["items"][0]["stages"] == {"comments": {"name": "Triage", "index": 2, "total": 4}}
    assert doc["items"][0]["steps"]["comments"] == "pending"
    assert doc["schema_version"] == 2


def test_the_report_has_no_stages_key_without_them():
    run = _run(_item(1, []))
    assert "stages" not in batch.report.build(run, active=True)["items"][0]
    assert "stages" not in batch.report.build(run, active=True, stages={})["items"][0]


def _main(argv):
    try:
        return cli.pr.main(list(argv), bin_dir=REPO_ROOT / "ai" / "bin")
    except SystemExit as exc:
        return exc.code


def _saved_run_with_a_running_comments_job(monkeypatch):
    rows = [PlanRow("o/r", "/r", 1, "t", "b", "h", False, {Step.COMMENTS: StepNeed(True, "x")})]
    run = batch.scheduler.new_run(rows, steps=[Step.COMMENTS], selected=None, pool=1)
    run.id = "stg1"
    run.status = RunStatus.WAITING
    run.items[0].jobs = [Job(step=Step.COMMENTS, entry_id=11, submitted_at="t")]
    monkeypatch.setattr(batch.queue_entries.QueueEntries, "states",
                        lambda self, ids: {i: EntryState.RUNNING for i in ids})
    monkeypatch.setattr(core.trail_query, "discover_trails", lambda since: [])
    monkeypatch.setattr(core.trail_query, "load_events", lambda trails: _stage_events(11))
    return seed(run)


def test_status_full_stages_adds_the_running_steps_stage(monkeypatch, capsys):
    run = _saved_run_with_a_running_comments_job(monkeypatch)
    assert _main(["batch", "status", run.id, "--full", "--stages"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["stages"] == {run.items[0].key: {"comments": {"name": "Triage", "index": 2, "total": 4}}}


def test_status_full_leaves_the_trail_unread_without_stages(monkeypatch, capsys):
    run = _saved_run_with_a_running_comments_job(monkeypatch)
    assert _main(["batch", "status", run.id, "--full"]) == 0
    assert "stages" not in json.loads(capsys.readouterr().out)


def test_stages_without_full_is_refused(monkeypatch, capsys):
    run = _saved_run_with_a_running_comments_job(monkeypatch)
    assert _main(["batch", "status", run.id, "--stages"]) != 0
    assert "--stages adds to --full" in capsys.readouterr().err
