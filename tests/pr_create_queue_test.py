"""The queue slots `pr.create.run_create` holds: heavy for the push, agent for the AI call."""

from __future__ import annotations

from contextlib import contextmanager

import pytest

from pr_create_support import (  # noqa: E402
    AI_TITLE, h, run_create,  # noqa: F401
)
import core.heavy_gate  # noqa: E402
from core.heavy_gate import GateUnavailable, HeavyWork, NO_HOLD  # noqa: E402
from pr.create import CreateOptions  # noqa: E402


@pytest.fixture
def holds(h, monkeypatch):
    """Install a factory that records each hold that would wait, in event order."""
    refused: set[HeavyWork] = set()

    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        if not hooks:
            yield NO_HOLD
            return
        h.event(f"hold-{work.value}")
        if work in refused:
            raise GateUnavailable("no room", retryable=True)
        yield NO_HOLD
        h.event(f"release-{work.value}")

    monkeypatch.setattr(core.heavy_gate, "_factory", factory)
    return refused


def test_the_agent_slot_is_taken_after_the_push_and_held_only_for_the_ai_call(h, holds):
    h.repo()

    assert run_create(h.ctx(), CreateOptions()) == 0

    assert h.events == [
        "token", "nesting", "push", "hold-push", "release-push",
        "hold-generate", "ai", "release-generate", "gh",
    ]


def test_a_hand_written_title_and_body_ask_for_no_agent_slot(h, holds):
    h.repo()

    opts = CreateOptions(title="feat: mine", body="## Summary\n\nmine")
    assert run_create(h.ctx(), opts) == 0

    assert "hold-generate" not in h.events
    assert "ai" not in h.events


def test_a_dry_run_asks_for_no_agent_slot(h, holds):
    h.repo()

    assert run_create(h.ctx(), CreateOptions(dry_run=True)) == 0

    assert "hold-generate" not in h.events


def test_no_agent_slot_still_opens_the_pr_with_commit_derived_content(h, holds, capsys):
    h.repo()
    holds.add(HeavyWork.GENERATE)

    assert run_create(h.ctx(), CreateOptions()) == 0

    err = capsys.readouterr().err
    assert "✗ No agent slot for the PR description: no room" in err
    assert "opening with commit-derived content" in err
    assert "ai" not in h.events
    assert h.events[-2:] == ["hold-generate", "gh"]
    assert AI_TITLE not in h.gh_calls[0]
    assert h.remote_has_branch()


def test_no_push_slot_exits_tempfail_without_calling_ai_or_gh(h, holds, capsys):
    h.repo()
    holds.add(HeavyWork.PUSH)

    assert run_create(h.ctx(), CreateOptions()) == 75

    err = capsys.readouterr().err
    assert "timed out waiting for an otto-queue slot" in err
    assert "hold-generate" not in h.events
    assert "ai" not in h.events
    assert "gh" not in h.events
    assert not h.remote_has_branch()
