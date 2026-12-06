"""Tests for agent.invoke — the one owner of an agent invocation.

``agent.registry`` says what a phase is set to and ``agent.phases`` says what it
resolves to; here the subject is what the three runners do with that. Chiefly:
that each phase reaches only the runner its shape names, that what the phase
resolved to is what the backend is told, and that a runner spends nothing the
shape has no use for.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import agent.invoke
import agent.phases
import agent.backend
from core.phases import Phase, PhaseShape
import agent.session


def _answers(*replies):
    """A backend stub returning each reply in turn, recording the prompts it saw."""
    seen = []
    remaining = list(replies)

    def prompt(text, **kwargs):
        seen.append((text, kwargs))
        return remaining.pop(0) if remaining else ("", 0)

    return prompt, seen


@pytest.fixture
def backend(monkeypatch):
    """Install a prompt stub and hand back the calls it recorded."""

    def install(*replies):
        prompt, seen = _answers(*replies)
        monkeypatch.setattr(agent.backend, "prompt", prompt)
        return seen

    return install


class TestRunPromptResult:
    def test_reports_the_answer_and_its_verdict(self, backend, tmp_path):
        backend(("the answer", 0))
        result = agent.invoke.run_prompt(
            Phase.DESCRIBE, "ask", cwd=tmp_path, usable=lambda t: True,
        )
        assert result == agent.invoke.PromptResult("the answer", 0, True)
        assert result.ok

    def test_an_unusable_answer_is_not_ok(self, backend, tmp_path):
        backend(("nonsense", 0), ("nonsense", 0))
        result = agent.invoke.run_prompt(
            Phase.DESCRIBE, "ask", cwd=tmp_path, usable=lambda t: False,
        )
        assert result.exit_code == 0
        assert not result.usable
        assert not result.ok

    def test_a_failed_call_is_never_usable(self, backend, tmp_path):
        """There is no answer to judge, whatever the predicate would say of "".

        Reporting usable=True on a failure would let a caller reading `.usable`
        consume the empty string the backend returned with its error.
        """
        backend(("", 1))
        result = agent.invoke.run_prompt(
            Phase.DESCRIBE, "ask", cwd=tmp_path, usable=lambda t: True,
        )
        assert not result.usable
        assert not result.ok

    def test_the_verdict_judges_the_answer_that_came_back(self, backend, tmp_path):
        """After a retry that is the second answer, which is the one returned.

        A verdict computed against the first would call the result unusable
        while handing the caller an answer that parses perfectly well.
        """
        backend(("nonsense", 0), ("42", 0))
        result = agent.invoke.run_prompt(
            Phase.DESCRIBE, "ask", cwd=tmp_path, usable=lambda t: t.isdigit(),
        )
        assert (result.text, result.usable) == ("42", True)


class TestRunPromptRetry:
    def test_an_unparseable_answer_earns_one_retry(self, backend, tmp_path):
        seen = backend(("nonsense", 0), ("42", 0))
        result = agent.invoke.run_prompt(
            Phase.DESCRIBE, "ask", cwd=tmp_path, usable=lambda t: t.isdigit(),
        )
        assert result.text == "42"
        assert result.ok
        assert len(seen) == 2

    def test_the_retry_carries_the_original_prompt(self, backend, tmp_path):
        seen = backend(("nonsense", 0), ("42", 0))
        agent.invoke.run_prompt(
            Phase.DESCRIBE, "ask", cwd=tmp_path, usable=lambda t: t.isdigit(),
        )
        assert seen[1][0].endswith("ask")
        assert seen[1][0] != "ask"

    def test_a_failed_call_is_not_retried(self, backend, tmp_path):
        """The backend already reported why, and the same call would reproduce it."""
        seen = backend(("", 1))
        agent.invoke.run_prompt(
            Phase.DESCRIBE, "ask", cwd=tmp_path, usable=lambda t: t.isdigit(),
        )
        assert len(seen) == 1


class TestRunPromptResolution:
    """What the phase resolved to is what the backend is told."""

    def _kwargs(self, backend, tmp_path, **kw):
        seen = backend(("ok", 0))
        agent.invoke.run_prompt(
            Phase.DESCRIBE, "ask", cwd=tmp_path, usable=lambda t: True, **kw,
        )
        return seen[0][1]

    def test_passes_the_resolved_model_and_thinking_level(self, backend, tmp_path):
        kwargs = self._kwargs(backend, tmp_path)
        settings = agent.phases.phase_settings(Phase.DESCRIBE, None)
        assert (kwargs["model"], kwargs["thinking"], kwargs["provider"]) == (
            settings.model, settings.thinking, settings.provider)

    def test_the_provider_and_level_come_from_the_phases_model(self, backend, tmp_path, monkeypatch):
        """One reference names all three, so the backend gets all three from it."""
        monkeypatch.delenv(Phase.DESCRIBE.thinking_env_key, raising=False)
        monkeypatch.delenv("WORKBENCH_AI_THINKING", raising=False)
        monkeypatch.setenv(Phase.DESCRIBE.model_env_key, "openai/gpt-6-luna:low")
        kwargs = self._kwargs(backend, tmp_path)
        assert (kwargs["model"], kwargs["provider"], kwargs["thinking"]) == (
            "gpt-6-luna", "openai", "low")

    def test_an_env_override_reaches_the_backend(self, backend, tmp_path, monkeypatch):
        """Being a phase is what earns these calls an operator-movable model."""
        monkeypatch.setenv(Phase.DESCRIBE.model_env_key, "claude-haiku-4-5")
        assert self._kwargs(backend, tmp_path)["model"] == "claude-haiku-4-5"

    def test_the_working_directory_is_passed_as_a_string(self, backend, tmp_path):
        # ai_backend stats it and the CLI is spawned in it; a Path would reach
        # neither as itself.
        assert self._kwargs(backend, tmp_path)["cwd"] == str(tmp_path)

    def test_the_ledger_task_defaults_to_the_phase(self, backend, tmp_path):
        assert self._kwargs(backend, tmp_path)["task"] == "describe"

    def test_a_caller_may_bill_to_a_narrower_task(self, backend, tmp_path):
        # One rebase phase spans six of these, so the ledger separates them.
        kwargs = self._kwargs(backend, tmp_path, task="lockfile-regen")
        assert kwargs["task"] == "lockfile-regen"

    def test_the_pr_coordinates_are_forwarded(self, backend, tmp_path):
        kwargs = self._kwargs(backend, tmp_path, repo="o/r", pr="7")
        assert (kwargs["repo"], kwargs["pr"]) == ("o/r", "7")


class TestRunPromptSpendsNothingItCannotUse:
    """A stateless call has no turn loop and no cap the pipeline enforces.

    ``agent_registry_test`` pins no ``max_turns`` or ``max_budget`` for a
    prompt-shaped phase on the grounds that nothing reads them. This is what
    makes that true — without it, the registry's silence would only mean the
    fields were never looked at *yet*.
    """

    @pytest.mark.parametrize("resolver", ["phase_turns", "phase_budget"])
    def test_neither_sizing_resolver_is_consulted(
        self, backend, tmp_path, monkeypatch, resolver,
    ):
        def refuse(*args, **kwargs):
            raise AssertionError(f"run_prompt consulted {resolver}")

        monkeypatch.setattr(agent.phases, resolver, refuse)
        backend(("ok", 0))
        agent.invoke.run_prompt(
            Phase.DESCRIBE, "ask", cwd=tmp_path, usable=lambda t: True,
        )

    def test_the_backend_is_told_no_turn_or_budget_ceiling(self, backend, tmp_path):
        seen = backend(("ok", 0))
        agent.invoke.run_prompt(
            Phase.DESCRIBE, "ask", cwd=tmp_path, usable=lambda t: True,
        )
        assert "max_turns" not in seen[0][1]
        assert "max_budget" not in seen[0][1]


class TestShapeGuards:
    """A phase reaches exactly the runner its spec names.

    The three entry points differ in what they hand the agent — tools, write
    access to the branch, neither — so running a phase through the wrong one
    grants it powers nobody declared. The error names both shapes because the
    fix is always one of the two: change the call, or change the spec.
    """

    @pytest.mark.parametrize("phase", [
        p for p, s in agent.invoke.PHASES.items() if s.shape is not PhaseShape.PROMPT
    ])
    def test_run_prompt_refuses_a_phase_of_another_shape(self, phase, tmp_path):
        with pytest.raises(ValueError, match="run_prompt"):
            agent.invoke.run_prompt(
                phase, "ask", cwd=tmp_path, usable=lambda t: True,
            )

    @pytest.mark.parametrize("phase", [
        p for p, s in agent.invoke.PHASES.items() if s.shape is not PhaseShape.FIX
    ])
    def test_run_fix_refuses_a_phase_of_another_shape(self, phase, tmp_path):
        with pytest.raises(ValueError, match="run_fix"):
            agent.invoke.run_fix(
                phase, "fix it", cwd=tmp_path,
                session_log=str(tmp_path / "s.jsonl"), produced=None,
            )

    def test_the_refusal_names_the_shape_the_spec_gave(self, tmp_path):
        with pytest.raises(ValueError, match="prompt"):
            agent.invoke.run_fix(
                Phase.DESCRIBE, "fix it", cwd=tmp_path,
                session_log=str(tmp_path / "s.jsonl"), produced=None,
            )

    def test_a_guard_rejects_before_the_backend_is_reached(self, monkeypatch, tmp_path):
        def refuse(*args, **kwargs):
            raise AssertionError("the backend was reached for a mis-shaped phase")

        monkeypatch.setattr(agent.backend, "prompt", refuse)
        with pytest.raises(ValueError):
            agent.invoke.run_prompt(
                Phase.FIX, "ask", cwd=tmp_path, usable=lambda t: True,
            )


class TestRunFixWithoutAGuard:
    """``produced=None`` is a caller with no signal that work landed."""

    def _invocation(self, monkeypatch, calls):
        monkeypatch.setattr(
            agent.backend, "invoke_fix",
            lambda inv: calls.append(inv) or 0,
        )

    def test_the_pass_runs_once_and_is_not_retried(self, monkeypatch, tmp_path):
        calls = []
        self._invocation(monkeypatch, calls)
        result = agent.invoke.run_fix(
            Phase.CI_FIX, "fix it", cwd=tmp_path,
            session_log=str(tmp_path / "s.jsonl"), produced=None,
        )
        assert len(calls) == 1
        assert result == agent.invoke.FixResult(0, None)
        assert result.ok

    def test_the_result_names_the_model_the_backend_was_given(
        self, monkeypatch, tmp_path,
    ):
        calls = []
        self._invocation(monkeypatch, calls)
        result = agent.invoke.run_fix(
            Phase.CI_FIX, "fix it", cwd=tmp_path,
            session_log=str(tmp_path / "s.jsonl"), produced=None,
            model="anthropic/claude-test-1",
        )
        assert calls[0].model == "claude-test-1"
        assert result.model == calls[0].model

    def test_the_phase_sizes_the_pass_when_the_caller_does_not(
        self, monkeypatch, tmp_path,
    ):
        calls = []
        self._invocation(monkeypatch, calls)
        agent.invoke.run_fix(
            Phase.CI_FIX, "fix it", cwd=tmp_path,
            session_log=str(tmp_path / "s.jsonl"), produced=None,
        )
        assert calls[0].max_turns == agent.phases.phase_turns(Phase.CI_FIX)
        assert calls[0].max_budget == agent.phases.phase_budget(Phase.CI_FIX)

    def test_a_caller_that_sized_the_pass_itself_keeps_its_numbers(
        self, monkeypatch, tmp_path,
    ):
        """It already put the turn count in the prompt; the two must agree."""
        calls = []
        self._invocation(monkeypatch, calls)
        agent.invoke.run_fix(
            Phase.CI_FIX, "fix it", cwd=tmp_path,
            session_log=str(tmp_path / "s.jsonl"), produced=None,
            max_turns=7, max_budget=0.25,
        )
        assert (calls[0].max_turns, calls[0].max_budget) == (7, 0.25)

    def test_the_worktree_is_the_only_directory_granted_by_default(
        self, monkeypatch, tmp_path,
    ):
        calls = []
        self._invocation(monkeypatch, calls)
        agent.invoke.run_fix(
            Phase.CI_FIX, "fix it", cwd=tmp_path,
            session_log=str(tmp_path / "s.jsonl"), produced=None,
        )
        assert calls[0].add_dirs == [str(tmp_path)]


class TestRunAgentQuotaRetry:
    """A 429 is the one failure worth trying again unchanged."""

    def _agent(self, monkeypatch, codes, *, quota=True):
        calls = []
        remaining = list(codes)
        monkeypatch.setattr(
            agent.backend, "invoke_agent",
            lambda inv: calls.append(inv) or remaining.pop(0),
        )
        monkeypatch.setattr(agent.session, "is_quota_error",
                            lambda log_path: quota)
        monkeypatch.setattr(agent.invoke.time, "sleep", lambda seconds: None)
        return calls

    def _inv(self, tmp_path, model="sonnet", provider=None):
        return agent.backend.AgentInvocation(
            prompt="p", cwd=str(tmp_path), model=model, provider=provider,
            session_log=str(tmp_path / "s.jsonl"),
        )

    def test_a_quota_failure_is_retried_once(self, monkeypatch, tmp_path):
        calls = self._agent(monkeypatch, [1, 0])
        assert agent.invoke.run_agent(self._inv(tmp_path)) == 0
        assert len(calls) == 2

    def test_a_quota_failure_with_no_model_is_retried_too(self, monkeypatch, tmp_path):
        """A phase on the backend's default model hits quota like any other."""
        calls = self._agent(monkeypatch, [1, 0])
        assert agent.invoke.run_agent(self._inv(tmp_path, model=None)) == 0
        assert len(calls) == 2

    def test_any_other_failure_is_returned_as_is(self, monkeypatch, tmp_path):
        calls = self._agent(monkeypatch, [1], quota=False)
        assert agent.invoke.run_agent(self._inv(tmp_path)) == 1
        assert len(calls) == 1

    def test_a_success_is_not_retried(self, monkeypatch, tmp_path):
        calls = self._agent(monkeypatch, [0])
        assert agent.invoke.run_agent(self._inv(tmp_path)) == 0
        assert len(calls) == 1

    def test_a_429_holds_back_the_agents_on_that_provider_only(self, monkeypatch, tmp_path):
        """The throttle is keyed by the provider the invocation names."""
        monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path))
        self._agent(monkeypatch, [1, 0])
        throttle = agent.invoke.QuotaThrottle()
        inv = self._inv(tmp_path, model="grok-4.6", provider="xai")
        agent.invoke.run_agent(inv, throttle=throttle)
        assert throttle.resume_at("xai") > 0
        assert throttle.resume_at() == 0

        slept = []
        monkeypatch.setattr(agent.invoke.time, "sleep", lambda s: slept.append(s))
        agent.invoke.QuotaThrottle().wait_if_needed("google-vertex-claude")
        assert slept == []
        agent.invoke.QuotaThrottle().wait_if_needed("xai")
        assert slept

    def test_an_agent_waits_on_the_provider_it_calls(self, monkeypatch, tmp_path):
        monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path))
        self._agent(monkeypatch, [0])
        waits = []

        class Recording:
            def wait_if_needed(self, provider=None):
                waits.append(provider)

        inv = self._inv(tmp_path, model="grok-4.6", provider="xai")
        agent.invoke.run_agent(inv, throttle=Recording())
        assert waits == ["xai"]

    def test_a_shared_throttle_holds_the_other_agents_back(
        self, monkeypatch, tmp_path,
    ):
        monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path))
        self._agent(monkeypatch, [1, 0])
        throttle = agent.invoke.QuotaThrottle()
        agent.invoke.run_agent(self._inv(tmp_path), throttle=throttle)
        # The backoff the failure set is what a sibling agent waits out.
        assert throttle.resume_at() > 0

        slept = []
        monkeypatch.setattr(agent.invoke.time, "sleep", lambda s: slept.append(s))
        agent.invoke.QuotaThrottle().wait_if_needed()
        assert slept
        assert slept[0] == pytest.approx(30, abs=2)


