import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from batch.run_session import SessionRecipe  # noqa: E402
from batch.target_session import TargetSessionError  # noqa: E402
from batch.watch import (  # noqa: E402
    Hold, Need, SubmitTick, TickSkip, WatchState, live_label,
    session_recipe_for_hold, tick,
)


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


def test_live_labels_tick_skip_does_not_submit_or_ping():
    submitted = []
    notified = []

    def live():
        raise TickSkip("busy")

    result = tick(
        load_needs=lambda: (Need("o/r#1", "ci"),),
        live_labels=live,
        submit=lambda ready: submitted.append(ready) or SubmitTick(ready, False),
        holds=lambda: (), notify=lambda h: notified.append(h),
        ensure_session=lambda h: None, state=WatchState(paged=set()),
    )
    assert result.skipped == "busy"
    assert submitted == []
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


def test_ensure_session_runs_only_on_new_hold():
    HOLD = Hold("o/r#1", "threads_need_human:comments", "/wt")
    started = []
    state = WatchState(paged=set())
    def ensure(h):
        started.append(h.key)
        return "target-abc"
    kwargs = dict(
        load_needs=lambda: (), live_labels=lambda: frozenset(),
        submit=lambda ready: SubmitTick((), False),
        holds=lambda: (HOLD,), notify=lambda h: None,
        ensure_session=ensure, state=state,
    )
    r1 = tick(**kwargs)
    r2 = tick(**kwargs)
    assert r1.sessions == ("o/r#1",)
    assert r2.sessions == ()
    assert started == ["o/r#1"]


def test_empty_worktree_still_notifies_without_session():
    hold = Hold("o/r#1", "ci_failing:ci", "")
    started = []
    notified = []
    tick(
        load_needs=lambda: (), live_labels=lambda: frozenset(),
        submit=lambda ready: SubmitTick((), False),
        holds=lambda: (hold,), notify=lambda h: notified.append(h),
        ensure_session=lambda h: started.append(h) or None,
        state=WatchState(paged=set()),
    )
    assert notified == [hold]
    # adapter in Task 4 must not call Herdr when worktree == ""


def test_session_recipe_for_hold_skips_empty_worktree():
    called = []
    hold = Hold("o/r#1", "ci_failing:ci", "")

    def recipe(h):
        called.append(h)
        return SessionRecipe("id", "n", "/wt", ("pi",), {})

    assert session_recipe_for_hold(hold, recipe) is None
    assert called == []


def test_session_recipe_for_hold_swallows_target_session_error():
    hold = Hold("o/r#1", "ci_failing:ci", "/wt")

    def recipe(_h):
        raise TargetSessionError("no worktree")

    assert session_recipe_for_hold(hold, recipe) is None


def test_session_recipe_for_hold_returns_recipe():
    hold = Hold("o/r#1", "ci_failing:ci", "/wt")
    rec = SessionRecipe("id", "n", "/wt", ("pi",), {})
    assert session_recipe_for_hold(hold, lambda _h: rec) is rec
