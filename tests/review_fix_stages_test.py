"""The review fix pass on the staged engine: which items are planned, what the
plan and escalate stages spend against `--max-cost`, and what a stage's failure
does to the review document.
"""

import json
import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import pytest
from conftest import git_out

LIB_DIR = str(Path(__file__).resolve().parent.parent / "ai" / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import agent.invoke
import fix.plan_model
import fix.plan_store
import fix.stage_wiring
import fix.verify
import review.fix
import review.fix_stages
from config.workbench_config import FixConfig, ModelsConfig, WorkbenchConfig
from core.phases import Phase
from pr.fix import FixOutcome, Handoff, ItemOutcome
from review_fix_pass_support import (
    _PUSHED, _finding, _make_job, _tracking, git_wt,  # noqa: F401
)
from review_record_support import finding, record


def _install_failing_pre_commit(tmp_path) -> None:
    """Make every later `git commit` in `git_wt` fail, the way a hook does."""
    hook = tmp_path / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho 'gate refused' >&2\nexit 1\n")
    hook.chmod(0o755)


def _cfg(*, plan_stage=True, deep="claude-opus"):
    return replace(
        WorkbenchConfig(),
        fix=replace(FixConfig(), plan_stage=plan_stage),
        models=replace(ModelsConfig(), deep=deep),
    )


def _adapter(job, findings, *, cfg=None, max_cost=None, violations=None):
    job.config = cfg if cfg is not None else _cfg()
    return review.fix.ReviewFixAdapter(job, findings, violations, max_cost=max_cost)


def _cost_log(path: Path, usd: float) -> None:
    path.write_text(json.dumps({"type": "result", "total_cost_usd": usd}) + "\n")


@pytest.fixture
def job(git_wt, tmp_path):
    return _make_job(git_wt, tmp_path, files=["a.py"])


class TestWhichItemsAreStaged:
    def test_a_finding_turns_every_stage_on(self, job):
        adapter = _adapter(job, [_finding("M1")])
        assert adapter.plan_phase is Phase.FIX_PLAN
        assert adapter.implement_phase is Phase.FIX_IMPLEMENT
        assert adapter.escalate_phase is Phase.FIX_ESCALATE

    def test_the_plan_stage_switch_turns_them_off(self, job):
        adapter = _adapter(job, [_finding("M1")], cfg=_cfg(plan_stage=False))
        assert (adapter.plan_phase, adapter.implement_phase,
                adapter.escalate_phase) == (None, None, None)

    def test_an_unset_deep_tier_leaves_the_single_agent_path(self, job):
        adapter = _adapter(job, [_finding("M1")], cfg=_cfg(deep=None))
        assert adapter.plan_phase is None

    def test_a_pass_of_only_nits_is_not_staged(self, job):
        adapter = _adapter(job, [_finding("N1"), _finding("I2")])
        assert adapter.plan_phase is None
        assert adapter.staged_items() == []

    def test_nits_and_violations_stay_off_the_stages(self, job):
        violation = _violation("SA1")
        adapter = _adapter(
            job, [_finding("M1"), _finding("N2"), _finding("S3")],
            violations=[violation])
        assert [s.item.id for s in adapter.staged_items()] == ["M1", "S3"]
        assert {i.id for i in adapter.items()} == {"M1", "N2", "S3", "SA1"}

    def test_a_static_violation_never_escalates(self, job):
        adapter = _adapter(job, [_finding("M1")], violations=[_violation("SA1")])
        handed_back = ItemOutcome(
            id="SA1", outcome=FixOutcome.NEEDS_HUMAN, verified=False,
            handoff=Handoff.VERIFY_BROKEN)
        assert adapter.escalates(handed_back) is False

    def test_a_nit_never_escalates(self, job):
        adapter = _adapter(job, [_finding("M1"), _finding("N2")])
        handed_back = ItemOutcome(
            id="N2", outcome=FixOutcome.NEEDS_HUMAN, verified=False,
            handoff=Handoff.AGENT_HANDBACK)
        assert adapter.escalates(handed_back) is False

    def test_a_planned_finding_escalates_by_the_engines_rule(self, job):
        adapter = _adapter(job, [_finding("M1")])
        handed_back = ItemOutcome(
            id="M1", outcome=FixOutcome.NEEDS_HUMAN, verified=False,
            handoff=Handoff.AGENT_HANDBACK)
        assert adapter.escalates(handed_back) is True

    def test_the_branch_files_are_the_plans_pr_files(self, job):
        assert _adapter(job, [_finding("M1")]).pr_files() == frozenset({"a.py"})

    def test_no_branch_files_means_unknown_not_everything_outside(self, git_wt, tmp_path):
        bare = _make_job(git_wt, tmp_path)
        assert _adapter(bare, [_finding("M1")]).pr_files() is None


def _violation(vid: str):
    from review.static_analysis import StaticViolation
    return StaticViolation(
        id=vid, file="a.py", line=3, message="nesting depth 5", context="f")


class TestMaxCost:
    def test_spent_is_the_pipelines_logs_plus_the_fix_passes(self, job):
        review_dir = Path(job.review_file).parent
        _cost_log(review_dir / "holistic.jsonl", 1.0)
        _cost_log(review_dir / "group-1.jsonl", 2.0)
        _cost_log(review_dir / "group-2.jsonl", 4.0)
        _cost_log(review_dir / "synthesis.jsonl", 8.0)
        _cost_log(review_dir / "fix.jsonl", 16.0)
        _cost_log(review_dir / "fix_verify-1.jsonl", 32.0)
        _cost_log(review_dir / "plan-session-1.jsonl", 64.0)
        _cost_log(review_dir / "escalate-session-1.jsonl", 128.0)
        assert review.fix_stages.spent(job.review_file) == 255.0

    def test_a_review_past_its_cap_does_not_start_a_plan(self, job):
        _cost_log(Path(job.review_file).parent / "synthesis.jsonl", 5.0)
        adapter = _adapter(job, [_finding("M1")], max_cost=5.0)
        assert adapter.plan_phase is None
        assert adapter.escalate_phase is None

    def test_a_review_under_its_cap_plans(self, job):
        _cost_log(Path(job.review_file).parent / "synthesis.jsonl", 4.99)
        assert _adapter(job, [_finding("M1")], max_cost=5.0).plan_phase is Phase.FIX_PLAN

    def test_no_cap_never_gates(self, job):
        _cost_log(Path(job.review_file).parent / "synthesis.jsonl", 1000.0)
        assert _adapter(job, [_finding("M1")]).plan_phase is Phase.FIX_PLAN

    def test_the_plans_own_spend_stops_the_escalation(self, job):
        adapter = _adapter(job, [_finding("M1")], max_cost=5.0)
        assert adapter.plan_phase is Phase.FIX_PLAN
        handed_back = ItemOutcome(
            id="M1", outcome=FixOutcome.NEEDS_HUMAN, verified=False,
            handoff=Handoff.AGENT_HANDBACK)
        assert adapter.escalates(handed_back) is True
        _cost_log(Path(job.review_file).parent / "plan-session-1.jsonl", 5.0)
        assert adapter.escalates(handed_back) is False

    def test_run_fix_pass_hands_the_cap_to_the_adapter(self, job):
        seen = []

        class _Stop(Exception):
            pass

        def build(*args, **kwargs):
            seen.append(kwargs.get("max_cost"))
            raise _Stop

        write = record(finding("M1", "boom", path="a.py", checkbox=True))
        from review.store import write_review
        from review.types import ReviewMeta
        write_review(Path(job.review_file), write, ReviewMeta())
        with patch.object(review.fix, "ReviewFixAdapter", side_effect=build):
            with pytest.raises(_Stop):
                review.fix.run_fix_pass(job, max_cost=7.5)
        assert seen == [7.5]


class TestPlannedTests:
    def _plan(self, adapter, item, **kwargs):
        fields = dict(
            schema=fix.plan_model.PLAN_SCHEMA, item_id=item.id,
            verdict=fix.plan_model.PlanVerdict.FIX, mode=fix.plan_model.PlanMode.ACT,
            reason="", files=("a.py",), change="edit a",
            test="tests/a_test.py::test_a — asserts a",
            item_digest=fix.plan_model.item_digest(item),
        )
        fields.update(kwargs)
        fix.plan_store.save(fix.plan_model.ItemPlan(**fields), adapter.plans_dir)

    def test_the_saved_plans_test_line_is_returned(self, job):
        adapter = _adapter(job, [_finding("M1")])
        self._plan(adapter, adapter.items()[0])
        assert adapter.planned_tests() == {"M1": "tests/a_test.py::test_a — asserts a"}

    def test_a_plan_written_for_another_item_text_is_ignored(self, job):
        adapter = _adapter(job, [_finding("M1")])
        self._plan(adapter, adapter.items()[0], item_digest="0" * 64)
        assert adapter.planned_tests() == {}

    def test_a_plan_that_is_not_a_fix_owes_no_test(self, job):
        adapter = _adapter(job, [_finding("M1")])
        self._plan(adapter, adapter.items()[0],
                   verdict=fix.plan_model.PlanVerdict.DISMISS, reason="handled")
        assert adapter.planned_tests() == {}

    def test_no_plans_means_no_planned_tests(self, job):
        assert _adapter(job, [_finding("M1")]).planned_tests() == {}


class TestInfrastructureFailureIsNotAVerdict:
    def test_an_unusable_plan_is_work_still_owed(self):
        invalid = ItemOutcome(
            id="M1", outcome=FixOutcome.NEEDS_HUMAN, reason="no usable plan",
            handoff=Handoff.PLAN_INVALID)
        out = review.fix_stages.settled([invalid])
        assert out[0].outcome is FixOutcome.DEFERRED
        assert invalid.outcome is FixOutcome.NEEDS_HUMAN

    def test_a_plans_hand_back_is_still_a_hand_back(self):
        asked = ItemOutcome(
            id="M1", outcome=FixOutcome.NEEDS_HUMAN, reason="design call",
            handoff=Handoff.PLAN_NEEDS_HUMAN)
        assert review.fix_stages.settled([asked])[0].outcome is FixOutcome.NEEDS_HUMAN


class TestStageFilesAreSwept:
    """Everything the stages write beside the review is the sweep's to remove."""

    def _litter(self, review_dir: Path) -> list[Path]:
        files = [
            review_dir / "plan-tracking-1.md", review_dir / "plan-tracking-2.md",
            review_dir / "escalate-tracking-1.md",
            review_dir / "plan-session-1.jsonl",
            review_dir / "escalate-session-1.jsonl",
            review_dir / "plans" / "M1.json",
            review_dir / "escalations" / "M1.json",
        ]
        for path in files:
            path.parent.mkdir(exist_ok=True)
            path.write_text("x\n")
        return files

    def test_a_finished_review_directory_keeps_none_of_them(self, tmp_path):
        import review.gc
        review_dir = tmp_path / "review"
        review_dir.mkdir()
        (review_dir / "review.md").write_text("deliverable\n")
        self._litter(review_dir)

        review.gc.cleanup_intermediates(review_dir)

        assert sorted(p.name for p in review_dir.iterdir()) == ["review.md"]

    def test_the_adapters_paths_are_the_ones_the_sweep_names(self, job):
        """A path the engine writes that no glob reaches would outlive every sweep."""
        import fnmatch
        import fix.batches
        adapter = _adapter(job, [_finding("M1")])
        for written in (adapter.plan_tracking_path(3), adapter.escalate_tracking_path(2)):
            assert any(fnmatch.fnmatch(written.name, g)
                       for g in fix.batches.STAGE_TRACKING_GLOBS), written
        for written in (adapter.plan_session_log(3), adapter.escalate_session_log(2)):
            assert any(fnmatch.fnmatch(written.name, g)
                       for g in fix.batches.STAGE_SESSION_GLOBS), written
        assert adapter.plans_dir.name == fix.batches.PLANS_DIRNAME
        assert adapter.escalations_dir.name == fix.batches.ESCALATIONS_DIRNAME

    def test_the_stage_session_logs_are_kept_with_the_pass(self, tmp_path):
        import review.fix_logs
        review_dir = tmp_path / "review"
        review_dir.mkdir()
        (review_dir / "plan-session-1.jsonl").write_text("{}\n")
        (review_dir / "escalate-session-1.jsonl").write_text("{}\n")

        target = review.fix_logs.keep(review_dir, "20261208T120000")

        assert sorted(p.name for p in target.iterdir()) == [
            "escalate-session-1.jsonl", "plan-session-1.jsonl"]
        review.fix_logs.clear(review_dir)
        assert not list(review_dir.glob("*-session-*.jsonl"))


# ── end to end, against a real repo ─────────────────────────────────────────


def _tick(path: Path, label: str, reason: str = "") -> None:
    text = path.read_text()
    old = f"- [ ] {label}"
    if reason and f"{old} — <why>" in text:
        text = text.replace(f"{old} — <why>", f"- [x] {label} — {reason}", 1)
    else:
        text = text.replace(old, f"- [x] {label}", 1)
    path.write_text(text)


def _stub(job, git_wt, *, planned_test, fixed_reason, seen, models=None):
    def run_fix(phase, _prompt, **kwargs):
        seen.append(phase)
        if models is not None:
            models[phase] = kwargs.get("model")
        art = Path(job.artifact_dir)
        if phase is Phase.FIX_PLAN:
            for path in sorted(art.glob("plan-tracking-*.md")):
                _tick(path, "fix")
                path.write_text(path.read_text().replace(
                    "- [x] fix",
                    f"- [x] fix\n\nFiles: a.py\nChange: edit a\nTest: {planned_test}\n", 1))
        elif phase in (Phase.FIX_IMPLEMENT, Phase.FIX):
            (git_wt / "a.py").write_text("changed\n")
            _tick(_tracking(job), "fixed", fixed_reason)
        return agent.invoke.FixResult(0, None)

    return run_fix


def _staged_pass(
    git_wt, tmp_path, *, planned_test, fixed_reason, findings=None,
    model="", models=None,
):
    rec = record(*(findings or [
        finding("M1", "Missing guard", path="a.py", checkbox=True)]))
    job = _make_job(git_wt, tmp_path, rec=rec, files=["a.py"])
    job.config = _cfg()
    job.model = model
    seen = []
    stub = _stub(job, git_wt, planned_test=planned_test,
                 fixed_reason=fixed_reason, seen=seen, models=models)
    with patch.object(fix.verify, "run", return_value={}), \
         patch("git.push.push", return_value=_PUSHED), \
         patch.object(agent.invoke, "run_fix", side_effect=stub):
        rc = review.fix.run_fix_pass(job)
    return job, seen, rc


class TestAStagedPass:
    def test_a_finding_is_planned_then_implemented_and_committed(self, git_wt, tmp_path):
        job, seen, rc = _staged_pass(
            git_wt, tmp_path, planned_test="No test: wording only",
            fixed_reason="No test: wording only")
        assert rc == 0
        assert seen == [Phase.FIX_PLAN, Phase.FIX_IMPLEMENT]
        assert "fix: self-review findings" in git_out(git_wt, "log", "-1", "--format=%s")
        assert "- [x] **[M1]**" in Path(job.review_file).read_text()

    def test_a_nit_takes_the_old_path_in_the_same_commit(self, git_wt, tmp_path):
        job, seen, rc = _staged_pass(
            git_wt, tmp_path, planned_test="No test: wording only",
            fixed_reason="No test: wording only",
            findings=[
                finding("M1", "Missing guard", path="a.py", checkbox=True),
                finding("N2", "Naming", path="a.py", checkbox=True),
            ])
        assert rc == 0
        assert seen == [Phase.FIX_PLAN, Phase.FIX_IMPLEMENT, Phase.FIX]
        review = Path(job.review_file).read_text()
        assert "- [x] **[M1]**" in review
        assert "- [x] **[N2]**" in review

    def test_the_model_flag_reaches_the_implementer_and_not_the_plan(
            self, git_wt, tmp_path):
        models = {}
        _staged_pass(
            git_wt, tmp_path, planned_test="No test: wording only",
            fixed_reason="No test: wording only", model="the-flag-model",
            models=models)
        assert models == {Phase.FIX_PLAN: None, Phase.FIX_IMPLEMENT: "the-flag-model"}

    def test_a_plans_named_test_is_owed_even_when_the_implementer_waives_it(
            self, git_wt, tmp_path):
        _staged_pass(
            git_wt, tmp_path,
            planned_test="tests/a_test.py::test_a — asserts a",
            fixed_reason="No test: wording only")
        assert "1 without a test" in git_out(git_wt, "log", "-1", "--format=%B")

    def test_a_plan_that_exempts_the_change_leaves_the_commit_unhedged(
            self, git_wt, tmp_path):
        _staged_pass(
            git_wt, tmp_path, planned_test="No test: wording only",
            fixed_reason="Test: tests/a_test.py::test_a — asserts a")
        assert "without a test" not in git_out(git_wt, "log", "-1", "--format=%B")

    def test_a_commit_that_fails_leaves_no_finding_ticked(
            self, git_wt, tmp_path, live_git_hooks):
        """A staged pass whose commit is refused must not report the fix as done."""
        _install_failing_pre_commit(tmp_path)
        job, seen, _rc = _staged_pass(
            git_wt, tmp_path, planned_test="No test: wording only",
            fixed_reason="No test: wording only")
        review = Path(job.review_file).read_text()
        assert seen == [Phase.FIX_PLAN, Phase.FIX_IMPLEMENT]
        assert "- [ ] **[M1]**" in review
        assert "- [x] **[M1]**" not in review
