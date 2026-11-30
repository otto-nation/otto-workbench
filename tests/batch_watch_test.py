import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from batch.watch import Hold, Need, SubmitTick, TickSkip, WatchState, live_label, tick  # noqa: E402


def _tick(*, needs, live=frozenset(), submit_result=None, busy=False, holds=(), state=None):
    submitted = []

    def submit(ready):
        submitted.append(ready)
        return SubmitTick(tuple(ready), busy=busy)

    result = tick(
        load_needs=lambda: tuple(needs),
        live_labels=lambda: frozenset(live),
        submit=submit if submit_result is None else (lambda ready: submit_result),
        holds=lambda: tuple(holds),
        notify=lambda h: None,
        ensure_session=lambda h: None,
        state=state or WatchState(paged=set()),
    )
    return result, submitted


def test_live_label_matches_submit_ready():
    assert live_label("o/r#1", "ci") == "pr batch · ci · o/r#1"


def test_tick_does_not_submit_a_live_label():
    need = Need("o/r#1", "ci")
    result, submitted = _tick(
        needs=[need], live={live_label("o/r#1", "ci")})
    assert result.skipped is None
    assert submitted == [()]
    assert result.submitted == ()


def test_tick_submits_need_when_not_live():
    need = Need("o/r#1", "ci")
    result, submitted = _tick(needs=[need])
    assert submitted == [(need,)]
    assert result.submitted == (need,)


def test_github_skip_does_not_submit_or_ping():
    def load():
        raise TickSkip("github")
    notified = []
    result = tick(
        load_needs=load, live_labels=lambda: frozenset(),
        submit=lambda ready: SubmitTick(ready, False),
        holds=lambda: (), notify=lambda h: notified.append(h),
        ensure_session=lambda h: None, state=WatchState(paged=set()),
    )
    assert result.skipped == "github"
    assert result.submitted == ()
    assert notified == []


def test_busy_skip_does_not_ping():
    notified = []
    result, _ = _tick(needs=[Need("o/r#1", "ci")], busy=True)
    # re-call with notify spy:
    result = tick(
        load_needs=lambda: (Need("o/r#1", "ci"),),
        live_labels=lambda: frozenset(),
        submit=lambda ready: SubmitTick(ready, True),
        holds=lambda: (), notify=lambda h: notified.append(h),
        ensure_session=lambda h: None, state=WatchState(paged=set()),
    )
    assert result.skipped == "busy"
    assert notified == []


HOLD = Hold("o/r#1", "ci_failing:ci", "/wt/branch")


def test_clean_tick_does_not_notify():
    notified = []
    tick(
        load_needs=lambda: (), live_labels=lambda: frozenset(),
        submit=lambda ready: SubmitTick((), False),
        holds=lambda: (), notify=lambda h: notified.append(h),
        ensure_session=lambda h: None, state=WatchState(paged=set()),
    )
    assert notified == []


def test_hold_notifies_once_then_not_again():
    notified = []
    state = WatchState(paged=set())
    kwargs = dict(
        load_needs=lambda: (), live_labels=lambda: frozenset(),
        submit=lambda ready: SubmitTick((), False),
        holds=lambda: (HOLD,), notify=lambda h: notified.append(h),
        ensure_session=lambda h: None, state=state,
    )
    r1 = tick(**kwargs)
    r2 = tick(**kwargs)
    assert r1.notified == (HOLD,)
    assert r2.notified == ()
    assert notified == [HOLD]


def test_cleared_finding_can_notify_again():
    notified = []
    state = WatchState(paged=set())
    def run(holds):
        return tick(
            load_needs=lambda: (), live_labels=lambda: frozenset(),
            submit=lambda ready: SubmitTick((), False),
            holds=lambda: holds, notify=lambda h: notified.append(h),
            ensure_session=lambda h: None, state=state,
        )
    run((HOLD,))
    run(())          # finding gone → drop from paged
    run((HOLD,))     # recurrence
    assert notified == [HOLD, HOLD]
