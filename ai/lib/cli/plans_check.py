"""``plans check`` — judge a plan or spec's filename and frontmatter before it is written.

```
plans check --workspace DIR --path FILE < content
```

Reads the content a Write is about to put at FILE from stdin. Every path inside `DIR` is
checked (`core.workspace_docs.in_workspace`): a `.md` directly inside `DIR/plans`, `DIR/specs`
or their `archive/` (`core.workspace_docs.kind_of`) must have a valid `<slug>.md` filename and
valid frontmatter; a path inside `DIR/prototypes` must be `<topic>/v<N>/<file>` and its content is not
judged (prototypes are plain web files); any other path inside `DIR` (PR bodies, comment
replies, scratch files) is refused and directed to `/tmp/workbench/`. Anything outside `DIR` is none of this command's
business and passes. Both write guards call it with the workspace `resolve-workspace` printed,
so neither restates the contract.

Exit codes:
  0  FILE is outside the workspace, or is a valid plan or spec
  4  refused: stderr names each problem and shows a valid block (or `/tmp/workbench/` for non-doc files)
  2  usage error (argparse's code); a guard must not read this as a refusal
"""

# doc-group: cli

from __future__ import annotations

import argparse
import os
import sys
from pathlib import PurePosixPath

import core.version
import core.workspace_docs
from core.exit_codes import ExitCode

SCRIPT = "plans check"

EXAMPLE = """\
---
status: draft
branch: not-created
created: 2026-01-01
spec: topic.md
pr: 123
prototypes: loan-screen
---"""

# Shown beside EXAMPLE, never inside it: the block is meant to be copied, and the parser
# reads a trailing comment as part of the value.
VOCABULARY = """\
filename: <slug>.md (lowercase kebab-case; no date prefix, no -plan/-spec/-design suffix)
status: draft | approved | in-progress | shipped | parked | superseded
branch: one or more comma-separated branch names, not-created, or n/a
created: YYYY-MM-DD (updated is derived from the file's mtime)
spec: plans only, optional (<slug>.md)
pr: optional (one or more comma-separated PR numbers); required once status is shipped
prototypes: optional (one or more comma-separated topics under <workspace>/prototypes/, made with `prototype new`)"""


def build_parser() -> argparse.ArgumentParser:
    """The plans check parser, for `main` and prose-ref validation."""
    parser = argparse.ArgumentParser(
        prog=SCRIPT,
        description="Judge the filename and frontmatter of a plan or spec read from stdin.",
    )
    parser.add_argument("-V", "--version", action="store_true", help="print version and exit")
    parser.add_argument("--workspace", help="the repository's workspace directory (resolve-workspace)")
    parser.add_argument("--path", help="absolute path the content will be written to")
    return parser


def refusal(
    path: str, kind: core.workspace_docs.Kind, problems: tuple[core.workspace_docs.Problem, ...],
) -> str:
    """The message a refused plan or spec write is answered with."""
    lines = [f"{path} is a {kind.name.lower()}, and its filename or frontmatter does not meet the contract:"]
    lines.extend(f"  - {p.field}: {p.message}" for p in problems)
    lines.append("")
    lines.append("Name the file `<slug>.md` and open it with a block like this:")
    lines.append(EXAMPLE)
    lines.append("")
    lines.append(VOCABULARY)
    return "\n".join(lines)


def non_doc_refusal(path: str, workspace: str) -> str:
    """The message a write into the workspace outside plans/<slug>.md and specs/<slug>.md receives."""
    return (
        f"{path} is inside the repository's workspace ({workspace}), which holds only "
        "plans (`plans/<slug>.md`), specs (`specs/<slug>.md`) and prototypes "
        f"(`{core.workspace_docs.PROTOTYPES_DIRNAME}/<topic>/v<N>/<file>`, made with `prototype new`). "
        "PR descriptions, review replies, issue bodies, patches and scratch files belong under "
        f"`{core.workspace_docs.TMP_SCRATCH_DIR}/` (for example `{core.workspace_docs.TMP_SCRATCH_DIR}/pr-body.md` "
        f"or `{core.workspace_docs.TMP_SCRATCH_DIR}/reply.md`), never in the workspace."
    )


def _prototype_verdict(path: str, workspace: str) -> int:
    """Allow a file at `prototypes/<topic>/v<N>/<file>`; refuse any other path under `prototypes/`."""
    problem = core.workspace_docs.prototype_path(path, workspace)
    if problem is None:
        return ExitCode.OK
    print(f"{path}: {problem.message}. Make a round with `prototype new <topic>`.", file=sys.stderr)
    return ExitCode.REFUSED


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print(core.version.version_string(SCRIPT))
        return ExitCode.OK
    if not args.workspace or not args.path:
        parser.error("--workspace and --path are required")

    # The one canonicaliser both guards rely on: realpath collapses `..` and
    # follows symlinks even past a directory that does not exist yet, so the
    # first spec in a fresh specs/ is judged by the same path as the tenth.
    path = os.path.realpath(args.path)
    workspace = os.path.realpath(args.workspace)
    # Read the content before judging the path, whichever way the verdict goes. A guard pipes the
    # content in through `jq`; a verdict that returned first closed the pipe under the writer, and
    # `jq: error: writing output failed: Broken pipe` reached the refusal message on a loaded machine.
    content = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    kind = core.workspace_docs.kind_of(path, workspace)
    if kind is None:
        if core.workspace_docs.in_prototypes(path, workspace):
            return _prototype_verdict(path, workspace)
        if core.workspace_docs.in_workspace(path, workspace):
            print(non_doc_refusal(path, workspace), file=sys.stderr)
            return ExitCode.REFUSED
        return ExitCode.OK
    parsed = core.workspace_docs.parse(kind, content, name=PurePosixPath(path).name)
    if parsed.ok:
        return ExitCode.OK
    print(refusal(path, kind, parsed.problems), file=sys.stderr)
    return ExitCode.REFUSED
