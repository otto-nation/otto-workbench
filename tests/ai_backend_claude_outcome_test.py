"""What the Claude backend says about a failed attempt, for failover to read.

The 404 envelope is the verbatim stdout of `claude -p --output-format json --model
claude-nonexistent-test` (Claude Code 2.1.345, Vertex, exit 1), with stderr
`[claude-code:unrecognized_model] {...}` and the SessionEnd hook noise.

Not: whether a failure triggers a backup (`agent_failover_test`).
"""

from __future__ import annotations

import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import agent.backend
import agent.backend_claude
import agent.failover
from agent.backend_events import claude_run_error
from agent.failover import Reason, classify

NOT_FOUND = {
    "is_error": True, "num_turns": 1, "subtype": "success", "api_error_status": 404,
    "terminal_reason": "api_error", "type": "result", "total_cost_usd": 0,
    "result": (
        "There's an issue with the selected model (claude-nonexistent-test). It may not exist "
        "or you may not have access to it. Run --model to pick a different model. "
        "(Vertex region: us, from CLOUD_ML_REGION)"
    ),
}
QUOTA = {"type": "result", "is_error": True, "api_error_status": 429, "result": "API Error: 429 rate_limit_error"}
RETRY_429 = {"type": "system", "subtype": "api_retry", "attempt": 3, "error_status": 429, "error": "rate_limit"}
RETRY_529 = {"type": "system", "subtype": "api_retry", "attempt": 2, "error_status": 529, "error": "overloaded"}
OK = {"type": "result", "is_error": False, "result": "done", "total_cost_usd": 0.1}


def test_a_404_envelope_reads_as_a_model_the_provider_does_not_serve():
    error = claude_run_error([NOT_FOUND])
    assert error.startswith("404 There's an issue with the selected model")
    assert classify(error) is Reason.PROVIDER_ERROR


def test_a_429_result_is_quota_and_the_last_error_result_wins():
    assert classify(claude_run_error([NOT_FOUND, QUOTA])) is Reason.QUOTA
    assert classify(claude_run_error([QUOTA, NOT_FOUND])) is Reason.PROVIDER_ERROR


def test_with_no_error_result_the_last_api_retry_is_the_account():
    assert classify(claude_run_error([RETRY_429, RETRY_529])) is Reason.PROVIDER_ERROR
    assert classify(claude_run_error([RETRY_529, RETRY_429])) is Reason.QUOTA


def test_a_clean_run_that_retried_has_an_error_only_if_it_failed():
    assert claude_run_error([OK]) == ""
    assert claude_run_error([]) == ""


def _completed(stdout, stderr="", returncode=1):
    return types.SimpleNamespace(stdout=stdout, stderr=stderr, returncode=returncode)


def test_a_failed_prompt_carries_the_envelopes_account_not_the_hook_noise(monkeypatch, tmp_path):
    monkeypatch.setattr(
        agent.backend_claude.subprocess, "run",
        lambda *a, **kw: _completed(
            json.dumps(NOT_FOUND),
            '[claude-code:unrecognized_model] {"model":"claude-nonexistent-test"}\n'
            "SessionEnd hook [...] failed: Hook cancelled\n"))
    outcome = agent.backend_claude.prompt("q", cwd=str(tmp_path), model="claude-nonexistent-test")
    assert outcome.exit_code == 1
    assert outcome.error.startswith("404 There's an issue")
    assert classify(outcome.error) is Reason.PROVIDER_ERROR


def test_a_failed_prompt_with_no_envelope_falls_back_to_what_the_cli_printed(monkeypatch, tmp_path):
    monkeypatch.setattr(
        agent.backend_claude.subprocess, "run", lambda *a, **kw: _completed("", "API rate limit exceeded: 429"))
    outcome = agent.backend_claude.prompt("q", cwd=str(tmp_path))
    assert classify(outcome.error) is Reason.QUOTA


def test_a_successful_prompt_has_no_error(monkeypatch, tmp_path):
    monkeypatch.setattr(
        agent.backend_claude.subprocess, "run", lambda *a, **kw: _completed(json.dumps(OK), returncode=0))
    assert agent.backend_claude.prompt("q", cwd=str(tmp_path)).error is None


class _Proc:
    def __init__(self, lines, stderr, returncode):
        import io
        self.stdout = iter(lines)
        self.stderr = io.StringIO(stderr)
        self.stdin = types.SimpleNamespace(write=lambda s: None, close=lambda: None)
        self.returncode = returncode

    def wait(self, timeout=None):
        return self.returncode


@pytest.fixture
def fake_proc(monkeypatch):
    def install(lines, stderr="", returncode=1):
        monkeypatch.setattr(
            subprocess, "Popen", lambda *a, **kw: _Proc([json.dumps(r) + "\n" for r in lines], stderr, returncode))
    return install


def _inv(tmp_path, log=True):
    return agent.backend.AgentInvocation(
        prompt="p", cwd=str(tmp_path), session_log=str(tmp_path / "s.jsonl") if log else "")


def test_an_agent_run_reads_its_failure_from_its_own_log(fake_proc, tmp_path):
    fake_proc([RETRY_429, NOT_FOUND], stderr="boom\n")
    outcome = agent.backend_claude.invoke_agent(_inv(tmp_path))
    assert outcome.exit_code == 1 and outcome.error.startswith("404 ")


def test_an_agent_run_that_exited_non_zero_with_no_result_reports_its_stderr(fake_proc, tmp_path):
    fake_proc([], stderr="Overloaded: 529\n")
    outcome = agent.backend_claude.invoke_agent(_inv(tmp_path))
    assert classify(outcome.error) is Reason.PROVIDER_ERROR


def test_a_clean_agent_run_has_no_error_whatever_it_retried(fake_proc, tmp_path):
    fake_proc([RETRY_429, OK], returncode=0)
    outcome = agent.backend_claude.invoke_agent(_inv(tmp_path))
    assert (outcome.exit_code, outcome.error) == (0, None)


def test_a_fix_pass_without_a_log_still_reports_why_it_failed(fake_proc, tmp_path, capsys):
    fake_proc([QUOTA], stderr="[claude-code:api_error] 429\n")
    outcome = agent.backend_claude.invoke_fix(_inv(tmp_path, log=False))
    assert classify(outcome.error) is Reason.QUOTA
    # stderr is still shown as it arrives, not swallowed by the capture.
    assert "[claude-code:api_error] 429" in capsys.readouterr().err


def test_a_fix_pass_with_a_log_appends_the_stderr_it_captured(fake_proc, tmp_path):
    fake_proc([NOT_FOUND], stderr="[claude-code:unrecognized_model]\n")
    inv = _inv(tmp_path)
    outcome = agent.backend_claude.invoke_fix(inv)
    log = Path(inv.session_log).read_text()
    assert "--- stderr (exit 1) ---" in log and "unrecognized_model" in log
    assert outcome.error.startswith("404 ")


def test_a_recovered_retry_before_a_non_error_result_is_not_the_account():
    assert claude_run_error([RETRY_429, OK]) == ""
