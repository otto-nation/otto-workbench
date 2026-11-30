"""`pr batch watch` CLI: --once/--install/--uninstall and usage."""

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
BIN_DIR = REPO_ROOT / "ai" / "bin"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import batch.queue_entries  # noqa: E402
import cli.pr  # noqa: E402
import cli.pr_batch  # noqa: E402
import cli.pr_batch_common  # noqa: E402
import cli.pr_batch_watch  # noqa: E402
import config.workbench_config  # noqa: E402
import otto_queue.ledger  # noqa: E402
from batch.watch import Hold, Need, SubmitTick, WatchState, tick  # noqa: E402


def _main(argv):
    try:
        return cli.pr.main(list(argv), bin_dir=BIN_DIR)
    except SystemExit as exc:
        return exc.code


def test_watch_without_flag_is_usage():
    assert _main(["batch", "watch"]) == 2


def test_once_without_checkout_is_usage(monkeypatch):
    monkeypatch.setattr(
        config.workbench_config, "load_config_or_default",
        lambda *_a, **_k: config.workbench_config.WorkbenchConfig())
    assert _main(["batch", "watch", "--once"]) == 2


def test_contract_lists_watch_once():
    flags = " ".join(f for g in cli.pr_batch.CONTRACT.groups for f in g.flags)
    assert "watch --once" in flags
    assert "watch --install" in flags


HOLD = Hold("o/r#1", "ci_failing:ci", "/wt")
NEED = Need("o/r#1", "comments")


def _recording_trail():
    trail = SimpleNamespace(events=[])

    def info(action, detail, data=None):
        trail.events.append((action, detail, data))

    trail.info = info
    return trail


def _fake_started(*_a, **_k):
    return SimpleNamespace(
        session=SimpleNamespace(run=object(), commit=lambda: None),
        trail=SimpleNamespace(finish=lambda: None),
    )


def test_submit_jobs_one_still_pages_when_not_busy(monkeypatch):
    trail = _recording_trail()
    adapter = cli.pr_batch_watch._OnceTick("/wt", Path("/bin"), trail)
    adapter.plan = object()
    monkeypatch.setattr(cli.pr_batch, "_start_run", _fake_started)
    monkeypatch.setattr(cli.pr_batch, "_emit_started", lambda run: None)
    monkeypatch.setattr(cli.pr_batch_common, "submit_jobs", lambda *a, **k: 1)
    notified = []
    result = tick(
        load_needs=lambda: (NEED,),
        live_labels=lambda: frozenset(),
        submit=adapter.submit,
        holds=lambda: (HOLD,),
        notify=lambda h: notified.append(h) or True,
        state=WatchState(paged=set()),
    )
    assert result.skipped is None
    assert result.submitted == (NEED,)
    assert notified == [HOLD]
    assert trail.events == []


def test_submit_emits_run_started(monkeypatch):
    trail = _recording_trail()
    adapter = cli.pr_batch_watch._OnceTick("/wt", Path("/bin"), trail)
    adapter.plan = object()
    emitted = []
    monkeypatch.setattr(cli.pr_batch, "_start_run", _fake_started)
    monkeypatch.setattr(cli.pr_batch, "_emit_started", lambda run: emitted.append(run))
    monkeypatch.setattr(cli.pr_batch_common, "submit_jobs", lambda *a, **k: 0)
    adapter.submit((NEED,))
    assert len(emitted) == 1


def test_notify_returns_false_when_herdr_fails(monkeypatch):
    trail = _recording_trail()
    adapter = cli.pr_batch_watch._OnceTick("/wt", Path("/bin"), trail)

    def fail_run(*_a, **_k):
        return subprocess.CompletedProcess(["herdr"], 1)

    monkeypatch.setattr(cli.pr_batch_watch.subprocess, "run", fail_run)
    assert adapter.notify(HOLD) is False
    assert trail.events == []


def test_notify_logs_and_names_target_session_when_herdr_succeeds(monkeypatch):
    trail = _recording_trail()
    adapter = cli.pr_batch_watch._OnceTick("/wt", Path("/bin"), trail)
    calls = []

    def ok_run(cmd, *a, **k):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(list(cmd), 0)

    monkeypatch.setattr(cli.pr_batch_watch.subprocess, "run", ok_run)
    assert adapter.notify(HOLD) is True
    assert trail.events == [("watch_notified", HOLD.key, {"finding": HOLD.finding})]
    body = calls[0][calls[0].index("--body") + 1]
    assert HOLD.finding in body
    assert "pr --repo-dir /wt target session" in body


def test_notify_omits_session_command_without_worktree(monkeypatch):
    trail = _recording_trail()
    adapter = cli.pr_batch_watch._OnceTick("/wt", Path("/bin"), trail)
    calls = []

    def ok_run(cmd, *a, **k):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(list(cmd), 0)

    monkeypatch.setattr(cli.pr_batch_watch.subprocess, "run", ok_run)
    hold = Hold("o/r#1", "ci_failing:ci", "")
    assert adapter.notify(hold) is True
    body = calls[0][calls[0].index("--body") + 1]
    assert body == hold.finding
    assert "target session" not in body


def test_ledger_busy_in_live_labels_does_not_submit(monkeypatch):
    trail = _recording_trail()
    adapter = cli.pr_batch_watch._OnceTick("/wt", Path("/bin"), trail)

    def busy_open(self):
        raise otto_queue.ledger.LedgerBusy("busy")

    monkeypatch.setattr(batch.queue_entries.QueueEntries, "_open", busy_open)
    submitted = []
    notified = []
    result = tick(
        load_needs=lambda: (NEED,),
        live_labels=adapter.live_labels,
        submit=lambda ready: submitted.append(ready) or SubmitTick(ready, False),
        holds=lambda: (HOLD,),
        notify=lambda h: notified.append(h) or True,
        state=WatchState(paged=set()),
    )
    assert result.skipped == "busy"
    assert submitted == []
    assert notified == []
    assert trail.events == [("watch_skipped", "/wt", {"reason": "busy"})]


def test_unreadable_ledger_in_live_labels_does_not_submit(monkeypatch):
    trail = _recording_trail()
    adapter = cli.pr_batch_watch._OnceTick("/wt", Path("/bin"), trail)
    monkeypatch.setattr(
        batch.queue_entries.QueueEntries, "_open", lambda self: None)
    submitted = []
    result = tick(
        load_needs=lambda: (NEED,),
        live_labels=adapter.live_labels,
        submit=lambda ready: submitted.append(ready) or SubmitTick(ready, False),
        holds=lambda: (),
        notify=lambda h: True,
        state=WatchState(paged=set()),
    )
    assert result.skipped == "busy"
    assert submitted == []
    assert trail.events == [("watch_skipped", "/wt", {"reason": "busy"})]
