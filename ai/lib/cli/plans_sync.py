"""``plans sync`` — move plans and specs to the status their pull requests settle.

```
plans sync [--repo-dir DIR | --all] [--apply] [--quiet] [--count]
```

For every live plan and spec whose status is `draft`, `approved` or `in-progress` and whose
`branch` names a real branch, asks GitHub for the pull requests on that branch (one REST call per
distinct branch) and writes only what the answer settles: `shipped` once the PR merged into the
default branch, `in-progress` while one is open, the `pr` number when none was recorded. Anything the
evidence does not settle — two PRs, a PR merged before the document existed, a PR merged into a
stacked parent, a recorded `pr` the branch does not have — is reported and left alone, and so is a
closed-unmerged branch: parking is a human call. `workspace.verdict` holds the decision table.

Without `--apply` it is a dry run: one line per document says what it would write. With `--apply`
each original is first copied under `<state>/workspace-backup/<repo>-<hash>/<UTC time>-<pid>/`, and
the file is re-read just before the replace, so an edit saved during the network call survives and a
document someone else already moved is left as they set it. A change, an ambiguity, a conflict or a
refusal is printed on stderr even under `--quiet`, which is where the maintenance log reads it.
`--count` prints `workspaces=W docs_updated=U docs_ambiguous=A docs_conflicts=C docs_failed=F` on
stdout, for the maintenance wrapper; a dry run counts what it would update.

Exit codes: 0 done, including documents reported as ambiguous, conflicting or invalid (they would
otherwise make the timer warn every cycle); 1 a lookup failed, a workspace could not be read, or a
write was refused; 2 usage error; 75 stopped early because GitHub or `gh` said the next call would
fail too (a throttle, no login, a timeout, a server error), so a later run may finish it.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import config.workbench_projects
import core.version
import workspace.listing
import workspace.sync
import workspace.update
import workspace.verdict
from core.exit_codes import ExitCode
from workspace.sync import ChangeState

SCRIPT = "plans sync"

# What is always worth a line in the maintenance log, whatever `--quiet` says.
_LOUD_STATES = frozenset({ChangeState.UPDATED, ChangeState.REFUSED, ChangeState.FAILED})
_LOUD_VERDICTS = frozenset({workspace.verdict.Verdict.AMBIGUOUS, workspace.verdict.Verdict.CONFLICT})


def build_parser() -> argparse.ArgumentParser:
    """The plans sync parser, for `main` and prose-ref validation."""
    parser = argparse.ArgumentParser(
        prog=SCRIPT,
        description="Move plans and specs to the status their GitHub pull requests settle.",
    )
    parser.add_argument("-V", "--version", action="store_true", help="print version and exit")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--repo-dir", help="a checkout of the repository (default: the current directory)")
    scope.add_argument("--all", action="store_true", help="every repository registered on this machine")
    parser.add_argument("--apply", action="store_true",
                        help="write the changes, after backing each original up (default: a dry run)")
    parser.add_argument("--quiet", action="store_true",
                        help="print only changes, ambiguities, conflicts and failures, and nothing else")
    parser.add_argument("--count", action="store_true",
                        help="print one line of counts (workspaces, docs_updated, docs_ambiguous, "
                             "docs_conflicts, docs_failed)")
    return parser


def _where(change: workspace.sync.DocChange) -> str:
    return f"{change.repo}/{change.kind.value}/{change.name}"


def _line(change: workspace.sync.DocChange) -> str:
    where = _where(change)
    if change.state in (ChangeState.UPDATED, ChangeState.WOULD_UPDATE, ChangeState.UNCHANGED) and change.edit:
        new = change.edit.status.value if change.edit.status else change.status.value
        pr = f" pr {change.edit.pr}" if change.edit.pr is not None else ""
        return f"{change.state.value:<12} {where}  {change.status.value} -> {new}{pr}  [{change.reason}]"
    label = change.verdict.value if change.verdict and change.state is ChangeState.REPORTED else change.state.value
    return f"{label:<12} {where}  [{change.reason}]"


def _is_loud(change: workspace.sync.DocChange) -> bool:
    return change.state in _LOUD_STATES or change.verdict in _LOUD_VERDICTS


def _containers(args: argparse.Namespace) -> list[Path]:
    repo_dirs = config.workbench_projects.registered() if args.all else [Path(args.repo_dir or ".")]
    return workspace.listing.containers_of(repo_dirs)


def _show(result: workspace.sync.ContainerSync, quiet: bool) -> None:
    for change in result.changes:
        if _is_loud(change):
            print(f"{SCRIPT}: {_line(change)}", file=sys.stderr)
        elif not quiet:
            print(f"{SCRIPT}: {_line(change)}")
    if result.skipped and not quiet:
        print(f"{SCRIPT}: {result.repo}: skipped, {result.skipped}")
    if result.unreadable:
        print(f"{SCRIPT}: {result.repo}: {result.unreadable} workspace file(s) could not be read", file=sys.stderr)


def _tally(change: workspace.sync.DocChange) -> str:
    """Which count a document adds to: updated, failed, ambiguous, conflicts, or none."""
    if change.state in (ChangeState.UPDATED, ChangeState.WOULD_UPDATE):
        return "updated"
    if change.state in (ChangeState.FAILED, ChangeState.REFUSED):
        return "failed"
    if change.verdict is workspace.verdict.Verdict.AMBIGUOUS:
        return "ambiguous"
    return "conflicts" if change.verdict is workspace.verdict.Verdict.CONFLICT else ""


def _counts(results: list[workspace.sync.ContainerSync]) -> Counter:
    counts: Counter = Counter()
    for result in results:
        counts["failed"] += result.unreadable
        counts.update(tally for tally in map(_tally, result.changes) if tally)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print(core.version.version_string(SCRIPT))
        return ExitCode.OK
    if args.repo_dir and not Path(args.repo_dir).is_dir():
        parser.error(f"--repo-dir {args.repo_dir}: not a directory")
    stamp = workspace.update.backup_stamp()
    results: list[workspace.sync.ContainerSync] = []
    stopped = ""
    containers = _containers(args)
    for container in containers:
        backup = workspace.update.backup_dir(container, stamp) if args.apply else None
        result = workspace.sync.sync_container(container, backup)
        results.append(result)
        _show(result, args.quiet)
        if result.stopped:
            stopped = result.stopped
            break
    counts = _counts(results)
    if stopped:
        print(f"{SCRIPT}: stopped early, {stopped}", file=sys.stderr)
    if args.count:
        print(f"workspaces={len(results)} docs_updated={counts['updated']} docs_ambiguous={counts['ambiguous']} "
              f"docs_conflicts={counts['conflicts']} docs_failed={counts['failed']}")
    elif not args.quiet:
        verb = "updated" if args.apply else "would update"
        print(f"{SCRIPT}: {counts['updated']} {verb}, {counts['ambiguous']} ambiguous, "
              f"{counts['conflicts']} conflicting, {counts['failed']} failed"
              + ("" if args.apply else "; dry run, nothing written; --apply writes it"))
    if stopped:
        return ExitCode.TEMPFAIL
    return ExitCode.FAILURE if counts["failed"] else ExitCode.OK
