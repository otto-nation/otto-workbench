"""``prototype`` — prototypes in a repository's workspace, behind one command.

```
prototype new | list | serve | gc [flags]
```

A prototype is a working version of a screen, flow or service, kept as plain web files at
`<workspace>/prototypes/<topic>/v<N>/` — the workspace `resolve-workspace` prints, outside every
checkout, so a prototype never reaches a pull request and can be deleted without touching a branch.
`prototype <command> --help` prints that command's flags.

- `new TOPIC` makes the next round: a copy of the last one, or an empty folder holding the
  `grounding.md` template for a topic's first round. It prints the path.
- `list` names every round, newest touch last.
- `serve TOPIC [vN]` shows a round: opened in a local browser, or — on a host with none — served
  on the host's tailnet address (`workspace.prototype_serve`). It refuses a round whose `grounding.md`
  does not say what the prototype copied from the product and what it proposes.
- `gc` deletes rounds nothing has written to for `--age` days. A dry run until `--apply`.

Exit codes: 0 done; 1 failed (no workspace, no such round); 2 usage error; 4 refused (a round with
no grounding); 69 no tailnet address to serve on.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import datetime
import os
import shutil
import sys
import time
import webbrowser
from collections.abc import Callable
from pathlib import Path

import config.workbench_projects
import core.cli_reference
import core.version
import core.workspace_docs
import workspace.listing
import workspace.prototype_serve
import workspace.prototypes
from core.exit_codes import ExitCode

SCRIPT = "prototype"
DEFAULT_AGE_DAYS = 30
DEFAULT_TTL_HOURS = 4
VIA_CHOICES = ("auto", "open", "tailnet")


def _base(name: str, description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=f"{SCRIPT} {name}", description=description)
    parser.add_argument("-V", "--version", action="store_true", help="print version and exit")
    return parser


def _repo_dir(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--repo-dir", default=".", help="a checkout of the repository (default: the current directory)")


def _round(value: str) -> int:
    number = core.workspace_docs.round_number(value)
    if number is None:
        raise argparse.ArgumentTypeError(f"'{value}' is not a round name like v1")
    return number


def _new() -> argparse.ArgumentParser:
    parser = _base("new", "Make the next round of a topic and print its path.")
    parser.add_argument("topic", help="kebab-case topic name")
    parser.add_argument("--from", dest="base", type=_round, metavar="vN",
                        help="start from this round instead of the latest")
    _repo_dir(parser)
    return parser


def _list() -> argparse.ArgumentParser:
    parser = _base("list", "List the rounds of every topic.")
    _repo_dir(parser)
    return parser


def _serve() -> argparse.ArgumentParser:
    parser = _base("serve", "Show a round in a browser, or on the host's tailnet address when it has none.")
    parser.add_argument("topic", help="topic name")
    parser.add_argument("round", nargs="?", type=_round, metavar="vN", help="round (default: the latest)")
    parser.add_argument("--via", choices=VIA_CHOICES, default="auto",
                        help="open: local browser; tailnet: serve on the tailnet address; auto: by whether a browser exists")
    parser.add_argument("--ttl", type=float, default=DEFAULT_TTL_HOURS, metavar="HOURS",
                        help="tailnet only: stop serving after this long (default: %(default)s)")
    _repo_dir(parser)
    return parser


def _gc() -> argparse.ArgumentParser:
    parser = _base("gc", "Delete rounds nothing has written to for a while.")
    parser.add_argument("--age", type=float, default=DEFAULT_AGE_DAYS, metavar="DAYS",
                        help="delete rounds untouched for this many days (default: %(default)s)")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--repo-dir", help="a checkout of the repository (default: the current directory)")
    scope.add_argument("--all", action="store_true", help="every repository registered on this machine")
    parser.add_argument("--apply", action="store_true", help="delete the rounds (default: a dry run)")
    return parser


PARSERS: dict[str, tuple[str, Callable[[], argparse.ArgumentParser]]] = {
    "new": ("Make the next round of a topic", _new),
    "list": ("List the rounds of every topic", _list),
    "serve": ("Show a round in a browser, or on the tailnet when there is none", _serve),
    "gc": ("Delete rounds nothing has written to for a while", _gc),
}


def reference_shape() -> core.cli_reference.CLIShape:
    """Everything `prototype` accepts, rendered from each command's own parser."""
    return core.cli_reference.CLIShape(
        prog=SCRIPT,
        commands=tuple(core.cli_reference.Command(name, help_, build()) for name, (help_, build) in PARSERS.items()),
    )


def usage() -> str:
    """The text `prototype -h` prints."""
    width = max(len(name) for name in PARSERS)
    rows = "\n".join(f"  {name:<{width}}  {help_}" for name, (help_, _) in PARSERS.items())
    return (
        "usage: prototype <command> [flags]\n\n"
        "Prototypes in a repository's workspace.\n\n"
        f"commands:\n{rows}\n\n"
        "`prototype <command> --help` prints that command's flags.\n"
    )


def _workspace(repo_dir: str) -> Path | None:
    found = workspace.prototypes.workspace_of(Path(repo_dir))
    if found is None:
        print(f"{SCRIPT}: {repo_dir} is an ordinary clone with no workspace; convert it with `wt-init`", file=sys.stderr)
    return found


