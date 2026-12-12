"""`pr batch` — rebase, CI and comments across my open PRs.

    pr batch plan   --checkout DIR …           which PRs need which steps (JSON)
    pr batch run    --checkout DIR … [opts]    start a run; NDJSON events on stdout
    pr batch watch  --once [--checkout DIR]    one poll; submit ready, page new holds
    pr batch cancel [RUN_ID] [--kill]          stop the run; a recorded cancel is final
    pr batch status [RUN_ID] [--full [--stages]] [--offline]   the run report (JSON)
    pr batch report [RUN_ID] [--offline] [--format json|md]         per-PR session commands

Omitting RUN_ID on cancel picks this checkout's newest unfinished covering run, else its newest covering, and refuses when none covers this repo or more than one unfinished run does. status/report fall back to the newest run on the machine and say so on stderr.

`run` submits ready jobs and returns: 0 when every still-needed step was submitted or already succeeded, 1 when something needed remains unsubmitted (`submit_ready`). AI is opt-in (`--with-ai`). Review is not in the thin orchestrator yet. Every step runs drafted. Nothing is pushed unless `--auto-publish ff`. --no-verify skips the pre-push hook on those publishes. `--continue ID` submits ready jobs on an existing run.

cancel stops the run's queue jobs; a recorded cancel is final.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import batch.events
import batch.inbox
import batch.plan
import batch.report
import batch.scheduler
import batch.store
import config.workbench_config
import cli.contract_notes
import core.command_contract
import core.log
import core.serde
import review.focus
from batch.model import STEP_ORDER, RebaseWhen, Run, Step, StepStatus
from batch.requests import Outcome
from core.exit_codes import ExitCode
from core.trail import TRAIL_ROOT_ENV, Trail

EXIT_OK = batch.report.EXIT_OK

CONTRACT = core.command_contract.CommandContract(
    summary="Rebase, CI, comments and (opt-in) self-review across my open PRs. "
            "A default run never opens a decision.",
    groups=(
        core.command_contract.FlagGroup(
            "plan", ("plan --checkout", "plan --needs")),
        core.command_contract.FlagGroup(
            "run scope", ("run --checkout", "run --plan", "run --continue",
                           "run --prs", "run --select", "run --rebase")),
        core.command_contract.FlagGroup(
            "run steps", ("run --steps", "run --with-ai",
                           "run --focus", "run --focus-file")),
        core.command_contract.FlagGroup(
            "run publishing", ("run --auto-publish", "run --no-verify")),
        core.command_contract.FlagGroup(
            "run output", ("run --verbose",)),
        core.command_contract.FlagGroup(
            "cancel", ("cancel run_id", "cancel --kill")),
        core.command_contract.FlagGroup(
            "status/report", ("status run_id", "status --full", "status --stages", "status --list",
                               "status --offline", "report run_id",
                               "report --format", "report --offline")),
        core.command_contract.FlagGroup(
            "watch", ("watch --once", "watch --install", "watch --uninstall",
                       "watch --checkout")),
    ),
    remote_effects=(
        core.command_contract.RemoteEffect(
            "",
            "nothing",
            "nowhere",
            "every step runs drafted — nothing is pushed or posted",
            "n/a"),
        core.command_contract.RemoteEffect(
            "run --auto-publish",
            "a clean fast-forward of refs/heads/<branch> when an item closes "
            "with no findings",
            "origin",
            "pr push --expect <remote_sha> "
            "(docs/ai-automation.md#pr-push-contract). Never a force push, "
            "never a closeout.",
            "a refused push leaves the item unpushed; the run continues"),
        core.command_contract.RemoteEffect(
            "watch --once",
            "a clean fast-forward of refs/heads/<branch> when an item closes "
            "with no findings",
            "origin",
            "pr push --expect <remote_sha> "
            "(docs/ai-automation.md#pr-push-contract). Never a force push, "
            "never a closeout.",
            "a refused push leaves the item unpushed; the run continues"),
        core.command_contract.RemoteEffect(
            "run --no-verify",
            "nothing extra: changes how those publish pushes run",
            "origin",
            "skips the pre-push hook on every publish push; persisted so "
            "--continue honours it",
            "as for the push"),
    ),
    exits=(
        core.command_contract.ExitOutcome(
            ExitCode.OK, "the run is done or cancelled"),
        core.command_contract.ExitOutcome(
            ExitCode.FAILURE, "it stopped without settling",
            (core.command_contract.NextStep("", ("pr batch run --continue ID",)),)),
        core.command_contract.ExitOutcome(
            ExitCode.USAGE,
            "bad flags, missing --checkout/--plan, or an unknown subcommand"),
    ),
    examples=(
        core.command_contract.Example(
            "pr batch run --checkout DIR",
            "rebase, ci, comments; drafted; no AI, no review"),
        core.command_contract.Example(
            "pr batch run --checkout DIR --auto-publish ff",
            "the same, fast-forwarding a clean close"),
        core.command_contract.Example(
            "pr batch run --continue ID", "submit ready jobs on an existing run"),
    ),
    notes=(
        cli.contract_notes.PUSH_WAIT,
        "Batch declares NO_LOCK; 75 is not an exit. LockBusy on an item is "
        "exit 1 (fail), not TEMPFAIL. A default run never opens a decision.",
    ),
)


def _steps(text: str) -> list[Step]:
    try:
        return [Step(s.strip()) for s in text.split(",") if s.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


@dataclass(frozen=True)
class Selection:
    key: str
    steps: list[Step]


def _selection(text: str) -> Selection:
    key, _, steps = text.partition("=")
    if not key or not steps:
        raise argparse.ArgumentTypeError(f"--select wants KEY=STEPS, got {text!r}")
    return Selection(key, _steps(steps))


_DEFAULT_STEPS = [Step.REBASE, Step.CI, Step.COMMENTS]

_RUN_EPILOG = """\
recipes:
  pr batch run --checkout DIR                     rebase, ci, comments; no AI
  pr batch run --checkout DIR --with-ai=rebase,ci,comments
  pr batch run --checkout DIR --steps rebase,ci   rebase and CI where needed
  pr batch run --checkout DIR --rebase behind     also rebase PRs that are only behind
  pr batch run --continue ID                      submit ready jobs on an existing run

