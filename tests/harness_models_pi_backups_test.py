"""Backups in Pi's model settings and in the routed session's requirements.

Not: Claude Code's `fallbackModel` (`harness_models_fallback_test`), the router
that fails over to them (`pi_extensions_model_router_failover.bats`).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from conftest import _load_lib

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import agent.failover
from agent.harness_models import AutoNeedsTiers, harness_models
from config.workbench_config import ModelBackupsConfig, ModelsConfig

from workbench_config_support import roots, _write  # noqa: F401

config_cli = _load_lib("config_cli")

_TIERS = dict(deep="anthropic/claude-opus-5-5", standard="anthropic/claude-sonnet-5-5", light="anthropic/claude-haiku-5-5")


def _models(session=None, **backups):
    return ModelsConfig(**_TIERS, session=session, backups=ModelBackupsConfig(**backups))


def test_pi_enables_every_backup_after_the_tiers_and_the_session_once():
    pi = harness_models(_models("deep", deep=["xai/grok-4.6", "anthropic/claude-sonnet-5-5"], light=["xai/grok-4.6"])).pi
    assert pi.enabled == [
        "anthropic/claude-opus-5-5", "anthropic/claude-sonnet-5-5", "anthropic/claude-haiku-5-5", "xai/grok-4.6",
    ]


def test_a_backups_level_is_carried_into_pi_thinking_levels():
    pi = harness_models(_models(None, deep=["xai/grok-4.6:low"])).pi
    assert pi.thinking_levels["xai/grok-4.6"] == "low"


def test_the_routed_session_enables_the_router_first_and_the_backups_last():
    pi = harness_models(_models("auto", standard=["xai/grok-4.6"])).pi
    assert pi.enabled[0] == "workbench/auto" and pi.enabled[-1] == "xai/grok-4.6"


def test_the_routed_session_refuses_a_backup_that_names_no_provider():
    with pytest.raises(AutoNeedsTiers) as caught:
        harness_models(_models("auto", deep=["xai/grok-4.6", "claude-opus-4-6"], light=["gemini-4-neon"]))
    assert "models.backups.deep[1]" in str(caught.value) and "models.backups.light[0]" in str(caught.value)
    assert "models.backups.deep[0]" not in str(caught.value)


def test_a_session_that_is_not_routed_takes_a_bare_backup():
    assert harness_models(_models("deep", deep=["claude-opus-4-6"])).pi.enabled[-1] == "claude-opus-4-6"


def test_config_models_prints_the_failover_markers_the_router_compiles(capsys, roots):
    config_root, _ = roots
    _write(config_root / "config.yml", "models:\n  deep: anthropic/claude-opus-5-5\n")
    assert config_cli.main(["models"]) == 0
    assert json.loads(capsys.readouterr().out)["failover_markers"] == agent.failover.marker_sources()
