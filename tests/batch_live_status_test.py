"""A schema-3 run reports what the queue says its steps are doing."""

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import batch.live_status  # noqa: E402
import batch.model  # noqa: E402
import batch.plan  # noqa: E402
import batch.queue_entries  # noqa: E402
import batch.report  # noqa: E402
import batch.scheduler  # noqa: E402
import batch.session_report  # noqa: E402
import cli.pr  # noqa: E402
from batch.model import (STEP_ORDER, Item, ItemStatus, Job, Run, RunStatus,  # noqa: E402
                         Step, StepRecord, StepStatus)
from batch.plan import PlanRow, StepNeed  # noqa: E402
from batch_report_support import make_item, make_run, no_debt  # noqa: E402
from batch_session_support import seed  # noqa: E402
from otto_queue.model import EntryState  # noqa: E402

BIN_DIR = REPO_ROOT / "ai" / "bin"


def _item(jobs, *, status=ItemStatus.QUEUED, steps=None):
    records = steps if steps is not None else [StepRecord(s) for s in STEP_ORDER]
    return Item(key="o/r#1", repo="o/r", repo_dir="/r", pr=1, branch="b", head_sha="s",
                worktree="/wt", status=status, steps=records, jobs=jobs)


def _run(item, *, schema_version=3):
    return Run(id="r1", started_at="2026-12-10T10:00:00+00:00", steps=list(STEP_ORDER), pool=1,
               auto_publish=[], status=RunStatus.RUNNING, items=[item],
               schema_version=schema_version)


def _live(item, states, **kw):
    return batch.live_status.current(_run(item, **kw), states)["o/r#1"]


def test_a_step_with_a_running_job_is_running_and_so_is_its_item():
    live = _live(_item([Job(Step.CI, 5)]), {5: EntryState.RUNNING})
    assert live.steps[Step.CI] is StepStatus.RUNNING
    assert live.steps[Step.REBASE] is StepStatus.PENDING
    assert live.status is ItemStatus.RUNNING


@pytest.mark.parametrize("state, expected", [
    (EntryState.DONE, StepStatus.DONE),
    (EntryState.FAILED, StepStatus.FAILED),
    (EntryState.CANCELLED, StepStatus.INTERRUPTED),
    (EntryState.TEMPFAIL, StepStatus.INTERRUPTED),
])
def test_a_finished_job_gives_its_step_the_matching_status(state, expected):
    live = _live(_item([Job(Step.CI, 5)]), {5: state})
    assert live.steps[Step.CI] is expected
    assert live.status is ItemStatus.QUEUED


def test_a_queued_job_or_no_job_leaves_the_recorded_status():
    live = _live(_item([Job(Step.CI, 5)]), {5: EntryState.QUEUED})
    assert live.steps[Step.CI] is StepStatus.PENDING
    steps = [StepRecord(Step.CI, StepStatus.SKIPPED), StepRecord(Step.REVIEW)]
    assert _live(_item([], steps=steps), {}).steps == {
        Step.CI: StepStatus.SKIPPED, Step.REVIEW: StepStatus.PENDING}


def test_only_the_newest_job_of_a_step_counts():
    jobs = [Job(Step.CI, 5), Job(Step.CI, 6)]
    assert _live(_item(jobs), {5: EntryState.RUNNING, 6: EntryState.FAILED}
                 ).steps[Step.CI] is StepStatus.FAILED
    assert _live(_item(jobs), {5: EntryState.FAILED, 6: EntryState.RUNNING}
                 ).steps[Step.CI] is StepStatus.RUNNING


def test_an_item_that_is_not_busy_stays_as_recorded_while_a_step_runs():
    live = _live(_item([Job(Step.CI, 5)], status=ItemStatus.NEEDS_SESSION),
                 {5: EntryState.RUNNING})
    assert live.steps[Step.CI] is StepStatus.RUNNING
    assert live.status is ItemStatus.NEEDS_SESSION


def _two_step_item(**kw):
    steps = [StepRecord(Step.CI), StepRecord(Step.REVIEW, StepStatus.SKIPPED)]
    return _item([Job(Step.CI, 5)], steps=steps, **kw)


def test_an_item_whose_wanted_steps_are_all_done_is_done():
    live = _live(_two_step_item(), {5: EntryState.DONE})
    assert live.steps == {Step.CI: StepStatus.DONE, Step.REVIEW: StepStatus.SKIPPED}
    assert live.status is ItemStatus.DONE


def test_an_item_with_a_wanted_step_not_yet_done_is_not_done():
    steps = [StepRecord(Step.CI), StepRecord(Step.REVIEW)]
    live = _live(_item([Job(Step.CI, 5)], steps=steps), {5: EntryState.DONE})
    assert live.status is ItemStatus.QUEUED
    assert _live(_two_step_item(), {5: EntryState.FAILED}).status is ItemStatus.QUEUED


