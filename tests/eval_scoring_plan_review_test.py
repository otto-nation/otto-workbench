"""Tests for eval.scoring_plan_review: the report reader, the scores, the prompt and the task.

The task runs against a case built in the test's own directory, so none of this
needs the corpus or a model.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import agent.backend
from core.phases import Phase
from eval.scoring import RunOutcome
from eval.scoring_plan_review import (
    ACCEPT_PRECISION, ACCEPT_RECALL, MIN_GAIN, PLAN_FILE, DefectKind, PlanReviewTask,
    PlantedDefect, Report, build_prompt, parse_defects, read_reports, score_reports,
)
from eval.task import RunOptions, get_task

ANCHORS = {"open-choice": "whichever is easier", "no-file-list": "the relevant modules"}


@pytest.fixture(autouse=True)
def _a_configured_model(monkeypatch, tmp_path):
    monkeypatch.setenv("WORKBENCH_AI_MODEL", "claude-sonnet-5")
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))


def _case(tmp_path: Path, kinds=("open-choice", "no-file-list")) -> Path:
    case = tmp_path / "case"
    (case / "src").mkdir(parents=True)
    (case / "src" / PLAN_FILE).write_text("Pick whichever is easier.\nUpdate the relevant modules.\n")
    (case / "src" / "store.py").write_text("class Store: ...\n")
    (case / "manifest.json").write_text(json.dumps({
        "name": "c", "task": "plan-review",
        "defects": [{"kind": k, "anchor": ANCHORS[k]} for k in kinds],
    }))
    return case


def _perfect(defects):
    return [Report(d.kind.value, f"... {d.anchor} ...") for d in defects]


class TestParseDefects:
    def test_a_control_has_none(self):
        assert parse_defects({}) == []

    def test_an_unknown_kind_is_refused(self):
        with pytest.raises(ValueError):
            parse_defects({"defects": [{"kind": "vibes", "anchor": "x"}]})

    @pytest.mark.parametrize("anchor", ["", "   \n "])
    def test_an_anchor_that_matches_everything_is_refused(self, anchor):
        with pytest.raises(ValueError, match="empty anchor"):
            parse_defects({"defects": [{"kind": "open-choice", "anchor": anchor}]})


class TestScoring:
    DEFECTS = [PlantedDefect(DefectKind.OPEN_CHOICE, "whichever is easier"),
               PlantedDefect(DefectKind.NO_FILE_LIST, "the relevant modules")]

    def test_a_perfect_reviewer_scores_one(self):
        assert score_reports(self.DEFECTS, _perfect(self.DEFECTS)) == (1.0, 1.0)

    def test_a_reviewer_that_finds_nothing_misses_everything_and_is_never_wrong(self):
        assert score_reports(self.DEFECTS, []) == (0.0, 1.0)

    def test_a_control_scores_one_for_a_silent_reviewer_and_zero_precision_for_noise(self):
        assert score_reports([], []) == (1.0, 1.0)
        assert score_reports([], [Report("open-choice", "anything")]) == (1.0, 0.0)

    def test_the_kind_must_agree(self):
        wrong = [Report("missing-api", "pick whichever is easier")]
        assert score_reports(self.DEFECTS, wrong) == (0.0, 0.0)

    def test_the_quote_must_hold_the_anchor_ignoring_case_and_whitespace(self):
        report = [Report("open-choice", "Pick   WHICHEVER\nis easier, later")]
        assert score_reports(self.DEFECTS, report) == (0.5, 1.0)

    def test_two_reports_cannot_claim_one_defect(self):
        twice = [Report("open-choice", "whichever is easier")] * 2
        assert score_reports(self.DEFECTS, twice) == (0.5, 0.5)

    def test_one_report_cannot_claim_two_defects(self):
        both = [Report("open-choice", "whichever is easier; the relevant modules")]
        assert score_reports(self.DEFECTS, both) == (0.5, 1.0)

    def test_noise_beside_a_perfect_review_costs_precision_only(self):
        noise = [Report(kind.value, "the whole plan") for kind in DefectKind]
        recall, precision = score_reports(self.DEFECTS, _perfect(self.DEFECTS) + noise)
        assert recall == 1.0
        assert precision < 1.0


def test_the_accept_thresholds_are_fixed_before_a_run_and_are_sane():
    assert 0.5 < ACCEPT_RECALL <= 1.0
    assert 0.5 < ACCEPT_PRECISION <= 1.0
    assert 0.0 < MIN_GAIN < 0.5


class TestReadReports:
    def test_reads_what_the_reviewer_wrote(self, tmp_path):
        out = tmp_path / "r.json"
        out.write_text(json.dumps({"defects": [{"kind": "open-choice", "quote": "q", "why": "w"}]}))
        assert read_reports(str(out)) == [Report("open-choice", "q")]

    @pytest.mark.parametrize("text", ["", "not json", "{}", '{"defects": [{"kind": "x"}]}', '{"defects": 3}'])
    def test_an_unreadable_file_is_no_reports(self, tmp_path, text):
        out = tmp_path / "r.json"
        out.write_text(text)
        assert read_reports(str(out)) == []

    def test_a_missing_file_is_no_reports(self, tmp_path):
        assert read_reports(str(tmp_path / "nope.json")) == []


class TestPrompt:
    def test_names_the_plan_the_output_and_every_kind(self):
        prompt = build_prompt("/tmp/out/plan-review.json", 15)
        assert PLAN_FILE in prompt
        assert "/tmp/out/plan-review.json" in prompt
        assert all(kind.value in prompt for kind in DefectKind)
        assert "${" not in prompt


class TestTask:
    def test_is_registered_and_borrows_the_disprove_phase(self):
        assert get_task("plan-review").phase is Phase.DISPROVE

    def _run(self, monkeypatch, case, write):
        seen = {}

        def fake(inv):
            seen["inv"] = inv
            write(inv)
            return 0

        monkeypatch.setattr(agent.backend, "invoke_agent", fake)
        artifacts = PlanReviewTask().run(case, RunOptions(model="claude-sonnet-5"))
        manifest = json.loads((case / "manifest.json").read_text())
        return seen["inv"], artifacts, PlanReviewTask().score(artifacts, manifest)

    def test_a_correct_review_scores_one_in_the_fixture_repo(self, monkeypatch, tmp_path):
        case = _case(tmp_path)
        defects = parse_defects(json.loads((case / "manifest.json").read_text()))

        def write(inv):
            Path(inv.output_path).write_text(json.dumps({"defects": [
                {"kind": r.kind, "quote": r.quote, "why": "w"} for r in _perfect(defects)]}))

        inv, _, result = self._run(monkeypatch, case, write)
        assert (result.recall, result.precision) == (1.0, 1.0)
        assert inv.phase == "disprove"
        assert Path(inv.cwd, PLAN_FILE).exists()
        assert Path(inv.cwd, "store.py").exists()

    def test_a_review_that_wrote_nothing_is_not_a_perfect_score(self, monkeypatch, tmp_path):
        _, artifacts, result = self._run(monkeypatch, _case(tmp_path), lambda inv: None)
        assert result.recall == 0.0
        assert artifacts.outcome is RunOutcome.NOT_RUN
