"""Which repository a session belongs to, so the Sessions panel groups by repo, not by worktree.

``repo_of(path)`` is the directory that holds the repository: the bare-repo container
for a worktree under one, the checkout itself for an ordinary clone. A worktree that
was removed after the session ended has no directory left to ask git, so the nearest
ancestor that still exists answers instead (a removed worktree's parent is its
container). A path nothing exists above returns *path* unchanged.
"""

# doc-group: platform

from __future__ import annotations

import os
from pathlib import Path

import git.client


def _existing(path: Path) -> Path | None:
    for candidate in (path, *path.parents):
        if candidate.is_dir():
            return candidate
    return None


def repo_of(path: str) -> str:
    """The repository directory *path* sits in, or *path* when git cannot say."""
    start = _existing(Path(path)) if path else None
    if start is None:
        return path
    raw = git.client.out("rev-parse", "--git-common-dir", cwd=start)
    if not raw:
        return path
    common = Path(os.path.normpath(Path(raw) if Path(raw).is_absolute() else start.resolve() / raw))
    # A bare container keeps its repository in `<container>/.git`, as does an ordinary clone.
    return str(common.parent) if common.name == ".git" else str(common)
