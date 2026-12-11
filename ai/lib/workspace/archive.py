"""Move finished plans and specs into `archive/`, where the Plans panel and `plans list` stop showing them.

`archive_paths(paths, apply)` moves each document into the `archive/` directory under its kind
(`plans/x.md` to `plans/archive/x.md`); `finished(container)` names the live documents worth moving —
the `shipped` and `superseded` ones. Only a document whose frontmatter meets the contract and whose
status is in `core.workspace_docs.ARCHIVABLE` moves, so what is hidden is work that is no longer
live and a document that needs attention is never filed away. The frontmatter is not touched: an
archived document is the same document in another directory, and a `shipped` one still names its PR.

The move is a rename within one directory tree, so it is atomic and keeps the file's bytes, mode and
modification time (the panel orders by it). It never replaces a file already in `archive/`. Without
`apply` nothing moves and each result says what would.

A plan or spec that quotes another document's path (`specs/x.md`) is left pointing at the old place;
`Result.stale_refs` names those documents so the caller can say so, leaving out any that the same call
archives too, since nobody follows a path out of the archive. A plan's own `spec:` field is a
bare filename the lister resolves into `archive/`, so it needs no repair.

Public: `Outcome`, `Result`, `archive_paths`, `finished`.
"""

# doc-group: platform

from __future__ import annotations

import os
import re
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path

import core.workspace_docs
import workspace.listing
from core.workspace_docs import ARCHIVE_DIRNAME, Kind


class Outcome(Enum):
    MOVED = "moved"
    WOULD_MOVE = "would move"
    ALREADY = "already archived"
    REFUSED = "refused"


@dataclass(frozen=True)
class Result:
    """What happened to one document; *reason* says why when it was refused."""

    path: str
    outcome: Outcome
    reason: str = ""
    status: str = ""
    # Live documents quoting the path this one left, as `<kind>/<name>`.
    stale_refs: tuple[str, ...] = ()


def finished(container: Path) -> list[Path]:
    """The live documents of *container*'s workspace that are `shipped` or `superseded`, in listing order."""
    done = {core.workspace_docs.Status.SHIPPED, core.workspace_docs.Status.SUPERSEDED}
    listing = workspace.listing.list_container(container)
    return [Path(d.path) for d in listing.docs if d.meta is not None and d.meta.status in done]


def archive_paths(paths: list[Path], apply: bool) -> list[Result]:
    """One `Result` per path of *paths*, a plan or spec file, in order; each is moved only when *apply*."""
    resolved = [Path(os.path.realpath(given)) for given in paths]
    results: list[Result] = []
    seen: set[Path] = set()
    for path in resolved:
        # A path named twice was handled by its first mention.
        results.append(Result(str(path), Outcome.ALREADY) if path in seen else _one(path, apply))
        seen.add(path)
    leaving = {(_workspace_of(path), _ref(path)) for path, r in zip(resolved, results, strict=True)
               if r.outcome in (Outcome.MOVED, Outcome.WOULD_MOVE)}
    return [replace(r, stale_refs=tuple(ref for ref in r.stale_refs if (_workspace_of(path), ref) not in leaving))
            for path, r in zip(resolved, results, strict=True)]


def _ref(path: Path) -> str:
    """How a document's path is quoted: `<kind>/<name>`."""
    return f"{path.parent.name}/{path.name}"


def _workspace_of(path: Path) -> Path | None:
    """The nearest ancestor of *path* named like a workspace, or None."""
    return next((p for p in path.parents if p.name == core.workspace_docs.WORKSPACE_DIRNAME), None)


def _one(path: Path, apply: bool) -> Result:
    def refused(reason: str, status: str = "") -> Result:
        return Result(str(path), Outcome.REFUSED, reason, status)

    workspace_dir = _workspace_of(path)
    kind = core.workspace_docs.kind_of(str(path), str(workspace_dir)) if workspace_dir else None
    if workspace_dir is None or kind is None:
        return refused("not a plan or spec directly in a workspace's plans/ or specs/")
    if core.workspace_docs.is_archived(str(path), str(workspace_dir)):
        return Result(str(path), Outcome.ALREADY)
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError as exc:
        return refused(f"cannot read: {exc}")
    parsed = core.workspace_docs.parse(kind, text, name=path.name)
    if parsed.meta is None or not parsed.ok:
        return refused("frontmatter or filename does not meet the contract; fix it first (plans check)")
    status = parsed.meta.status
    if status not in core.workspace_docs.ARCHIVABLE:
        allowed = ", ".join(sorted(s.value for s in core.workspace_docs.ARCHIVABLE))
        return refused(f"status is {status.value}; only {allowed} work is archived", status.value)
    dest = path.parent / ARCHIVE_DIRNAME / path.name
    if dest.exists():
        return refused(f"{dest} already exists", status.value)
    stale = _quoting(workspace_dir, kind, path)
    if not apply:
        return Result(str(path), Outcome.WOULD_MOVE, "", status.value, stale)
    try:
        dest.parent.mkdir(exist_ok=True)
        # link fails if dest appeared since the check above; rename would silently replace it.
        os.link(path, dest)
    except FileExistsError:
        return refused(f"{dest} already exists", status.value)
    except OSError as exc:
        return refused(f"cannot move: {exc}", status.value)
    try:
        path.unlink()
    except OSError as exc:
        # Leave one copy, not two: the document stays where it was.
        dest.unlink(missing_ok=True)
        return refused(f"cannot move: {exc}", status.value)
    return Result(str(dest), Outcome.MOVED, "", status.value, stale)


def _text(path: Path) -> str | None:
    try:
        return path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return None


def _quoting(workspace_dir: Path, kind: Kind, moved: Path) -> tuple[str, ...]:
    """The live documents of the workspace, other than *moved*, that quote `<kind>/<name>`."""
    needle = f"{kind.value}/{moved.name}"
    # Whole path only: not `myspecs/x.md`, not `specs/x.md.bak`.
    pattern = re.compile(rf"(?<![\w.-]){re.escape(needle)}(?![\w-]|\.\w)")
    live = [doc for each in Kind for doc in sorted((workspace_dir / each.value).glob("*.md")) if doc != moved]
    texts = {doc: _text(doc) for doc in live}
    return tuple(_ref(doc) for doc, text in texts.items() if text and pattern.search(text))
