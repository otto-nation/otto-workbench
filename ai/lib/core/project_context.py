"""Which file holds a repo's agent instructions — resolved in one place.

``AGENTS.md`` is the only name. Pi reads it, and Claude Code reads it natively
from ``CLAUDE_CODE_MIN_VERSION`` — but only when no ``CLAUDE.md`` exists in the
directory chain. A ``CLAUDE.md`` anywhere in that chain, even a pointer file,
shadows the sibling ``AGENTS.md`` for Claude Code, so the workbench never
creates one and treats every tracked one as something to remove.

Every caller that reads or appends to the file — review preflight,
``workbench-rules project``, the SessionStart hook, ``ai sync``'s report —
asks here rather than carrying its own candidate list. Bash reads through the
CLI below, the way it asks ``pr_template.py`` for a template. A ``CLAUDE.md`` is
never read as instructions: it is only detected, so it can be reported.

The CLI prints one record:

    <relative path or empty><newline><state>

where state is ``agents``, ``legacy`` (a CLAUDE.md and no AGENTS.md), ``split``
(both) or ``none`` (``ContextState``). Exit 0 for every repo state; non-zero
only for a root that is not a directory. ``--shadows`` lists the CLAUDE.md
files instead, one per line.
"""

# doc-group: platform

from __future__ import annotations

import argparse
import subprocess
import sys
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

# Bash runs this file by path, which puts ai/lib/core on sys.path instead of
# ai/lib, so the package import below needs the parent added in that case.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import core.timeouts  # noqa: E402

_WORKBENCH_LIB = Path(__file__).resolve().parent.parent.parent.parent / "lib"
if _WORKBENCH_LIB.is_dir() and str(_WORKBENCH_LIB) not in sys.path:
    sys.path.insert(0, str(_WORKBENCH_LIB))
import git_layout  # noqa: E402

# The only instructions file, and the one the workbench writes.
AGENTS_FILE = "AGENTS.md"

# Agent-facing architecture narrative. Not product docs (`docs/architecture.md`)
# and not Claude Code config. Lives either committed in the working tree or
# private at the bare-repo container.
ARCHITECTURE_FILE = ".agents/architecture.md"
PRIVATE_ARCHITECTURE_FILE = "architecture.md"

# Root-level names Claude Code reads as project instructions ahead of AGENTS.md.
# `.claude/CLAUDE.md` is where the scaffold once put it.
SHADOW_FILES = ("CLAUDE.md", ".claude/CLAUDE.md")

# The first Claude Code release that reads AGENTS.md as project instructions
# without a CLAUDE.md import. otto-workbench requires it; `ai sync` warns below
# it. lib/constants.sh carries the same value for bash, and
# tests/project_context_test.py holds the two together.
CLAUDE_CODE_MIN_VERSION = "2.1.277"


class ContextState(Enum):
    """What a repo's instructions look like. Values are the CLI's state line."""

    AGENTS = "agents"
    LEGACY = "legacy"
    SPLIT = "split"
    NONE = "none"


@dataclass(frozen=True)
class ProjectContext:
    """A repo's instructions file, relative to its root, and what kind it is.

    ``path`` is ``AGENTS.md``, or empty when the repo has none — a CLAUDE.md is
    never an answer. ``shadows`` names every CLAUDE.md that makes Claude Code
    ignore an AGENTS.md, and is empty for a repo that has none.
    """

    path: str
    state: ContextState
    shadows: tuple[str, ...] = ()

    @property
    def found(self) -> bool:
        """Whether the repo has an AGENTS.md."""
        return bool(self.path)


def tracked_shadows(root: Path) -> tuple[str, ...]:
    """Every CLAUDE.md under ``root``, tracked at any depth or sitting at the root.

    Tracked nested files are found through ``git ls-files`` so a monorepo's
    per-directory CLAUDE.md files are named, not only the root one. A root
    that is not a git work tree is read from disk alone.
    """
    found = {name for name in SHADOW_FILES if (root / name).is_file()}
    try:
        listing = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--", ":(glob)**/CLAUDE.md"],
            capture_output=True, text=True, check=False,
            timeout=core.timeouts.LOCAL,
        )
    except (OSError, subprocess.TimeoutExpired):
        listing = None
    if listing is not None and listing.returncode == 0:
        found.update(name for name in listing.stdout.split("\0") if name)
    return tuple(sorted(found))


def resolve(root: Path) -> ProjectContext:
    """Resolve the instructions file for the checkout at ``root``.

    ``root`` must be the top of the work tree: ``AGENTS.md`` is looked up
    root-relative, so a subdirectory reads as a repo with none.
    """
    shadows = tracked_shadows(root)
    if (root / AGENTS_FILE).is_file():
        state = ContextState.SPLIT if shadows else ContextState.AGENTS
        return ProjectContext(AGENTS_FILE, state, shadows)
    if shadows:
        return ProjectContext("", ContextState.LEGACY, shadows)
    return ProjectContext("", ContextState.NONE)


