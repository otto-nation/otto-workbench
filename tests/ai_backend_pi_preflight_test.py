"""Preflight of Pi's models over each phase's chain: a phase passes when any member is listed.

Not: how a chain is resolved (`agent_backups_test`), the settle rule itself
(`agent_failover_test`).
"""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from conftest import unreadable_catalogue

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import agent.backend
import agent.pi_binary
import agent.pi_models
from agent.models import ModelRef


def _preflight(models, trail, cwd):
    """`agent.backend.preflight` on Pi, from a map of reference to the phases requesting it."""
    chains: dict = {}
    for ref, phases in models.items():
        for phase in phases:
            chains.setdefault(phase, []).append(ref)
    return agent.backend.preflight(chains, trail, cwd)


@pytest.fixture
def _pi_backend(monkeypatch):
    monkeypatch.setenv("AI_BACKEND", "pi")


@pytest.mark.usefixtures("_pi_backend")
class TestPreflight:
    def test_vertex_quota_is_not_its_config_surface(self, monkeypatch):
        """Pi resolves models itself, so exported Vertex env must not reach a quota check."""
        monkeypatch.setattr(agent.pi_models, "catalogue_text", unreadable_catalogue)
        models = {ModelRef("claude-sonnet-5"): ["group"]}
        assert _preflight(models, MagicMock(), ".") is True

    def test_a_model_the_named_provider_does_not_serve_stops_the_run(self, monkeypatch):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: _PREFLIGHT_LISTING)
        trail = MagicMock()
        models = {
            ModelRef("claude-sonnet-5", "google-vertex-claude"): ["single"],
            ModelRef("claude-sonnet-5", "xai"): ["scout"],
        }
        assert _preflight(models, trail, ".") is False
        reason = trail.decision.call_args.kwargs["reason"]
        assert "xai" in reason
        assert "claude-sonnet-5" in reason
        assert trail.decision.call_count == 1

    def test_every_phase_is_judged_by_its_own_provider(self, monkeypatch):
        """grok under xai and a Claude id under its own provider both pass in one run."""
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: _PREFLIGHT_LISTING)
        models = {
            ModelRef("claude-sonnet-5", "google-vertex-claude"): ["single"],
            ModelRef("grok-4.6", "xai"): ["scout"],
        }
        assert _preflight(models, MagicMock(), ".") is True

    def test_a_bare_id_is_judged_by_pis_default_provider(self, monkeypatch):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: _PREFLIGHT_LISTING)
        monkeypatch.setattr(agent.pi_models, "default_provider", lambda: "google-vertex-claude")
        assert _preflight(
            {ModelRef("claude-sonnet-5"): ["single"]}, MagicMock(), ".",
        ) is True
        assert _preflight(
            {ModelRef("grok-4.6"): ["scout"]}, MagicMock(), ".",
        ) is False

    def test_a_phase_passes_when_a_backup_in_its_chain_is_listed(self, monkeypatch):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: _PREFLIGHT_LISTING)
        trail = MagicMock()
        chains = {"scout": [ModelRef("gone", "xai"), ModelRef("grok-4.6", "xai")]}
        assert agent.backend.preflight(chains, trail, ".") is True
        assert trail.decision.call_count == 0
        assert "primary xai/gone is unavailable" in trail.warn.call_args.args[1]
        assert "xai/grok-4.6 covers it" in trail.warn.call_args.args[1]

    def test_a_phase_whose_whole_chain_is_unlisted_stops_the_run(self, monkeypatch):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: _PREFLIGHT_LISTING)
        trail = MagicMock()
        chains = {"scout": [ModelRef("gone", "xai"), ModelRef("also-gone", "xai")]}
        assert agent.backend.preflight(chains, trail, ".") is False
        assert trail.decision.call_count == 2

    def test_every_failure_is_reported_before_the_run_stops(self, monkeypatch):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", lambda _pi: _PREFLIGHT_LISTING)
        trail = MagicMock()
        models = {ModelRef("nope-1", "xai"): ["scout"], ModelRef("nope-2", "xai"): ["group"]}
        assert _preflight(models, trail, ".") is False
        assert trail.decision.call_count == 2

    def test_an_unreadable_catalogue_does_not_stop_the_run(self, monkeypatch):
        monkeypatch.setattr(agent.pi_models, "catalogue_text", unreadable_catalogue)
        trail = MagicMock()
        models = {ModelRef("anything", "xai"): ["scout"]}
        assert _preflight(models, trail, ".") is True
        assert trail.warn.call_count == 1
        assert trail.warn.call_args.args[0] == "model_preflight"
        assert "no catalogue in tests" in trail.warn.call_args.args[1]
        assert trail.decision.call_count == 0

    def test_no_pi_to_choose_does_not_stop_the_run(self, monkeypatch):
        """The spawn that needs one reports why; preflight is an optional lookup."""
        def unresolvable(_cwd):
            raise agent.pi_binary.PiUnresolvable("no pi")
        monkeypatch.setattr(agent.pi_binary, "resolve", unresolvable)
        trail = MagicMock()
        models = {ModelRef("anything", "xai"): ["scout"]}
        assert _preflight(models, trail, ".") is True
        assert trail.warn.call_count == 1
        assert trail.warn.call_args.args[0] == "model_preflight"
        assert "no pi could be chosen" in trail.warn.call_args.args[1]
        assert trail.decision.call_count == 0


_PREFLIGHT_LISTING = """\
provider              model              context  max-out  thinking  images
google-vertex-claude  claude-sonnet-5    1M       128K     yes       yes
xai                   grok-4.6           500K     500K     yes       yes
"""
