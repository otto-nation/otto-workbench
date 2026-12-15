"""A prompt is budgeted against the narrowest window in its phase's chain.

A failover serves the same prompt from a backup, so a prompt that only the
primary's window holds is rejected by the model that then serves it. The four
sites that budget a prompt read one helper (`review.budget.chain_*`).

Not: how a chain is resolved (`agent_backups_test`), the single-model budget
(`review_prompt_window_test`).
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import review.orchestrate
import review.registry
from agent.models import ModelRef
from config.workbench_config import ModelBackupsConfig, ModelsConfig, WorkbenchConfig
from core.phases import Phase
from review.budget import (
    chain_budget_bytes, chain_ladder_target_bytes, chain_window_tokens, collection_budget_bytes,
    ladder_target_bytes, model_window_tokens, phase_chain_models, prompt_budget_bytes,
)
from review.prompt_fit import verify_prompt

WIDE, NARROW = "claude-sonnet-5-5", "claude-sonnet-4-6"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv("AI_BACKEND", "pi")
    monkeypatch.delenv("WORKBENCH_AI_MODEL", raising=False)
    for phase in Phase:
        monkeypatch.delenv(phase.model_env_key, raising=False)


def _cfg(**backups) -> WorkbenchConfig:
    return WorkbenchConfig(models=ModelsConfig(
        deep=WIDE, standard=WIDE, light=WIDE, backups=ModelBackupsConfig(**backups)))


def test_the_window_budget_and_target_are_the_narrowest_members():
    assert model_window_tokens(WIDE, cwd=".") > model_window_tokens(NARROW, cwd=".")
    assert chain_window_tokens([WIDE, NARROW], cwd=".") == model_window_tokens(NARROW, cwd=".")
    assert chain_budget_bytes([WIDE, NARROW], cwd=".") == prompt_budget_bytes(NARROW, cwd=".")
    assert chain_ladder_target_bytes([WIDE, NARROW], cwd=".") == ladder_target_bytes(NARROW, cwd=".")
    assert chain_ladder_target_bytes([WIDE], cwd=".") == ladder_target_bytes(WIDE, cwd=".")


def test_a_chain_member_with_no_recorded_window_is_not_guessed():
    from review.budget import UnknownModelWindow
    with pytest.raises(UnknownModelWindow):
        chain_window_tokens([WIDE, "gpt-nobody-measured"], cwd=".")


def test_a_phase_chain_lists_its_primary_then_its_backups_and_a_concrete_model_none():
    cfg = _cfg(standard=[f"xai/{NARROW}"])
    assert phase_chain_models(Phase.SCOUT, None, cfg) == [WIDE, NARROW]
    assert phase_chain_models(Phase.SCOUT, "xai/other", cfg) == ["other"]
    assert phase_chain_models(Phase.SCOUT, None, WorkbenchConfig()) == [None]


def test_under_claude_a_backup_on_another_provider_does_not_narrow_the_budget(monkeypatch):
    import agent.backend_claude
    monkeypatch.setenv("AI_BACKEND", "claude")
    monkeypatch.setattr(agent.backend_claude, "ledger_provider", lambda: "anthropic")
    cfg = _cfg(standard=[f"xai/{NARROW}"])
    assert phase_chain_models(Phase.SCOUT, None, cfg) == [WIDE]
    cfg = _cfg(standard=[f"anthropic/{NARROW}"])
    assert phase_chain_models(Phase.SCOUT, None, cfg) == [WIDE, NARROW]


def test_collection_is_sized_for_the_narrowest_backup_of_any_phase(tmp_path):
    (tmp_path / ".workbench.yml").write_text(
        f"models:\n  deep: {WIDE}\n  standard: {WIDE}\n  light: {WIDE}\n"
        f"  backups:\n    standard: [{NARROW}]\n")
    assert collection_budget_bytes(project_root=tmp_path) == ladder_target_bytes(NARROW, cwd=tmp_path)


def test_collection_without_backups_is_unchanged(tmp_path):
    (tmp_path / ".workbench.yml").write_text(f"models:\n  deep: {WIDE}\n  standard: {WIDE}\n  light: {WIDE}\n")
    assert collection_budget_bytes(project_root=tmp_path) == ladder_target_bytes(WIDE, cwd=tmp_path)


def test_the_group_merge_cap_reads_the_chain(monkeypatch):
    import review.pipeline
    from review_prompt_support import _make_job, _make_preflight
    job = _make_job(_make_preflight())
    seen = {}
    monkeypatch.setattr(review.pipeline, "phase_chain_models", lambda *a, **k: [WIDE, NARROW])
    monkeypatch.setattr(
        review.pipeline, "chain_ladder_target_bytes",
        lambda models, *a, **k: seen.setdefault("models", models) and 400_000)
    review.pipeline._group_merge_cap(job)
    assert seen["models"] == [WIDE, NARROW]


def test_build_prompt_hands_the_fit_the_primary_and_its_backups(monkeypatch):
    from review_prompt_support import _make_job, _make_preflight
    seen = {}
    monkeypatch.setattr(review.registry, "fit_rendered_prompt", lambda phase, job, **kw: seen.update(kw) or "p")
    monkeypatch.setattr(review.registry, "phase_chain_models", lambda *a, **k: [WIDE, NARROW, "third"])
    review.registry.build_prompt(Phase.SCOUT, _make_job(_make_preflight()), max_turns=5)
    assert (seen["model"], seen["backups"]) == (WIDE, [NARROW, "third"])


def test_the_token_limit_is_the_narrowest_windows(monkeypatch):
    monkeypatch.setenv("WORKBENCH_AI_MEASURE_TOKENS", "1")
    # Between the narrow window and the wide one, so only the chain's minimum refuses it.
    counted = model_window_tokens(NARROW, cwd=".") + 1_000
    with patch("review.prompt_stats.count_tokens", return_value=counted):
        alone = verify_prompt("x", model=WIDE, phase=Phase.SCOUT, backend=None, budget_bytes=10_000, cwd=".")
        chained = verify_prompt(
            "x", model=WIDE, phase=Phase.SCOUT, backend=None, budget_bytes=10_000, cwd=".", backups=[NARROW])
    assert alone.ok and not chained.ok and chained.token_overshoot > 0


def test_the_derivable_check_covers_every_member_of_a_chain():
    trail = MagicMock()
    chains = {Phase.SCOUT: (ModelRef(WIDE), ModelRef("gpt-nobody-measured"))}
    assert review.orchestrate._budgets_are_derivable(chains, trail, ".") is False
    assert trail.decision.called
    assert review.orchestrate._budgets_are_derivable({Phase.SCOUT: (ModelRef(WIDE), ModelRef(NARROW))}, trail, ".")
