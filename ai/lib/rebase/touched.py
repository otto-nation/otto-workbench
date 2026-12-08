"""Whether later commits have touched recorded one-sided or stale files."""

# doc-group: platform

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import git.client


def touches(wt: str, files: list[str], rev: str, *, since: str = "") -> bool:
    """Whether commits in *rev* changed every one of *files*."""
    if not files:
        return False
    names = _names(wt, rev, since=since)
    return names is not None and set(files) <= names


def remaining(
    wt: str,
    files: list[str],
    local: str,
    *,
    rebase_head: str = "",
    created_at: str = "",
    remote_sha: str = "",
    pre_rebase_head: str = "",
) -> list[str]:
    """Files among *files* that no later commit has touched, in *files* order.

    A later commit is one after *rebase_head* (when set) or after *created_at*.
    When that cannot be judged, every file is returned so the record still
    prints.
    """
    if not files:
        return []
    changed = _later_changed(
        wt, local,
        rebase_head=rebase_head, created_at=created_at,
        remote_sha=remote_sha, pre_rebase_head=pre_rebase_head,
    )
    if changed is None:
        return list(files)
    return [f for f in files if f not in changed]


def stale_resolved(
    wt: str,
    files: list[str],
    local: str,
    *,
    rebase_head: str = "",
    created_at: str = "",
    remote_sha: str = "",
    pre_rebase_head: str = "",
) -> bool:
    """Whether every file in *files* was changed by a commit after the finding."""
    if not files:
        return False
    changed = _later_changed(
        wt, local,
        rebase_head=rebase_head, created_at=created_at,
        remote_sha=remote_sha, pre_rebase_head=pre_rebase_head,
    )
    return changed is not None and set(files) <= changed


def _later_changed(
    wt: str,
    local: str,
    *,
    rebase_head: str,
    created_at: str,
    remote_sha: str,
    pre_rebase_head: str,
) -> set[str] | None:
    """Names a later commit changed, or None when nothing later can be judged."""
    if not wt or not local or not Path(wt).is_dir():
        return None
    if rebase_head:
        if local == rebase_head:
            return None
        if not git.client.ok(
            "merge-base", "--is-ancestor", rebase_head, local, cwd=wt,
        ):
            return None
        return _names(wt, f"{rebase_head}..{local}")
    if not created_at or local in (remote_sha, pre_rebase_head):
        return None
    committed_at = git.client.out("log", "-1", "--format=%cI", local, cwd=wt)
    try:
        later = datetime.fromisoformat(committed_at) > datetime.fromisoformat(created_at)
    except ValueError:
        return None
    if not later:
        return None
    # git log --since truncates to whole seconds and is inclusive (>=),
    # so the rebase/merge commit from the same wall-clock second as created_at
    # would otherwise count as a later change of every file it touched.
    since = f"@{int(datetime.fromisoformat(created_at).timestamp()) + 1}"
    return _names(wt, local, since=since)


def _names(wt: str, rev: str, *, since: str = "") -> set[str] | None:
    args = ["log", "--format=", "--name-only"]
    if since:
        args.append(f"--since={since}")
    r = git.client.run(*args, rev, cwd=wt)
    if not r.ok:
        return None
    return set(r.stdout.split("\n"))
