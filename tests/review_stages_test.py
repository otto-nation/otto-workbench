"""Tests for how a multi-phase review announces its stages (`review.steps.ReviewStage`)."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

LIB_DIR = Path(__file__).resolve().parent.parent / "ai" / "lib"
sys.path.insert(0, str(LIB_DIR))

import core.workbench_paths  # noqa: E402
import review.phase_runs  # noqa: E402
import review.steps  # noqa: E402
from core.phases import Phase  # noqa: E402
from core.trail import Trail  # noqa: E402
from review.phases import PhaseResult  # noqa: E402
from review.steps import ReviewStage  # noqa: E402


def _stage_events() -> list[dict]:
    events = []
    for path in sorted(core.workbench_paths.trail_dir().glob("*.jsonl")):
        events += [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [e for e in events if (e.get("data") or {}).get("stage")]


def _job(trail=None):
    return SimpleNamespace(review_file="/nowhere/review.md", trail=trail)


class TestReviewStageOrder:
    def test_the_stages_are_numbered_in_the_order_the_pipeline_runs_them(self):
        assert [(s.name, s.value) for s in ReviewStage] == [
            ("SCAN", 1), ("GROUPS", 2), ("MERGE", 3), ("SYNTHESIS", 4), ("DISPROVE", 5),
        ]


class TestMergeStage:
    def test_the_merge_is_announced_as_stage_three_of_five(self, monkeypatch, capsys):
        monkeypatch.setattr(review.steps, "_phase_merge", lambda *a, **k: "merged")
        monkeypatch.setattr(review.steps, "_is_incremental", lambda job: False)

        result = review.steps._merge_round(_job(), [], [], ())

        assert result == "merged"
        lines = capsys.readouterr().err.splitlines()
        assert lines[0].endswith("[3/5] Merge…")
        assert lines[1].startswith("✓ [3/5] Merge done (")

    def test_the_merge_records_its_place_in_the_job_trail(self, monkeypatch):
        monkeypatch.setattr(review.steps, "_phase_merge", lambda *a, **k: "merged")
        monkeypatch.setattr(review.steps, "_is_incremental", lambda job: False)
        trail = Trail.start(script="test", context={})

        review.steps._merge_round(_job(trail), [], [], ())
        trail.finish()

        events = _stage_events()
        assert [e["event_type"] for e in events] == ["span_start", "span_end"]
        assert [e["data"]["stage"] for e in events] == [
            {"index": 3, "total": 5}, {"index": 3, "total": 5},
        ]


class TestGroupStage:
    def test_a_group_phase_that_raises_is_reported_failed_and_the_error_propagates(
        self, monkeypatch, capsys,
    ):
        def boom(*a, **k):
            raise RuntimeError("pool died")

        monkeypatch.setattr(review.steps, "_phase_group_reviews", boom)

        with pytest.raises(RuntimeError, match="pool died"):
            review.steps._run_group_phase(_job(), [], 0, "", 1, {}, SimpleNamespace())

        err = capsys.readouterr().err
        assert "[2/5] Group review…" in err
        assert "[2/5] Group review failed" in err


class TestScanStage:
    def test_the_scan_runs_under_stage_one_and_the_runner_adds_no_second_announcement(
        self, monkeypatch, capsys,
    ):
        seen = {}

        def fake_run_phase(job, phase, announce, **kw):
            seen["announce"] = announce
            return PhaseResult()

        monkeypatch.setattr(review.steps, "_scan_phase", lambda job: Phase.SCOUT)
        monkeypatch.setattr(review.steps, "_holistic_skip_reason", lambda *a: "")
        monkeypatch.setattr(review.steps, "phase_output_path", lambda *a: "/nowhere/scout.json")
        monkeypatch.setattr(review.steps, "run_phase", fake_run_phase)
        monkeypatch.setattr(review.phase_runs, "record", lambda *a, **k: None)
        monkeypatch.setattr(review.steps, "_write_pipeline_state", lambda *a: None)
        state = SimpleNamespace(scanned=False, done=set())

        review.steps._run_holistic_phase(_job(), 3, state, False)

        assert seen["announce"] == ""
        err = capsys.readouterr().err
        assert "[1/5] Scout…" in err
        assert "[1/5] Scout done" in err


class TestDisproveStage:
    def _patched(self, monkeypatch, counts):
        monkeypatch.setattr(review.steps, "render_body", lambda *a, **k: "body")
        monkeypatch.setattr(review.steps, "run_phase", lambda *a, **k: PhaseResult())
        monkeypatch.setattr(review.phase_runs, "record", lambda *a, **k: None)
        return SimpleNamespace(open_counts=counts)

    def test_a_challenged_gate_runs_as_stage_five(self, monkeypatch, capsys):
        record = self._patched(monkeypatch, {review.steps.SEVERITY_MUST: 2, review.steps.SEVERITY_SHOULD: 1})

        review.steps._phase_disprove(_job(), record)

        err = capsys.readouterr().err
        assert "[5/5] Disprove gate…" in err
        assert "[5/5] Disprove gate done" in err

    def test_a_gate_with_nothing_to_challenge_announces_no_stage(self, monkeypatch, capsys):
        record = self._patched(monkeypatch, {review.steps.SEVERITY_MUST: 0, review.steps.SEVERITY_SHOULD: 0})

        review.steps._phase_disprove(_job(), record)

        assert "[5/5]" not in capsys.readouterr().err
