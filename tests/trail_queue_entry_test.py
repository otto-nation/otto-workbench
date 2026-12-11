"""Every trail event records the otto-queue entry its process runs under.

That id is the one thing that ties a batch step's job to the trail events the
step's process tree wrote, so `pr batch status` can say which stage it is in.
"""

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import core.trail  # noqa: E402
import core.trail_query  # noqa: E402
import otto_queue.model  # noqa: E402


def test_the_origin_carries_the_entry_the_worker_exported(monkeypatch):
    monkeypatch.setenv("OTTO_QUEUE_ENTRY", "42")
    assert core.trail.process_origin()["queue_entry"] == 42


@pytest.mark.parametrize("value", [None, "", "abc", "4x", "-3", "4.5", "١٢"])
def test_an_unset_or_malformed_entry_is_left_out(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("OTTO_QUEUE_ENTRY", raising=False)
    else:
        monkeypatch.setenv("OTTO_QUEUE_ENTRY", value)
    assert "queue_entry" not in core.trail.process_origin()


def test_the_name_matches_the_one_the_queue_exports():
    assert core.trail.QUEUE_ENTRY_ENV == otto_queue.model.ENTRY_ENV


def test_a_recorded_event_reaches_the_trail_with_the_entry(monkeypatch):
    monkeypatch.setenv("OTTO_QUEUE_ENTRY", "7")
    trail = core.trail.Trail.start(script="entry-probe", context={}, record=True)
    trail.info("probe", "hello")
    events = [e for e in core.trail_query.load_events(core.trail_query.discover_trails())
              if e.get("script") == "entry-probe"]
    assert events and all(e["origin"]["queue_entry"] == 7 for e in events)
