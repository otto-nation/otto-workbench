"""``plans set`` — move the plans and specs that name a branch to a new status and PR.

```
plans set --branch BRANCH [--status STATUS] [--pr N] [--repo-dir DIR]
```

Finds every plan and spec in the workspace of the repository `DIR` belongs to (default: the
current directory) whose comma-separated frontmatter `branch` list includes `BRANCH`, and sets
its `status` and/or `pr`. On a multi-branch document, `--pr` is appended rather than replacing
the existing list. `workspace.update` does the rewriting and judges the result against
`core.workspace_docs`, the contract the write guards enforce, so an update the contract refuses
(`--status shipped` on a document with no `pr`) leaves that file as it was and prints why.

Prints one line per matching document (`updated`, `unchanged` or `refused`), or says that no
document names the branch. A repository with no workspace (an ordinary clone) has nothing to
update; that is said and is not an error.

Exit codes: 0 done (including no matching document); 1 a matching document was refused; 2 usage
error, including a sentinel `--branch` (`not-created`, `n/a`) and no `--status` or `--pr`.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import core.version
import core.workspace_docs
import workspace.listing
import workspace.update
from core.exit_codes import ExitCode

SCRIPT = "plans set"


def _pr_number(text: str) -> int:
    if not (text.isascii() and text.isdigit()) or int(text) < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is not a PR number")
    return int(text)


def build_parser() -> argparse.ArgumentParser:
    """The plans set parser, for `main` and prose-ref validation."""
    parser = argparse.ArgumentParser(
        prog=SCRIPT, description="Set the status and PR of the plans and specs naming a branch.",
    )
    parser.add_argument("-V", "--version", action="store_true", help="print version and exit")
    parser.add_argument("--branch", help="the branch the documents name in their frontmatter")
    parser.add_argument("--status", choices=[s.value for s in core.workspace_docs.Status],
                        help="the status to set")
    parser.add_argument("--pr", type=_pr_number, help="the PR number to set")
    parser.add_argument("--repo-dir", default=".",
                        help="a checkout of the repository (default: the current directory)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print(core.version.version_string(SCRIPT))
        return ExitCode.OK
    if not args.branch:
        parser.error("--branch is required")
    if not Path(args.repo_dir).is_dir():
        parser.error(f"--repo-dir {args.repo_dir}: not a directory")
    status = core.workspace_docs.Status(args.status) if args.status else None
    edit = workspace.update.Edit(status, args.pr, append_pr=True)
    try:
        workspace.update.validate(args.branch, edit)
    except ValueError as exc:
        parser.error(str(exc))
    containers = workspace.listing.containers_of([Path(args.repo_dir)])
    if not containers:
        print(f"{SCRIPT}: no workspace for {args.repo_dir} (an ordinary clone); nothing to update")
        return ExitCode.OK
    updates = workspace.update.set_fields(containers[0], args.branch, edit)
    if not updates:
        print(f"{SCRIPT}: no plan or spec names branch {args.branch}")
        return ExitCode.OK
    for update in updates:
        print(f"{update.outcome.value}  {update.path}")
        if update.reason:
            print(f"{SCRIPT}: {update.path}: {update.reason}", file=sys.stderr)
    refused = any(u.outcome is workspace.update.Outcome.REFUSED for u in updates)
    return ExitCode.FAILURE if refused else ExitCode.OK
