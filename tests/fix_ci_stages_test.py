"""The CI fix pass on the staged engine: plan, implement, and the switch."""

import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from conftest import make_ctx

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import agent.invoke  # noqa: E402
import fix.ci  # noqa: E402
import fix.stage_wiring  # noqa: E402
import pr.ci_failures  # noqa: E402
from config.workbench_config import (  # noqa: E402
    FixConfig, ModelsConfig, WorkbenchConfig,
)
from core.phases import Phase  # noqa: E402
from pr.ci_report import CIReport  # noqa: E402
from pr.fix import FixOutcome, Handoff  # noqa: E402
from pr.state import PRIdentity, PRState  # noqa: E402

from fix_engine_support import _run  # noqa: E402
# autouse: stubs the worktree snapshots every pass reads; imported so it applies here
from fix_engine_support import snapshots  # noqa: E402, F401
from fix_engine_support import head, landed  # noqa: E402, F401

LOG_TEXT = "UNIQUE_CI_LOG_TEXT_THE_IMPLEMENTER_MUST_NOT_SEE"


def _cfg(*, plan_stage=True, deep="claude-opus"):
    return replace(
        WorkbenchConfig(),
        fix=replace(FixConfig(), plan_stage=plan_stage),
        models=replace(ModelsConfig(), deep=deep),
    )


def _adapter(tmp_path, cfg=None):
    item = pr.ci_failures.FailureItem(
        id="b-1", annotation=LOG_TEXT, file="src/a.py", line=3, diagnosis=None,
        fix_sha=None, outcome=None, headline=LOG_TEXT,
    )
    group = pr.ci_failures.FailureGroup(
        job="build", kind=pr.ci_failures.FailureKind.BUILD, items=(item,),
    )
    report = CIReport(
        repo="owner/repo", branch="feat/test", pr_number=42,
        run_id=100, run_ids=[100], run_number=7, head_sha="abc123",
        conclusion="failure", behind_main=0, failures={"build": group},
        progression={}, resolved_since_prior=[],
    )
    state = PRState(identity=PRIdentity(
        repo="owner/repo", branch="feat/test", pr_number=42,
        head_sha="abc123", worktree_root="",
    ))
    # The constructor reads the worktree's config; hand it this one, or a
    # default that leaves the stages for the isolated test env to decide.
    resolved = cfg if cfg is not None else _cfg(plan_stage=False)
    with patch.object(
        fix.stage_wiring, "load_config_or_default", return_value=resolved,
    ):
        return fix.ci.CIFixAdapter(
            report, make_ctx(worktree_root=tmp_path, target_dir=tmp_path), state,
        )


def _tick(path: Path, label: str, reason: str = "") -> None:
    text = path.read_text()
    old = f"- [ ] {label}"
    if reason and f"{old} — <why>" in text:
        text = text.replace(f"{old} — <why>", f"- [x] {label} — {reason}", 1)
    else:
        text = text.replace(old, f"- [x] {label}", 1)
    path.write_text(text)


def _answer_plan(adapter, plan):
    for path in sorted(adapter.artifacts.glob("plan-tracking-*.md")):
        if plan != "fix":
            _tick(path, "needs a person", "design call")
            continue
        _tick(path, "fix")
        path.write_text(path.read_text().replace(
            "- [x] fix",
            "- [x] fix\n\nFiles: src/a.py\nChange: edit a\n"
            "Test: No test: re-run the build\n",
            1,
        ))


def _stub(adapter, *, plan="fix"):
    """A `run_fix` that answers each stage's own checklist and records what it saw."""
    seen = []

    def run_fix(phase, prompt, **_kwargs):
        seen.append((phase, prompt))
        if phase is Phase.CI_PLAN:
            _answer_plan(adapter, plan)
        elif phase in (Phase.CI_IMPLEMENT, Phase.CI_FIX):
            _tick(adapter.tracking_path, "fixed", "re-ran the build: clean")
        return agent.invoke.FixResult(0, None)

    run_fix.seen = seen  # type: ignore[attr-defined]
    return run_fix


def _staged_run(adapter, stub):
    with patch.object(fix.stage_wiring, "pr_files", return_value=None):
        run, _ = _run(adapter, run_fix=stub)
    return run


def test_the_adapter_wires_plan_and_implement_without_an_escalation(tmp_path):
    adapter = _adapter(tmp_path, _cfg())
    assert adapter.plan_phase is Phase.CI_PLAN
    assert adapter.implement_phase is Phase.CI_IMPLEMENT
    assert adapter.escalate_phase is None


def test_switching_plan_stage_off_leaves_ci_on_the_single_agent_path(tmp_path):
    adapter = _adapter(tmp_path, _cfg(plan_stage=False))
    assert adapter.plan_phase is None
    assert adapter.implement_phase is None


def test_a_ci_pass_plans_then_implements_without_showing_the_log(
    tmp_path, landed, head,
):
    adapter = _adapter(tmp_path, _cfg())
    stub = _stub(adapter)

    run = _staged_run(adapter, stub)

    phases = [phase for phase, _prompt in stub.seen]
    assert phases == [Phase.CI_PLAN, Phase.CI_IMPLEMENT]
    assert run.outcomes[0].outcome is FixOutcome.FIXED
    plan_prompt, implement_prompt = (prompt for _phase, prompt in stub.seen)
    assert LOG_TEXT in plan_prompt
    assert LOG_TEXT not in implement_prompt
    assert "edit a" in implement_prompt


def test_a_plan_that_hands_a_failure_back_is_not_implemented_or_escalated(
    tmp_path, landed, head,
):
    adapter = _adapter(tmp_path, _cfg())
    stub = _stub(adapter, plan="needs a person")

    run = _staged_run(adapter, stub)

    assert [phase for phase, _prompt in stub.seen] == [Phase.CI_PLAN]
    assert run.outcomes[0].outcome is FixOutcome.NEEDS_HUMAN
    assert run.outcomes[0].handoff is Handoff.PLAN_NEEDS_HUMAN


def test_a_pass_with_the_switch_off_runs_only_the_fix_phase(
    tmp_path, landed, head,
):
    adapter = _adapter(tmp_path, _cfg(plan_stage=False))
    stub = _stub(adapter)

    run = _staged_run(adapter, stub)

    assert [phase for phase, _prompt in stub.seen] == [Phase.CI_FIX]
    assert run.outcomes[0].outcome is FixOutcome.FIXED


def test_pr_files_is_the_shared_branch_diff(tmp_path):
    adapter = _adapter(tmp_path)
    with patch.object(
        fix.stage_wiring, "pr_files", return_value=frozenset({"a.py"}),
    ) as shared:
        assert adapter.pr_files() == frozenset({"a.py"})
    shared.assert_called_once_with(adapter)