The rebase step takes only PRs whose merge with their base conflicts, checked
locally with `git merge-tree`; --rebase behind takes every PR behind its base.

`run` plans for itself — no `pr batch plan` first. It submits ready jobs and
returns; NDJSON events stream on stdout. Step output stays in the run's logs/
(--verbose streams it as step_log too).

A default run never waits on a decision: it exits 0 when every still-needed
step was submitted or already succeeded, 1 when something needed remains
unsubmitted; `pr batch report` prints what needs a person.
--auto-publish ff pushes a clean fast-forward (`pr push --expect`) when an
item closes with no findings; never a force push, closeout post or issue filing.
"""

_DEFAULT_RUN = (
    "this repo's newest unfinished covering run, else its newest covering, else the latest"
)
_DEFAULT_RUN_COVERING = (
    "this repo's newest unfinished covering run, else its newest covering"
)
_DEFAULT_RUN_REFUSES = (
    f"{_DEFAULT_RUN_COVERING}; refused when several unfinished runs cover this repo"
)


def build_parser() -> argparse.ArgumentParser:
    import cli.pr_batch_views
    parser = argparse.ArgumentParser(
        prog="pr batch",
        description=__doc__.split("\n")[0],
        epilog="\n".join(__doc__.split("\n")[1:]).strip(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("plan", help="Show which PRs need which steps")
    p.add_argument("--checkout", action="append", required=True, metavar="DIR",
                   help="A checkout whose open PRs to plan for; repeatable")
    p.add_argument("--needs", type=_steps, default=None, metavar="STEPS",
                   help=f"Judge only these steps' needs, any of {','.join(STEP_ORDER)}; "
                        "without rebase no branch is read or fetched (default: every step)")

    r = sub.add_parser("run", help="Start a run", epilog=_RUN_EPILOG,
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    src = r.add_mutually_exclusive_group(required=True)
    src.add_argument("--checkout", action="append", metavar="DIR",
                     help="A checkout whose open PRs to run on; repeatable")
    src.add_argument("--plan", metavar="FILE", help="A saved `pr batch plan` document")
    src.add_argument("--continue", dest="continue_id", metavar="ID",
                     help="Submit ready jobs on an existing run; do not mint a new id")
    r.add_argument("--steps", type=_steps, default=list(_DEFAULT_STEPS), metavar="STEPS",
                   help=f"Comma-separated steps, any of {','.join(STEP_ORDER)} "
                        f"(default: {','.join(s.value for s in _DEFAULT_STEPS)}; "
                        "review is not in the thin orchestrator yet). "
                        "Each runs only on PRs the plan marks as needing it")
    r.add_argument("--with-ai", type=_steps, default=[], metavar="STEPS",
                   help="Run these steps with today's AI argv; any of rebase,ci,comments")
    r.add_argument("--with-review", action="store_true", help=argparse.SUPPRESS)
    r.add_argument("--pool", type=int, default=None, help=argparse.SUPPRESS)
    r.add_argument("--auto-publish", choices=["ff"], default=None,
                   help="Push a clean fast-forward (`pr push --expect`) when an item closes "
                        "with no findings; never a force push, closeout post or issue filing")
    r.add_argument("--rebase", choices=[w.value for w in RebaseWhen],
                   default=RebaseWhen.CONFLICTS.value,
                   help="Which PRs the rebase step takes: only those that conflict with "
                        "their base (default), or every PR behind it")
    r.add_argument("--prs", default="", help="Comma-separated repo#number keys to include")
    r.add_argument("--select", type=_selection, action="append", default=[],
                   metavar="KEY=STEPS", help="Run exactly these steps for one PR")
    r.add_argument("--no-verify", action="store_true",
                   help="Skip the pre-push hook on every publish push (CI still runs the "
                        "gates). Persisted on the run so --continue honors it")
    review.focus.add_focus_args(r)
    r.add_argument("--verbose", action="store_true",
                   help="Also stream each step's stderr as step_log events "
                        "(it is always in the run's logs/)")

    c = sub.add_parser("cancel", help="Stop the run; a recorded cancel is final")
    c.add_argument("run_id", nargs="?", help=f"Run to cancel (default: {_DEFAULT_RUN_REFUSES})")
    c.add_argument("--kill", action="store_true", help="Also terminate running steps")

    s = sub.add_parser("status", help="Print a run's report: what needs action, and why (JSON)")
    s.add_argument("run_id", nargs="?", help=f"Run to show (default: {_DEFAULT_RUN})")
    s.add_argument("--full", action="store_true",
                   help="Print the raw run state, with the queue's reading as `live`, instead of the report")
    s.add_argument("--stages", action="store_true",
                   help="With --full, add the stage each running step is in as `stages` "
                        "(reads the trail, so it is opt-in)")
    s.add_argument("--list", action="store_true",
                   help="List this machine's runs, newest first, instead of one run's report")
    cli.pr_batch_views.offline(s)

    p = sub.add_parser("report", help="Print per-PR session commands for a run")
    p.add_argument("run_id", nargs="?", help=f"Run to show (default: {_DEFAULT_RUN})")
    p.add_argument("--format", choices=("json", "md"), default="",
                   help="Print JSON or markdown (default: one line per PR, then the report path)")
    cli.pr_batch_views.offline(p)

    w = sub.add_parser("watch", help="Poll open PRs; submit ready steps and page new holds")
    mode = w.add_mutually_exclusive_group(required=True)
    mode.add_argument("--once", action="store_true",
                      help="One tick: submit ready needs, page new holds, then exit")
    mode.add_argument("--install", action="store_true",
                      help="Install the machine timer (launchd or systemd)")
    mode.add_argument("--uninstall", action="store_true",
                      help="Remove the machine timer")
    w.add_argument("--checkout", action="append", default=[], metavar="DIR",
                   help="A checkout whose open PRs to watch; repeatable. "
                        "Else batch.watch_checkouts")
    return parser


def _cfg(dirs: list[str]):
    return config.workbench_config.load_config_or_default(dirs[0] if dirs else None).batch


def _plan(args) -> batch.plan.Plan:
    if args.plan:
        return core.serde.from_dict(batch.plan.Plan, json.loads(Path(args.plan).read_text()))
    # Named PRs are read by number: a search would read every open PR only for
    # _start_run to keep these.
    keys = [k for k in args.prs.split(",") if k]
    return batch.plan.build_run_plan(args.checkout, keys or None)


class _Reporter:
    """Where a `run` session's drains report: NDJSON events, and a failure count.

    Called with `(run, outcome)` for every request the session applies, so it
    emits at once with no buffering. `counting` is off while the scheduler
    loop runs: a request the loop applies is reported as an event, as it
    always was, but only the entry drain, `finish`, and this process's
    hand-off decide the exit code — hand-off drains count because this
    process applied them.
    """

    def __init__(self) -> None:
        self.failed = 0
        self.counting = True

    def __call__(self, run: Run, outcome: Outcome) -> None:
        if self.counting and not outcome.ok:
            self.failed += 1
            print(f"pr batch: {outcome.error}", file=sys.stderr)
        batch.scheduler.emit_outcome(run, outcome, emit=batch.events.emit)


def _driver_inbox(bin_dir: Path, reporter: _Reporter) -> batch.inbox.Inbox:
    """The inbox a `run` session drains with: outcomes to *reporter*."""
    return batch.inbox.Inbox(batch.inbox.ApplyContext(report=reporter))


@dataclass(frozen=True)
class _Started:
    """A run that has been planned, opened and first committed, ready to submit."""

    session: batch.store.Session
    trail: Trail


def _check_run_args(parser: argparse.ArgumentParser, args) -> None:
    if Step.REVIEW in (args.with_ai or []):
        parser.error("review needs --with-review, not --with-ai")
    selected_review = any(Step.REVIEW in s.steps for s in args.select)
    if args.with_review or Step.REVIEW in args.steps or selected_review:
        parser.error("review is not in the thin orchestrator yet")


def _warn_focus_without_review(run: Run) -> None:
    """Warn when --focus was given but some items have no review step planned."""
    keys = [i.key for i in run.items if not any(
        s.step is Step.REVIEW and s.status is not StepStatus.SKIPPED for s in i.steps)]
    if not keys:
        return
    core.log.warn(
        "--focus applies only to review steps; these items have no review step: "
        + ", ".join(keys))


def _checkouts(checkout: list[str] | None, rows: list[batch.plan.PlanRow],
               ref_dirs: list[str]) -> list[str]:
    """The absolute checkouts a run is recorded over: `--checkout` wins, else the
    surviving rows' repos, else the plan's own repo dirs when every row was filtered out."""
    if checkout:
        return sorted({os.path.abspath(d) for d in checkout})
    return (sorted({r.repo_dir for r in rows})
            or sorted({os.path.abspath(d) for d in ref_dirs}))


def ceiling(requested: int | None, cfg: config.workbench_config.BatchConfig) -> int:
    """The run's --pool width: at least 1, at most cfg.pool_max."""
    return max(1, min(requested if requested is not None else cfg.pool_max, cfg.pool_max))


