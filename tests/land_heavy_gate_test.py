"""git.land._commit takes one HeavyWork.COMMIT hold across commit + hook retry."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import core.heavy_gate  # noqa: E402
import git.client  # noqa: E402
import git.land  # noqa: E402
from core.heavy_gate import GateUnavailable, HeavyWork  # noqa: E402
from core.proc import CmdResult  # noqa: E402
from git.land import CommitStatus  # noqa: E402


class _Hold:
    env = {"OTTO_QUEUE_ENTRY": "7", "OTTO_QUEUE_CLASS": "heavy"}

    def __init__(self) -> None:
        self.codes: list[int] = []

    def wrap_argv(self, argv: list[str]) -> list[str]:
        return ["wrap", *argv]

    def record(self, exit_status: int) -> None:
        self.codes.append(exit_status)


@pytest.fixture(autouse=True)
def _restore_factory():
    previous = core.heavy_gate._factory
    yield
    core.heavy_gate.install(previous)


def _install(factory):
    core.heavy_gate.install(factory)


def _reach_commit(monkeypatch) -> None:
    monkeypatch.setattr(git.client, "is_dirty", lambda *a, **k: True)
    monkeypatch.setattr(git.land, "_stage", lambda *a, **k: None)


def test_commit_acquires_one_hold_spanning_the_hook_retry(monkeypatch):
    holds: list[dict] = []

    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        hold = _Hold()
        holds.append({"work": work, "cwd": cwd, "label": label,
                      "hooks": hooks, "hold": hold})
        yield hold

    _install(factory)
    _reach_commit(monkeypatch)
    monkeypatch.setattr(git.land, "_hook_rewrites", lambda *a, **k: ["f.py"])
    monkeypatch.setattr(git.client, "ok", lambda *a, **k: True)
    monkeypatch.setattr(git.client, "head_sha", lambda **k: "abc")
    runs: list[tuple] = []

    def fake_run(*args, **kwargs):
        runs.append((args, kwargs))
        commits = [a for a, _ in runs if a and a[0] == "commit"]
        if args and args[0] == "commit" and len(commits) == 1:
            return CmdResult(1, "", "rewritten")
        return CmdResult(0, "", "")

    monkeypatch.setattr(git.client, "run", fake_run)

    made = git.land._commit("/wt/repo", message="feat: x", paths=None, trail=None)

    assert made.sha == "abc"
    assert made.outcome is None
    assert len(holds) == 1
    assert holds[0]["work"] is HeavyWork.COMMIT
    assert holds[0]["cwd"] == "/wt/repo"
    assert holds[0]["hooks"] is True
    assert holds[0]["label"] == "git commit (repo)"
    commits = [(a, k) for a, k in runs if a and a[0] == "commit"]
    assert len(commits) == 2
    hold = holds[0]["hold"]
    for _, kwargs in commits:
        assert kwargs["wrap"].__self__ is hold
        assert kwargs["wrap"](["git"]) == ["wrap", "git"]
        assert kwargs["env"]["OTTO_QUEUE_ENTRY"] == "7"
        assert kwargs["env"]["OTTO_QUEUE_CLASS"] == "heavy"
        assert kwargs["env"]["PATH"] == os.environ["PATH"]
    assert hold.codes == [0]


def test_gate_unavailable_is_a_failed_commit(monkeypatch):
    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        raise GateUnavailable("no slot")
        yield  # noqa: E402

    _install(factory)
    _reach_commit(monkeypatch)
    runs: list = []
    monkeypatch.setattr(git.client, "run", lambda *a, **k: runs.append(a) or CmdResult(0, "", ""))

    made = git.land._commit("/wt/repo", message="feat: x", paths=None, trail=None)

    assert made.sha == ""
    assert made.outcome is not None
    assert made.outcome.status is CommitStatus.COMMIT_FAILED
    assert made.outcome.error == "no slot"
    assert runs == []


def _sequence_runs(monkeypatch, codes):
    """Answer each `commit` with the next code in *codes*; return the call log."""
    calls: list[tuple] = []

    def fake_run(*args, **kwargs):
        calls.append(args)
        if args[:1] == ("commit",):
            code = codes[len([a for a in calls if a[:1] == ("commit",)]) - 1]
            return CmdResult(code, "", "queue busy" if code else "")
        return CmdResult(0, "", "")

    monkeypatch.setattr(git.client, "run", fake_run)
    monkeypatch.setattr(git.land, "_pause", lambda attempt: None)
    return calls


def test_a_commit_exiting_75_is_retried_until_it_lands(monkeypatch):
    _reach_commit(monkeypatch)
    monkeypatch.setattr(git.client, "head_sha", lambda **k: "abc")
    calls = _sequence_runs(monkeypatch, [75, 75, 0])

    made = git.land._commit("/wt/repo", message="feat: x", paths=None, trail=None)

    assert made.sha == "abc"
    assert made.outcome is None
    assert len([c for c in calls if c[:1] == ("commit",)]) == 3


def test_a_commit_still_exiting_75_reports_uncommitted_and_staged(monkeypatch):
    _reach_commit(monkeypatch)
    calls = _sequence_runs(monkeypatch, [75, 75, 75])

    made = git.land._commit("/wt/repo", message="feat: x", paths=None, trail=None)

    assert made.sha == ""
    assert made.outcome.status is CommitStatus.COMMIT_FAILED
    assert "staged and uncommitted" in made.outcome.error
    assert len([c for c in calls if c[:1] == ("commit",)]) == 3


def test_an_ordinary_commit_failure_is_not_retried(monkeypatch):
    _reach_commit(monkeypatch)
    monkeypatch.setattr(git.land, "_hook_rewrites", lambda *a, **k: [])
    calls = _sequence_runs(monkeypatch, [1])

    made = git.land._commit("/wt/repo", message="feat: x", paths=None, trail=None)

    assert made.outcome.status is CommitStatus.COMMIT_FAILED
    assert "staged and uncommitted" not in made.outcome.error
    assert len([c for c in calls if c[:1] == ("commit",)]) == 1


def test_a_retryable_hold_refusal_is_asked_again_then_reported(monkeypatch):
    attempts: list[int] = []

    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        attempts.append(1)
        if len(attempts) < 3:
            raise GateUnavailable("no room in 900s", retryable=True)
        yield _Hold()

    _install(factory)
    _reach_commit(monkeypatch)
    monkeypatch.setattr(git.client, "head_sha", lambda **k: "abc")
    _sequence_runs(monkeypatch, [0])

    made = git.land._commit("/wt/repo", message="feat: x", paths=None, trail=None)

    assert made.sha == "abc"
    assert len(attempts) == 3


def test_a_retryable_hold_refusal_that_persists_is_uncommitted(monkeypatch):
    attempts: list[int] = []

    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        attempts.append(1)
        raise GateUnavailable("no room in 900s", retryable=True)
        yield  # noqa: E402

    _install(factory)
    _reach_commit(monkeypatch)
    _sequence_runs(monkeypatch, [0])

    made = git.land._commit("/wt/repo", message="feat: x", paths=None, trail=None)

    assert made.outcome.status is CommitStatus.COMMIT_FAILED
    assert "staged and uncommitted" in made.outcome.error
    assert len(attempts) == 3


def test_a_push_queue_timeout_does_not_trigger_regen_retry(monkeypatch, tmp_path):
    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        raise GateUnavailable("entry 18258 found no room in 3600s", retryable=True)
        yield  # noqa: E402

    _install(factory)
    monkeypatch.setenv(git.push.PUSH_HEARTBEAT_ENV, "0")
    monkeypatch.setattr(git.push, "plan_line", lambda *a, **k: "Will push feat/x")
    monkeypatch.setattr(git.client, "head_sha", lambda **k: "1a2b3c4d")
    monkeypatch.setattr(git.client, "current_branch", lambda *a, **k: "feat/x")
    monkeypatch.setattr(git.land, "_modified", lambda *a, **k: {"dirty.json"})
    regen_calls: list = []
    monkeypatch.setattr(
        git.land, "_retry_after_regen",
        lambda *a, **k: regen_calls.append(a) or None,
    )

    landed = git.land.land_head(
        tmp_path, gated=False, owner_check=None, regen="chore: regen",
    )

    assert landed.ok is False
    assert landed.tempfail is True
    assert landed.push is not None
    assert landed.push.refusal is git.push.Refusal.QUEUE_TIMEOUT
    assert regen_calls == []
