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
