"""Tests for batch.autopublish: the fast-forward push the scheduler runs at item close."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import batch.autopublish  # noqa: E402
import batch.model  # noqa: E402
from batch.autopublish import FastForward  # noqa: E402
from batch.publish import TreeState  # noqa: E402
from pr.comments_fix import CloseoutDebt  # noqa: E402
from rebase.types import RefDivergence  # noqa: E402


def _item():
    steps = [batch.model.StepRecord(s) for s in batch.model.STEP_ORDER]
    return batch.model.Item(key="o/r#1", repo="o/r", repo_dir="/r", pr=1, branch="feat",
                            head_sha="r0", worktree="/wt", steps=steps)


def _run():
    return batch.model.Run(id="run-1", started_at="2026-12-04T00:00:00Z",
                           steps=[], pool=1, auto_publish=[])


def test_fast_forward_push_takes_a_queue_ticket(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    tree = TreeState(local="l1", remote="r0",
                     divergence=RefDivergence(ahead=2, behind=0, comparable=True))
    seen = []

    def runner(argv, log_path=None):
        seen.append(argv)
        return 0

    got = batch.autopublish.fast_forward(
        _run(), _item(), CloseoutDebt(), unpublished=False, pr_bin="pr",
        tree=lambda _item: tree, runner=runner, emit=lambda *a, **k: None)

    assert got is FastForward.PUSHED
    assert seen == [["pr", "push", "--expect", "r0", "--repo-dir", "/wt"]]
    assert "--no-queue" not in seen[0]
