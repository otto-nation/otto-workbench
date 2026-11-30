"""`pr batch watch` — one poll of open PRs, or the machine timer.

    pr batch watch --once [--checkout DIR]
    pr batch watch --install
    pr batch watch --uninstall
"""

# doc-group: cli

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import batch.inbox
import batch.plan
import batch.queue_entries
import batch.target_report
import batch.target_session
import batch.watch
import batch.watch_install
import batch.watch_state
import cli.pr_batch_common
import config.workbench_config
import config.workbench_config_write
import git.topology
import otto_queue.ledger
import pr.context
import pr.state
import pr.target
from batch.model import Step
from batch.plan import Plan, PlanRow
from batch.watch import Hold, Need, SubmitTick, TickSkip
from core.trail import Trail
from otto_queue.model import LIVE_STATES
from otto_queue.submit import SubmitOutcome

_WATCH_STEPS = (Step.REBASE, Step.CI, Step.COMMENTS)
_AGENT_NAME_MAX = 32
_AGENT_SLUG = re.compile(r"[^a-z0-9_-]+")


def cmd_watch(args, bin_dir: Path) -> int:
    """Dispatch `--once` / `--install` / `--uninstall`."""
    if args.install:
        return _install(args, bin_dir)
    if args.uninstall:
        return _uninstall()
    return _once(args, bin_dir)


def _install(args, bin_dir: Path) -> int:
    cfg = config.workbench_config.load_config_or_default(None).batch
    checkout = args.checkout or cfg.watch_checkout
    if not checkout:
        print("pr batch: watch --install needs --checkout or batch.watch_checkout",
              file=sys.stderr)
        return 2
    if args.checkout:
        config.workbench_config_write.set_value(
            "batch.watch_checkout", args.checkout)
    platform = batch.watch_install.current_platform()
    batch.watch_install.install(
        platform=platform,
        write=batch.watch_install.write_file,
        load=lambda: batch.watch_install.load_units(platform),
        set_watch=_set_watch,
        workbench_dir=_workbench_dir(bin_dir),
        interval=cfg.watch_interval,
        log_dir=batch.watch_install.log_dir(platform),
    )
    return 0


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
    checkout = args.checkout or cfg.watch_checkout
    if not checkout:
        print("pr batch: watch --once needs --checkout or batch.watch_checkout",
              file=sys.stderr)
        return 2
    trail = Trail.start(script="pr-batch-watch", context={"checkout": checkout},
                        record=True)
    tick = _OnceTick(checkout, bin_dir, trail)
    try:
        state = batch.watch_state.load()
        batch.watch.tick(
            load_needs=tick.load_needs,
            live_labels=tick.live_labels,
            submit=tick.submit,
            holds=tick.holds,
            notify=tick.notify,
            ensure_session=tick.ensure_session,
            state=state,
        )
        batch.watch_state.save(state)
    finally:
        tick.drop_unowned_refs()
        trail.finish()
    return 0


