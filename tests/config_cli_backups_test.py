"""`otto-workbench config set models.backups.<tier>` — the writes a chain could not use are refused.

Not: how a chain resolves (`agent_backups_test`).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from conftest import _load_lib

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import config.workbench_config

config_cli = _load_lib("config_cli")


def _loaded() -> config.workbench_config.WorkbenchConfig:
    return config.workbench_config.load_config()


def _written() -> str:
    path = config.workbench_config.global_config_path()
    return path.read_text() if path.exists() else ""


def test_a_backup_list_is_written_in_order():
    assert config_cli.main(["set", "models.backups.deep", "[xai/grok-4.6:low, google-vertex/gemini-4-neon]"]) == 0
    assert _loaded().models.backups.deep == ["xai/grok-4.6:low", "google-vertex/gemini-4-neon"]


def test_an_empty_list_clears_the_backups():
    assert config_cli.main(["set", "models.backups.deep", "[xai/grok-4.6]"]) == 0
    assert config_cli.main(["set", "models.backups.deep", "[]"]) == 0
    assert _loaded().models.backups.deep == []


@pytest.mark.parametrize(("value", "message"), [
    ("[light]", "cannot be the tier name 'light'"),
    ("[xai/grok-4.6, xai/grok-4.6:high]", "models.backups.{tier}[1] repeats xai/grok-4.6"),
    ("[sonnet]", "Claude alias 'sonnet'"),
    ("[xai/grok-4.6, claude-haiku-4-5]", "models.backups.{tier}[1] cannot be 'claude-haiku-4-5': Haiku is too light"),
])
@pytest.mark.parametrize("tier", ["deep", "standard"])
def test_a_list_a_chain_could_not_use_is_refused_and_not_written(tier, value, message, capsys):
    assert config_cli.main(["set", f"models.backups.{tier}", value]) == 1
    assert message.format(tier=tier) in capsys.readouterr().err
    assert "backups" not in _written()


def test_the_light_tier_may_back_up_onto_haiku():
    assert config_cli.main(["set", "models.backups.light", "[claude-haiku-4-5]"]) == 0
    assert _loaded().models.backups.light == ["claude-haiku-4-5"]


def test_a_backup_equal_to_the_same_files_primary_is_refused(capsys):
    assert config_cli.main(["set", "models.deep", "xai/grok-4.6:high"]) == 0
    assert config_cli.main(["set", "models.backups.deep", "[xai/grok-4.6:low]"]) == 1
    assert "models.backups.deep[0] repeats xai/grok-4.6" in capsys.readouterr().err
    assert "backups" not in _written()


def test_a_list_must_be_a_flow_sequence(capsys):
    assert config_cli.main(["set", "models.backups.deep", "xai/grok-4.6"]) == 1
    assert "flow sequence" in capsys.readouterr().err


def test_config_models_exports_each_tiers_backups_with_default_levels(capsys):
    assert config_cli.main(["set", "models.deep", "anthropic/claude-opus-5-5"]) == 0
    assert config_cli.main(["set", "models.backups.deep", "[xai/grok-4.6]"]) == 0
    capsys.readouterr()
    assert config_cli.main(["models"]) == 0
    import json
    assert json.loads(capsys.readouterr().out)["backups"] == {
        "deep": [{"provider": "xai", "id": "grok-4.6", "level": "high"}]}
