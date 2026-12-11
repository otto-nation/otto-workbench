"""`open_stage` names the stage a run is in from the span events it wrote."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import core.stages  # noqa: E402
import core.trail_query  # noqa: E402
from core.stages import OpenStage, open_stage  # noqa: E402
from core.trail import Trail  # noqa: E402


def _ev(kind, name, index, total, invocation="a", **extra):
    return {"event_type": kind, "span": name, "action": name, "invocation": invocation,
            "data": {"stage": {"index": index, "total": total}, **extra}}


def _start(*args, **kw):
    return _ev("span_start", *args, **kw)


def _end(*args, **kw):
    return _ev("span_end", *args, **kw)


def test_a_started_stage_with_no_end_is_the_open_one():
    events = [_start("Fetch", 1, 3), _end("Fetch", 1, 3), _start("Triage", 2, 3)]
    assert open_stage(events) == OpenStage("Triage", 2, 3)


def test_a_run_with_every_stage_ended_has_none():
    assert open_stage([_start("Fetch", 1, 2), _end("Fetch", 1, 2)]) is None


def test_a_failed_end_still_closes_the_stage():
    assert open_stage([_start("Fetch", 1, 2), _end("Fetch", 1, 2, failed=True)]) is None


def test_the_latest_open_stage_wins_when_an_outer_one_is_still_open():
    events = [_start("Review", 1, 3), _start("Scan", 1, 5, invocation="b")]
    assert open_stage(events) == OpenStage("Scan", 1, 5)


def test_an_end_closes_only_its_own_invocations_stage():
    events = [_start("Fetch", 1, 3, invocation="a"), _start("Fetch", 1, 3, invocation="b"),
              _end("Fetch", 1, 3, invocation="b")]
    # `b` ended its Fetch; `a`'s is still open, so it is the answer.
    assert open_stage(events) == OpenStage("Fetch", 1, 3)
    assert open_stage(events[:2]) == OpenStage("Fetch", 1, 3)
    assert open_stage([events[1], events[2]]) is None


def test_a_span_that_is_not_a_stage_is_ignored():
    plain = {"event_type": "span_start", "span": "work", "invocation": "a", "data": None}
    assert open_stage([plain, _start("Fetch", 1, 2)]) == OpenStage("Fetch", 1, 2)
    assert open_stage([plain]) is None


def test_a_stage_written_by_stage_is_open_inside_it_and_closed_after():
    trail = Trail.start(script="open-stage-probe", context={}, record=True)

    def mine():
        return [e for e in core.trail_query.load_events(core.trail_query.discover_trails())
                if e.get("script") == "open-stage-probe"]

    with core.stages.stage("Triage", 2, 4, trail=trail):
        assert open_stage(mine()) == OpenStage("Triage", 2, 4)
    assert open_stage(mine()) is None
