"""Whether *cwd* is a repository listed in `queue.heavy_repos`.

The name is the parent of `--git-common-dir`, matching `queue-guard-check`.
"""

# doc-group: queue

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import git.client
from config.workbench_config import load_config


def repo_name(cwd: str | Path) -> str | None:
    """The repository name `queue.heavy_repos` matches, or None outside a repo."""
    common = git.client.out(
        "rev-parse", "--path-format=absolute", "--git-common-dir", cwd=cwd,
    )
    if not common:
        return None
    return Path(common).parent.name


def is_listed(cwd: str | Path, repos: Sequence[str] | None = None) -> bool:
    """Exact membership of `repo_name(cwd)` in *repos* (or config, if omitted)."""
    if repos is None:
        repos = load_config().queue.heavy_repos
    name = repo_name(cwd)
    return name is not None and name in repos
