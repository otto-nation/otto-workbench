"""``prototype gc`` — delete prototype rounds whose work has landed.

```
prototype gc [--repo-dir DIR | --all] [--age DAYS] [--apply] [--quiet] [--count]
```

Reads every plan and spec in the workspace of the repository `DIR` belongs to (default: the current
directory) or, with `--all`, of every repository registered on this machine, and deletes a prototype
topic only when each document naming it in `prototypes:` is `shipped` or `superseded` and the topic has
sat untouched for a week (`workspace.prototype_sweep` has the full rules). A topic a live document names
is never deleted. A topic no document names is never deleted by default: once it has been untouched for
30 days it is named on stderr, so it can be linked from a plan or spec, or deleted with `--age`.

`--age DAYS` additionally deletes the rounds of unreferenced topics untouched for that long. A repository
with a plan or spec whose frontmatter cannot be read is skipped and named on stderr: that document may be
the one that names a topic as live.

Without `--apply` it is a dry run: one line per round says what would go, and nothing does. `--quiet` drops
the per-round lines; warnings and failures stay. `--count` prints
`repos=R removed=M stale_unreferenced=S skipped=K failed=F` on stdout, for the maintenance wrapper.

Exit codes: 0 done (including nothing to do); 1 a round could not be deleted; 2 usage error.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path

import config.workbench_projects
import workspace.listing
import workspace.prototype_sweep
import workspace.prototypes
from core.exit_codes import ExitCode
from core.workspace_docs import WORKSPACE_DIRNAME

SCRIPT = "prototype gc"


def build_parser() -> argparse.ArgumentParser:
    """The prototype gc parser, for `run` and the tool reference."""
    parser = argparse.ArgumentParser(
        prog=SCRIPT, description="Delete prototype rounds whose work has landed.",
    )
    parser.add_argument("-V", "--version", action="store_true", help="print version and exit")
    parser.add_argument("--age", type=float, metavar="DAYS",
                        help="also delete rounds of topics no plan or spec names, untouched for this many days")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--repo-dir", help="a checkout of the repository (default: the current directory)")
    scope.add_argument("--all", action="store_true", help="every repository registered on this machine")
    parser.add_argument("--apply", action="store_true", help="delete the rounds (default: a dry run)")
    parser.add_argument("--quiet", action="store_true", help="print no line per round; warnings and failures stay")
    parser.add_argument("--count", action="store_true",
                        help="print one line of counts (repos, removed, stale_unreferenced, skipped, failed)")
    return parser


def _delete(ws: Path, victim: workspace.prototype_sweep.Victim) -> bool:
    """Delete one round; False (after saying why on stderr) when it could not be, so the sweep goes on."""
    try:
        workspace.prototypes.remove(ws, [victim.round])
    except (ValueError, OSError) as exc:
        print(f"{SCRIPT}: {exc}", file=sys.stderr)
        return False
    return True


def _warn_stale(topics: tuple[workspace.prototype_sweep.Topic, ...], now: float) -> None:
    for topic in topics:
        days = int((now - topic.touched) // 86400)
        print(f"{SCRIPT}: {topic.name} is named by no plan or spec and untouched for {days} days; "
              f"add `prototypes: {topic.name}` to the document it belongs to, "
              f"or `prototype gc --age {workspace.prototype_sweep.STALE_DAYS} --apply` deletes it", file=sys.stderr)


def _sweep_container(container: Path, args: argparse.Namespace, now: float, tally: Counter) -> None:
    sweep = workspace.prototype_sweep.classify(container, now)
    if sweep.unreadable:
        tally["skipped"] += 1
        print(f"{SCRIPT}: {container}: skipped, {len(sweep.unreadable)} plan or spec could not be read "
              f"(first: {sweep.unreadable[0]}); `plans list` shows what is wrong with it", file=sys.stderr)
        return
    decided = workspace.prototype_sweep.plan(sweep, now, args.age)
    _warn_stale(decided.stale_unreferenced, now)
    tally["stale_unreferenced"] += len(decided.stale_unreferenced)
    ws = container / WORKSPACE_DIRNAME
    for victim in decided.victims:
        if args.apply and not _delete(ws, victim):
            tally["failed"] += 1
            continue
        tally["removed"] += 1
        if not args.quiet:
            verb = "deleted" if args.apply else "would delete"
            entry = victim.round
            print(f"{verb:<12}  {entry.topic} v{entry.number}  ({victim.reason})  {entry.path}")


def run(args: argparse.Namespace) -> int:
    """Sweep the chosen repositories; the exit status is 1 when any round could not be deleted."""
    repo_dirs = config.workbench_projects.registered() if args.all else [Path(args.repo_dir or ".")]
    containers = workspace.listing.containers_of(repo_dirs)
    tally: Counter = Counter()
    now = time.time()
    for container in containers:
        _sweep_container(container, args, now, tally)
    if args.count:
        print(f"repos={len(containers)} removed={tally['removed']} stale_unreferenced={tally['stale_unreferenced']} "
              f"skipped={tally['skipped']} failed={tally['failed']}")
    else:
        verb = "deleted" if args.apply else "would delete (dry run; --apply deletes them)"
        print(f"{SCRIPT}: {tally['removed']} {verb}"
              + (f", {tally['failed']} failed" if tally["failed"] else "")
              + (f", {tally['skipped']} repo skipped" if tally["skipped"] else ""))
    return ExitCode.FAILURE if tally["failed"] else ExitCode.OK
