"""Claude Code's ``fallbackModel``, taken from the session tier's ``models.backups``.

Not: the rest of the Claude and Pi views (`harness_models_test`), writing the
settings file (`claude_settings_models.bats`).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from conftest import _load_lib

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

from agent.harness_models import harness_models
from config.workbench_config import ModelBackupsConfig, ModelsConfig

from workbench_config_support import roots, _write  # noqa: F401

config_cli = _load_lib("config_cli")

OPUS, SONNET, HAIKU = "anthropic/claude-opus-5-5", "anthropic/claude-sonnet-5-5", "anthropic/claude-haiku-5-5"


def _models(session, **backups):
    return ModelsConfig(
        deep=OPUS, standard=SONNET, light=HAIKU, session=session,
        backups=ModelBackupsConfig(**backups),
    )


def test_a_session_on_a_tier_falls_back_to_that_tiers_backups_in_order():
    claude = harness_models(_models("deep", deep=["anthropic/claude-opus-4-6", "claude-sonnet-5-5"])).claude
    assert claude.fallback == ["claude-opus-4-6", "claude-sonnet-5-5"]
    assert claude.skipped == []


def test_the_session_tiers_level_does_not_reach_the_fallback_ids():
    claude = harness_models(_models("deep:high", deep=["anthropic/claude-opus-4-6:low"])).claude
    assert claude.fallback == ["claude-opus-4-6"]


def test_only_the_session_tiers_backups_are_followed():
    claude = harness_models(_models("deep", standard=["anthropic/claude-sonnet-4-6"])).claude
    assert claude.fallback == []


def test_a_routed_session_follows_the_standard_tier_its_opusplan_builds_on():
    claude = harness_models(_models("auto", deep=["anthropic/claude-opus-4-6"], standard=["anthropic/claude-sonnet-4-6"])).claude
    assert (claude.model, claude.fallback) == ("opusplan", ["claude-sonnet-4-6"])


def test_a_routed_session_with_no_claude_model_has_nothing_to_fall_back_from():
    models = ModelsConfig(
        deep="xai/grok-4.6", standard=SONNET, light="openai/gpt-6-luna", session="auto",
        backups=ModelBackupsConfig(standard=["anthropic/claude-sonnet-4-6"]),
    )
    claude = harness_models(models).claude
    assert (claude.model, claude.fallback) == (None, [])


@pytest.mark.parametrize("session", [None, "anthropic/claude-opus-5-5"])
def test_no_session_tier_means_no_fallback(session):
    assert harness_models(_models(session, deep=["claude-opus-4-6"])).claude.fallback == []


def test_a_backup_that_is_not_a_claude_model_is_left_out_and_said():
    claude = harness_models(_models("deep", deep=["xai/grok-4.6", "claude-opus-4-6"])).claude
    assert claude.fallback == ["claude-opus-4-6"]
    assert any("xai/grok-4.6 is not a Claude model" in line for line in claude.skipped)


def test_a_backup_repeating_an_earlier_id_across_providers_is_left_out_and_said():
    claude = harness_models(_models("deep", deep=["anthropic/claude-opus-4-6", "google-vertex-claude/claude-opus-4-6"])).claude
    assert claude.fallback == ["claude-opus-4-6"]
    assert any("claude-opus-4-6 repeats" in line for line in claude.skipped)


def test_a_backup_naming_the_session_model_through_another_provider_is_left_out():
    claude = harness_models(_models("deep", deep=["google-vertex-claude/claude-opus-5-5", "claude-opus-4-6"])).claude
    assert claude.fallback == ["claude-opus-4-6"]
    assert any("claude-opus-5-5 repeats" in line for line in claude.skipped)


def test_more_than_three_entries_are_cut_to_three_and_said():
    ids = [f"claude-opus-4-{n}" for n in range(1, 6)]
    claude = harness_models(_models("deep", deep=ids)).claude
    assert claude.fallback == ids[:3]
    assert len(claude.skipped) == 2
    assert all("past the 3 entries" in line for line in claude.skipped)
    assert "claude-opus-4-4" in claude.skipped[0] and "claude-opus-4-5" in claude.skipped[1]


def test_config_models_prints_the_fallback_the_sync_writes(capsys, roots):
    config_root, _ = roots
    _write(config_root / "config.yml", (
        "models:\n  deep: anthropic/claude-opus-5-5\n  session: deep\n"
        "  backups:\n    deep: [claude-opus-4-6]\n"
    ))
    assert config_cli.main(["models"]) == 0
    assert json.loads(capsys.readouterr().out)["claude"]["fallbackModel"] == ["claude-opus-4-6"]


def test_config_models_prints_an_empty_fallback_when_there_is_none(capsys, roots):
    config_root, _ = roots
    _write(config_root / "config.yml", "models:\n  deep: anthropic/claude-opus-5-5\n  session: deep\n")
    assert config_cli.main(["models"]) == 0
    assert json.loads(capsys.readouterr().out)["claude"]["fallbackModel"] == []


def test_a_routed_session_leaves_out_a_backup_naming_the_standard_primary():
    claude = harness_models(_models(
        "auto", standard=["google-vertex-claude/claude-sonnet-5-5", "anthropic/claude-sonnet-4-6"],
    )).claude
    assert claude.fallback == ["claude-sonnet-4-6"]
    assert any("claude-sonnet-5-5 repeats" in line for line in claude.skipped)