def _start_run(held: contextlib.ExitStack, args, plan, inbox: batch.inbox.Inbox, *, focus) -> _Started:
    """Mint the run from *plan*, open it with `batch.store.create` on *held*, commit.

    The run reaches disk only at that first commit. If the start is refused or
    fails before then, `create` leaves no directory behind. Any failure before
    the commit drops the plan's refs, since nothing else would record them to
    drop later. Item targets are not held: submit_ready returns without waiting,
    so a later `pr update` in the worktree must not be refused.
    """
    try:
        keys = {k for k in args.prs.split(",") if k}
        rows = [r for r in plan.rows if not keys or r.key in keys]
        selected = {s.key: s.steps for s in args.select} if args.select else None
        dirs = sorted({r.repo_dir for r in rows}) or (args.checkout or [])
        checkouts = _checkouts(args.checkout, rows, plan.ref_dirs)
        cfg = _cfg(dirs)
        run = batch.scheduler.new_run(rows, steps=args.steps, selected=selected,
                                      pool=ceiling(args.pool, cfg),
                                      now=datetime.now(timezone.utc),
                                      ref_namespace=plan.ref_namespace, ref_dirs=plan.ref_dirs,
                                      no_verify=args.no_verify, focus=focus,
                                      with_ai=args.with_ai,
                                      auto_publish_ff=args.auto_publish == "ff",
                                      rebase_when=RebaseWhen(args.rebase),
                                      checkouts=checkouts)
        if focus:
            _warn_focus_without_review(run)
        session = held.enter_context(batch.store.create(run, inbox=inbox,
                                                        command=f"pr batch run {run.id}"))
        trail = Trail.start(script="pr-batch", context={"run": run.id}, record=True)
        run.trail_root = os.environ.get(TRAIL_ROOT_ENV, "")
        session.commit()
    except BaseException:
        batch.plan.drop_refs(plan.ref_dirs, plan.ref_namespace)
        raise
    # The committed run owns the namespace now; the plan's claim only covered
    # the window before it existed, and one owner is what gc reads.
    batch.plan.remove_claim(plan.ref_namespace)
    return _Started(session, trail)


