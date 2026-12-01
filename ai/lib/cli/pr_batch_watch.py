"""`pr batch watch` — one poll of open PRs, or the machine timer.

    pr batch watch --once [--checkout DIR]...
    pr batch watch --install [--checkout DIR]...
    pr batch watch --uninstall
"""

# doc-group: cli

from __future__ import annotations

import argparse
import contextlib
import os
import subprocess
import sys
from pathlib import Path

import batch.inbox
import batch.plan
import batch.store
import batch.target_report
import batch.watch
import batch.watch_install
import batch.watch_state
import cli.pr_batch_common
import config.workbench_config
import config.workbench_config_write
import git.topology
import otto_queue.ledger
import pr.state
import pr.target
from batch.model import FINISHED_RUN, RunStatus, Step
from batch.plan import Plan, PlanRow
from batch.watch import Hold, Need, SubmitTick, TickSkip
import core.flock_wait
import core.timeouts
import core.workbench_paths
from core.trail import Trail
from otto_queue.model import LIVE_STATES
from otto_queue.submit import SubmitOutcome

_WATCH_STEPS = (Step.REBASE, Step.CI, Step.COMMENTS)


def cmd_watch(args, bin_dir: Path) -> int:
    """Dispatch `--once` / `--install` / `--uninstall`."""
    if args.install:
        return _install(args, bin_dir)
    if args.uninstall:
        return _uninstall()
    return _once(args, bin_dir)


def _install(args, bin_dir: Path) -> int:
    cfg = config.workbench_config.load_config_or_default(None).batch
    dirs = _watch_dirs(args, cfg)
    if not dirs:
        print("pr batch: watch --install needs --checkout or batch.watch_checkouts",
              file=sys.stderr)
        return 2
    platform = batch.watch_install.current_platform()
    status = batch.watch_install.install(
        platform=platform,
        write=batch.watch_install.write_file,
        load=lambda: batch.watch_install.load_units(platform),
        set_watch=_set_watch,
        workbench_dir=_workbench_dir(bin_dir),
        interval=cfg.watch_interval,
        log_dir=batch.watch_install.log_dir(platform),
        remove=lambda: batch.watch_install.remove_units(platform),
    )
    if status == 0 and args.checkout:
        config.workbench_config_write.set_value(
            "batch.watch_checkouts", _flow_checkouts(dirs))
    return status


def _uninstall() -> int:
    platform = batch.watch_install.current_platform()
    batch.watch_install.uninstall(
        platform=platform,
        unload=lambda: batch.watch_install.unload_units(platform),
        remove=lambda: batch.watch_install.remove_units(platform),
        set_watch=_set_watch,
    )
    return 0


def _set_watch(value: bool) -> None:
    config.workbench_config_write.set_value(
        "batch.watch", "true" if value else "false")


def _workbench_dir(bin_dir: Path) -> Path:
    for key in ("WORKBENCH_STABLE_DIR", "WORKBENCH_DIR"):
        value = os.environ.get(key)
        if value:
            return Path(value)
    return bin_dir.parent.parent


def _once(args, bin_dir: Path) -> int:
    cfg = config.workbench_config.load_config_or_default(None).batch
    dirs = _watch_dirs(args, cfg)
    if not dirs:
        print("pr batch: watch --once needs --checkout or batch.watch_checkouts",
              file=sys.stderr)
        return 2
    label = ",".join(dirs)
    trail = Trail.start(script="pr-batch-watch", context={"checkouts": dirs},
                        record=True)
    tick = _OnceTick(dirs, bin_dir, trail)
    try:
        return _run_locked_tick(tick, trail, label)
    finally:
        tick.drop_unowned_refs()
        trail.finish()


