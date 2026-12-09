"""The pre-push fix pass on the staged engine: plan, implement, and the switch."""

import sys
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import agent.invoke  # noqa: E402
import fix.stage_wiring  # noqa: E402
import rebase.prepush  # noqa: E402
from config.workbench_config import (  # noqa: E402
    FixConfig, ModelsConfig, WorkbenchConfig,
)
from core.phases import Phase  # noqa: E402
from pr.fix import FixOutcome, Handoff  # noqa: E402

from fix_engine_support import _run  # noqa: E402
# autouse: stubs the worktree snapshots every pass reads; imported so it applies here
from fix_engine_support import snapshots  # noqa: E402, F401
from fix_engine_support import head, landed  # noqa: E402, F401
from pr_rebase_support import _LEASE  # noqa: E402

CHECK_OUTPUT = "UNIQUE_CHECK_OUTPUT_THE_IMPLEMENTER_MUST_NOT_SEE server.go"


def _cfg(*, plan_stage=True, deep="claude-opus"):
    return replace(
        WorkbenchConfig(),
        fix=replace(FixConfig(), plan_stage=plan_stage),
        models=replace(ModelsConfig(), deep=deep),
    )


def _adapter(tmp_path, cfg=None, *, resolved=("server.go", "other.go")):
    # The constructor reads the worktree's config; hand it this one, or a
    # default that leaves the stages for the isolated test env to decide.
    resolved_cfg = cfg if cfg is not None else _cfg(plan_stage=False)
    with patch.object(
        fix.stage_wiring, "load_config_or_default", return_value=resolved_cfg,
    ):
        return rebase.prepush.PrePushFixAdapter(
            str(tmp_path), ["server.go"], CHECK_OUTPUT,
            args=_LEASE.args, resolved=resolved,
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
            "- [x] fix\n\nFiles: server.go\nChange: gofmt it\n"
            "Test: No test: re-run the check\n",
            1,
        ))


def _stub(adapter, *, plan="fix"):
    """A `run_fix` that answers each stage's own checklist and records what it saw."""
    seen = []

    def run_fix(phase, prompt, **_kwargs):
        seen.append((phase, prompt))
        if phase is Phase.PREPUSH_PLAN:
            _answer_plan(adapter, plan)
        elif phase in (Phase.PREPUSH_IMPLEMENT, Phase.PREPUSH_FIX):
            _tick(adapter.tracking_path, "fixed", "re-ran the check: clean")
        return agent.invoke.FixResult(0, None)

    run_fix.seen = seen  # type: ignore[attr-defined]
    return run_fix


def _staged_run(adapter, stub):
    run, _ = _run(adapter, run_fix=stub)
    return run


def test_the_adapter_wires_plan_and_implement_without_an_escalation(tmp_path):
    adapter = _adapter(tmp_path, _cfg())
    assert adapter.plan_phase is Phase.PREPUSH_PLAN
    assert adapter.implement_phase is Phase.PREPUSH_IMPLEMENT
    assert adapter.escalate_phase is None


def test_switching_plan_stage_off_leaves_the_pass_on_the_single_agent_path(tmp_path):
    adapter = _adapter(tmp_path, _cfg(plan_stage=False))
    assert adapter.plan_phase is None
    assert adapter.implement_phase is None


def test_a_pass_plans_then_implements_without_showing_the_check_output(
    tmp_path, landed, head,
):
    adapter = _adapter(tmp_path, _cfg())
    stub = _stub(adapter)

    run = _staged_run(adapter, stub)

    assert [phase for phase, _prompt in stub.seen] == [
        Phase.PREPUSH_PLAN, Phase.PREPUSH_IMPLEMENT,
    ]
    assert run.outcomes[0].outcome is FixOutcome.FIXED
    plan_prompt, implement_prompt = (prompt for _phase, prompt in stub.seen)
    assert CHECK_OUTPUT in plan_prompt
    assert CHECK_OUTPUT not in implement_prompt
    assert "gofmt it" in implement_prompt


def test_a_plan_that_hands_a_file_back_is_not_implemented_or_escalated(
    tmp_path, landed, head,
):
    adapter = _adapter(tmp_path, _cfg())
    stub = _stub(adapter, plan="needs a person")

    run = _staged_run(adapter, stub)

    assert [phase for phase, _prompt in stub.seen] == [Phase.PREPUSH_PLAN]
    assert run.outcomes[0].outcome is FixOutcome.NEEDS_HUMAN
    assert run.outcomes[0].handoff is Handoff.PLAN_NEEDS_HUMAN


def test_a_pass_with_the_switch_off_runs_only_the_fix_phase(
    tmp_path, landed, head,
):
    adapter = _adapter(tmp_path, _cfg(plan_stage=False))
    stub = _stub(adapter)

    run = _staged_run(adapter, stub)

    assert [phase for phase, _prompt in stub.seen] == [Phase.PREPUSH_FIX]
    assert run.outcomes[0].outcome is FixOutcome.FIXED


def test_pr_files_is_exactly_the_files_the_rebase_resolved(tmp_path):
    adapter = _adapter(tmp_path, resolved=("server.go", "other.go"))
    assert adapter.pr_files() == frozenset({"server.go", "other.go"})


def test_pr_files_is_unknown_when_nothing_was_resolved(tmp_path):
    assert _adapter(tmp_path, resolved=()).pr_files() is None


def test_fix_push_failures_hands_every_resolved_file_to_the_adapter(tmp_path):
    (tmp_path / "server.go").write_text("package main\n")
    seen = {}

    def capture(adapter, **_kwargs):
        seen["resolved"] = adapter.resolved
        return type("Run", (), {"landed": None})()

    with patch.object(rebase.prepush.agent.backend, "is_available", return_value=True), \
         patch.object(rebase.prepush.fix.engine, "run", side_effect=capture):
        rebase.prepush.fix_push_failures(
            str(tmp_path), "vet: server.go", ["server.go", "other.go", "server.go"],
            args=_LEASE.args,
        )

    assert seen["resolved"] == frozenset({"server.go", "other.go"})
