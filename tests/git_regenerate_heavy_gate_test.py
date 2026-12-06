"""git.regenerate.run_regeneration takes one HeavyWork.REGEN hold across retries."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import core.heavy_gate  # noqa: E402
import git.regenerate  # noqa: E402
from core.heavy_gate import GateUnavailable, HeavyWork  # noqa: E402
from core.proc import CmdResult  # noqa: E402


class _Hold:
    env = {"OTTO_QUEUE_ENTRY": "5", "OTTO_QUEUE_CLASS": "heavy"}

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


def test_regen_holds_once_across_the_mise_retry(tmp_path):
    hold = _Hold()
    holds: list[dict] = []

    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        holds.append({"work": work, "cwd": cwd, "label": label, "hooks": hooks})
        yield hold

    core.heavy_gate.install(factory)
    calls: list[dict] = []

    def fake_try_run(cmd, *, cwd, timeout=None, wrap=None, env=None):
        calls.append({"cmd": list(cmd), "cwd": cwd, "wrap": wrap, "env": env})
        if cmd[:1] != ["mise"]:
            return CmdResult(127, "", "command not found")
        return CmdResult(0, "", "")

    with patch.object(git.regenerate, "try_run", side_effect=fake_try_run), \
            patch.object(git.regenerate, "detect_mise", return_value=False), \
            patch.object(git.regenerate, "_stage_regenerated", return_value=True), \
            patch("shutil.which", return_value="/usr/bin/mise"):
        ok = git.regenerate.run_regeneration(
            git.regenerate.RegenJob(
                regen_dir=str(tmp_path), cmd=("pnpm", "install"),
                files=["pnpm-lock.yaml"],
            ),
            cwd=str(tmp_path),
        )

    assert ok is True
    assert len(holds) == 1
    assert holds[0]["work"] is HeavyWork.REGEN
    assert holds[0]["cwd"] == str(tmp_path)
    assert holds[0]["label"] == f"regen ({tmp_path.name})"
    assert holds[0]["hooks"] is True
    assert len(calls) == 2
    for call in calls:
        assert call["wrap"].__self__ is hold
        assert call["wrap"](["pnpm"]) == ["wrap", "pnpm"]
        assert call["env"]["OTTO_QUEUE_ENTRY"] == "5"
        assert call["env"]["PATH"] == os.environ["PATH"]
    assert hold.codes == [0]


def test_gate_unavailable_returns_false_without_running(tmp_path):
    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        raise GateUnavailable("no regen slot")
        yield  # noqa: E402

    core.heavy_gate.install(factory)
    ran: list = []

    with patch.object(
        git.regenerate, "try_run",
        side_effect=lambda *a, **k: ran.append(1) or CmdResult(0, "", ""),
    ):
        ok = git.regenerate.run_regeneration(
            git.regenerate.RegenJob(
                regen_dir=str(tmp_path), cmd=("pnpm", "install"),
                files=["pnpm-lock.yaml"],
            ),
            cwd=str(tmp_path),
        )

    assert ok is False
    assert ran == []
