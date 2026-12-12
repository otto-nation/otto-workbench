"""Read-only `pr batch` views: plan, status and report.

Moved out of `cli.pr_batch` so the dispatcher stays under the file-size cap.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

import batch.live
import batch.live_status
import batch.plan
import batch.publish
import batch.queue_entries
import batch.report
import batch.report_md
import batch.session_report
import batch.step_stages
import batch.store
import cli.pr_batch_common
import core.report
import core.serde
from batch.model import Item, Run

EXIT_OK = batch.report.EXIT_OK


def offline(p: argparse.ArgumentParser) -> None:
    p.add_argument("--offline", action="store_true",
                   help="Skip the `github` section: report only what this machine saved, "
                        "without asking GitHub for the run's repos' open PRs. Without it, a read "
                        "runs `git fetch` in every repo and a GraphQL search (slower, uses API quota), "
                        "even while a job is RUNNING")


def report(run: Run, active: bool, github: dict | None = None,
           sessions: list | None = None, stages: dict | None = None,
           live: dict | None = None) -> dict:
    """The whole report for *run*, with what its inbox still holds and what it rejected."""
    return batch.report.build(run, active=active,
                              pending_requests=batch.store.pending_requests(run.id),
                              failed_requests=batch.store.failed_requests(run.id),
                              github=github, sessions=sessions, stages=stages, live=live)


def run_list() -> dict:
    """Every saved run on this machine, newest first: what a picker needs, not the runs themselves."""
    runs = []
    for run_id in reversed(batch.store.run_ids()):
        entry = {"id": run_id, "run_dir": str(batch.store.run_dir(run_id))}
        try:
            run = batch.store.load(run_id)
        except (batch.store.RunNotFound, ValueError, TypeError) as err:
            # A state file that vanished, no longer parses, or no longer fits the Run shape is still a
            # run directory; say so rather than dropping it from the list.
            runs.append({**entry, "error": str(err) or type(err).__name__})
            continue
        runs.append({**entry, "started_at": run.started_at, "status": run.status.value,
                     "active": cli.pr_batch_common.is_active(run_id),
                     "items": len(run.items), "repos": sorted({i.repo for i in run.items})})
    return {"schema_version": batch.report.SCHEMA_VERSION, "runs": runs}


def cmd_status(args) -> int:
    """`status`: the run report, or the raw state with `--full`."""
    if args.list:
        if args.run_id or args.full or args.offline:
            return cli.pr_batch_common.fail("--list takes no run id, no --full and no --offline")
        core.report.emit_json(run_list())
        return EXIT_OK
    if args.stages and not args.full:
        return cli.pr_batch_common.fail("--stages adds to --full; the report already carries stages")
    run_id = cli.pr_batch_common.resolve_run_id(args.run_id)
    if not run_id:
        return cli.pr_batch_common.fail("no batch runs yet")
    try:
        run = batch.store.load(run_id)
    except batch.store.RunNotFound:
        return cli.pr_batch_common.fail(f"no run {run_id}")
    active = cli.pr_batch_common.is_active(run_id)
    states = _queue_states(run)
    live = batch.live_status.current(run, states)
    if args.full:
        doc = {"schema_version": run.schema_version, "active": active,
               # Where the run's state.json and logs live, so a
               # consumer can watch it without deriving the path.
               # Optional, so the schema does not bump.
               "run_dir": str(batch.store.run_dir(run.id)),
               "run": core.serde.to_dict(run),
               # What the queue says each item and step is doing, by
               # item key; `run` stays as recorded. Optional, so the
               # schema does not bump.
               "live": {key: item.to_dict() for key, item in live.items()}}
        if args.stages:
            # Opt-in: it parses the trail, which a poll of every run should not pay for.
            doc["stages"] = batch.report.stages_view(batch.step_stages.current(run, states))
        core.report.emit_json(doc)
        return EXIT_OK
    core.report.emit_json(report(run, active, _github(run, args.offline),
                                 stages=batch.step_stages.current(run, states), live=live))
    return EXIT_OK


def _queue_states(run: Run) -> dict:
    """Each indexed job's queue state, read once for everything `status` derives from it."""
    entries = [job.entry_id for item in run.items for job in item.jobs]
    return batch.queue_entries.QueueEntries().states(entries) if entries else {}


def _github(run: Run, offline: bool) -> dict:
    """The report's `github` section: GitHub's open PRs for *run*'s repos, unless *offline*."""
    return batch.live.skipped() if offline else batch.live.view(run, cwd=os.getcwd())


def cmd_plan(args) -> int:
    # A standalone plan is a read: no namespace, nothing to drop. `run --plan`
    # from a saved file reads mergeStateStatus instead of namespaced refs.
    steps = frozenset(args.needs) if args.needs else None
    core.report.emit_json(core.serde.to_dict(batch.plan.build_plan(args.checkout, steps)))
    return EXIT_OK


def write_report(run: Run, *, offline: bool) -> tuple[Path | None, dict]:
    """Write `report.json` and `report.md` under the run dir; return the path and document.

    Offline skips GitHub and `peek_tree`; the tree is read from local objects.
    A missing worktree is never probed. An active run returns the document
    without writing files, so a live job is not racing a report rewrite.
    """
    github = _github(run, offline)
    reader = batch.publish.local_tree if offline else batch.publish.peek_tree
    live = batch.live_status.current(run, _queue_states(run))
    entries = batch.session_report.sessions(run, tree=lambda item: _tree(item, reader), live=live)
    active = cli.pr_batch_common.is_active(run.id)
    doc = report(run, active, github, sessions=[e.to_dict() for e in entries], live=live)
    if active:
        return None, doc
    directory = batch.store.run_dir(run.id)
    directory.mkdir(parents=True, exist_ok=True)
    core.serde.write_json(directory / "report.json", doc)
    markdown = batch.report_md.render_markdown(doc)
    dest = directory / "report.md"
    fd, tmp = tempfile.mkstemp(dir=directory, prefix="report.md.", suffix=".tmp")
    try:
        try:
            handle = os.fdopen(fd, "w")
        except BaseException:
            os.close(fd)
            raise
        with handle:
            handle.write(markdown)
        core.serde.replace_file(Path(tmp), dest)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return dest, doc


def cmd_report(args) -> int:
    """`report`: write the files, then print stdout lines, JSON, or markdown."""
    run_id = cli.pr_batch_common.resolve_run_id(args.run_id)
    if not run_id:
        return cli.pr_batch_common.fail("no batch runs yet")
    try:
        run = batch.store.load(run_id)
    except batch.store.RunNotFound:
        return cli.pr_batch_common.fail(f"no run {run_id}")
    path, doc = write_report(run, offline=args.offline)
    if args.format == "json":
        core.report.emit_json(doc)
        return EXIT_OK
    if args.format == "md":
        print(batch.report_md.render_markdown(doc), end="")
        return EXIT_OK
    lines = batch.report_md.stdout_lines(doc)
    if lines:
        print(lines)
    if path is not None:
        print(f"report: {path}")
    return EXIT_OK


def _tree(item: Item, reader):
    """*reader* only when the worktree is a directory; never a relative probe."""
    wt = item.worktree
    if not (wt and Path(wt).is_dir()):
        return None
    return reader(item)
