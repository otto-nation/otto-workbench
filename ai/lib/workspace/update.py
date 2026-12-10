"""Move the plans and specs naming a branch to a new `status` and `pr`.

`set_fields(container, branch, edit)` finds every plan and spec in the container's workspace
whose frontmatter `branch` is *branch* and rewrites its `status` and `pr` lines, leaving every
other line as it was. This is how a document's state follows its work: the PR opens and the
documents name it, the PR merges and they are `shipped`.

The rewritten text is judged by `core.workspace_docs.parse` — the contract the write guards
use — before anything is written, so an update the contract refuses (`shipped` with no `pr`)
leaves that file untouched and says why. A
file is replaced atomically, keeping its mode. A sentinel branch (`not-created`, `n/a`) names
no branch and would match every draft, so it is refused rather than searched for.

A rewrite that keeps the original first copies it under the state root's `workspace-backup/`, in the
layout `backup_dir` names, because the workspace is outside every checkout and git cannot give it back.
Every command that replaces a document and keeps the original uses these helpers, so a backup is found the same way whichever wrote it.

Public: `Edit`, `Outcome`, `Update`, `set_fields`, `validate`, `replace_text`, `BACKUP_DIRNAME`,
`backup_stamp`, `backup_dir`, `backup_file`.
"""

# doc-group: platform

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path

import core.serde
import core.workbench_paths
import core.workspace_docs
import workspace.listing


BACKUP_DIRNAME = "workspace-backup"


@dataclass(frozen=True)
class Edit:
    """The fields to set; a field left None is not touched."""

    status: core.workspace_docs.Status | None = None
    pr: int | None = None


class Outcome(Enum):
    UPDATED = "updated"
    UNCHANGED = "unchanged"
    REFUSED = "refused"


@dataclass(frozen=True)
class Update:
    """What happened to one document; *reason* says why when it was refused."""

    path: str
    outcome: Outcome
    reason: str = ""


def validate(branch: str, edit: Edit) -> None:
    """Raise ValueError for a sentinel branch or an empty edit."""
    if branch in (core.workspace_docs.NOT_CREATED, core.workspace_docs.NOT_APPLICABLE):
        raise ValueError(f"'{branch}' names no branch; give the branch a document names")
    if edit.status is None and edit.pr is None:
        raise ValueError("nothing to set: give a status or a pr")


def set_fields(container: Path, branch: str, edit: Edit) -> list[Update]:
    """Apply *edit* to every plan and spec in *container* naming *branch*; one `Update` each.

    Raises ValueError for a sentinel branch or an empty edit, before reading anything.
    """
    validate(branch, edit)
    listing = workspace.listing.list_container(container)
    unreadable = [Update(err.path, Outcome.REFUSED, f"cannot read: {err.message}") for err in listing.errors]
    return unreadable + [_apply(doc, edit) for doc in listing.docs
                         if doc.meta is not None and doc.meta.branch == branch]


def _apply(doc: workspace.listing.Doc, edit: Edit) -> Update:
    path = Path(doc.path)
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return Update(doc.path, Outcome.REFUSED, f"cannot read: {exc}")
    new = _rewritten(text, edit)
    problems = core.workspace_docs.parse(doc.kind, new).problems
    if problems:
        return Update(doc.path, Outcome.REFUSED, "; ".join(p.message for p in problems))
    if new == text:
        return Update(doc.path, Outcome.UNCHANGED)
    try:
        replace_text(path, new)
    except OSError as exc:
        return Update(doc.path, Outcome.REFUSED, f"cannot write: {exc}")
    return Update(doc.path, Outcome.UPDATED)


def _rewritten(text: str, edit: Edit) -> str:
    """*text* with `status` and `pr` set in its frontmatter block, which the caller has seen is valid."""
    lines = text.splitlines(keepends=True)
    eol = "\r\n" if lines[0].endswith("\r\n") else "\n"
    end = next(i for i, line in enumerate(lines[1:], 1)
               if line.rstrip() == core.workspace_docs.FRONTMATTER_DELIMITER)
    wanted = {}
    if edit.status is not None:
        wanted["status"] = edit.status.value
    if edit.pr is not None:
        wanted["pr"] = str(edit.pr)
    for key, value in wanted.items():
        index = next((i for i in range(1, end) if lines[i].partition(":")[0] == key), None)
        if index is None:
            lines.insert(end, f"{key}: {value}{eol}")
            end += 1
        else:
            lines[index] = f"{key}: {value}{eol}"
    return "".join(lines)


def replace_text(path: Path, text: str) -> None:
    """Write *text* over *path* through a sibling temp file, keeping the file's mode."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        shutil.copymode(path, tmp)
        core.serde.replace_file(Path(tmp), path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def backup_stamp() -> str:
    """The UTC time, to the second, naming one run's backup directory."""
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def backup_dir(container: Path, stamp: str) -> Path:
    """`<state>/workspace-backup/<repo>-<hash>/<stamp>`: where one run saves what it is about to replace.

    The hash is of the container's resolved path, so two same-named containers do not share a directory.
    """
    resolved = container.resolve()
    digest = hashlib.sha256(str(resolved).encode()).hexdigest()[:8]
    return core.workbench_paths.state_dir() / BACKUP_DIRNAME / f"{resolved.name}-{digest}" / stamp


def backup_file(path: Path, dest: Path) -> None:
    """Copy *path* to *dest*, refusing to replace a copy already there."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise FileExistsError(f"{dest} already exists")
    shutil.copy2(path, dest)
