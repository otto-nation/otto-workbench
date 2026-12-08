"""`cli.queue_gate`'s idempotency key, and the class `cli.heavy_gate` holds work in."""

from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

from conftest import git_in, init_repo

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.heavy_gate  # noqa: E402
import cli.queue_gate  # noqa: E402
import core.heavy_gate  # noqa: E402
import otto_queue.heavy_repos  # noqa: E402
import otto_queue.ticket  # noqa: E402
from cli.queue_gate import QUEUED_MARKER, gate, idem_key_for  # noqa: E402
from core.heavy_gate import HeavyWork  # noqa: E402
from otto_queue.ledger import Ledger  # noqa: E402
from otto_queue.model import (  # noqa: E402
    ENTRY_CLASS_ENV, ENTRY_ENV, EntryClass, EntryState, nested_bypasses,
)
from otto_queue.ticket import TicketOutcome, TicketResult  # noqa: E402

PY = sys.executable


@pytest.fixture(autouse=True)
def _clear_env(monkeypatch):
    for name in (QUEUED_MARKER, cli.queue_gate.NO_QUEUE_ENV, ENTRY_ENV, ENTRY_CLASS_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(cli.queue_gate, "_repo_label", lambda _repo_dir: "acme/widget")
    yield
    # `gate` sets the marker straight on os.environ, outside monkeypatch.
    os.environ.pop(QUEUED_MARKER, None)
    cli.heavy_gate.set_no_queue(False)


@pytest.fixture
def repo(tmp_path):
    path = init_repo(tmp_path / "repo")
    git_in(path, "commit", "-q", "--allow-empty", "--no-verify", "-m", "one")
    return path


def _key(repo, command="review", argv=("--self", "--fix"), **kw):
    kw.setdefault("entry_class", EntryClass.AGENT)
    return idem_key_for(command, list(argv), pr_ref=None, repo_dir=str(repo), **kw)


def test_the_same_launch_for_the_same_commit_has_one_key(repo):
    first = _key(repo)
    assert first is not None
    assert _key(repo) == first


def test_a_new_commit_a_new_flag_or_a_new_command_changes_the_key(repo):
    before = _key(repo)
    assert _key(repo, argv=("--self",)) != before
    assert _key(repo, command="fix", argv=()) != before
    git_in(repo, "commit", "-q", "--allow-empty", "--no-verify", "-m", "two")
    assert _key(repo) != before


def test_force_is_not_part_of_the_key(repo):
    """A forced run records the key the next plain launch reuses."""
    assert _key(repo, argv=("--self", "--fix", "--force")) == _key(repo)


def test_a_launch_that_names_a_pr_has_no_key(repo):
    """HEAD here is not that PR's head, so it cannot identify the run."""
    key = idem_key_for("review", ["--self"], EntryClass.AGENT,
                       pr_ref="42", repo_dir=str(repo))
    assert key is None


@pytest.mark.parametrize("entry_class", [EntryClass.LIGHT, EntryClass.HEAVY])
def test_only_an_agent_class_launch_has_a_key(repo, entry_class):
    assert _key(repo, entry_class=entry_class) is None


def test_a_command_that_runs_no_agent_has_no_key(repo):
    """`pr create` takes a ticket, but reusing a finished create would skip the PR."""
    assert _key(repo, command="create", argv=()) is None


def test_no_key_without_a_repo_or_a_commit(repo, tmp_path, monkeypatch):
    empty = init_repo(tmp_path / "empty")
    assert _key(empty) is None
    monkeypatch.setattr(cli.queue_gate, "_repo_label", lambda _repo_dir: None)
    assert _key(repo) is None


def test_gate_hands_the_ticket_its_key_and_force(repo, monkeypatch):
    seen = {}

    def fake_run(request, _policy, **_kw):
        seen["key"] = request.idem_key
        seen["force"] = request.force
        return TicketResult(0, TicketOutcome.RAN, 1)

    monkeypatch.setattr(otto_queue.ticket, "run_ticket", fake_run)
    kw = {"reexec": (PY, "-c", "pass"), "entry_class": EntryClass.AGENT,
          "label": "L", "repo_dir": str(repo)}
    assert gate("review", ["--self", "--fix"], **kw) == 0
    assert seen == {"key": _key(repo), "force": False}
    os.environ.pop(QUEUED_MARKER)
    assert gate("review", ["--self", "--fix", "--force"], **kw) == 0
    assert seen == {"key": _key(repo), "force": True}


def test_a_repeat_of_a_finished_launch_runs_nothing_and_force_runs_it_again(
        repo, tmp_path):
    marker = tmp_path / "ran"
    probe = f"import pathlib; pathlib.Path({str(marker)!r}).open('a').write('x')"
    kw = {"reexec": (PY, "-c", probe), "entry_class": EntryClass.AGENT,
          "label": "L", "repo_dir": str(repo)}

    assert gate("review", ["--self", "--fix"], **kw) == 0
    os.environ.pop(QUEUED_MARKER)
    assert gate("review", ["--self", "--fix"], **kw) == 0
    assert marker.read_text() == "x"
    assert [e.state for e in Ledger.open().entries()] == [EntryState.DONE]

    os.environ.pop(QUEUED_MARKER)
    assert gate("review", ["--self", "--fix", "--force"], **kw) == 0
    assert marker.read_text() == "xx"


def _record_holds(monkeypatch):
    calls = []

    @contextmanager
    def fake_ticket(entry_class, *, label, cwd, policy, **_kw):
        calls.append(entry_class)
        yield core.heavy_gate.NO_HOLD

    monkeypatch.setattr("otto_queue.hold.hold_ticket", fake_ticket)
    monkeypatch.setattr("cli.otto_queue.machine_policy", lambda: "policy")
    monkeypatch.setattr(otto_queue.heavy_repos, "is_listed", lambda cwd, repos=None: False)
    return calls


def test_generate_takes_an_agent_hold_in_every_repo(tmp_path, monkeypatch):
    calls = _record_holds(monkeypatch)
    with cli.heavy_gate.open_hold(HeavyWork.GENERATE, cwd=tmp_path, label="x"):
        pass
    assert calls == [EntryClass.AGENT]


def test_push_still_takes_a_heavy_hold(tmp_path, monkeypatch):
    calls = _record_holds(monkeypatch)
    with cli.heavy_gate.open_hold(HeavyWork.PUSH, cwd=tmp_path, label="x"):
        pass
    assert calls == [EntryClass.HEAVY]


def test_a_light_ticket_does_not_cover_the_agent_hold_generate_takes():
    """The outer ticket of `pr create` is light, so GENERATE still queues."""
    env = {ENTRY_ENV: "7", ENTRY_CLASS_ENV: "light"}
    assert nested_bypasses(EntryClass.AGENT, env) is False
    assert nested_bypasses(EntryClass.HEAVY, env) is False