class _OnceTick:
    """Adapters `tick` calls for one `--once` poll."""

    def __init__(self, checkouts: list[str], bin_dir: Path, trail: Trail) -> None:
        self.checkouts = checkouts
        self.bin_dir = bin_dir
        self.trail = trail
        self.plan: Plan | None = None
        self.run_owns_refs = False

    def load_needs(self) -> tuple[Need, ...]:
        try:
            self.plan = batch.plan.build_run_plan(self.checkouts, None)
        except batch.plan.PlanError:
            self.trail.info("watch_skipped", ",".join(self.checkouts),
                            data={"reason": "github"})
            raise TickSkip("github") from None
        needs: list[Need] = []
        for row in self.plan.rows:
            needs.extend(_needed_from_row(row))
        return tuple(needs)

    def live_labels(self) -> frozenset[str]:
        try:
            ledger = otto_queue.ledger.Ledger.open()
        except otto_queue.ledger.LedgerBusy:
            self._skip("busy")
            return frozenset()
        except otto_queue.ledger.LedgerError:
            self._skip("ledger")
            return frozenset()
        return _live_labels(ledger)

    def _skip(self, reason: str) -> None:
        self.trail.info("watch_skipped", ",".join(self.checkouts),
                        data={"reason": reason})
        raise TickSkip(reason)

    def submit(self, ready: tuple[Need, ...]) -> SubmitTick:
        if not ready or self.plan is None:
            return SubmitTick((), False)
        import cli.otto_queue
        import cli.pr_batch
        import otto_queue.submit
        queued: list[Need] = []
        busy = False
        failed = False

        def submit(request):
            nonlocal busy, failed
            result = otto_queue.submit.submit(
                request, cli.otto_queue.machine_policy())
            if result.outcome is SubmitOutcome.BUSY:
                busy = True
            elif result.outcome is SubmitOutcome.NO_WORKER or result.entry_id is None:
                failed = True
            else:
                need = _need_from_request(request)
                if need is not None:
                    queued.append(need)
            return result

        covering = _covering_unfinished(ready)
        if covering is not None:
            if self._continue_run(covering, submit):
                busy = True
        else:
            self._mint_run(ready, submit, queued)
        if busy and not queued:
            self.trail.info("watch_skipped", ",".join(self.checkouts),
                            data={"reason": "busy"})
            return SubmitTick(tuple(queued), True, failed=failed)
        return SubmitTick(tuple(queued), False, failed=failed)

    def _continue_run(self, run_id: str, submit) -> bool:
        import cli.pr_batch_common
        try:
            with batch.store.session(
                run_id, batch.store.Role.DRIVER,
                inbox=batch.inbox.Inbox(batch.inbox.ApplyContext()),
                command=f"pr batch run --continue {run_id}",
            ) as session:
                cli.pr_batch_common.submit_jobs(
                    session.run, str(self.bin_dir / "pr"), submit=submit)
                session.commit()
        except (batch.store.RunBusy, batch.store.RunNotFound,
                batch.store.RunUnreachable):
            return True
        return False

    def _mint_run(self, ready: tuple[Need, ...], submit, queued: list[Need]) -> None:
        import cli.pr_batch
        ns = _run_namespace(self.checkouts, ready)
        with contextlib.ExitStack() as held:
            started = cli.pr_batch._start_run(
                held, ns, self.plan,
                batch.inbox.Inbox(batch.inbox.ApplyContext()),
                focus=())
            self.run_owns_refs = True
            _finish_mint(started, self.bin_dir, submit, queued)

    def holds(self) -> tuple[Hold, ...]:
        if self.plan is None:
            return ()
        found: list[Hold] = []
        for row in self.plan.rows:
            found.extend(_holds_for_row(row))
        return tuple(found)

    def notify(self, hold: Hold) -> bool:
        body = hold.finding
        if hold.worktree:
            body = f"{hold.finding}\npr --repo-dir {hold.worktree} target session"
        try:
            proc = subprocess.run(
                ["herdr", "notification", "show", hold.key,
                 "--body", body, "--sound", "request"],
                check=False, capture_output=True,
                timeout=core.timeouts.LOCAL,
            )
        except (OSError, subprocess.TimeoutExpired):
            return False
        if proc.returncode != 0:
            return False
        self.trail.info("watch_notified", hold.key, data={"finding": hold.finding})
        return True

    def drop_unowned_refs(self) -> None:
        if self.plan is None or self.run_owns_refs:
            return
        batch.plan.drop_refs(self.plan.ref_dirs, self.plan.ref_namespace)


