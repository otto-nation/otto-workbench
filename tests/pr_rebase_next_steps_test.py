"""`pr update` prints the contract's Next: block on stderr after exit 3."""

import sys
from pathlib import Path
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.pr_update  # noqa: E402
import pr.context  # noqa: E402
import rebase.commands  # noqa: E402
import rebase.inspect  # noqa: E402
import rebase.types  # noqa: E402
import rebase.update  # noqa: E402
from rebase.pr_snapshot import LookupStatus  # noqa: E402
from rebase.update import Action, UpdatePlan  # noqa: E402

from conftest import make_ctx  # noqa: E402

_PLAN = UpdatePlan(action=Action.REBASE, base="main", lookup=LookupStatus.NO_PR,
                   target_ref="origin/main")


@pytest.fixture
def ran(monkeypatch, tmp_path):
    ctx = make_ctx(branch="isaac/feat/x", worktree_root=tmp_path)

    def run(rc, paused):
        monkeypatch.setattr(pr.context, "resolve", lambda **kw: ctx)
        monkeypatch.setattr(rebase.inspect, "rebase_in_progress", lambda cwd: paused)
        monkeypatch.setattr(rebase.inspect, "merge_in_progress", lambda cwd: False)
        monkeypatch.setattr(rebase.types, "recorded_target_base", lambda c: "origin/main")
        monkeypatch.setattr(rebase.update, "gather", lambda *a, **k: mock.Mock(snapshot=None))
        monkeypatch.setattr(rebase.update, "choose", lambda *a, **k: _PLAN)
        monkeypatch.setattr(rebase.commands, "cmd_start", lambda *a, **k: rc)
        monkeypatch.setattr(rebase.commands, "cmd_push", lambda *a, **k: rc)
        trail = mock.MagicMock()
        monkeypatch.setattr(cli.pr_update.Trail, "start", lambda **k: trail)
        return cli.pr_update.main([])
    return run


def test_a_paused_stop_prints_how_to_finish(ran, capsys):
    assert ran(3, True) == 3
    _, err = capsys.readouterr()
    assert "Next:\n" in err
    assert "rebase --continue" in err
    assert "pr update --push-only" in err
    assert "ls-remote" not in err


def test_a_clean_abort_prints_how_to_retry(ran, capsys):
    assert ran(3, False) == 3
    err = capsys.readouterr().err
    assert "pr update --fix --branch isaac/feat/x" in err
    assert "rebase --continue" not in err


def test_success_prints_no_next_block(ran, capsys):
    assert ran(0, False) == 0
    assert "Next:" not in capsys.readouterr().err


def test_an_unreadable_worktree_keeps_exit_3(monkeypatch, tmp_path):
    """The Next: block is advice; failing to read the tree must not replace exit 3."""
    ctx = make_ctx(branch="isaac/feat/x", worktree_root=tmp_path / "gone")
    monkeypatch.setattr(pr.context, "resolve", lambda **kw: ctx)
    monkeypatch.setattr(rebase.inspect, "rebase_in_progress", lambda cwd: False)
    monkeypatch.setattr(rebase.inspect, "merge_in_progress", lambda cwd: False)
    monkeypatch.setattr(rebase.update, "gather", lambda *a, **k: mock.Mock(snapshot=None))
    monkeypatch.setattr(rebase.update, "choose", lambda *a, **k: _PLAN)
    monkeypatch.setattr(rebase.commands, "cmd_start", lambda *a, **k: 3)
    monkeypatch.setattr(cli.pr_update.Trail, "start", lambda **k: mock.MagicMock())
    assert cli.pr_update.main([]) == 3


def test_next_state_swallows_oserror(monkeypatch):
    monkeypatch.setattr(rebase.inspect, "rebase_in_progress",
                        mock.Mock(side_effect=OSError("gone")))
    assert cli.pr_update.next_state("/gone") == ""


def test_failure_mentions_checkout_m_and_dropped_changes_override(ran, capsys):
    """Exit 1 next-steps name the hook restore and the documented override."""
    assert ran(1, False) == 1
    err = capsys.readouterr().err
    assert "checkout -m" in err
    assert "WORKBENCH_ALLOW_DROPPED_CHANGES=1 pr update" in err
