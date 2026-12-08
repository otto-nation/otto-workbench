"""cli.heavy_gate policy: listed repos, PUSH always, no-queue vs nested job."""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.heavy_gate  # noqa: E402
import cli.queue_gate  # noqa: E402
import core.heavy_gate  # noqa: E402
import git.client  # noqa: E402
import otto_queue.heavy_repos  # noqa: E402
from core.heavy_gate import GateUnavailable, HeavyWork, NO_HOLD  # noqa: E402
from otto_queue.hold import HoldUnavailable  # noqa: E402
from otto_queue.model import ENTRY_CLASS_ENV, ENTRY_ENV  # noqa: E402
from otto_queue.ticket import TicketOutcome  # noqa: E402


@pytest.fixture(autouse=True)
def _restore_globals(monkeypatch):
    previous = core.heavy_gate._factory
    cli.heavy_gate.set_no_queue(False)
    monkeypatch.delenv(cli.queue_gate.NO_QUEUE_ENV, raising=False)
    monkeypatch.delenv(ENTRY_ENV, raising=False)
    monkeypatch.delenv(ENTRY_CLASS_ENV, raising=False)
    yield
    cli.heavy_gate.set_no_queue(False)
    core.heavy_gate.install(previous)


def test_importing_cli_does_not_import_otto_queue_hold():
    probe = (
        "import sys\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import cli\n"
        "assert 'otto_queue.hold' not in sys.modules, sorted(\n"
        "    m for m in sys.modules if m.startswith('otto_queue'))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe, str(LIB_DIR)],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr + result.stdout


def test_repo_name_is_the_common_dir_parent(tmp_path):
    subprocess.run(
        ["git", "init", "-q", "-b", "main", str(tmp_path)], check=True,
    )
    common = git.client.out(
        "rev-parse", "--path-format=absolute", "--git-common-dir", cwd=tmp_path,
    )
    assert otto_queue.heavy_repos.repo_name(tmp_path) == Path(common).parent.name
    assert otto_queue.heavy_repos.repo_name(tmp_path) == tmp_path.name


def test_is_listed_is_exact_membership(tmp_path):
    subprocess.run(
        ["git", "init", "-q", "-b", "main", str(tmp_path)], check=True,
    )
    name = tmp_path.name
    assert otto_queue.heavy_repos.is_listed(tmp_path, repos=[name]) is True
    assert otto_queue.heavy_repos.is_listed(tmp_path, repos=[f"{name}-pro"]) is False
    assert otto_queue.heavy_repos.is_listed(tmp_path, repos=[]) is False


def test_is_listed_loads_config_when_repos_omitted(tmp_path, monkeypatch):
    subprocess.run(
        ["git", "init", "-q", "-b", "main", str(tmp_path)], check=True,
    )

    class _Queue:
        heavy_repos = [tmp_path.name]

    class _Cfg:
        queue = _Queue()

    monkeypatch.setattr(
        otto_queue.heavy_repos, "load_config", lambda project_root=None: _Cfg(),
    )
    assert otto_queue.heavy_repos.is_listed(tmp_path) is True


def _ticket_calls(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    @contextmanager
    def fake_ticket(entry_class, *, label, cwd, policy, **kw):
        calls.append({
            "entry_class": entry_class, "label": label, "cwd": cwd, "policy": policy,
        })
        hold = core.heavy_gate.NO_HOLD
        yield hold

    monkeypatch.setattr("otto_queue.hold.hold_ticket", fake_ticket)
    monkeypatch.setattr("cli.otto_queue.machine_policy", lambda: "policy")
    return calls


@pytest.mark.parametrize("work", [HeavyWork.COMMIT, HeavyWork.VERIFY, HeavyWork.REGEN])
def test_compute_work_gates_only_when_listed_and_hooks_on(work, monkeypatch, tmp_path):
    calls = _ticket_calls(monkeypatch)
    monkeypatch.setattr(otto_queue.heavy_repos, "is_listed", lambda cwd, repos=None: False)
    with cli.heavy_gate.open_hold(work, cwd=tmp_path, label="x", hooks=True) as slot:
        assert slot is NO_HOLD
    assert calls == []

    monkeypatch.setattr(otto_queue.heavy_repos, "is_listed", lambda cwd, repos=None: True)
    with cli.heavy_gate.open_hold(work, cwd=tmp_path, label="x", hooks=False) as slot:
        assert slot is NO_HOLD
    assert calls == []

    with cli.heavy_gate.open_hold(work, cwd=tmp_path, label="x", hooks=True) as slot:
        assert slot is NO_HOLD
    assert len(calls) == 1
    assert calls[0]["label"] == "x"
    assert calls[0]["cwd"] == tmp_path
    assert calls[0]["policy"] == "policy"


def test_push_gates_whenever_hooks_are_on(monkeypatch, tmp_path):
    calls = _ticket_calls(monkeypatch)
    monkeypatch.setattr(otto_queue.heavy_repos, "is_listed", lambda cwd, repos=None: False)
    with cli.heavy_gate.open_hold(
        HeavyWork.PUSH, cwd=tmp_path, label="git push", hooks=True,
    ) as slot:
        assert slot is NO_HOLD
    assert len(calls) == 1

    with cli.heavy_gate.open_hold(
        HeavyWork.PUSH, cwd=tmp_path, label="git push", hooks=False,
    ) as slot:
        assert slot is NO_HOLD
    assert len(calls) == 1


def test_no_queue_bypasses_only_outside_a_queued_job(monkeypatch, tmp_path):
    calls = _ticket_calls(monkeypatch)
    monkeypatch.setattr(otto_queue.heavy_repos, "is_listed", lambda cwd, repos=None: True)
    monkeypatch.delenv(ENTRY_ENV, raising=False)
    cli.heavy_gate.set_no_queue(True)
    with cli.heavy_gate.open_hold(
        HeavyWork.PUSH, cwd=tmp_path, label="x", hooks=True,
    ) as slot:
        assert slot is NO_HOLD
    assert calls == []

    cli.heavy_gate.set_no_queue(False)
    monkeypatch.setenv(cli.queue_gate.NO_QUEUE_ENV, "1")
    with cli.heavy_gate.open_hold(
        HeavyWork.PUSH, cwd=tmp_path, label="x", hooks=True,
    ) as slot:
        assert slot is NO_HOLD
    assert calls == []

    monkeypatch.setenv(ENTRY_ENV, "9")
    monkeypatch.setenv(ENTRY_CLASS_ENV, "agent")
    with cli.heavy_gate.open_hold(
        HeavyWork.PUSH, cwd=tmp_path, label="nested", hooks=True,
    ) as slot:
        assert slot is NO_HOLD
    assert len(calls) == 1


def test_hold_unavailable_becomes_gate_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(otto_queue.heavy_repos, "is_listed", lambda cwd, repos=None: True)

    @contextmanager
    def fake_ticket(*a, **k):
        raise HoldUnavailable(TicketOutcome.TIMED_OUT, "no room")
        yield  # noqa: E402

    monkeypatch.setattr("otto_queue.hold.hold_ticket", fake_ticket)
    monkeypatch.setattr("cli.otto_queue.machine_policy", lambda: "policy")
    with pytest.raises(GateUnavailable, match="no room"):
        with cli.heavy_gate.open_hold(
            HeavyWork.COMMIT, cwd=tmp_path, label="x", hooks=True,
        ):
            pytest.fail("hold entered")


def test_queue_gate_flag_sets_no_queue(monkeypatch):
    flagged: list[bool] = []
    monkeypatch.setattr(cli.heavy_gate, "set_no_queue", flagged.append)
    monkeypatch.setattr("otto_queue.ticket.ENTRY_ENV", ENTRY_ENV)
    assert cli.queue_gate.gate(
        "create", [], reexec=["pr", "create"], entry_class=None,
        label="x", no_queue=True,
    ) is None
    assert flagged == [True]


@pytest.mark.parametrize(
    ("outcome", "retryable"),
    [(TicketOutcome.TIMED_OUT, True), (TicketOutcome.STUCK, False),
     (TicketOutcome.CANCELLED, False)],
)
def test_only_a_wait_that_ran_out_is_retryable(monkeypatch, tmp_path, outcome, retryable):
    monkeypatch.setattr(otto_queue.heavy_repos, "is_listed", lambda cwd, repos=None: True)

    @contextmanager
    def fake_ticket(*a, **k):
        raise HoldUnavailable(outcome, "refused")
        yield  # noqa: E402

    monkeypatch.setattr("otto_queue.hold.hold_ticket", fake_ticket)
    monkeypatch.setattr("cli.otto_queue.machine_policy", lambda: "policy")
    with pytest.raises(GateUnavailable) as caught:
        with cli.heavy_gate.open_hold(
            HeavyWork.COMMIT, cwd=tmp_path, label="x", hooks=True,
        ):
            pytest.fail("hold entered")
    assert caught.value.retryable is retryable
