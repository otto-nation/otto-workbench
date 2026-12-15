"""Backup models per tier: the chain `tier_chain` builds and how a phase carries it.

Not: the writes that refuse a bad list (`config_cli_backups_test`), the failover
that spends a chain (`agent_failover_test`).
"""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import agent.phase_report
import agent.phases
import config.workbench_config
from agent.harness_models import alias_tier_refusal, harness_models
from agent.models import BadBackups, ModelRef, parse_backups, tier_chain
from agent.phases import ModelTarget, ReviewModelTooLight, phase_model_overrides, phase_settings
from agent.registry import PHASES
from config.workbench_config import ModelBackupsConfig, ModelsConfig, PhaseOverride, WorkbenchConfig
from core.phases import Phase, Tier

from workbench_config_support import roots, _write  # noqa: F401


@pytest.fixture(autouse=True)
def _no_env_layers(monkeypatch):
    for key in ("WORKBENCH_AI_MODEL", "WORKBENCH_AI_THINKING"):
        monkeypatch.delenv(key, raising=False)
    for phase in Phase:
        monkeypatch.delenv(phase.model_env_key, raising=False)
        monkeypatch.delenv(phase.thinking_env_key, raising=False)


def _models(**kwargs) -> ModelsConfig:
    backups = kwargs.pop("backups", {})
    return ModelsConfig(backups=ModelBackupsConfig(**backups), **kwargs)


def _cfg(models: ModelsConfig) -> WorkbenchConfig:
    return WorkbenchConfig(models=models)


# ── tier_chain ───────────────────────────────────────────────────────────────


def test_a_chain_is_the_primary_then_its_backups_in_order():
    models = _models(deep="anthropic/claude-opus-5-5:high", backups={"deep": ["xai/grok-4.6:medium", "gemini-4-neon"]})
    assert tier_chain(Tier.DEEP, models) == (
        ModelRef("claude-opus-5-5", "anthropic", "high"),
        ModelRef("grok-4.6", "xai", "medium"),
        ModelRef("gemini-4-neon"),
    )


def test_a_tier_with_no_primary_has_no_chain_even_with_backups():
    assert tier_chain(Tier.DEEP, _models(backups={"deep": ["xai/grok-4.6"]})) == ()


def test_a_tier_with_no_backups_is_just_its_primary():
    assert tier_chain(Tier.LIGHT, _models(light="claude-haiku-5-5")) == (ModelRef("claude-haiku-5-5"),)


def test_a_backup_equal_to_the_primary_is_dropped_not_refused():
    # A repo overriding only models.deep to a model the machine lists as a backup.
    models = _models(deep="xai/grok-4.6:low", backups={"deep": ["xai/grok-4.6:high", "gemini-4-neon"]})
    assert tier_chain(Tier.DEEP, models) == (ModelRef("grok-4.6", "xai", "low"), ModelRef("gemini-4-neon"))


def test_a_project_primary_that_is_a_global_backup_drops_it_across_scopes(roots):
    config_root, project = roots
    _write(config_root / "config.yml", "models:\n  deep: a/a1\n  backups:\n    deep: [b/b1, c/c1]\n")
    _write(project / ".workbench.yml", "models:\n  deep: b/b1\n")
    cfg = config.workbench_config.load_config(project)
    assert tier_chain(Tier.DEEP, cfg.models) == (ModelRef("b1", "b"), ModelRef("c1", "c"))
    _write(project / ".workbench.yml", "models:\n  deep: b/b1\n  backups:\n    deep: []\n")
    assert tier_chain(Tier.DEEP, config.workbench_config.load_config(project).models) == (ModelRef("b1", "b"),)


@pytest.mark.parametrize(("values", "message"), [
    (["deep"], r"models.backups.deep\[0\] cannot be the tier name 'deep'"),
    (["light:low"], r"models.backups.deep\[0\] cannot be the tier name"),
    (["x/a", "x/a:high"], r"models.backups.deep\[1\] repeats x/a"),
    (["x/a", " "], r"models.backups.deep\[1\] is empty"),
])
def test_a_list_a_chain_cannot_use_is_refused_naming_the_entry(values, message):
    models = _models(deep="p/primary", backups={"deep": values})
    with pytest.raises(BadBackups, match=message):
        tier_chain(Tier.DEEP, models)