def _covering_unfinished(ready: tuple[Need, ...]) -> str | None:
    keys = {need.key for need in ready}
    found: str | None = None
    for run_id in batch.store.run_ids():
        try:
            run = batch.store.load(run_id)
        except (batch.store.RunNotFound, ValueError, TypeError):
            continue
        if run.status in FINISHED_RUN:
            continue
        if keys <= {item.key for item in run.items}:
            found = run_id
    return found


def _need_from_request(request) -> Need | None:
    label = getattr(request, "label", None) or ""
    parts = label.split(" · ", 2)
    if len(parts) != 3 or parts[0] != "pr batch":
        return None
    return Need(parts[2], parts[1])


def _watch_dirs(args, cfg) -> list[str]:
    raw = list(args.checkout or ()) or list(cfg.watch_checkouts)
    return [os.path.abspath(d) for d in raw if d]


def _flow_checkouts(dirs: list[str]) -> str:
    return "[" + ", ".join(dirs) + "]"


def _run_namespace(checkouts: list[str], ready: tuple[Need, ...]) -> argparse.Namespace:
    import cli.pr_batch
    grouped: dict[str, list[Step]] = {}
    for need in ready:
        grouped.setdefault(need.key, []).append(Step(need.step))
    return argparse.Namespace(
        prs="",
        select=[cli.pr_batch.Selection(key, steps) for key, steps in grouped.items()],
        checkout=list(checkouts),
        pool=None,
        no_verify=False,
        with_ai=list(_WATCH_STEPS),
        auto_publish="ff",
        rebase="conflicts",
        steps=list(_WATCH_STEPS),
    )


def _worktree_for(row: PlanRow) -> str:
    if not row.repo_dir or not Path(row.repo_dir).is_dir():
        return ""
    try:
        found = git.topology.find_worktree_for_branch(row.branch, cwd=row.repo_dir)
    except (OSError, ValueError):
        return ""
    return str(found) if found else ""


def _needed_from_row(row: PlanRow) -> list[Need]:
    out: list[Need] = []
    for step in _WATCH_STEPS:
        need = row.need_for(step)
        if need is None or not need.needed:
            continue
        out.append(Need(row.key, step.value))
    return out


def _live_labels(ledger) -> frozenset[str]:
    return frozenset(
        entry.label for entry in ledger.entries()
        if entry.state in LIVE_STATES and entry.label
    )


def _holds_for_row(row: PlanRow) -> list[Hold]:
    state = pr.state.load_state(pr.target.target_dir(row.repo_key, row.branch))
    if state is None:
        return []
    worktree = _worktree_for(row)
    return [
        Hold(row.key, f"{finding.reason.value}:{finding.step}", worktree)
        for finding in batch.target_report.findings(state)
    ]


def _run_locked_tick(tick: _OnceTick, trail: Trail, checkout: str) -> int:
    lock = core.workbench_paths.state_dir() / "batch" / "watch.lock"
    with core.flock_wait.held(lock, wait_s=0) as locked:
        if not locked:
            trail.info("watch_skipped", checkout, data={"reason": "busy"})
            return 0
        state = batch.watch_state.load()
        result = batch.watch.tick(
            load_needs=tick.load_needs,
            live_labels=tick.live_labels,
            submit=tick.submit,
            holds=tick.holds,
            notify=tick.notify,
            state=state,
        )
        batch.watch_state.save(state)
    return 1 if result.failed else 0


def _finish_mint(started, bin_dir: Path, submit, queued: list[Need]) -> None:
    try:
        import cli.pr_batch
        cli.pr_batch._emit_started(started.session.run)
        cli.pr_batch_common.submit_jobs(
            started.session.run, str(bin_dir / "pr"), submit=submit)
        if not queued:
            started.session.run.status = RunStatus.CANCELLED
        started.session.commit()
    finally:
        started.trail.finish()