class ArchitectureMode(Enum):
    """Where a repo's architecture.md lives, or NONE when it has none."""

    COMMITTED = "committed"
    PRIVATE = "private"
    NONE = "none"


@dataclass(frozen=True)
class ArchitectureContext:
    """Resolved architecture.md location and surrounding repo layout.

    ``path`` is the winning file on disk, or ``None`` when none exists.
    ``others`` holds any lower-precedence architecture.md file also present on
    disk; ``conflict`` is True when both a committed file
    (``.agents/architecture.md``) and a private file
    (``<container>/architecture.md``) exist simultaneously.
    """

    path: Path | None
    mode: ArchitectureMode
    worktree: Path | None = None
    container: Path | None = None
    others: tuple[Path, ...] = ()
    conflict: bool = False

    @property
    def found(self) -> bool:
        """Whether any architecture.md file exists for this repo."""
        return self.path is not None

    @property
    def label(self) -> str:
        """Prompt-safe heading label for the resolved file, or '' when none."""
        if self.mode is ArchitectureMode.COMMITTED:
            return ARCHITECTURE_FILE
        if self.mode is ArchitectureMode.PRIVATE:
            return f"{PRIVATE_ARCHITECTURE_FILE} (private)"
        return ""


@dataclass(frozen=True)
class ArchitectureTarget:
    """Where a new architecture.md should be written for a chosen mode."""

    path: Path | None
    mode: ArchitectureMode
    error: str = ""

    @property
    def ok(self) -> bool:
        """Whether the requested placement mode is available here."""
        return self.path is not None and not self.error


@dataclass(frozen=True)
class _RepoLayout:
    """Worktree and bare-repo container resolved for one starting directory."""

    worktree: Path | None
    container: Path | None


def _bare_container_without_worktree(start: Path) -> Path | None:
    """The bare-repo container *start* sits in when no worktree resolved.

    ``git_layout.container_dir`` asks git for ``--show-toplevel`` and returns
    None on a bare container itself. When a container has no default worktree
    (or when running from the otto-ai-tools tarball without
    ``bin/resolve-worktree``), pure git still identifies ``<container>/.git``.
    A plain bare clone named ``foo.git`` has ``shared.name != ".git"`` and its
    parent is not bare, so it answers None.
    """
    shared = git_layout.shared_dir(str(start))
    if not shared:
        return None
    shared_path = Path(shared)
    if shared_path.name != ".git":
        return None
    candidate = shared_path.parent
    is_bare = git_layout.git(str(candidate), "rev-parse", "--is-bare-repository") == "true"
    has_tree = bool(git_layout.git(str(candidate), "rev-parse", "--show-toplevel"))
    return candidate if (is_bare and not has_tree) else None


def _resolve_layout(start: Path) -> _RepoLayout:
    """Resolve worktree and bare-repo container for *start*."""
    if not start.is_dir():
        return _RepoLayout(None, None)
    wt_str = git_layout.project_root(str(start))
    if wt_str:
        container_str = git_layout.container_dir(wt_str)
        return _RepoLayout(
            worktree=Path(wt_str),
            container=Path(container_str) if container_str else None,
        )
    return _RepoLayout(worktree=None, container=_bare_container_without_worktree(start))


def resolve_architecture(start: Path) -> ArchitectureContext:
    """Locate the architecture.md governing *start*, with precedence and conflict state.

    Precedence: committed (``<worktree>/.agents/architecture.md``), then
    private (``<container>/architecture.md``). For a non-git directory (neither
    worktree nor container), checks ``start`` directly for
    ``.agents/architecture.md`` so callers on plain directories keep working.
    """
    layout = _resolve_layout(start)
    if layout.worktree is not None:
        tree_root: Path | None = layout.worktree
    elif layout.container is None:
        tree_root = start.resolve()
    else:
        tree_root = None

    committed = (
        tree_root / ARCHITECTURE_FILE
        if tree_root is not None and (tree_root / ARCHITECTURE_FILE).is_file()
        else None
    )
    private = (
        layout.container / PRIVATE_ARCHITECTURE_FILE
        if layout.container is not None and (layout.container / PRIVATE_ARCHITECTURE_FILE).is_file()
        else None
    )

    candidates: list[tuple[ArchitectureMode, Path]] = []
    if committed is not None:
        candidates.append((ArchitectureMode.COMMITTED, committed))
    if private is not None:
        candidates.append((ArchitectureMode.PRIVATE, private))

    if not candidates:
        return ArchitectureContext(
            path=None,
            mode=ArchitectureMode.NONE,
            worktree=layout.worktree,
            container=layout.container,
        )

    mode, winner = candidates[0]
    others = tuple(p for _, p in candidates[1:])
    return ArchitectureContext(
        path=winner,
        mode=mode,
        worktree=layout.worktree,
        container=layout.container,
        others=others,
        conflict=(committed is not None and private is not None),
    )