def test_an_item_holding_a_finding_is_not_done_when_its_steps_are():
    item = _two_step_item()
    item.findings = [batch.model.Finding(batch.model.FindingReason.CONFLICT_HANDWRITTEN, "rebase")]
    assert _live(item, {5: EntryState.DONE}).status is ItemStatus.QUEUED


def test_an_item_with_no_steps_is_not_done():
    assert _live(_item([], steps=[]), {}).status is ItemStatus.QUEUED


def test_a_run_saved_before_schema_3_is_left_as_recorded():
    run = _run(_item([Job(Step.CI, 5)]), schema_version=2)
    assert batch.live_status.current(run, {5: EntryState.RUNNING}) == {}


def test_the_report_uses_the_queue_reading_for_counts_status_and_steps():
    run = _run(_item([Job(Step.CI, 5)]))
    live = batch.live_status.current(run, {5: EntryState.RUNNING})
    doc = batch.report.build(run, active=True, live=live)
    assert doc["counts"]["items"] == {"running": 1}
    assert doc["items"][0]["status"] == "running"
    assert doc["items"][0]["steps"]["ci"] == "running"


def test_the_report_without_it_says_what_the_run_recorded():
    doc = batch.report.build(_run(_item([Job(Step.CI, 5)])), active=True)
    assert doc["counts"]["items"] == {"queued": 1}
    assert doc["items"][0]["status"] == "queued"
    assert doc["items"][0]["steps"]["ci"] == "pending"


def _main(argv):
    try:
        return cli.pr.main(list(argv), bin_dir=BIN_DIR)
    except SystemExit as exc:
        return exc.code


def _saved_run_with_a_running_ci_job(monkeypatch, *, held_in=None):
    rows = [PlanRow("o/r", "/r", 1, "t", "b", "h", False, {Step.CI: StepNeed(True, "x")})]
    run = batch.scheduler.new_run(rows, steps=[Step.CI], selected=None, pool=1)
    run.id = "live1"
    run.status = RunStatus.WAITING
    run.items[0].jobs = [Job(step=Step.CI, entry_id=7, submitted_at="t")]
    if held_in is not None:
        run.items[0].worktree = str(held_in)
        run.items[0].pre_rebase_head = "p0"
        run.items[0].findings = [_stale_finding()]
    monkeypatch.setattr(batch.queue_entries.QueueEntries, "states",
                        lambda self, ids: {i: EntryState.RUNNING for i in ids})
    return seed(run)


def test_status_reports_the_queue_reading(monkeypatch, capsys):
    run = _saved_run_with_a_running_ci_job(monkeypatch)
    assert _main(["batch", "status", run.id, "--offline"]) == 0
    item = json.loads(capsys.readouterr().out)["items"][0]
    assert (item["status"], item["steps"]) == ("running", {"ci": "running"})


def test_status_full_keeps_the_run_raw_and_adds_the_reading_beside_it(monkeypatch, capsys):
    run = _saved_run_with_a_running_ci_job(monkeypatch)
    assert _main(["batch", "status", run.id, "--full"]) == 0
    doc = json.loads(capsys.readouterr().out)
    recorded = doc["run"]["items"][0]
    assert (recorded["status"], recorded["steps"][0]["status"]) == ("queued", "pending")
    assert doc["live"] == {recorded["key"]: {"status": "running", "steps": {"ci": "running"}}}


def _stale_finding():
    return batch.model.Finding(reason=batch.model.FindingReason.STALE_GENERATED, step="rebase",
                               files=["a.pb.go"])


def test_a_session_entry_states_what_the_queue_reads(tmp_path):
    item = make_item(1, worktree=str(tmp_path), pre_rebase_head="p0", status=ItemStatus.QUEUED,
                     findings=[_stale_finding()])
    live = {item.key: batch.live_status.LiveItem(ItemStatus.RUNNING, {})}
    seen = batch.session_report.sessions(make_run([item]), closeout=no_debt, tree=None, live=live)
    assert seen[0].state == "running"
    recorded = batch.session_report.sessions(make_run([item]), closeout=no_debt, tree=None)
    assert recorded[0].state == "queued"


def test_batch_report_states_what_the_queue_reads(monkeypatch, capsys, tmp_path):
    run = _saved_run_with_a_running_ci_job(monkeypatch, held_in=tmp_path)
    monkeypatch.setattr(batch.plan, "closeout_debt", no_debt)
    assert _main(["batch", "report", run.id, "--format", "json", "--offline"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["counts"]["items"] == {"running": 1}
    assert doc["items"][0]["steps"] == {"ci": "running"}
    assert [s["state"] for s in doc["sessions"]] == ["running"]
