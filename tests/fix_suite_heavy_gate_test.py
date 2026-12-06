"""fix.suite.run takes a HeavyWork.VERIFY hold before the timeout clock starts."""

from __future__ import annotations

import sys
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import core.children  # noqa: E402
import core.heavy_gate  # noqa: E402
import fix.suite  # noqa: E402
from core.heavy_gate import GateUnavailable, HeavyWork  # noqa: E402


class _Hold:
    env = {"OTTO_QUEUE_ENTRY": "11", "OTTO_QUEUE_CLASS": "heavy"}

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


def _script(tmp_path: Path, name: str, body: str) -> str:
    path = tmp_path / name
    path.write_text(f"#!/usr/bin/env bash\n{body}\n")
    path.chmod(0o755)
    return str(path)


def test_verify_hold_starts_before_the_timeout_clock(tmp_path):
    """A wait inside the gate must not eat `timeout_s` or `duration_s`."""

    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        assert work is HeavyWork.VERIFY
        assert cwd == tmp_path
        assert label == f"verify ({tmp_path.name})"
        assert hooks is True
        time.sleep(0.4)
        yield core.heavy_gate.NO_HOLD

    core.heavy_gate.install(factory)
    cmd = _script(tmp_path, "ok", "exit 0")

    result = fix.suite.run(tmp_path, cmd, 1)

    assert result.status is fix.suite.SuiteStatus.GREEN
    # Queue wait is outside the suite clock: a 0.4s hold must not land in
    # duration_s. GREEN alone is not enough — with progress_s=0, communicate's
    # timeout starts after the wait, so a pre-hold `started` still goes GREEN.
    assert result.duration_s < 0.2


def test_verify_forwards_wrap_and_env_and_records_the_exit(tmp_path, monkeypatch):
    hold = _Hold()

    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        yield hold

    core.heavy_gate.install(factory)
    seen: dict = {}

    def fake_spawn(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        seen["env"] = kwargs.get("env")
        proc = Mock()
        proc.returncode = 7
        proc.args = cmd
        proc.communicate.return_value = ("failed\n", "")
        return proc

    monkeypatch.setattr(core.children, "spawn", fake_spawn)

    result = fix.suite.run(tmp_path, "pytest -q", 30)

    assert result.status is fix.suite.SuiteStatus.RED
    assert seen["cmd"] == ["wrap", "pytest", "-q"]
    assert seen["env"]["OTTO_QUEUE_ENTRY"] == "11"
    assert seen["env"]["OTTO_QUEUE_CLASS"] == "heavy"
    assert hold.codes == [7]


def test_gate_unavailable_is_a_suite_error(tmp_path, monkeypatch):
    @contextmanager
    def factory(work, *, cwd, label, hooks=True):
        raise GateUnavailable("no verify slot")
        yield  # noqa: E402

    core.heavy_gate.install(factory)
    monkeypatch.setattr(
        core.children, "spawn",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not spawn")),
    )

    result = fix.suite.run(tmp_path, "pytest -q", 30)

    assert result.status is fix.suite.SuiteStatus.ERROR
    assert result.command == "pytest -q"
    assert result.output_tail == "no verify slot"
