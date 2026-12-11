"""A stage body that finishes without raising can still end `failed`."""

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import core.stages  # noqa: E402
import core.workbench_paths  # noqa: E402
from core.trail import Trail  # noqa: E402


def _span_ends():
    root = core.workbench_paths.trail_dir()
    events = [json.loads(ln) for p in sorted(root.glob("*.jsonl"))
              for ln in p.read_text().splitlines() if ln.strip()]
    return [e for e in events if e.get("event_type") == "span_end"]


def test_a_zero_status_is_done(capsys):
    with core.stages.stage("Work", 1, 1) as st:
        assert st.result(0) == 0
    assert "✓ [1/1] Work done" in capsys.readouterr().err


def test_a_non_zero_status_is_failed_and_handed_back(capsys):
    with core.stages.stage("Work", 1, 1) as st:
        assert st.result(3) == 3
    err = capsys.readouterr().err
    assert "✗ [1/1] Work failed" in err
    assert " done" not in err


def test_fail_marks_a_stage_that_returned_nothing(capsys):
    with core.stages.stage("Work", 1, 1) as st:
        st.fail()
    assert "✗ [1/1] Work failed" in capsys.readouterr().err


def test_the_trail_end_carries_the_verdict():
    trail = Trail.start(script="outcome-probe", context={})
    with core.stages.stage("Bad", 1, 2, trail=trail) as st:
        st.result(1)
    with core.stages.stage("Good", 2, 2, trail=trail) as st:
        st.result(0)
    trail.finish()
    ends = {e["span"]: bool(e["data"].get("failed")) for e in _span_ends()
            if e.get("script") == "outcome-probe" and "stage" in (e.get("data") or {})}
    assert ends == {"Bad": True, "Good": False}


def test_a_raising_body_is_still_failed_and_still_raises(capsys):
    try:
        with core.stages.stage("Work", 1, 1):
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    else:
        raise AssertionError("the stage swallowed the error")
    assert "✗ [1/1] Work failed" in capsys.readouterr().err
