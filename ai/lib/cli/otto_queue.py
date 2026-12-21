"""`otto-queue`: run a command through this machine's queue, see what it holds, wait for or cancel an entry.

The library is `otto_queue`; this module is the parser, the output and the exit
codes. Flags, exit codes and examples are `CONTRACT` below. Admission is
`otto_queue.admission.QueuePolicy` under the machine-wide config (`batch.*`), never a
repo's, because the budget belongs to the machine. Jobs are admitted against
`workbench.slice`'s cgroup chain, or the worker's own chain when no slice is
usable; tickets against their caller's. `worker` and `job-exec` are run by the
supervisor and the worker, not by hand.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import functools
import json
import os
import shlex
import sys
import time
from pathlib import Path

import config.workbench_config
import core.cli_reference
import core.command_contract
import core.log
import core.serde
import otto_queue.admission
import otto_queue.guard
import otto_queue.hogs
import otto_queue.holders
import otto_queue.job
import otto_queue.lease
import otto_queue.ledger
import otto_queue.stuck
import otto_queue.submit
import otto_queue.supervisor
import otto_queue.ticket
import otto_queue.waiter
import otto_queue.worker
from core.exit_codes import ExitCode
from otto_queue.model import (
    PRIORITY_HIGH, PRIORITY_NORMAL, PRIORITY_VALUES,
    Entry, EntryClass, EntryState, Priority,
)
from otto_queue.ticket import CancelOutcome

CONTRACT = core.command_contract.CommandContract(
    summary="Run background work through this machine's queue, so it waits for "
            "room instead of overloading the host.",
    groups=(
        core.command_contract.FlagGroup(
            "run", ("--ticket", "--class", "--priority", "--label", "--key", "--force", "--no-reuse", "--wait", "argv")),
        core.command_contract.FlagGroup(
            "submit", ("--run-here", "--queue-only", "--follow", "--env")),
        core.command_contract.FlagGroup("worker", ("--idle",)),
        core.command_contract.FlagGroup("status", ("--json", "--slots")),
        core.command_contract.FlagGroup("cancel", ("id", "--stuck")),
    ),
    exits=(
        core.command_contract.ExitOutcome(
            ExitCode.OK,
            "status listed the ledger; cancel stopped a waiting or running entry; "
            "run's command succeeded; submit queued or joined the job (its id on stdout), "
            "or with --run-here ran it here and it succeeded, or with --follow the job ended 0; "
            "wait's entry ended 0"),
        core.command_contract.ExitOutcome(
            ExitCode.FAILURE,
            "cancel named no live entry (unknown id, or already finished); wait named "
            "no entry, or the entry ended without a status; a ticket ended stuck behind "
            "an unclaimed job; the ledger could not be opened",
            (core.command_contract.NextStep(
                "", ("otto-queue status", "cancel a live id from that list")),)),
        core.command_contract.ExitOutcome(
            ExitCode.USAGE,
            "no subcommand, run without --ticket, or run with no command after --"),
        core.command_contract.ExitOutcome(
            ExitCode.UNAVAILABLE,
            "submit --queue-only: no worker could take the job, so it was withdrawn "
            "and nothing ran; or the ledger could not be opened, so nothing was queued",
            (core.command_contract.NextStep(
                "", ("run the command yourself", "or retry once a worker is up")),)),
        core.command_contract.ExitOutcome(
            ExitCode.TEMPFAIL,
            "no slot before --wait, or another process holds the ledger; retry; wait, and submit "
            "--follow: the entry did not end before --wait and stays queued, so run "
            "`otto-queue wait ID` again",
            (core.command_contract.NextStep(
                "", ("otto-queue status", "retry once a slot or the ledger is free")),)),
        core.command_contract.ExitOutcome(
            ExitCode.CANCELLED,
            "the entry was cancelled before it ran, or Ctrl-C interrupted the CLI (a "
            "waited-on entry is left as it was)"),
    ),
    examples=(
        core.command_contract.Example(
            "otto-queue run --ticket --class light -- pytest tests/foo_test.py",
            "wait for a light slot, then run pytest here"),
        core.command_contract.Example(
            "otto-queue run --ticket --label nightly-build -- make",
            "show a label instead of the command in status"),
        core.command_contract.Example(
            "otto-queue run --ticket --key review:main -- pr review --self",
            "join a live review with that key, or reuse a done one's status"),
        core.command_contract.Example(
            "otto-queue submit --key nightly -- pr gc",
            "queue pr gc and print its entry id; never runs it here"),
        core.command_contract.Example(
            "otto-queue submit --run-here --key nightly -- pr gc",
            "the same, but run it here when no worker can start"),
        core.command_contract.Example(
            "otto-queue submit --follow -- make build",
            "queue make build, print its id, wait for it and exit with its status"),
        core.command_contract.Example(
            "otto-queue wait 12",
            "wait for entry 12 and exit with its status; runs it here when no worker is alive"),
        core.command_contract.Example(
            "otto-queue status", "list live entries and recent finished ones"),
        core.command_contract.Example(
            "otto-queue status --json", "the same, one JSON object per entry"),
        core.command_contract.Example(
            "otto-queue status --json --slots",
            "the same, with a leading line of slot counts, the host verdict, and the 24 h failure count"),
        core.command_contract.Example(
            "otto-queue cancel 12", "stop waiting entry 12, or SIGTERM a running one"),
        core.command_contract.Example(
            "otto-queue cancel --stuck",
            "SIGTERM every running entry with no CPU or child progress for queue.stuck_holder_minutes"),
    ),
    notes=(
        "run, submit --run-here when it ran the job here, submit --follow, and wait also exit with COMMAND's own status.",
        "submit --env NAME limits the job's environment to the named variables (plus the queue's own); "
        "without it the job inherits the worker's.",
        "A waiting entry names the entries holding its class's slots and how long each has held one. "
        "A holder whose process tree used no CPU and started or ended no process for "
        "`queue.stuck_holder_minutes` (default 30) is called out by waiters and `status`, counted from "
        "the first time one of them saw it; `cancel --stuck` stops those, and nothing cancels one unasked.",
        "--key is idempotent: a live match is joined, a done match returns its "
        "status, --force runs regardless.",
        "Admission is machine-wide `otto_queue.admission.QueuePolicy` (`batch.*` in "
        "the workbench config), never a repo's.",
        "The ledger is queue/queue.db under WORKBENCH_STATE_DIR "
        "(default ~/.local/state/workbench).",
    ),
    reference="docs/ai-automation.md#otto-queue-contract",
    # MCP's flag-only mapping cannot express remainder argv or a required
    # positional, and worker is a long-running supervisor process:
    #   run, submit — nargs=REMAINDER after -- (`--argv` is not a flag)
    #   cancel, wait — required positional id (`--id` is unrecognized)
    #   worker — started by the supervisor, not a request/response call
    mcp_exclude=("run", "submit", "worker", "cancel", "wait"),
)


def _seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a number of seconds: {value!r}") from exc
    if seconds < 0:
        raise argparse.ArgumentTypeError("cannot be negative")
    return seconds


def _add_entry_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--class", dest="entry_class", choices=[c.value for c in EntryClass],
                        default=EntryClass.HEAVY.value,
                        help="heavy: counted and memory-checked (default); "
                             "agent: counted only, bounds LLM loops; "
                             "light: counted only, short reads")
    parser.add_argument(
        "--priority", choices=[p.value for p in Priority], default=None,
        help="Priority within the class: high (auto-selected for hook-on git "
             "commit), normal (default), or low (background maintenance); "
             "older entries age up so lower-priority work never starves",
    )
    parser.add_argument("--label",
                        help="What `status` and the Herdr queue view show for this entry")
    parser.add_argument("--key", help="Join a live entry with this key, or return a done one's status")
    parser.add_argument("--force", action="store_true", help="Run even when --key matches an entry")
    parser.add_argument("--no-reuse", dest="reuse", action="store_false",
                        help="With --key, run again when only a finished entry matches; a live one is still joined")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="otto-queue")
    sub = parser.add_subparsers(dest="command")
    run = sub.add_parser("run", help="Run a command once the queue admits it")
    run.add_argument("--ticket", action="store_true", required=True,
                     help="Run the command in this process and terminal once admitted")
    _add_entry_flags(run)
    run.add_argument("--wait", type=_seconds, default=otto_queue.ticket.DEFAULT_WAIT_S,
                     help="Seconds to wait for a slot before exiting 75 (default: %(default)g)")
    run.add_argument("argv", nargs=argparse.REMAINDER, help="-- and the command to run")
    submit = sub.add_parser("submit", help="Queue a command durably and print its entry id (not when it runs here: stdout is the job's); `otto-queue wait ID` waits for it")
    _add_entry_flags(submit)
    modes = submit.add_mutually_exclusive_group()
    modes.add_argument("--run-here", dest="mode", action="store_const", const=otto_queue.submit.SubmitMode.RUN_HERE.value,
                       help="When no worker can start, run the job in this process (unattended callers such as scheduled maintenance)")
    modes.add_argument("--queue-only", dest="mode", action="store_const", const=otto_queue.submit.SubmitMode.QUEUE_ONLY.value,
                       help="When no worker can start, withdraw the job and exit 69 instead of running it here")
    submit.set_defaults(mode=otto_queue.submit.SubmitMode.ADD.value)
    submit.add_argument("--follow", action="store_true",
                        help="After queueing, wait for the job and exit with its status (as `otto-queue wait ID`)")
    submit.add_argument("--wait", type=_seconds, default=otto_queue.ticket.DEFAULT_WAIT_S,
                        help="With --follow, seconds to wait before exiting 75 and leaving the job queued "
                             "(default: %(default)g)")
    submit.add_argument("--env", dest="env_allow", action="append", default=[], metavar="NAME",
                        help="Pass only this environment variable to the job (repeatable); "
                             "without it the job inherits the worker's environment")
    submit.add_argument("argv", nargs=argparse.REMAINDER, help="-- and the command to run")
    worker = sub.add_parser("worker", help="Run queued jobs until idle; started by the supervisor")
    worker.add_argument("--idle", type=_seconds, default=otto_queue.worker.IDLE_S,
                        help="Seconds with no job before exiting (default: %(default)g)")
    worker.add_argument("--slice", default=otto_queue.supervisor.SLICE, help=argparse.SUPPRESS)
    status = sub.add_parser("status", help="List live entries and the most recent finished ones")
    status.add_argument("--json", action="store_true", help="One JSON object per entry")
    status.add_argument("--slots", action="store_true",
                        help="With --json, a leading line of slot counts, the host verdict, and the 24 h failure count")
    cancel = sub.add_parser("cancel", help="Cancel a waiting or running entry")
    cancel.add_argument("id", type=int, nargs="?", help="The entry's id, from status")
    cancel.add_argument("--stuck", action="store_true",
                        help="Instead of an id: cancel every running entry that has made no CPU or child "
                             "progress for queue.stuck_holder_minutes")
    wait = sub.add_parser("wait", help="Wait for an entry to end and exit with its status")
    wait.add_argument("id", type=int, help="The entry's id, as `submit` printed it")
    wait.add_argument("--wait", type=_seconds, default=otto_queue.ticket.DEFAULT_WAIT_S,
                      help="Seconds to wait before exiting 75 and leaving the entry queued (default: %(default)g)")
    core.command_contract.attach_help(parser, CONTRACT)
    # Subcommand flags live on the subparsers; regrouping would leave empty
    # titled sections on the top-level help.
    parser._action_groups[:] = [g for g in parser._action_groups if g._group_actions]
    return parser


def reference_shape() -> core.cli_reference.CLIShape:
    """Everything otto-queue accepts, with CONTRACT on the CLI as a whole."""
    shape = core.cli_reference.shape_of(build_parser(), "otto-queue")
    return core.cli_reference.CLIShape(
        prog=shape.prog, globals=shape.globals, commands=shape.commands,
        contract=CONTRACT,
    )


def _tracked_heavy() -> otto_queue.hogs.TrackedHeavy:
    return otto_queue.ledger.Ledger.open().running_heavy()


def machine_policy() -> otto_queue.admission.QueuePolicy:
    cfg = config.workbench_config.load_config_or_default(None)
    return otto_queue.admission.QueuePolicy(
        cfg.batch, queue=cfg.queue,
        hogs=otto_queue.hogs.scan, tracked_heavy=_tracked_heavy)


def _command(args: argparse.Namespace, parser: argparse.ArgumentParser) -> tuple[str, ...]:
    argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
    if not argv:
        parser.error(f"{args.command} needs a command after --")
    return tuple(argv)


def _priority_for(raw: str | None, argv: tuple[str, ...]) -> int:
    if raw is not None:
        return PRIORITY_VALUES[Priority(raw)]
    if otto_queue.guard.git_hook_kind(argv) == "commit":
        return PRIORITY_HIGH
    return PRIORITY_NORMAL


def _run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    argv = _command(args, parser)
    request = otto_queue.ticket.TicketRequest(
        argv=argv, cwd=os.getcwd(), entry_class=EntryClass(args.entry_class),
        idem_key=args.key, force=args.force, reuse=args.reuse, wait_s=args.wait,
        label=args.label, priority=_priority_for(args.priority, argv))
    return otto_queue.ticket.run_ticket(request, machine_policy()).exit_status


def _submit(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    argv = _command(args, parser)
    request = otto_queue.submit.SubmitRequest(
        argv=argv, cwd=os.getcwd(), entry_class=EntryClass(args.entry_class),
        idem_key=args.key, force=args.force, reuse=args.reuse, mode=otto_queue.submit.SubmitMode(args.mode),
        label=args.label, env_allow=tuple(args.env_allow),
        priority=_priority_for(args.priority, argv))
    result = otto_queue.submit.submit(request, machine_policy())
    if result.entry_id is not None and result.outcome in (
            otto_queue.submit.SubmitOutcome.QUEUED, otto_queue.submit.SubmitOutcome.JOINED):
        print(result.entry_id, flush=True)
        if args.follow:
            return otto_queue.waiter.wait_entry(result.entry_id, machine_policy(), wait_s=args.wait).exit_status
    return result.exit_status


def _shim() -> Path:
    return Path(__file__).resolve().parents[2] / "bin" / "otto-queue"


def _job_slice(name: str) -> str | None:
    """*name* when jobs can run in it here; None on macOS, or where systemd-run cannot place them.

    A None slice means jobs use the worker's own cgroup chain.
    """
    if not sys.platform.startswith("linux"):
        return None
    # Jobs run in the per-class child slices (Launcher.argv), so those must be
    # installed and usable; a stale parent alone would leave only the parent cap.
    children = {otto_queue.supervisor.slice_for_class(c, parent=name)
                for c in otto_queue.supervisor.EntryClass}
    if all(otto_queue.supervisor.scopes_usable(c) for c in sorted(children)):
        return name
    core.log.warn(f"otto-queue: systemd-run --user cannot place jobs in {name}; they run without its memory cap")
    return None


def _job_policy(slice_name: str | None) -> otto_queue.admission.QueuePolicy:
    """Admission for jobs: where their memory lands (open decision a).

    The slice's cgroup chain when jobs run in *slice_name*; the worker's own
    chain when no slice is usable and they run as its children.
    """
    cgroup = None if slice_name is None else otto_queue.admission.slice_cgroup(slice_name)
    host = functools.partial(otto_queue.admission.read_host, cgroup=cgroup)
    cfg = config.workbench_config.load_config_or_default(None)
    return otto_queue.admission.QueuePolicy(
        cfg.batch, host=host, queue=cfg.queue,
        hogs=otto_queue.hogs.scan, tracked_heavy=_tracked_heavy)


def _worker(args: argparse.Namespace) -> int:
    slice_name = _job_slice(args.slice)
    launcher = otto_queue.worker.Launcher(job_exec=(sys.executable, str(_shim()), "job-exec"),
                                          slice_name=slice_name)
    return otto_queue.worker.run_worker(_job_policy(slice_name), launcher=launcher, idle_s=args.idle)


def _age(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.0f}s"
    if seconds < 3600:
        return f"{seconds / 60:.0f}m"
    return f"{seconds / 3600:.1f}h"


def _line(entry: Entry, now: float, *, worker_alive: bool = False,
          running: int = 0, host_admits: bool = True, stuck_holder: str | None = None) -> str:
    since = entry.started_at or entry.created_at
    status = "" if entry.exit_status is None else f" exit {entry.exit_status}"
    retry = ""
    if entry.state is EntryState.QUEUED and entry.not_before is not None and entry.not_before > now:
        retry = f"  retry in {_age(entry.not_before - now)}, attempt {entry.attempts + 1}"
    stuck = otto_queue.stuck.unclaimed_job(
        ahead=entry, now=now, worker_alive=worker_alive, running=running,
        host_admits=host_admits)
    note = f"  {stuck or stuck_holder}" if stuck or stuck_holder else ""
    title = entry.label if entry.label else shlex.join(entry.argv)
    return (f"  #{entry.id:<5} {entry.kind.value:<6} {entry.entry_class.value:<5} {entry.state.value:<9} "
            f"{_age(now - since):>5}{status}{retry}{note}  {title}")


def _json_row(entry: Entry, now: float, *, worker_alive: bool, running: int,
              host_admits: bool = True, stuck_holder: str | None = None) -> dict:
    row = core.serde.to_dict(entry)
    stuck = otto_queue.stuck.unclaimed_job(
        ahead=entry, now=now, worker_alive=worker_alive, running=running,
        host_admits=host_admits)
    if stuck or stuck_holder:
        row["stuck"] = stuck or stuck_holder
    return row


SLOTS_HEADER_SCHEMA = 1
FAILED_24H_S = 24 * 3600


def _host_status(policy: otto_queue.admission.QueuePolicy) -> dict | None:
    """The host check a heavy entry uses; None when the probe cannot run."""
    try:
        verdict = policy.verdict(EntryClass.HEAVY, 0, host_room=True)
    except Exception:
        return None
    return {"admit_heavy": verdict.admit, "reason": verdict.reason or None}


def _heavy_admits(host: dict | None) -> bool:
    return True if host is None else bool(host["admit_heavy"])


def _row_admits(entry: Entry, heavy_admits: bool) -> bool:
    return heavy_admits if entry.entry_class is EntryClass.HEAVY else True


def _failed_24h(ledger: otto_queue.ledger.Ledger) -> int | None:
    try:
        return ledger.count_failed_since(time.time() - FAILED_24H_S)
    except Exception:
        return None


def _slot_header(entries: list[Entry], policy: otto_queue.admission.QueuePolicy,
                 ledger: otto_queue.ledger.Ledger) -> dict:
    running = [e for e in entries if e.state is EntryState.RUNNING]
    return {
        "slots": {
            c.value: {"running": sum(e.entry_class is c for e in running),
                      "limit": policy.limit(c)}
            for c in EntryClass
        },
        "host": _host_status(policy),
        "failed_24h": _failed_24h(ledger),
        "schema": SLOTS_HEADER_SCHEMA,
    }


def _stuck_holders(ledger: otto_queue.ledger.Ledger, policy: otto_queue.admission.QueuePolicy,
                   now: float) -> dict[int, str]:
    """Each running entry that has made no progress for the threshold, with why; recorded as a side effect."""
    found = otto_queue.holders.holders(
        ledger, None, now=now, threshold_s=otto_queue.holders.stuck_threshold_s(policy))
    return {h.entry.id: otto_queue.holders.idle_note(h) for h in found if h.stuck}


def _status(args: argparse.Namespace) -> int:
    ledger = otto_queue.ledger.Ledger.open()
    ledger.reap_orphans()
    entries = ledger.entries()
    policy = machine_policy()
    host = _host_status(policy)
    heavy_admits = _heavy_admits(host)
    now = time.time()
    worker_alive = otto_queue.lease.worker_alive(ledger.root)
    running = [e for e in entries if e.state is EntryState.RUNNING]
    running_by_class = {
        cls: sum(1 for e in running if e.entry_class is cls) for cls in EntryClass}
    stuck_holders = _stuck_holders(ledger, policy, now)
    if args.json:
        if args.slots:
            print(json.dumps(_slot_header(entries, policy, ledger)))
        for entry in entries:
            print(json.dumps(_json_row(
                entry, now, worker_alive=worker_alive,
                running=running_by_class[entry.entry_class],
                host_admits=_row_admits(entry, heavy_admits),
                stuck_holder=stuck_holders.get(entry.id))))
        return ExitCode.OK
    parts = [f"{c.value} {sum(e.entry_class is c for e in running)}/{policy.limit(c)} running"
             for c in EntryClass]
    if not heavy_admits and host and host.get("reason"):
        parts.append(f"heavy blocked: {host['reason']}")
    print(" · ".join(parts))
    for entry in entries:
        print(_line(entry, now, worker_alive=worker_alive,
                    running=running_by_class[entry.entry_class],
                    host_admits=_row_admits(entry, heavy_admits),
                    stuck_holder=stuck_holders.get(entry.id)))
    return ExitCode.OK


def _job_exec_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="otto-queue job-exec")
    parser.add_argument("id", type=int)
    parser.add_argument("--slot-fd", type=int, default=None)
    return parser


def _job_exec(args: argparse.Namespace) -> int:
    return otto_queue.job.run_job(args.id, args.slot_fd).exit_status


def _wait(args: argparse.Namespace) -> int:
    return otto_queue.waiter.wait_entry(args.id, machine_policy(), wait_s=args.wait).exit_status


def _cancel_stuck(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if args.id is not None:
        parser.error("cancel takes an id or --stuck, not both")
    ledger = otto_queue.ledger.Ledger.open()
    ledger.reap_orphans()
    found = [h for h in otto_queue.holders.holders(
        ledger, None, threshold_s=otto_queue.holders.stuck_threshold_s(machine_policy())) if h.stuck]
    if not found:
        core.log.error("otto-queue: no stuck holder (one is counted from the first time it was seen idle)")
        return ExitCode.FAILURE
    for holder in found:
        core.log.info(f"otto-queue: {otto_queue.holders.stuck_note(holder)}")
        otto_queue.ticket.cancel_entry(ledger, holder.entry.id)
        core.log.ok(f"otto-queue: cancelled entry {holder.entry.id}")
    return ExitCode.OK


def _cancel(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.stuck:
        return _cancel_stuck(parser, args)
    if args.id is None:
        parser.error("cancel needs an id or --stuck")
    result = otto_queue.ticket.cancel_entry(otto_queue.ledger.Ledger.open(), args.id)
    if result.outcome is CancelOutcome.NOT_FOUND:
        core.log.error(f"otto-queue: no entry {args.id}")
        return ExitCode.FAILURE
    if result.outcome is CancelOutcome.FINISHED:
        core.log.error(f"otto-queue: entry {args.id} already ended ({result.entry.state.value})")
        return ExitCode.FAILURE
    if result.outcome is CancelOutcome.SIGNALLED:
        core.log.ok(f"otto-queue: cancelled entry {args.id}; sent SIGTERM to pid {result.entry.pid}")
        return ExitCode.OK
    core.log.ok(f"otto-queue: cancelled entry {args.id}")
    return ExitCode.OK


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    try:
        if argv[:1] == ["job-exec"]:
            return _job_exec(_job_exec_parser().parse_args(argv[1:]))
        parser = build_parser()
        args = parser.parse_args(argv)
        if args.command is None:
            parser.print_help()
            return ExitCode.USAGE
        handlers = {
            "run": lambda: _run(args, parser),
            "submit": lambda: _submit(args, parser),
            "status": lambda: _status(args),
            "cancel": lambda: _cancel(args, parser),
            "wait": lambda: _wait(args),
            "worker": lambda: _worker(args),
        }
        return handlers[args.command]()
    except KeyboardInterrupt:
        return ExitCode.CANCELLED
    except otto_queue.ledger.LedgerBusy as exc:
        core.log.error(f"otto-queue: {exc}")
        return ExitCode.TEMPFAIL
    except otto_queue.ledger.LedgerError as exc:
        core.log.error(f"otto-queue: {exc}")
        return ExitCode.FAILURE