def test_the_same_id_on_two_providers_is_two_backups():
    assert len(parse_backups(Tier.DEEP, ["a/m", "b/m"])) == 2


def test_the_write_rule_refuses_a_backup_equal_to_the_same_scopes_primary():
    with pytest.raises(BadBackups, match=r"models.backups.deep\[1\] repeats p/primary"):
        parse_backups(Tier.DEEP, ["x/a", "p/primary:low"], primary="p/primary:high")


# ── What a phase carries ─────────────────────────────────────────────────────

DEEP = _models(
    deep="anthropic/claude-opus-5-5:high",
    standard="anthropic/claude-sonnet-5-5",
    backups={"deep": ["xai/grok-4.6:medium", "google-vertex/gemini-4-neon"]},
)
CHAIN = ["xai/grok-4.6:medium", "google-vertex/gemini-4-neon"]


def test_a_phase_on_the_tier_layer_carries_the_tiers_backups():
    resolved = agent.phases.resolve_phase_model(Phase.SYNTHESIS, None, _cfg(DEEP))
    assert resolved.ref == ModelRef("claude-opus-5-5", "anthropic", "high")
    assert [b.spec() for b in resolved.backups] == CHAIN


@pytest.mark.parametrize("explicit", ["deep", "deep:low"])
def test_borrowing_a_tier_by_name_carries_that_tiers_backups(explicit):
    # scout reads the standard tier; --model deep takes deep's chain with it.
    resolved = agent.phases.resolve_phase_model(Phase.SCOUT, explicit, _cfg(DEEP))
    assert [b.spec() for b in resolved.backups] == CHAIN


def test_a_concrete_model_carries_no_backups(monkeypatch):
    cfg = _cfg(DEEP)
    assert phase_settings(Phase.SYNTHESIS, "google-vertex/gemini-4-neon", cfg).backups == ()
    monkeypatch.setenv(Phase.SYNTHESIS.model_env_key, "xai/grok-4.6")
    assert phase_settings(Phase.SYNTHESIS, None, cfg).backups == ()


def test_the_env_layer_borrowing_a_tier_carries_the_chain(monkeypatch):
    monkeypatch.setenv(Phase.SCOUT.model_env_key, "deep")
    assert len(phase_settings(Phase.SCOUT, None, _cfg(DEEP)).backups) == 2


def test_each_backup_runs_at_its_own_level_then_the_phases_default():
    settings = phase_settings(Phase.SYNTHESIS, None, _cfg(DEEP))
    assert settings.backups == (
        ModelTarget("grok-4.6", "xai", "medium"),
        # No level of its own: the phase's spec answers, as for a primary with none.
        ModelTarget("gemini-4-neon", "google-vertex", PHASES[Phase.SYNTHESIS].thinking),
    )


def test_a_level_written_on_the_tier_name_runs_the_whole_chain():
    settings = phase_settings(Phase.SYNTHESIS, "deep:low", _cfg(DEEP))
    assert settings.thinking == "low"
    assert [t.thinking for t in settings.backups] == ["low", "low"]


@pytest.mark.parametrize("env", ["WORKBENCH_AI_THINKING", Phase.SYNTHESIS.thinking_env_key])
def test_a_thinking_key_above_the_tier_runs_the_whole_chain(monkeypatch, env):
    monkeypatch.setenv(env, "minimal")
    settings = phase_settings(Phase.SYNTHESIS, None, _cfg(DEEP))
    assert [settings.thinking, *(t.thinking for t in settings.backups)] == ["minimal"] * 3


def test_a_per_phase_thinking_config_runs_the_whole_chain():
    cfg = dataclasses.replace(
        _cfg(DEEP), agent=dataclasses.replace(_cfg(DEEP).agent, phases={Phase.SYNTHESIS: PhaseOverride(thinking="low")}))
    settings = phase_settings(Phase.SYNTHESIS, None, cfg)
    assert [settings.thinking, *(t.thinking for t in settings.backups)] == ["low"] * 3


# ── The review floor ─────────────────────────────────────────────────────────