def _emit_started(run: Run) -> None:
    batch.events.emit("run_started", run=run.id, pool=run.pool, trail_root=run.trail_root,
                      steps=[s.value for s in run.steps],
                      auto_publish="ff" if run.auto_publish_ff else None,
                      with_ai=None if run.with_ai is None else [s.value for s in run.with_ai],
                      rebase=run.rebase_when.value)
    for item in run.items:
        batch.events.emit("item_queued", run=run.id, item=item.key,
                          steps=[s.step.value for s in item.steps])


def _cmd_run(args, bin_dir: Path) -> int:
    import cli.pr_batch_common
    if args.continue_id:
        return cli.pr_batch_common.continue_run(args.continue_id, str(bin_dir / "pr"))
    try:
        focus = review.focus.operator_texts(args)
        review.focus.operator_areas(focus)
    except review.focus.FocusInputError as exc:
        return cli.pr_batch_common.fail(str(exc))
    plan = _plan(args)
    reporter = _Reporter()
    # The run lock is held only while writing the index and submitting; it is
    # released before return so a later `pr update` in the worktree is not refused.
    with contextlib.ExitStack() as held:
        started = _start_run(held, args, plan, _driver_inbox(bin_dir, reporter), focus=focus)
        _emit_started(started.session.run)
        try:
            code = cli.pr_batch_common.submit_jobs(started.session.run, str(bin_dir / "pr"))
            started.session.commit()
        finally:
            started.trail.finish()
    return 0 if code == 0 else 1


def cmd_batch(argv: list[str], ctx, *, bin_dir: Path, schema_version: str | None = None,
              **_kw) -> int:
    import cli.pr_batch_common
    import cli.pr_batch_requests
    import cli.pr_batch_views
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            return cli.pr_batch_views.cmd_plan(args)
        if args.command == "run":
            _check_run_args(parser, args)
            return _cmd_run(args, bin_dir)
        if args.command == "watch":
            import cli.pr_batch_watch
            return cli.pr_batch_watch.cmd_watch(args, bin_dir)
        if args.command == "cancel":
            return cli.pr_batch_requests.cmd_cancel(args, bin_dir)
        if args.command == "report":
            return cli.pr_batch_views.cmd_report(args)
        # status
        return cli.pr_batch_views.cmd_status(args)
    except batch.plan.PlanError as exc:
        return cli.pr_batch_common.fail(str(exc))
