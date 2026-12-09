"""``workspace-doc-archive`` — move finished plans and specs into `archive/`.

```
workspace-doc-archive [--apply] FILE...
workspace-doc-archive [--apply] --finished [--repo-dir DIR | --all]
```

Moves each plan or spec FILE into the `archive/` directory under its kind (`plans/x.md` to
`plans/archive/x.md`). With `--finished` it takes every live `shipped` or `superseded` document in the
workspace of the repository `DIR` belongs to (default: the current directory) or, with `--all`, of every
repository registered on this machine. `workspace.archive` decides what may move: only a document whose
frontmatter meets the contract and whose status is `shipped`, `superseded` or `parked`. Anything else is
refused by name, and the rest still move.

Without `--apply` it is a dry run: one line per document says what would move, and nothing does. The move
is a rename, so frontmatter, bytes and modification time are unchanged; `workspace-list --archived`
shows the result. A live document that quotes a moved document's `<kind>/<name>` path is named on stderr,
since it now points at the old place.

Exit codes: 0 done (including nothing to do); 1 a document was refused; 2 usage error.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import config.workbench_projects
import core.version
import workspace.archive
import workspace.listing
from core.exit_codes import ExitCode

SCRIPT = "workspace-doc-archive"


def build_parser() -> argparse.ArgumentParser:
    """The workspace-doc-archive parser, for `main` and prose-ref validation."""
    parser = argparse.ArgumentParser(
        prog=SCRIPT,
        description="Move finished plans and specs into archive/.",
    )
    parser.add_argument("-V", "--version", action="store_true", help="print version and exit")
    parser.add_argument("files", nargs="*", metavar="FILE", help="a plan or spec to archive")
    parser.add_argument("--finished", action="store_true",
                        help="every live shipped or superseded document, instead of FILEs")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--repo-dir", help="with --finished: a checkout of the repository (default: the current directory)")
    scope.add_argument("--all", action="store_true", help="with --finished: every repository registered on this machine")
    parser.add_argument("--apply", action="store_true", help="move the documents (default: a dry run)")
    return parser


def _targets(args: argparse.Namespace) -> list[Path]:
    if not args.finished:
        return [Path(f) for f in args.files]
    repo_dirs = config.workbench_projects.registered() if args.all else [Path(args.repo_dir or ".")]
    return [p for container in workspace.listing.containers_of(repo_dirs) for p in workspace.archive.finished(container)]


def _line(result: workspace.archive.Result) -> str:
    return f"{result.outcome.value:<16}  {result.status or '-':<10}  {result.path}"


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print(core.version.version_string(SCRIPT))
        return ExitCode.OK
    if args.finished == bool(args.files):
        parser.error("give FILEs to archive, or --finished")
    if (args.repo_dir or args.all) and not args.finished:
        parser.error("--repo-dir and --all go with --finished")
    if args.repo_dir and not Path(args.repo_dir).is_dir():
        parser.error(f"--repo-dir {args.repo_dir}: not a directory")
    results = workspace.archive.archive_paths(_targets(args), args.apply)
    refused = [r for r in results if r.outcome is workspace.archive.Outcome.REFUSED]
    for result in results:
        print(_line(result), file=sys.stderr if result in refused else sys.stdout)
        if result.reason:
            print(f"{SCRIPT}: {result.path}: {result.reason}", file=sys.stderr)
        for ref in result.stale_refs:
            print(f"{SCRIPT}: {ref} still quotes the old path of {Path(result.path).name}", file=sys.stderr)
    moved = sum(r.outcome in (workspace.archive.Outcome.MOVED, workspace.archive.Outcome.WOULD_MOVE) for r in results)
    verb = "moved" if args.apply else "would move (dry run; --apply moves them)"
    print(f"{SCRIPT}: {moved} {verb}" + (f", {len(refused)} refused" if refused else ""))
    return ExitCode.FAILURE if refused else ExitCode.OK