LIGHT_BACKUP = _models(
    standard="anthropic/claude-sonnet-5-5", light="claude-haiku-5-5",
    backups={"standard": ["xai/grok-4.6", "claude-haiku-4-5"]},
)


def test_a_haiku_backup_is_refused_for_a_review_phase_naming_its_slot():
    with pytest.raises(ReviewModelTooLight, match=r"models\.backups\.standard\[1\] puts the phase 'scout' on claude-haiku-4-5"):
        agent.phases.resolve_phase_model(Phase.SCOUT, None, _cfg(LIGHT_BACKUP))


def test_a_haiku_backup_is_refused_through_a_borrowed_tier_and_a_per_run_override():
    with pytest.raises(ReviewModelTooLight, match=r"models\.backups\.standard\[1\]"):
        agent.phases.resolve_phase_model(Phase.SYNTHESIS, "standard", _cfg(LIGHT_BACKUP))
    with pytest.raises(ReviewModelTooLight, match=r"models\.backups\.standard\[1\]"):
        phase_model_overrides(["scout=standard"], _cfg(LIGHT_BACKUP))


def test_a_haiku_backup_does_not_stop_a_phase_off_the_review_floor():
    assert agent.phases.resolve_phase_model(Phase.CI_FIX, None, _cfg(LIGHT_BACKUP)).backups


def test_a_concrete_review_model_is_not_held_to_a_tiers_backups():
    resolved = agent.phases.resolve_phase_model(Phase.SCOUT, "xai/grok-4.6", _cfg(LIGHT_BACKUP))
    assert resolved.backups == ()


# ── Reporting ────────────────────────────────────────────────────────────────


def test_the_phase_report_names_each_tiers_backups_and_each_phases_chain(roots):
    config_root, project = roots
    _write(config_root / "config.yml", (
        "models:\n  deep: anthropic/claude-opus-5-5:high\n  standard: anthropic/claude-sonnet-5-5\n"
        "  backups:\n    deep: [xai/grok-4.6:low]\n"))
    document = agent.phase_report.phase_report(project).as_json()
    assert document["schema"] == 1
    assert document["tiers"]["deep"]["backups"] == ["xai/grok-4.6:low"]
    assert document["tiers"]["deep"]["backups_scope"] == "global"
    assert document["tiers"]["standard"]["backups"] == [] and document["tiers"]["standard"]["backups_scope"] is None
    assert document["phases"]["synthesis"]["backups"] == [{"provider": "xai", "id": "grok-4.6", "level": "low"}]
    assert document["phases"]["scout"]["backups"] == []


def test_a_bad_backup_list_stays_on_the_phase_that_reads_it(roots):
    config_root, project = roots
    _write(config_root / "config.yml", "models:\n  deep: a/a1\n  backups:\n    deep: [deep]\n")
    document = agent.phase_report.phase_report(project).as_json()
    assert "tier name" in document["phases"]["synthesis"]["error"]
    assert document["phases"]["synthesis"]["model"] is None


def test_harness_models_lists_each_set_tiers_backups_with_default_levels():
    view = harness_models(_models(deep="anthropic/claude-opus-5-5", backups={"deep": ["xai/grok-4.6", "x/unknown"]}))
    assert view.backups == {Tier.DEEP: [ModelRef("grok-4.6", "xai", "high"), ModelRef("unknown", "x")]}


def test_harness_models_degrades_malformed_backups_to_empty_without_failing():
    view = harness_models(_models(deep="p/primary", backups={"deep": ["deep"]}))
    assert view.backups[Tier.DEEP] == []
    assert view.tiers and view.claude is not None and view.pi is not None


def test_a_backup_naming_a_claude_alias_is_refused_on_write():
    assert "Claude alias 'sonnet'" in alias_tier_refusal("models.backups.deep", "[xai/grok-4.6, sonnet]")
    assert alias_tier_refusal("models.backups.deep", "[xai/grok-4.6, claude-sonnet-5-5]") is None
    assert alias_tier_refusal("models.backups.light", "[haiku]") is not None
    # A list the writer cannot read is the writer's to refuse.
    assert alias_tier_refusal("models.backups.deep", "sonnet") is None
