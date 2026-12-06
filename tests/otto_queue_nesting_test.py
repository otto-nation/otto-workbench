"""Nesting partial order, worker capability degradation, and queue limit config."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import otto_queue.admission  # noqa: E402
import otto_queue.lease  # noqa: E402
import otto_queue.model  # noqa: E402
import otto_queue.submit  # noqa: E402
from config.workbench_config import QueueConfig  # noqa: E402
from otto_queue.model import ENTRY_CLASS_ENV, ENTRY_ENV, EntryClass  # noqa: E402


@pytest.mark.parametrize(
    ("env", "requested", "expected"),
    [
        ({}, EntryClass.LIGHT, False),
        ({}, EntryClass.AGENT, False),
        ({}, EntryClass.HEAVY, False),
        ({ENTRY_CLASS_ENV: "heavy"}, EntryClass.HEAVY, False),
        ({ENTRY_ENV: "10"}, EntryClass.LIGHT, True),
        ({ENTRY_ENV: "10"}, EntryClass.AGENT, True),
        ({ENTRY_ENV: "10"}, EntryClass.HEAVY, True),
        ({ENTRY_ENV: "10", ENTRY_CLASS_ENV: "light"}, EntryClass.LIGHT, True),
        ({ENTRY_ENV: "10", ENTRY_CLASS_ENV: "light"}, EntryClass.AGENT, False),
        ({ENTRY_ENV: "10", ENTRY_CLASS_ENV: "light"}, EntryClass.HEAVY, False),
        ({ENTRY_ENV: "10", ENTRY_CLASS_ENV: "agent"}, EntryClass.LIGHT, True),
        ({ENTRY_ENV: "10", ENTRY_CLASS_ENV: "agent"}, EntryClass.AGENT, True),
        ({ENTRY_ENV: "10", ENTRY_CLASS_ENV: "agent"}, EntryClass.HEAVY, False),
        ({ENTRY_ENV: "10", ENTRY_CLASS_ENV: "heavy"}, EntryClass.LIGHT, True),
        ({ENTRY_ENV: "10", ENTRY_CLASS_ENV: "heavy"}, EntryClass.AGENT, True),
        ({ENTRY_ENV: "10", ENTRY_CLASS_ENV: "heavy"}, EntryClass.HEAVY, True),
    ],
)
def test_nested_bypasses_partial_order(env, requested, expected):
    assert otto_queue.model.nested_bypasses(requested, env) is expected


def test_entry_class_display_order():
    assert [c.value for c in EntryClass] == ["heavy", "agent", "light"]


def test_queue_config_validates_limits():
    assert QueueConfig(heavy_max=2, agent_max=5).heavy_max == 2
    with pytest.raises(ValueError, match="queue.heavy_max"):
        QueueConfig(heavy_max=0)
    with pytest.raises(ValueError, match="queue.agent_max"):
        QueueConfig(agent_max=0)


def test_class_limit_defaults_and_overrides():
    assert otto_queue.admission.class_limit(EntryClass.HEAVY, platform="linux", cores=4) == 1
    assert otto_queue.admission.class_limit(EntryClass.HEAVY, platform="darwin", cores=18) == 2
    assert otto_queue.admission.class_limit(EntryClass.AGENT, platform="linux", cores=4) == 4
    assert otto_queue.admission.class_limit(EntryClass.AGENT, platform="darwin", cores=18) == 6
    cfg = QueueConfig(heavy_max=3, agent_max=8)
    assert otto_queue.admission.class_limit(EntryClass.HEAVY, platform="linux", cores=4, queue=cfg) == 3
    assert otto_queue.admission.class_limit(EntryClass.AGENT, platform="linux", cores=4, queue=cfg) == 8


def test_worker_supports_new_vs_old_worker(tmp_path: Path):
    # No worker alive -> new worker will start, supports all classes.
    assert otto_queue.lease.worker_supports(tmp_path, EntryClass.AGENT) is True
    # New worker holds lock and writes supported classes.
    lock = otto_queue.lease.take_worker(tmp_path)
    assert lock is not None
    try:
        assert otto_queue.lease.worker_supports(tmp_path, EntryClass.AGENT) is True
    finally:
        lock.release()
    # Simulate an old worker holding an empty worker.lock.
    lock = otto_queue.lease.take_worker(tmp_path)
    assert lock is not None
    os.ftruncate(lock.fd, 0)
    try:
        assert otto_queue.lease.worker_supports(tmp_path, EntryClass.AGENT) is False
        assert otto_queue.lease.worker_supports(tmp_path, EntryClass.HEAVY) is True
        assert otto_queue.lease.worker_supports(tmp_path, EntryClass.LIGHT) is True
    finally:
        lock.release()
