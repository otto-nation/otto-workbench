"""git.push._run_push takes a HeavyWork.PUSH hold when hooks are active."""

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
import git.push  # noqa: E402
from core.exit_codes import ExitCode  # noqa: E402
from core.heavy_gate import GateUnavailable, HeavyWork  # noqa: E402
from core.proc import CmdResult  # noqa: E402


class _Hold:
    env = {"OTTO_QUEUE_ENTRY": "3", "OTTO_QUEUE_CLASS": "heavy"}

    def __init__(self) -> None:
        self.codes: list[int] = []

    def wrap_argv(self, argv: list[str]) -> list[str]:
        return ["wrap", *argv]

    def record(self, exit_status: int) -> None:
        self.codes.append(exit_status)


@pytest.fixture(autouse=True)
def _restore_factory(monkeypatch):
    previous = core.heavy_gate._factory
    monkeypatch.setenv(git.push.PUSH_HEARTBEAT_ENV, "0")
    yield
    core.heavy_gate.install(previous)


def _spy_hold(monkeypatch) -> list[dict]:
    seen: list[dict] = []
    real = core.heavy_gate.hold

    @contextmanager
    def spy(work, *, cwd, label, hooks=True):
        seen.append({"work": work, "cwd": cwd, "label": label, "hooks": hooks})
        with real(work, cwd=cwd, label=label, hooks=hooks) as slot:
            yield slot

    monkeypatch.setattr(core.heavy_gate, "hold", spy)
    return seen


def test_a_normal_push_holds_with_hooks_on(monkeypatch):
    holds: list[dict] = []

    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        hold = _Hold()
        holds.append({"work": work, "cwd": cwd, "label": label,
                      "hooks": hooks, "hold": hold})
        yield hold

    core.heavy_gate.install(factory)
    seen = _spy_hold(monkeypatch)
    runs: list[tuple] = []

    def fake_run(*args, **kwargs):
        runs.append((args, kwargs))
        return CmdResult(0, "", "")

    monkeypatch.setattr(git.client, "run", fake_run)

    result = git.push._run_push(
        "/wt", ("origin", "HEAD:refs/heads/feat"), None, branch="feat",
    )

    assert result.ok
    assert seen == [{
        "work": HeavyWork.PUSH, "cwd": "/wt",
        "label": "git push (feat)", "hooks": True,
    }]
    assert holds[0]["hooks"] is True
    hold = holds[0]["hold"]
    assert runs[0][1]["wrap"].__self__ is hold
    assert runs[0][1]["wrap"](["git"]) == ["wrap", "git"]
    assert runs[0][1]["env"]["OTTO_QUEUE_ENTRY"] == "3"
    assert runs[0][1]["env"]["PATH"] == os.environ["PATH"]
    assert hold.codes == [0]


def test_a_dry_run_push_still_holds_with_hooks_on(monkeypatch):
    seen = _spy_hold(monkeypatch)
    monkeypatch.setattr(git.client, "run", lambda *a, **k: CmdResult(0, "", ""))

    git.push._run_push("/wt", ("-n", "origin", "HEAD:feat"), None, branch="feat")

    assert seen[0]["hooks"] is True
    assert seen[0]["work"] is HeavyWork.PUSH


def test_no_verify_push_passes_hooks_false(monkeypatch):
    seen = _spy_hold(monkeypatch)
    monkeypatch.setattr(git.client, "run", lambda *a, **k: CmdResult(0, "", ""))

    git.push._run_push(
        "/wt", ("--no-verify", "origin", "HEAD:feat"), None, branch="feat",
    )

    assert seen[0]["hooks"] is False
    assert seen[0]["work"] is HeavyWork.PUSH


def test_gate_unavailable_is_tempfail_not_a_dropped_push(monkeypatch):
    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        raise GateUnavailable("queue unavailable", retryable=True)
        yield  # noqa: E402

    core.heavy_gate.install(factory)
    monkeypatch.setattr(
        git.client, "run",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("git must not run")),
    )

    result = git.push._run_push(
        "/wt", ("origin", "HEAD:feat"), None, branch="feat",
    )

    assert result.ok is False
    assert result.returncode == ExitCode.TEMPFAIL
    assert result.stdout == ""
    assert result.stderr == "queue unavailable"
    lowered = result.stderr.lower()
    assert not any(marker in lowered for marker in git.push._DROPPED_MARKERS)
    assert git.push._dropped(result) is False


def test_push_maps_queue_tempfail_to_non_repairable_queue_timeout(monkeypatch, tmp_path):
    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        raise GateUnavailable("entry 18253 found no room in 900s", retryable=True)
        yield  # noqa: E402

    core.heavy_gate.install(factory)
    monkeypatch.setattr(git.push, "plan_line", lambda *a, **k: "Will push feat/x")
    monkeypatch.setattr(
        git.client, "run",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("git push must not run")),
    )

    result = git.push.push(
        tmp_path, gated=False, owner_check=None, sha="1a2b3c4d", branch="feat/x",
    )

    assert result.status is git.push.PushStatus.REFUSED
    assert result.refusal is git.push.Refusal.QUEUE_TIMEOUT
    assert result.tempfail is True
    assert result.repairable is False
    assert result.relayed is False
    assert "entry 18253 found no room in 900s" in result.output


def test_non_retryable_gate_unavailable_is_not_tempfail_or_repairable(monkeypatch, tmp_path):
    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        raise GateUnavailable("queue entry cancelled")
        yield  # noqa: E402

    core.heavy_gate.install(factory)
    monkeypatch.setattr(git.push, "plan_line", lambda *a, **k: "Will push feat/x")
    monkeypatch.setattr(
        git.client, "run",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("git push must not run")),
    )

    raw = git.push._run_push("/wt", ("origin", "HEAD:feat"), None, branch="feat")
    assert raw.returncode == ExitCode.FAILURE

    result = git.push.push(
        tmp_path, gated=False, owner_check=None, sha="1a2b3c4d", branch="feat/x",
    )

    assert result.status is git.push.PushStatus.REFUSED
    assert result.refusal is git.push.Refusal.QUEUE_UNAVAILABLE
    assert result.tempfail is False
    assert result.repairable is False
    assert result.relayed is False