def architecture_target(start: Path, mode: ArchitectureMode) -> ArchitectureTarget:
    """Compute the write path for *mode* (COMMITTED or PRIVATE) from *start*.

    Validates *mode* upfront; NONE is never a write target.
    """
    if mode not in (ArchitectureMode.COMMITTED, ArchitectureMode.PRIVATE):
        raise ValueError(
            f"cannot target mode {mode.value!r}; choose 'committed' or 'private'"
        )
    if not start.is_dir():
        return ArchitectureTarget(None, mode, f"not a directory: {start}")

    layout = _resolve_layout(start)
    if mode is ArchitectureMode.COMMITTED:
        if layout.worktree is not None:
            return ArchitectureTarget(layout.worktree / ARCHITECTURE_FILE, mode)
        if layout.container is not None:
            return ArchitectureTarget(
                None,
                mode,
                f"{start}: bare-repo container has no resolvable default worktree "
                "for committed mode; run from inside a worktree or choose private mode",
            )
        return ArchitectureTarget(
            None,
            mode,
            f"{start}: not inside a git working tree; committed mode requires a git repository",
        )

    if layout.container is None:
        if layout.worktree is not None:
            return ArchitectureTarget(
                None,
                mode,
                f"{start}: an ordinary clone has no bare-repo container for a private "
                f"{PRIVATE_ARCHITECTURE_FILE}; convert it with 'wt-init' or use committed "
                f"mode ({ARCHITECTURE_FILE})",
            )
        return ArchitectureTarget(
            None,
            mode,
            f"{start}: not inside a bare-repo container; private mode requires a "
            "bare-repo worktree layout ('wt-init')",
        )
    return ArchitectureTarget(layout.container / PRIVATE_ARCHITECTURE_FILE, mode)


def architecture_path(root: Path) -> Path | None:
    """The architecture file for *root*, if one exists.

    Delegates to ``resolve_architecture`` so every Python reader follows the
    same committed -> private precedence as ``resolve-architecture``.
    """
    return resolve_architecture(root).path


def migration_hint(ctx: ProjectContext) -> str:
    """One sentence naming the CLAUDE.md files to rename or fold into AGENTS.md, or "" when none exist.

    Suggests, never performs: the file is tracked in a repo the workbench does
    not own, and renaming it is the repo's decision.
    """
    if not ctx.shadows:
        return ""
    names = ", ".join(ctx.shadows[:3]) + (" …" if len(ctx.shadows) > 3 else "")
    if ctx.state is ContextState.LEGACY:
        source = min(ctx.shadows, key=lambda n: (SHADOW_FILES.index(n) if n in SHADOW_FILES else len(SHADOW_FILES), n))
        move = f"git mv {source} {AGENTS_FILE}"
        return (f"{names} — {AGENTS_FILE} is the only instructions file name; "
                f"rename it: {move}"
                + (" and fold the others into "
                   f"{AGENTS_FILE}, then delete them" if len(ctx.shadows) > 1 else ""))
    return (f"{names} {'shadow' if len(ctx.shadows) > 1 else 'shadows'} {AGENTS_FILE} — Claude Code (>= {CLAUDE_CODE_MIN_VERSION}) "
            f"reads {AGENTS_FILE} only when no CLAUDE.md is in the directory chain; "
            f"fold {'them' if len(ctx.shadows) > 1 else 'it'} into {AGENTS_FILE} "
            f"and delete {'them' if len(ctx.shadows) > 1 else 'it'}")


def main(argv: list[str] | None = None) -> int:
    """Print the record documented in the module docstring, for bash."""
    parser = argparse.ArgumentParser(
        description="Resolve a repo's agent instructions file (AGENTS.md) and report CLAUDE.md shadows.")
    parser.add_argument(
        "--root", default=".",
        help="repo root to resolve against (default: the working directory)")
    parser.add_argument(
        "--hint", action="store_true",
        help="print the CLAUDE.md removal suggestion instead, or nothing when none is due")
    parser.add_argument(
        "--shadows", action="store_true",
        help="print every CLAUDE.md that shadows AGENTS.md, one per line")
    ns = parser.parse_args(argv)

    root = Path(ns.root)
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 1

    ctx = resolve(root)
    if ns.shadows:
        for name in ctx.shadows:
            print(name)
        return 0
    if ns.hint:
        hint = migration_hint(ctx)
        if hint:
            print(hint)
        return 0
    print(ctx.path)
    print(ctx.state.value)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