def _run_new(args: argparse.Namespace) -> int:
    ws = _workspace(args.repo_dir)
    if ws is None:
        return ExitCode.FAILURE
    try:
        print(workspace.prototypes.new_round(ws, args.topic, args.base))
    except ValueError as exc:
        print(f"{SCRIPT}: {exc}", file=sys.stderr)
        return ExitCode.FAILURE
    return ExitCode.OK


def _run_list(args: argparse.Namespace) -> int:
    ws = _workspace(args.repo_dir)
    if ws is None:
        return ExitCode.FAILURE
    for entry in sorted(workspace.prototypes.rounds(ws), key=lambda r: r.touched):
        day = datetime.datetime.fromtimestamp(entry.touched, tz=datetime.UTC).date().isoformat()
        print(f"{entry.topic}  v{entry.number}  {day}  {entry.path}")
    return ExitCode.OK


def _open(round_dir: Path) -> int:
    index = (round_dir / workspace.prototypes.INDEX_FILE).resolve()
    if not webbrowser.open(index.as_uri()):
        print(f"{SCRIPT}: no browser would open {index}; use --via tailnet", file=sys.stderr)
        return ExitCode.FAILURE
    print(index)
    return ExitCode.OK


def _tailnet(round_dir: Path, ttl_hours: float) -> int:
    try:
        endpoint = workspace.prototype_serve.tailnet_endpoint()
    except workspace.prototype_serve.TailnetError as exc:
        print(f"{SCRIPT}: {exc}", file=sys.stderr)
        return ExitCode.UNAVAILABLE
    workspace.prototype_serve.serve(round_dir, endpoint, ttl_hours, lambda url: print(url, flush=True))
    return ExitCode.OK


def _run_serve(args: argparse.Namespace) -> int:
    ws = _workspace(args.repo_dir)
    if ws is None:
        return ExitCode.FAILURE
    try:
        round_dir = workspace.prototypes.resolve_round(ws, args.topic, args.round)
    except ValueError as exc:
        print(f"{SCRIPT}: {exc}", file=sys.stderr)
        return ExitCode.FAILURE
    problem = workspace.prototypes.grounding_problem(round_dir)
    if problem:
        print(f"{SCRIPT}: refusing to show {round_dir}: {problem}", file=sys.stderr)
        return ExitCode.REFUSED
    if not (round_dir / workspace.prototypes.INDEX_FILE).is_file():
        print(f"{SCRIPT}: {round_dir} has no {workspace.prototypes.INDEX_FILE}", file=sys.stderr)
        return ExitCode.FAILURE
    via = args.via
    if via == "auto":
        via = "open" if workspace.prototype_serve.has_browser(sys.platform, os.environ, shutil.which) else "tailnet"
    return _open(round_dir) if via == "open" else _tailnet(round_dir, args.ttl)


def _delete(ws: Path, victim: workspace.prototypes.Round) -> bool:
    """Delete one round; False (after saying why on stderr) when it could not be, so the sweep goes on."""
    try:
        workspace.prototypes.remove(ws, [victim])
    except (ValueError, OSError) as exc:
        print(f"{SCRIPT}: {exc}", file=sys.stderr)
        return False
    return True


def _run_gc(args: argparse.Namespace) -> int:
    repo_dirs = config.workbench_projects.registered() if args.all else [Path(args.repo_dir or ".")]
    containers = workspace.listing.containers_of(repo_dirs)
    victims: list[tuple[Path, workspace.prototypes.Round]] = []
    for container in containers:
        ws = container / core.workspace_docs.WORKSPACE_DIRNAME
        victims.extend((ws, r) for r in workspace.prototypes.stale(ws, args.age, time.time()))
    failed = 0
    for ws, victim in victims:
        if args.apply and not _delete(ws, victim):
            failed += 1
            continue
        print(f"{'deleted' if args.apply else 'would delete':<12}  {victim.topic} v{victim.number}  {victim.path}")
    verb = "deleted" if args.apply else "would delete (dry run; --apply deletes them)"
    print(f"{SCRIPT}: {len(victims) - failed} {verb}" + (f", {failed} failed" if failed else ""))
    return ExitCode.FAILURE if failed else ExitCode.OK


_RUN: dict[str, Callable[[argparse.Namespace], int]] = {
    "new": _run_new, "list": _run_list, "serve": _run_serve, "gc": _run_gc,
}


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args:
        print(usage(), file=sys.stderr, end="")
        return ExitCode.USAGE
    first, rest = args[0], args[1:]
    if first in ("-h", "--help"):
        print(usage(), end="")
        return ExitCode.OK
    if first in ("-V", "--version"):
        print(core.version.version_string(SCRIPT))
        return ExitCode.OK
    if first not in PARSERS:
        print(f"{SCRIPT}: unknown command {first!r}\n\n{usage()}", file=sys.stderr, end="")
        return ExitCode.USAGE
    parsed = PARSERS[first][1]().parse_args(rest)
    if parsed.version:
        print(core.version.version_string(f"{SCRIPT} {first}"))
        return ExitCode.OK
    return _RUN[first](parsed)
