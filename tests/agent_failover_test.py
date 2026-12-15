"""Failover to backup models: what counts as a provider failure, and the chain that acts on it.

Not: how a chain is resolved (`agent_backups_test`), the backends' own error
extraction (`ai_backend_claude_test`, `ai_backend_pi_provider_error_test`).
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import agent.backend
import agent.failover
import agent.invoke
import agent.usage
from agent.backend import AgentInvocation
from agent.failover import (
    FailoverResult, InvocationOutcome, PromptOutcome, Reason, RefusalKind, classify, settle_preflight,
)
from agent.models import ModelRef, ModelTarget

PRIMARY = ModelTarget("opus", "anthropic", "high")
BACKUP = ModelTarget("grok", "xai", "medium")
SECOND = ModelTarget("gemini", "google-vertex", None)

# ── The classifier: every real log shape ─────────────────────────────────────

QUOTA = [
    '429 [{"error":{"code":429,"message":"Quota exceeded for aiplatform.googleapis.com/online_prediction",'
    '"status":"RESOURCE_EXHAUSTED"}}]',
    '{"error":{"message":"{\\"code\\": 429, \\"message\\": \\"TPM quota exhausted\\", '
    '\\"status\\": \\"RESOURCE_EXHAUSTED\\"}","code":429,"status":"Too Many Requests"}}',
    'xai API error (429): 429 "Too many requests for team abc and model grok-4.6"',
    "API error 429 rate_limit",
    "RESOURCE_EXHAUSTED",
]
PROVIDER = [
    "529 overloaded_error",
    "Overloaded",
    "The model is currently at capacity due to high demand. Please try again later.",
    "Service temporarily unavailable. The model's availability is currently degraded.",
    'xai API error (503): 503 "Service temporarily unavailable. The model did not respond to this request."',
    "xai API error (520): 520 <html>cloudflare-5xx-errors/error-520</html>",
    "Internal error during token generation",
    "500 Internal Server Error",
    *(f"HTTP {code}" for code in (502, 504, 524, 525)),
    "504 Gateway Timeout", "524 A Timeout Occurred", "xai API error (504): 504 Gateway Timeout",
    "ModelNotServed: grok-9 is not served",
    "404 not_found_error: model: claude-x",
    "model_not_found",
    "404 There's an issue with the selected model (claude-x). It may not exist",
    "Model foo is not available on provider bar",
]
NON_TRIGGER = [
    "Operation aborted", "This operation was aborted", "Request aborted",
    "xai API error (403): 403 status code (no body)",
    "401 Unauthorized", "permission denied", "authentication failed", "invalid_api_key",
    "Provider is not configured", "no credentials for google-vertex",
    "400 INVALID_ARGUMENT", "prompt is too long: 250000 tokens > 200000",
    "UND_ERR_HEADERS_TIMEOUT", "UND_ERR_SOCKET other side closed", "getaddrinfo EAI_AGAIN", "connect ETIMEDOUT",
    "request timed out", "agent stalled", "error_max_turns", "max_budget exceeded", "no_write_tool",
    "PiUnresolvable: no pi", "ModelNotConfigured: provider without model",
    # A 400 or 403 that mentions a model must never read as "not found".
    "403 forbidden: model gemini not found in your allow-list",
    "400 invalid_argument: model_not_found in request body",
    "", "something went wrong",
]


@pytest.mark.parametrize("text", QUOTA)
def test_quota_texts_are_quota(text):
    assert classify(text) is Reason.QUOTA


@pytest.mark.parametrize("text", PROVIDER)
def test_provider_texts_are_provider_errors(text):
    assert classify(text) is Reason.PROVIDER_ERROR


@pytest.mark.parametrize("text", NON_TRIGGER)
def test_everything_else_is_a_non_trigger(text):
    assert classify(text) is Reason.NON_TRIGGER


def test_a_refusal_before_spawn_follows_its_kind_not_its_text():
    assert classify("anything", RefusalKind.MODEL_NOT_SERVED) is Reason.PROVIDER_ERROR
    assert classify("429 quota exceeded", RefusalKind.LOCAL_CONFIG) is Reason.NON_TRIGGER
    assert classify(None, RefusalKind.MODEL_NOT_SERVED) is Reason.PROVIDER_ERROR


def test_a_success_is_never_a_trigger():
    assert agent.failover.reason_of(InvocationOutcome(0, "429")) is Reason.NON_TRIGGER


# ── The loop, against a fake backend ─────────────────────────────────────────


class FakeModule:
    """A backend whose answer per model is scripted, and which logs the way a real one does."""

    def __init__(self, answers: dict[str, InvocationOutcome | PromptOutcome]):
        self.answers = answers
        self.calls: list[str] = []

    def _answer(self, model):
        self.calls.append(model)
        return self.answers[model]

    def invoke_agent(self, inv):
        outcome = self._answer(inv.model)
        # Truncates, as every backend does, then writes this attempt's own result record.
        Path(inv.session_log).write_text(json.dumps({
            "type": "result", "total_cost_usd": 1.0,
            "modelUsage": {inv.model: {"costUSD": 1.0}},
            "usage": {"input_tokens": 1, "output_tokens": 1},
        }) + "\n")
        return outcome

    invoke_fix = invoke_agent

    def prompt(self, text, *, cwd, model, thinking, provider):
        return self._answer(model)

    def ledger_provider(self):
        return "anthropic"

    def ledger_thinking(self, thinking):
        return thinking


@pytest.fixture
def chain(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_BACKEND", "pi")
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    rows = []
    monkeypatch.setattr(agent.backend, "_record", lambda **kw: rows.append(kw))

    def install(answers):
        module = FakeModule(answers)
        monkeypatch.setattr(agent.backend, "_get_module", lambda: module)
        return module

    install.rows = rows
    install.tmp = tmp_path
    return install


def _inv(chain, **kw):
    kw.setdefault("backups", (BACKUP, SECOND))
    return AgentInvocation(
        prompt="p", cwd=str(chain.tmp), session_log=str(chain.tmp / "s.jsonl"),
        model="opus", provider="anthropic", thinking="high", phase="scout", **kw)


def test_a_provider_failure_moves_the_call_to_the_next_backup(chain):
    module = chain({
        "opus": InvocationOutcome(1, "429 Quota exceeded"),
        "grok": InvocationOutcome(0),
    })
    result = agent.backend.invoke_agent_result(_inv(chain))
    assert module.calls == ["opus", "grok"]
    assert (result.exit_code, result.served_model, result.served_provider, result.served_thinking) == (
        0, "grok", "xai", "medium")
    assert result.attempts == 2 and not result.final_is_quota


def test_every_candidate_failing_returns_the_last_failure_and_whether_it_was_quota(chain):
    chain({
        "opus": InvocationOutcome(1, "503 unavailable"),
        "grok": InvocationOutcome(1, "overloaded"),
        "gemini": InvocationOutcome(1, "Quota exceeded"),
    })
    result = agent.backend.invoke_agent_result(_inv(chain))
    assert (result.exit_code, result.served_model, result.attempts, result.final_is_quota) == (1, "gemini", 3, True)


def test_a_non_trigger_stops_the_chain_where_it_is(chain):
    module = chain({"opus": InvocationOutcome(1, "400 INVALID_ARGUMENT"), "grok": InvocationOutcome(0)})
    result = agent.backend.invoke_agent_result(_inv(chain))
    assert module.calls == ["opus"]
    assert (result.exit_code, result.served_model, result.attempts) == (1, "opus", 1)


def test_a_model_refused_before_spawn_fails_over_but_a_local_refusal_does_not(chain):
    module = chain({
        "opus": InvocationOutcome(1, "not served", RefusalKind.MODEL_NOT_SERVED),
        "grok": InvocationOutcome(1, "no pi", RefusalKind.LOCAL_CONFIG),
    })
    agent.backend.invoke_agent_result(_inv(chain))
    assert module.calls == ["opus", "grok"]


def test_a_call_without_backups_makes_one_attempt_whatever_it_failed_on(chain):
    module = chain({"opus": InvocationOutcome(1, "429")})
    result = agent.backend.invoke_agent_result(_inv(chain, backups=()))
    assert module.calls == ["opus"] and result.attempts == 1 and result.final_is_quota


def test_a_bare_exit_code_from_a_backend_is_an_outcome_with_no_error(chain):
    module = chain({"opus": 1, "grok": 0})
    assert agent.backend.invoke_agent_result(_inv(chain)).exit_code == 1
    assert module.calls == ["opus"]


def test_each_attempt_is_one_ledger_row_against_the_model_it_ran(chain):
    chain({"opus": InvocationOutcome(1, "529 overloaded"), "grok": InvocationOutcome(0)})
    agent.backend.invoke_agent_result(_inv(chain))
    assert [(r["model"], r["exit_code"], r["thinking"]) for r in chain.rows] == [
        ("opus", 1, "high"), ("grok", 0, "medium")]
    # Each row read only its own attempt's log: one result record, one dollar.
    assert [r["usage"].cost for r in chain.rows] == [1.0, 1.0]


def test_the_merged_log_keeps_every_attempt_and_the_ledger_never_reads_it_merged(chain):
    chain({"opus": InvocationOutcome(1, "529"), "grok": InvocationOutcome(0)})
    inv = _inv(chain)
    agent.backend.invoke_agent_result(inv)
    merged = [json.loads(line) for line in Path(inv.session_log).read_text().splitlines()]
    assert [next(iter(r["modelUsage"])) for r in merged] == ["opus", "grok"]
    assert agent.usage.parse_session_log(inv.session_log).cost == 2.0


def test_a_single_attempt_leaves_the_log_as_the_backend_wrote_it(chain):
    chain({"opus": InvocationOutcome(0)})
    inv = _inv(chain, backups=())
    agent.backend.invoke_agent_result(inv)
    assert len(Path(inv.session_log).read_text().splitlines()) == 1


def test_a_fix_pass_fails_over_the_same_way(chain, monkeypatch):
    module = chain({"opus": InvocationOutcome(1, "502"), "grok": InvocationOutcome(0)})
    monkeypatch.setattr(agent.backend.agent.git_guard, "guarded", MagicMock())
    guarded = agent.backend.agent.git_guard.guarded
    guarded.return_value.__enter__.return_value = {}
    monkeypatch.setattr(agent.backend.agent.machine_env, "base_env", lambda cwd: {})
    result = agent.backend.invoke_fix_result(_inv(chain))
    assert module.calls == ["opus", "grok"] and result.served_model == "grok"


def test_a_prompt_fails_over_and_returns_the_serving_models_text(chain):
    module = chain({
        "opus": PromptOutcome("", 1, None, "Quota exceeded"),
        "grok": PromptOutcome("the answer", 0),
    })
    result = agent.backend.prompt_result(
        "q", cwd=str(chain.tmp), model="opus", provider="anthropic", thinking="high",
        backups=(BACKUP,), phase="describe")
    assert module.calls == ["opus", "grok"]
    assert (result.text, result.exit_code, result.served_model) == ("the answer", 0, "grok")
    assert [r["entry_point"] for r in chain.rows] == ["prompt", "prompt"]


def test_the_plain_prompt_and_invoke_wrappers_keep_their_old_shapes(chain):
    chain({"opus": PromptOutcome("t", 0)})
    assert agent.backend.prompt("q", cwd=str(chain.tmp), model="opus") == ("t", 0)
    chain({"opus": InvocationOutcome(3)})
    assert agent.backend.invoke_agent(_inv(chain, backups=())) == 3


def test_under_claude_a_backup_on_another_provider_is_skipped_with_a_warning(chain, monkeypatch):
    module = chain({"opus": InvocationOutcome(1, "529"), "grok": InvocationOutcome(0), "gemini": InvocationOutcome(0)})
    monkeypatch.setenv("AI_BACKEND", "claude")
    import agent.backend_claude
    monkeypatch.setattr(agent.backend_claude, "ledger_provider", lambda: "anthropic")
    warnings = []
    monkeypatch.setattr(agent.failover.core.log, "warn", warnings.append)
    inv = _inv(chain, backups=(BACKUP, ModelTarget("sonnet", "anthropic", None)))
    module.answers["sonnet"] = InvocationOutcome(0)
    result = agent.backend.invoke_agent_result(inv)
    assert module.calls == ["opus", "sonnet"] and result.served_model == "sonnet"
    assert any("skipping backup xai/grok" in w for w in warnings)


def test_a_failover_warns_and_records_a_trail_event(chain, monkeypatch):
    chain({"opus": InvocationOutcome(1, "Quota exceeded"), "grok": InvocationOutcome(0)})
    warnings, events = [], []
    monkeypatch.setattr(agent.failover.core.log, "warn", warnings.append)
    monkeypatch.setattr(agent.failover.core.trail, "inherited_root", lambda: "root")
    monkeypatch.setattr(agent.failover.core.trail, "record_event", lambda *a, **kw: events.append((a, kw)))
    agent.backend.invoke_agent_result(_inv(chain))
    assert "anthropic/opus failed (quota) — failing over to xai/grok" in warnings[0]
    (args, kw), = events
    assert args[1] == "model_failover"
    assert kw["data"] == {
        "from_model": "opus", "from_provider": "anthropic", "to_model": "grok", "to_provider": "xai",
        "reason": "quota", "phase": "scout", "attempt": 1}


def test_no_trail_event_is_written_outside_a_trailed_run(chain, monkeypatch):
    chain({"opus": InvocationOutcome(1, "529"), "grok": InvocationOutcome(0)})
    monkeypatch.setattr(agent.failover.core.trail, "inherited_root", lambda: None)
    monkeypatch.setattr(
        agent.failover.core.trail, "record_event", lambda *a, **kw: pytest.fail("no root to inherit"))
    agent.backend.invoke_agent_result(_inv(chain))


class Throttle:
    def __init__(self):
        self.events = []

    def wait_if_needed(self, provider=None):
        self.events.append(("wait", provider))

    def report_exhausted(self, model, provider=None):
        self.events.append(("exhausted", model, provider))
        return 7.0


def test_each_candidate_waits_on_its_own_provider_and_a_quota_failure_is_reported_against_it(chain):
    chain({"opus": InvocationOutcome(1, "429"), "grok": InvocationOutcome(1, "429"), "gemini": InvocationOutcome(0)})
    throttle = Throttle()
    agent.backend.invoke_agent_result(_inv(chain), throttle=throttle)
    assert throttle.events == [
        ("wait", "anthropic"), ("exhausted", "opus", "anthropic"),
        ("wait", "xai"), ("exhausted", "grok", "xai"),
        ("wait", "google-vertex"),
    ]


def test_the_last_candidates_quota_is_left_for_the_one_backoff_after_the_chain(chain):
    chain({"opus": InvocationOutcome(1, "529"), "grok": InvocationOutcome(1, "429"), "gemini": InvocationOutcome(1, "429")})
    throttle = Throttle()
    result = agent.backend.invoke_agent_result(_inv(chain), throttle=throttle)
    assert result.final_is_quota
    assert ("exhausted", "gemini", "google-vertex") not in throttle.events


# ── run_agent: the single backoff after a chain ──────────────────────────────


def test_a_chain_that_ends_on_quota_backs_off_once_and_runs_the_chain_again(chain, monkeypatch):
    sleeps = []
    monkeypatch.setattr(agent.invoke.time, "sleep", sleeps.append)
    module = chain({"opus": InvocationOutcome(1, "529"), "grok": InvocationOutcome(1, "429")})
    runs = {"n": 0}
    original = module.invoke_agent

    def invoke(inv):
        outcome = original(inv)
        if inv.model == "grok":
            runs["n"] += 1
            if runs["n"] == 1:
                module.answers["grok"] = InvocationOutcome(0)
        return outcome
    module.invoke_agent = invoke
    rc = agent.invoke.run_agent(_inv(chain, backups=(BACKUP,)), throttle=Throttle())
    assert sleeps == [7.0]
    assert module.calls == ["opus", "grok", "opus", "grok"]
    assert rc == 0


def test_post_chain_retry_passes_throttle_to_replayed_candidates(chain, monkeypatch):
    monkeypatch.setattr(agent.invoke.time, "sleep", lambda s: None)
    chain({"opus": InvocationOutcome(1, "429"), "grok": InvocationOutcome(1, "429")})
    throttle = Throttle()
    agent.invoke.run_agent(_inv(chain, backups=(BACKUP,)), throttle=throttle)
    assert throttle.events[-3:] == [
        ("wait", "anthropic"), ("exhausted", "opus", "anthropic"), ("wait", "xai")]


def test_a_bare_backup_quota_error_is_not_attributed_to_the_primary_provider(chain, monkeypatch):
    monkeypatch.setattr(agent.invoke.time, "sleep", lambda s: None)
    chain({"opus": InvocationOutcome(1, "529"), "gemini": InvocationOutcome(1, "429")})
    throttle = Throttle()
    agent.invoke.run_agent(_inv(chain, backups=(ModelTarget("gemini", None, None),)), throttle=throttle)
    assert ("exhausted", "gemini", None) in throttle.events
    assert ("exhausted", "gemini", "anthropic") not in throttle.events


@pytest.mark.parametrize("text", ["foo.py:500", "bar.py:404", "used 429 tokens", "line 403 of foo.py"])
def test_bare_numbers_in_free_form_errors_do_not_match_status_codes(text):
    assert classify(text) is Reason.NON_TRIGGER


def test_a_leading_quota_status_is_not_overridden_by_a_later_line_number():
    assert classify("429 Quota exceeded\nfoo.py:403") is Reason.QUOTA
    assert classify("API rate limit exceeded: 429") is Reason.QUOTA


def test_a_chain_that_ends_on_a_non_quota_failure_does_not_replay_an_earlier_429(chain, monkeypatch):
    sleeps = []
    monkeypatch.setattr(agent.invoke.time, "sleep", sleeps.append)
    module = chain({"opus": InvocationOutcome(1, "429 Quota exceeded"), "grok": InvocationOutcome(1, "400 INVALID_ARGUMENT")})
    rc = agent.invoke.run_agent(_inv(chain, backups=(BACKUP,)), throttle=Throttle())
    assert rc == 1 and sleeps == [] and module.calls == ["opus", "grok"]


def test_a_call_without_backups_is_the_single_call_read_for_quota_from_its_log(monkeypatch, tmp_path):
    sleeps = []
    monkeypatch.setattr(agent.invoke.time, "sleep", sleeps.append)
    calls = []
    monkeypatch.setattr(agent.backend, "invoke_agent", lambda inv: calls.append(inv) or 1)
    monkeypatch.setattr(agent.invoke.agent.session, "is_quota_error", lambda log: True)
    agent.invoke.run_agent(AgentInvocation(prompt="p", cwd=str(tmp_path), session_log="x", model="opus"))
    assert len(calls) == 2 and sleeps == [30]


# ── Served-model attribution ─────────────────────────────────────────────────


def test_a_fix_result_names_the_model_that_served_it(monkeypatch, tmp_path):
    import agent.phases
    from core.phases import Phase
    settings = agent.phases.PhaseSettings("opus", "anthropic", "high", backups=(BACKUP,))
    monkeypatch.setattr(agent.invoke, "_resolved", lambda *a, **k: settings)
    monkeypatch.setattr(
        agent.backend, "invoke_fix_result",
        lambda inv: FailoverResult(0, served_model="grok", served_provider="xai"))
    result = agent.invoke.run_fix(
        Phase.CI_FIX, "p", cwd=tmp_path, session_log=str(tmp_path / "s"), produced=None)
    assert result.model == "grok"


def test_a_prompt_result_names_the_model_that_served_it(monkeypatch, tmp_path):
    import agent.phases
    from core.phases import Phase
    settings = agent.phases.PhaseSettings("opus", "anthropic", "high", backups=(BACKUP,))
    monkeypatch.setattr(agent.invoke, "_resolved", lambda *a, **k: settings)
    seen = {}

    def fake(text, **kw):
        seen.update(kw)
        return FailoverResult(0, text="ok", served_model="grok")
    monkeypatch.setattr(agent.backend, "prompt_result", fake)
    result = agent.invoke.run_prompt(Phase.DESCRIBE, "p", cwd=tmp_path, usable=lambda t: True)
    assert (result.text, result.model) == ("ok", "grok")
    assert seen["backups"] == (BACKUP,)


def test_an_eval_run_never_fails_over(monkeypatch):
    import agent.phases
    import eval.task
    settings = agent.phases.PhaseSettings("m", None, None, backups=(BACKUP,))
    monkeypatch.setattr(agent.phases, "phase_settings", lambda *a, **k: settings)
    assert eval.task.resolved_settings(types.SimpleNamespace(phase="scout"), "").backups == ()


# ── Preflight over chains ────────────────────────────────────────────────────

A, B, C = ModelRef("a", "p"), ModelRef("b", "q"), ModelRef("c", "r")


def _settle(chains, failures):
    trail, aborts = MagicMock(), []
    ok = settle_preflight(chains, failures, trail, lambda t, reason: aborts.append(reason))
    return ok, aborts, trail


def test_a_phase_passes_when_any_member_of_its_chain_is_servable():
    ok, aborts, trail = _settle({"scout": [A, B]}, {A: "a is gone"})
    assert ok and aborts == []
    assert "primary p/a is unavailable (a is gone); q/b covers it" in trail.warn.call_args.args[1]


def test_a_failed_backup_alone_only_warns():
    ok, aborts, trail = _settle({"scout": [A, B]}, {B: "b is gone"})
    assert ok and "backup q/b is unavailable" in trail.warn.call_args.args[1]


def test_a_phase_whose_every_member_failed_aborts_naming_each_failure_once_with_its_phases():
    ok, aborts, _ = _settle(
        {"scout": [A, B], "group": [A], "synth": [C]}, {A: "a gone.", B: "b gone.", C: "c gone."})
    assert not ok
    assert aborts == ["a gone. Phases: scout, group.", "b gone. Phases: scout.", "c gone. Phases: synth."]


def test_a_member_failing_in_one_phase_but_covered_in_another_still_stops_the_one_it_ends():
    ok, aborts, _ = _settle({"scout": [A], "group": [A, B]}, {A: "a gone."})
    assert not ok and aborts == ["a gone. Phases: scout."]


def test_backend_preflight_flattens_chains_per_reference_and_settles_them(monkeypatch):
    monkeypatch.setenv("AI_BACKEND", "pi")
    seen = {}

    def unservable(models, trail, cwd):
        seen["models"] = models
        return {ModelRef("a", "p"): "a gone."}
    module = types.SimpleNamespace(unservable=unservable)
    monkeypatch.setattr(agent.backend, "_get_module", lambda: module)
    chains = {"scout": [ModelRef("a", "p", "high"), B], "group": [ModelRef("a", "p")]}
    assert agent.backend.preflight(chains, MagicMock(), ".") is False
    assert seen["models"] == {A: ["scout", "group"], B: ["scout"]}
