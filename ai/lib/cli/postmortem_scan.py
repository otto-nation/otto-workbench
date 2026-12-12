"""Scan a Pi or Claude Code session transcript for friction signals.

```
postmortem-scan [-V|--version]
postmortem-scan [ID_OR_PATH] [--json] [--since-line N] [--max-chars N]
postmortem-scan [ID_OR_PATH] --slice START:END [--json] [--max-chars N]
```
"""

# doc-group: cli

from __future__ import annotations

import argparse
import os
import sys

import core.version
from pi_sessions.postmortem_events import load_events, resolve_target
from pi_sessions.postmortem_render import (
    DEFAULT_MAX_CHARS,
    render_json,
    render_markdown,
    render_slice_json,
    render_slice_markdown,
)
from pi_sessions.postmortem_scan import parse_slice_spec, read_slice, scan_session

SCRIPT = "postmortem-scan"


def build_parser() -> argparse.ArgumentParser:
    """The postmortem-scan parser, for `main` and for rendering usage tables."""
    parser = argparse.ArgumentParser(
        prog=SCRIPT,
        description="Scan a Pi or Claude Code session transcript for errors, guard friction, churn, and timeline spine.",
    )
    parser.add_argument("-V", "--version", action="store_true", help="print version and exit")
    parser.add_argument("target", nargs="?", help="session id or transcript path (default: $PI_SESSION_ID)")
    parser.add_argument("--json", action="store_true", help="emit the versioned JSON envelope")
    parser.add_argument("--since-line", type=int, metavar="N", help="filter detail listings to line >= N")
    parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS, metavar="N",
                        help=f"truncate rendered output (default: {DEFAULT_MAX_CHARS})")
    parser.add_argument("--slice", metavar="START:END", help="render JSONL lines START..END (inclusive, 1-based)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)

    if args.version:
        print(core.version.version_string(SCRIPT))
        return 0

    status = _validate(args)
    if status != 0:
        return status

    env = os.environ
    resolved = resolve_target(args.target, env)
    if resolved is None:
        sys.stderr.write("postmortem-scan: target missing or unrecognized\n")
        return 1

    if args.slice:
        window = parse_slice_spec(args.slice)
        sliced = read_slice(resolved, window.start, window.end)
        text = render_slice_json(sliced, max_chars=args.max_chars) if args.json else render_slice_markdown(sliced, max_chars=args.max_chars)
        print(text, end="" if text.endswith("\n") else "\n")
        return 0

    session = load_events(resolved)
    result = scan_session(session, since_line=args.since_line)
    text = render_json(result, max_chars=args.max_chars) if args.json else render_markdown(result, max_chars=args.max_chars)
    print(text, end="" if text.endswith("\n") else "\n")
    return 0


def _validate(args: argparse.Namespace) -> int:
    if args.slice and args.since_line is not None:
        sys.stderr.write("postmortem-scan: --slice cannot be combined with --since-line\n")
        return 2
    if args.since_line is not None and args.since_line < 1:
        sys.stderr.write("postmortem-scan: --since-line must be >= 1\n")
        return 2
    if args.max_chars < 1:
        sys.stderr.write("postmortem-scan: --max-chars must be >= 1\n")
        return 2
    if args.slice:
        try:
            parse_slice_spec(args.slice)
        except ValueError as exc:
            sys.stderr.write(f"postmortem-scan: {exc}\n")
            return 2
    return 0
