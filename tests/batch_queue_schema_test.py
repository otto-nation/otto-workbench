"""One predicate says whether the otto-queue, not the recorded statuses, tells what a run's steps do."""

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import batch.model  # noqa: E402
import batch.scheduler  # noqa: E402
from batch.model import STEP_ORDER, Run, RunStatus  # noqa: E402


def _run(schema_version):
    return Run(id="r1", started_at="2026-12-10T10:00:00+00:00", steps=list(STEP_ORDER), pool=1,
               auto_publish=[], status=RunStatus.RUNNING, schema_version=schema_version)


@pytest.mark.parametrize("version,expected", [(1, False), (2, False), (3, True), (4, True)])
def test_a_run_is_queue_backed_from_schema_3(version, expected):
    assert _run(version).queue_backed is expected


def test_a_new_run_and_a_default_run_are_queue_backed():
    assert batch.scheduler.new_run([], steps=[], selected=None, pool=1).queue_backed is True
    assert Run(id="r", started_at="t", steps=[], pool=1, auto_publish=[],
               status=RunStatus.RUNNING).schema_version == 3
