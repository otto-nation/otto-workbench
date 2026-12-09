"""A bare-repo container with a `main` worktree and an empty workspace, for the workspace suites."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

GIT_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com",
}


def git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, check=True, capture_output=True)


def make_container(base: Path) -> Path:
    """A container as `wt-init` makes one, under *base*. Slow (git), so build it once per module."""
    seed = base / "seed"
    seed.mkdir()
    git("init", "-q", "--initial-branch=main", cwd=seed)
    (seed / "f").write_text("x")
    git("add", "-A", cwd=seed)
    git("commit", "-qm", "init", cwd=seed)
    root = (base / "proj").resolve()
    root.mkdir()
    git("clone", "-q", "--bare", str(seed), str(root / ".git"), cwd=base)
    git("worktree", "add", "-q", str(root / "main"), "main", cwd=root)
    return root


def reset_workspace(container: Path) -> Path:
    """The container with an empty `workspace/{plans,specs}`."""
    workspace = container / "workspace"
    shutil.rmtree(workspace, ignore_errors=True)
    (workspace / "plans").mkdir(parents=True)
    (workspace / "specs").mkdir()
    return container