class _OnceTick:
    """Adapters `tick` calls for one `--once` poll."""

    def __init__(self, checkout: str, bin_dir: Path, trail: Trail) -> None:
        self.checkout = checkout
        self.bin_dir = bin_dir
        self.trail = trail
        self.plan: Plan | None = None
        self.rows: dict[str, PlanRow] = {}
        self.run_owns_refs = False

    def load_needs(self) -> tuple[Need, ...]:
        try:
            self.plan = batch.plan.build_run_plan([self.checkout], None)
        except batch.plan.PlanError:
            self.trail.info("watch_skipped", self.checkout, data={"reason": "github"})
            raise TickSkip("github") from None
        self.rows = {row.key: row for row in self.plan.rows}
        needs: list[Need] = []
        for row in self.plan.rows:
            for step in _WATCH_STEPS:
                need = row.need_for(step)
                if need is not None and need.needed:
                    needs.append(Need(row.key, step.value))
        return tuple(needs)

    def live_labels(self) -> frozenset[str]:
        qe = batch.queue_entries.QueueEntries()
        try:
            ledger = qe._open()
            if ledger is None:
                self._skip_busy()
            return frozenset(
                entry.label for entry in ledger.entries()
                if entry.state in LIVE_STATES and entry.label
            )
        except otto_queue.ledger.LedgerError:
            self._skip_busy()

    def _skip_busy(self) -> None:
        self.trail.info("watch_skipped", self.checkout, data={"reason": "busy"})
        raise TickSkip("busy")

    def submit(self, ready: tuple[Need, ...]) -> SubmitTick:
        if not ready or self.plan is None:
            return SubmitTick((), False)
        import cli.otto_queue
        import cli.pr_batch
        import otto_queue.submit
        ns = _run_namespace(self.checkout, ready)
        busy = False

        def submit(request):
            nonlocal busy
            result = otto_queue.submit.submit(
                request, cli.otto_queue.machine_policy())
            if result.outcome is SubmitOutcome.BUSY:
                busy = True
            return result

        with contextlib.ExitStack() as held:
            started = cli.pr_batch._start_run(
                held, ns, self.plan,
                batch.inbox.Inbox(batch.inbox.ApplyContext()),
                focus=())
            self.run_owns_refs = True
            try:
                cli.pr_batch_common.submit_jobs(
                    started.session.run, str(self.bin_dir / "pr"),
                    submit=submit)
                started.session.commit()
            finally:
                started.trail.finish()
        if busy:
            self.trail.info("watch_skipped", self.checkout, data={"reason": "busy"})
            return SubmitTick(ready, True)
        return SubmitTick(ready, False)

    def holds(self) -> tuple[Hold, ...]:
        if self.plan is None:
            return ()
        found: list[Hold] = []
        for row in self.plan.rows:
            state = pr.state.load_state(pr.target.target_dir(row.repo_key, row.branch))
            if state is None:
                continue
            worktree = _worktree_for(row)
            for finding in batch.target_report.findings(state):
                key = f"{finding.reason.value}:{finding.step}"
                found.append(Hold(row.key, key, worktree))
        return tuple(found)

    def notify(self, hold: Hold) -> None:
        subprocess.run(
            ["herdr", "notification", "show", hold.key,
             "--body", hold.finding, "--sound", "request"],
            check=False, capture_output=True,
        )
        self.trail.info("watch_notified", hold.key, data={"finding": hold.finding})

    def ensure_session(self, hold: Hold) -> str | None:
        row = self.rows.get(hold.key)
        recipe = batch.watch.session_recipe_for_hold(
            hold, lambda h: _recipe_for_hold(h, row))
        if recipe is None:
            return None
        listed = _herdr_agent_names()
        if listed is None:
            return None
        name = _agent_name(recipe.session_id)
        if name in listed:
            return name
        return None

    def drop_unowned_refs(self) -> None:
        if self.plan is None or self.run_owns_refs:
            return
        batch.plan.drop_refs(self.plan.ref_dirs, self.plan.ref_namespace)


def _run_namespace(checkout: str, ready: tuple[Need, ...]) -> argparse.Namespace:
    import cli.pr_batch
    grouped: dict[str, list[Step]] = {}
    for need in ready:
        grouped.setdefault(need.key, []).append(Step(need.step))
    return argparse.Namespace(
        prs="",
        select=[cli.pr_batch.Selection(key, steps) for key, steps in grouped.items()],
        checkout=[checkout],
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


def _recipe_for_hold(hold: Hold, row: PlanRow | None):
    if row is None:
        raise batch.target_session.TargetSessionError(f"no plan row for {hold.key}")
    wt = Path(hold.worktree) if hold.worktree else None
    ctx = pr.context.ResolvedContext(
        repo=row.repo,
        branch=row.branch,
        pr_number=row.pr,
        worktree_root=wt,
        head_sha=row.head_sha,
        target_dir=pr.target.target_dir(row.repo_key, row.branch),
    )
    return batch.target_session.recipe(ctx)


def _agent_name(session_id: str) -> str:
    slug = _AGENT_SLUG.sub("-", session_id.lower()).strip("-")
    if not slug or not slug[0].isalpha():
        slug = f"t{slug}"
    return slug[:_AGENT_NAME_MAX]


def _herdr_agent_names() -> set[str] | None:
    try:
        proc = subprocess.run(
            ["herdr", "agent", "list"],
            capture_output=True, text=True, timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (proc.stdout or "").strip()
    if proc.returncode != 0:
        return None
    if not text:
        return set()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {line.strip() for line in text.splitlines() if line.strip()}
    if isinstance(data, dict) and data.get("error"):
        return None
    return _names_from_list_payload(data)


def _names_from_list_payload(data: object) -> set[str]:
    names: set[str] = set()
    rows: object = data
    if isinstance(data, dict):
        rows = data.get("agents") or data.get("items") or data.get("data") or []
    if isinstance(rows, dict):
        rows = list(rows.values())
    if not isinstance(rows, list):
        return names
    for row in rows:
        if isinstance(row, str) and row:
            names.add(row)
        elif isinstance(row, dict):
            for key in ("id", "name", "agent"):
                val = row.get(key)
                if isinstance(val, str) and val:
                    names.add(val)
    return names
