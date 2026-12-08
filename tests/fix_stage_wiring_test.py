"""The shared stage switch: one config key, any domain's stages."""

import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import agent.phases  # noqa: E402
import core.log  # noqa: E402
import fix.stage_wiring  # noqa: E402
import git.client  # noqa: E402
import git.topology  # noqa: E402
from config.workbench_config import (  # noqa: E402
    FixConfig, ModelsConfig, WorkbenchConfig,
)
from core.phases import Phase  # noqa: E402

PLAN_ONLY = fix.stage_wiring.Stages(
    plan=Phase.COMMENTS_PLAN, implement=Phase.COMMENTS_IMPLEMENT,
    fallback=Phase.CI_FIX,
)


def _cfg(*, plan_stage=True, deep="claude-opus"):
    return replace(
        WorkbenchConfig(),
        fix=replace(FixConfig(), plan_stage=plan_stage),
        models=replace(ModelsConfig(), deep=deep),
    )


def _adapter(tmp_path, cfg):
    return SimpleNamespace(
        workdir=tmp_path, config=cfg,
        plan_phase=None, implement_phase=None, escalate_phase=None,
    )


def test_apply_sets_exactly_the_stages_named(tmp_path):
    adapter = _adapter(tmp_path, _cfg())
    fix.stage_wiring.apply(adapter, PLAN_ONLY)
    assert adapter.plan_phase is Phase.COMMENTS_PLAN
    assert adapter.implement_phase is Phase.COMMENTS_IMPLEMENT
    assert adapter.escalate_phase is None


def test_apply_clears_hooks_when_the_switch_is_off(tmp_path):
    adapter = _adapter(tmp_path, _cfg(plan_stage=False))
    adapter.plan_phase = Phase.COMMENTS_PLAN
    fix.stage_wiring.apply(adapter, PLAN_ONLY)
    assert adapter.plan_phase is None
    assert fix.stage_wiring.active(_cfg(plan_stage=False), PLAN_ONLY) is False


def test_unset_deep_tier_names_the_domains_own_path(tmp_path):
    adapter = _adapter(tmp_path, _cfg(deep=None))
    with patch.object(core.log, "error") as error:
        fix.stage_wiring.apply(adapter, PLAN_ONLY)
    error.assert_called_once()
    assert "deep tier is unset" in error.call_args.args[0]
    assert "today's ci_fix path" in error.call_args.args[0]
    assert adapter.plan_phase is None


def test_a_forced_light_model_names_the_domains_own_path():
    too_light = agent.phases.ReviewModelTooLight(
        Phase.COMMENTS_PLAN, "models.deep", "haiku",
    )
    with patch.object(
        agent.phases, "resolve_phase_model", side_effect=too_light,
    ):
        reason = fix.stage_wiring.unavailable(_cfg(), PLAN_ONLY)
    assert "plan stage cannot run" in reason
    assert reason.endswith("using today's ci_fix path")


def test_pr_files_is_the_branch_diff_against_the_default_branch(tmp_path):
    adapter = _adapter(tmp_path, _cfg())
    with patch.object(git.topology, "default_branch_cached", return_value="main"), \
         patch.object(git.client, "out", return_value="abc123") as out, \
         patch.object(git.client, "lines", return_value=["a.py", "b.py"]) as lines:
        names = fix.stage_wiring.pr_files(adapter)
    assert names == frozenset({"a.py", "b.py"})
    out.assert_called_once_with("merge-base", "main", "HEAD", cwd=tmp_path)
    assert lines.call_args.args == ("diff", "--name-only", "abc123...HEAD")


def test_pr_files_is_unknown_without_a_default_branch(tmp_path):
    adapter = _adapter(tmp_path, _cfg())
    with patch.object(git.topology, "default_branch_cached", return_value=""):
        assert fix.stage_wiring.pr_files(adapter) is None