class TestRunFixRetryPolicy:
    """The unproductive path must use the same formula as leftover retry."""

    def test_an_unproductive_fix_retry_uses_the_phase_formula(
        self, monkeypatch, tmp_path,
    ):
        calls = []
        monkeypatch.setattr(
            agent.backend, "invoke_fix",
            lambda inv: calls.append(inv.max_turns) or 0,
        )
        log = tmp_path / "s.jsonl"
        log.write_text(json.dumps({
            "type": "result", "subtype": "error_max_turns", "num_turns": 15,
        }) + "\n")
        agent.invoke.run_fix(
            Phase.FIX, "fix it", cwd=tmp_path,
            session_log=str(log), produced=lambda: False,
            max_turns=15,
        )
        assert calls[0] == 15
        assert calls[1] == agent.phases.phase_retry_turns(Phase.FIX, 15)

    def test_a_guarded_result_names_the_model_it_ran_on(self, monkeypatch, tmp_path):
        monkeypatch.setattr(agent.backend, "invoke_fix", lambda inv: 0)
        result = agent.invoke.run_fix(
            Phase.CI_FIX, "fix it", cwd=tmp_path,
            session_log=str(tmp_path / "s.jsonl"), produced=lambda: True,
            model="anthropic/claude-test-1",
        )
        assert result.model == "claude-test-1"
