"""``workspace-doc-init`` — give plans and specs written before the frontmatter contract their block.

```
workspace-doc-init [--repo-dir DIR | --all] [--apply] [--quiet]
```

Finds every plan and spec in the workspace of the repository `DIR` belongs to (default: the current
directory) or, with `--all`, of every repository registered on this machine, that does not open with
a frontmatter block, and prepends one: a `status` read from the document's own `Status:` line when it
says `draft`, `approved`, `accepted`, `superseded` or `parked` (anything else, or no line, is `parked`),
`branch: n/a`, and for a plan the `spec` its `Spec:` line names when that spec exists. A document in
`plans/archive/` or `specs/archive/` is included, and there a `draft` or `approved` it claims for itself is
`parked` instead: an archived document is not live work. `workspace.legacy` decides the values and `workspace.init` writes them.

Without `--apply` it is a dry run: one line per document says what it would add and why, and nothing
is written. With `--apply` each original is first copied under
`<state>/workspace-backup/<repo>-<hash>/<UTC timestamp>/`, then replaced; a document that already has a
block, valid or not, is never touched. `--quiet` prints only refusals and one summary line, and
nothing at all when there is nothing to do.

Exit codes: 0 done (including nothing to do); 1 a document was refused for its content; 2 usage error;
75 a document could not be read, backed up or written (a later run may get past it).
"""

# doc-group: cli

from __future__ import annotations

import argparse
import hashlib
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import config.workbench_projects
import core.version
import core.workbench_paths
import core.workspace_docs
import workspace.init
import workspace.listing
from core.exit_codes import ExitCode

SCRIPT = "workspace-doc-init"
BACKUP_DIRNAME = "workspace-backup"
_QUOTE_WIDTH = 60


def build_parser() -> argparse.ArgumentParser:
    """The workspace-doc-init parser, for `main` and prose-ref validation."""
    parser = argparse.ArgumentParser(
        prog=SCRIPT,
        description="Add frontmatter to the plans and specs written before the contract.",
    )
    parser.add_argument("-V", "--version", action="store_true", help="print version and exit")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--repo-dir", help="a checkout of the repository (default: the current directory)")
    scope.add_argument("--all", action="store_true", help="every repository registered on this machine")
    parser.add_argument("--apply", action="store_true",
                        help="write the frontmatter, after backing each original up (default: a dry run)")
    parser.add_argument("--quiet", action="store_true",
                        help="print only refusals and one summary line, and nothing when there is nothing to do")
    return parser


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _backup_key(container: Path) -> str:
    """A directory name for *container* that two same-named containers do not share."""
    digest = hashlib.sha256(str(container.resolve()).encode()).hexdigest()[:8]
    return f"{container.name}-{digest}"


def _name(result: workspace.init.Result) -> str:
    home = f"{result.repo}/{result.kind.value}"
    path = Path(result.path)
    if path.parent.name == core.workspace_docs.ARCHIVE_DIRNAME:
        home = f"{home}/{core.workspace_docs.ARCHIVE_DIRNAME}"
    return f"{home}/{path.name}"


def _line(result: workspace.init.Result) -> str:
    proposal = result.proposal
    if proposal is None:
        return f"{result.outcome.value:<9}  {'-':<10}  {_name(result)}"
    why = proposal.basis.value
    if proposal.quote:
        quote = proposal.quote if len(proposal.quote) <= _QUOTE_WIDTH else proposal.quote[:_QUOTE_WIDTH - 1] + "…"
        why = f"{why}: {quote}"
    spec = f"  spec {proposal.spec}" if proposal.spec else ""
    name = _name(result)
    return f"{result.outcome.value:<9}  {proposal.status.value:<10}  {name}{spec}  [{why}]"


def _summary(results: list[workspace.init.Result], apply: bool, backups: list[Path]) -> list[str]:
    done = [r for r in results if r.proposal is not None and r.outcome is not workspace.init.Outcome.REFUSED]
    by = Counter((r.proposal.status.value, r.proposal.basis.value) for r in done if r.proposal)
    lines = [f"{SCRIPT}: {len(done)} without frontmatter" + (" given a block" if apply else " would be given one")]
    lines += [f"  {count:>4}  {status:<10}  {basis}" for (status, basis), count in sorted(by.items())]
    paired = sum(1 for r in done if r.proposal and r.proposal.spec)
    if paired:
        lines.append(f"  {paired:>4}  plans with a spec")
    if apply:
        lines += [f"{SCRIPT}: originals saved under {b}" for b in backups]
    else:
        lines.append(f"{SCRIPT}: dry run, nothing written; --apply writes it")
    return lines


def _containers(args: argparse.Namespace) -> list[Path]:
    repo_dirs = config.workbench_projects.registered() if args.all else [Path(args.repo_dir or ".")]
    return workspace.listing.containers_of(repo_dirs)


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print(core.version.version_string(SCRIPT))
        return ExitCode.OK
    if args.repo_dir and not Path(args.repo_dir).is_dir():
        parser.error(f"--repo-dir {args.repo_dir}: not a directory")
    stamp = _stamp()
    results: list[workspace.init.Result] = []
    backups: list[Path] = []
    for container in _containers(args):
        backup = None
        if args.apply:
            backup = core.workbench_paths.state_dir() / BACKUP_DIRNAME / _backup_key(container) / stamp
        found = workspace.init.init_container(container, backup)
        results.extend(found)
        if backup is not None and any(r.outcome is workspace.init.Outcome.ADDED for r in found):
            backups.append(backup)
    refused = [r for r in results if r.outcome is workspace.init.Outcome.REFUSED]
    shown = refused if args.quiet else results
    for result in shown:
        print(_line(result), file=sys.stderr if result.outcome is workspace.init.Outcome.REFUSED else sys.stdout)
        if result.reason:
            print(f"{SCRIPT}: {result.path}: {result.reason}", file=sys.stderr)
    done = [r for r in results if r.outcome is not workspace.init.Outcome.REFUSED]
    if results and not (args.quiet and not done):
        lines = _summary(results, args.apply, backups)
        print("\n".join(lines[:1] if args.quiet else lines))
    elif not args.quiet:
        print(f"{SCRIPT}: no plan or spec lacks frontmatter")
    if any(r.retryable for r in refused):
        return ExitCode.TEMPFAIL
    return ExitCode.FAILURE if refused else ExitCode.OK
