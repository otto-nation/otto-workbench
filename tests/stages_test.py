"""Tests for core.stages: the one owner of how a stage is announced and recorded."""

import json
import sys
from pathlib import Path

import pytest

LIB_DIR = Path(__file__).resolve().parent.parent / "ai" / "lib"
sys.path.insert(0, str(LIB_DIR))

import core.stages  # noqa: E402
import core.trail_view  # noqa: E402
import core.workbench_paths  # noqa: E402
from core.stages import StageState, stage, stage_line  # noqa: E402
from core.trail import Trail  # noqa: E402


def _read_events() -> list[dict]:
    root = core.workbench_paths.trail_dir()
    events = []
    for path in sorted(root.glob("*.jsonl")):
        events += [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return events


def _span_events(label: str) -> list[dict]:
    return [e for e in _read_events() if e.get("span") == label]


class TestStageLine:
    def test_a_running_stage_names_its_place_and_ends_in_an_ellipsis(self):
        assert stage_line("Triage", 2, 5, StageState.RUNNING) == "[2/5] Triage…"

    def test_a_finished_stage_names_its_outcome_and_how_long_it_took(self):
        assert stage_line("Triage", 2, 5, StageState.DONE, 14_000) == "[2/5] Triage done (14s)"

    def test_a_failed_stage_says_so(self):
        assert stage_line("Triage", 2, 5, StageState.FAILED, 3_000) == "[2/5] Triage failed (3s)"

    def test_a_finished_stage_with_no_duration_omits_the_parenthesis(self):
        assert stage_line("Triage", 2, 5, StageState.DONE) == "[2/5] Triage done"

    def test_a_minute_or_more_reads_in_minutes(self):
        assert stage_line("Verify", 1, 3, StageState.DONE, 125_000) == "[1/3] Verify done (2m05s)"


class TestStageNarration:
    def test_it_announces_the_start_then_the_end_on_stderr_only(self, capsys):
        with stage("Triage", 2, 5):
            pass
        captured = capsys.readouterr()
        assert captured.out == ""
        lines = captured.err.splitlines()
        assert len(lines) == 2
        assert lines[0].endswith("[2/5] Triage…")
        assert lines[1].startswith("✓ [2/5] Triage done (")

    def test_a_raising_body_is_reported_failed_and_the_error_propagates(self, capsys):
        with pytest.raises(ValueError, match="boom"):
            with stage("Triage", 2, 5):
                raise ValueError("boom")
        err = capsys.readouterr().err.splitlines()
        assert err[-1].startswith("✗ [2/5] Triage failed (")

    def test_it_runs_the_body_with_no_trail(self, capsys):
        ran = []
        with stage("Triage", 1, 1, trail=None):
            ran.append(True)
        assert ran == [True]
        assert "[1/1] Triage…" in capsys.readouterr().err


class TestStageRecord:
    def test_both_span_events_carry_the_stage_position(self):
        trail = Trail.start(script="test", context={})
        with stage("Triage", 2, 5, trail=trail):
            pass
        trail.finish()
        start, end = _span_events("Triage")
        assert start["event_type"] == "span_start"
        assert start["data"] == {"stage": {"index": 2, "total": 5}}
        assert end["event_type"] == "span_end"
        assert end["data"] == {"stage": {"index": 2, "total": 5}}

    def test_a_failed_stage_marks_its_end_event(self):
        trail = Trail.start(script="test", context={})
        with pytest.raises(RuntimeError):
            with stage("Triage", 2, 5, trail=trail):
                raise RuntimeError("boom")
        trail.finish()
        _start, end = _span_events("Triage")
        assert end["data"] == {"stage": {"index": 2, "total": 5}, "failed": True}


class TestStageReplay:
    @staticmethod
    def _run_failing_stage(trail: Trail) -> None:
        with pytest.raises(RuntimeError):
            with stage("Triage", 2, 5, trail=trail):
                raise RuntimeError("boom")

    @staticmethod
    def _run_passing_stage(trail: Trail) -> None:
        with stage("Triage", 2, 5, trail=trail):
            pass

    def _show(self, capsys, *, fail: bool) -> str:
        trail = Trail.start(script="test", context={})
        (self._run_failing_stage if fail else self._run_passing_stage)(trail)
        trail.finish()
        capsys.readouterr()
        core.trail_view.show(trail.invocation)
        return capsys.readouterr().out

    def test_show_replays_a_stage_in_the_live_format(self, capsys):
        out = self._show(capsys, fail=False)
        assert "[2/5] Triage…" in out
        assert "[2/5] Triage done (" in out

    def test_show_does_not_repeat_the_duration_in_the_raw_form(self, capsys):
        out = self._show(capsys, fail=False)
        end_line = next(line for line in out.splitlines() if "Triage done" in line)
        assert "ms)" not in end_line

    def test_show_replays_a_failed_stage_as_failed(self, capsys):
        out = self._show(capsys, fail=True)
        assert "[2/5] Triage failed (" in out

    def test_a_span_that_is_not_a_stage_keeps_the_raw_form(self, capsys):
        trail = Trail.start(script="test", context={})
        with trail.span("post_review"):
            pass
        trail.finish()
        capsys.readouterr()
        core.trail_view.show(trail.invocation)
        out = capsys.readouterr().out
        end_line = next(line for line in out.splitlines() if "span_end" in line)
        assert "post_review" in end_line
        assert "ms)" in end_line


class TestStagesSequence:
    def test_stages_take_the_next_index_in_the_order_they_start(self, capsys):
        run = core.stages.Stages(3)
        with run.stage("Fetch"):
            pass
        with run.stage("Fix pass"):
            pass
        lines = [ln for ln in capsys.readouterr().err.splitlines() if ln.endswith("…")]
        assert [ln.split("] ")[0].split("[")[1] for ln in lines] == ["1/3", "2/3"]

    def test_a_stage_the_run_never_starts_leaves_the_total_standing(self, capsys):
        run = core.stages.Stages(4)
        with run.stage("Fetch"):
            pass
        assert "[1/4] Fetch…" in capsys.readouterr().err

    def test_each_stage_is_recorded_with_its_own_position(self):
        trail = Trail.start(script="test", context={})
        run = core.stages.Stages(2, trail=trail)
        with run.stage("Fetch"):
            pass
        with run.stage("Triage"):
            pass
        trail.finish()
        starts = {
            e["span"]: e["data"]["stage"]
            for e in _read_events() if e.get("event_type") == "span_start" and e.get("span") in {"Fetch", "Triage"}
        }
        assert starts == {"Fetch": {"index": 1, "total": 2}, "Triage": {"index": 2, "total": 2}}
