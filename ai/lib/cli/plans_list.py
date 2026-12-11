"""``plans list`` — the plans and specs in repository workspaces, with their metadata.

```
plans list [--repo-dir DIR | --all] [--archived] [--json]
```

Lists every plan and spec directly in `<container>/workspace/{plans,specs}` for the repository
`DIR` belongs to (default: the current directory) or, with `--all`, for every repository
registered on this machine (`otto-workbench projects`). Finished documents moved into `archive/` are left out
unless `--archived` is given; a plan still finds a spec that has been archived. `workspace.listing` reads the files;
`core.workspace_docs` owns the frontmatter contract and what is derived from the body.

`--json` prints `{"schema": 1, "docs": [...], "errors": [...]}`. A doc is `repo`, `kind`
(`plan` | `spec`), `name`, `path`, `mtime`, `archived`, `date`, `title`, `tasks` (`done`, `total`),
`status`, `branch`, `spec`, `pr`, `prototypes` (the prototype topics, a list), `worktree` (the checkout on `branch`, or null), `spec_exists`
(plans), `linked_plans` (specs) and `problems`. A doc whose frontmatter is invalid lists with
its `problems` and null `status`/`branch`/`spec`/`pr` and an empty `prototypes`. Without `--json` it prints one line per doc.

Exit codes: 0 listed (possibly nothing, and possibly with `errors`); 2 usage error.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import config.workbench_projects
import core.version
import workspace.listing
from core.exit_codes import ExitCode

SCRIPT = "plans list"
SCHEMA = 1


def build_parser() -> argparse.ArgumentParser:
    """The plans list parser, for `main` and prose-ref validation."""
    parser = argparse.ArgumentParser(
        prog=SCRIPT, description="List the plans and specs in repository workspaces.",
    )
    parser.add_argument("-V", "--version", action="store_true", help="print version and exit")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--repo-dir", help="a checkout of the repository to list (default: the current directory)")
    scope.add_argument("--all", action="store_true", help="every repository registered on this machine")
    parser.add_argument("--archived", action="store_true", help="include documents in archive/")
    parser.add_argument("--json", action="store_true", help="print the listing as JSON")
    return parser


def _line(doc: workspace.listing.Doc) -> str:
    status = doc.meta.status.value if doc.meta else "INVALID"
    name = f"archive/{doc.name}" if doc.archived else doc.name
    return f"{doc.repo}  {doc.kind.name.lower():<4}  {status:<11}  {name}"


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print(core.version.version_string(SCRIPT))
        return ExitCode.OK
    if args.repo_dir and not Path(args.repo_dir).is_dir():
        parser.error(f"--repo-dir {args.repo_dir}: not a directory")
    repo_dirs = config.workbench_projects.registered() if args.all else [Path(args.repo_dir or ".")]
    listing = workspace.listing.list_repos(repo_dirs, args.archived)
    for error in listing.errors:
        print(f"{SCRIPT}: cannot read {error.path}: {error.message}", file=sys.stderr)
    if args.json:
        print(json.dumps({
            "schema": SCHEMA,
            "docs": [doc.to_json() for doc in listing.docs],
            "errors": [{"path": e.path, "message": e.message} for e in listing.errors],
        }))
        return ExitCode.OK
    for doc in listing.docs:
        print(_line(doc))
    return ExitCode.OK
