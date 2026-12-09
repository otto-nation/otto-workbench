"""``workspace-doc-check`` — judge a plan or spec's frontmatter before it is written.

```
workspace-doc-check --workspace DIR --path FILE < content
```

Reads the content a Write is about to put at FILE from stdin. FILE is judged only when it
is a `.md` directly inside `DIR/plans`, `DIR/specs` or their `archive/` (`core.workspace_docs.kind_of`);
anything else is none of this command's business and passes. Both write guards call it
with the workspace `resolve-workspace` printed, so neither restates the contract.

Exit codes:
  0  FILE is not a plan or spec, or its frontmatter is valid
  4  refused: stderr names each problem and shows a valid block
  2  usage error (argparse's code); a guard must not read this as a refusal
"""

# doc-group: cli

from __future__ import annotations

import argparse
import os
import sys

import core.version
import core.workspace_docs
from core.exit_codes import ExitCode

SCRIPT = "workspace-doc-check"

EXAMPLE = """\
---
status: draft
branch: not-created
spec: 2026-01-01-x-design.md
pr: 123
---"""

# Shown beside EXAMPLE, never inside it: the block is meant to be copied, and the parser
# reads a trailing comment as part of the value.
VOCABULARY = """\
status: draft | approved | in-progress | shipped | parked | superseded
branch: a branch name, not-created, or n/a
spec: plans only, optional
pr: optional; required once status is shipped"""


def build_parser() -> argparse.ArgumentParser:
    """The workspace-doc-check parser, for `main` and prose-ref validation."""
    parser = argparse.ArgumentParser(
        prog=SCRIPT,
        description="Judge the frontmatter of a plan or spec read from stdin.",
    )
    parser.add_argument("-V", "--version", action="store_true", help="print version and exit")
    parser.add_argument("--workspace", help="the repository's workspace directory (resolve-workspace)")
    parser.add_argument("--path", help="absolute path the content will be written to")
    return parser


def refusal(
    path: str, kind: core.workspace_docs.Kind, problems: tuple[core.workspace_docs.Problem, ...],
) -> str:
    """The message a refused write is answered with."""
    lines = [f"{path} is a {kind.name.lower()}, and its frontmatter does not meet the contract:"]
    lines.extend(f"  - {p.field}: {p.message}" for p in problems)
    lines.append("")
    lines.append("Open the file with a block like this:")
    lines.append(EXAMPLE)
    lines.append("")
    lines.append(VOCABULARY)
    return "\n".join(lines)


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
    kind = core.workspace_docs.kind_of(path, os.path.realpath(args.workspace))
    if kind is None:
        return ExitCode.OK
    parsed = core.workspace_docs.parse(kind, sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    if parsed.ok:
        return ExitCode.OK
    print(refusal(path, kind, parsed.problems), file=sys.stderr)
    return ExitCode.REFUSED
