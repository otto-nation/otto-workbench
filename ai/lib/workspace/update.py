"""Move the plans and specs naming a branch to a new `status` and `pr`.

`set_fields(container, branch, edit)` finds every plan and spec in the container's workspace
whose frontmatter `branch` list includes *branch* and rewrites its `status` and `pr` lines, leaving every
other line as it was. This is how a document's state follows its work: the PR opens and the
documents name it, the PR merges and they are `shipped`.

The rewritten text is judged by `core.workspace_docs.parse` — the contract the write guards
use — before anything is written, so an update the contract refuses (`shipped` with no `pr`)
leaves that file untouched and says why. `update_doc` does one document, reading it afresh and,
for a caller that decided from an earlier read, refusing when the document has changed since. A
file is replaced atomically, keeping its mode. A sentinel branch (`not-created`, `n/a`) names
no branch and would match every draft, so it is refused rather than searched for.

A rewrite that keeps the original first copies it under the state root's `workspace-backup/`, in the
layout `backup_dir` names, because the workspace is outside every checkout and git cannot give it back.
Every command that replaces a document and keeps the original uses these helpers, so a backup is found the same way whichever wrote it.

Public: `Edit`, `Expected`, `Outcome`, `Update`, `set_fields`, `update_doc`, `validate`, `replace_text`,
`BACKUP_DIRNAME`, `backup_stamp`, `backup_dir`, `backup_file`, `backup_bytes`.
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
    pr: int | str | None = None
    # When True, a multi-branch document appends `pr` to its existing `pr` list instead of replacing it.
    append_pr: bool = False


@dataclass(frozen=True)
class Expected:
    """The frontmatter a caller decided on; `pr` is the string `DocMeta` holds."""

    status: core.workspace_docs.Status
    branch: str
    pr: str | None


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
    return unreadable + [update_doc(Path(doc.path), doc.kind, edit) for doc in listing.docs
                         if doc.meta is not None and branch in doc.meta.branches]


def update_doc(
    path: Path,
    kind: core.workspace_docs.Kind,
    edit: Edit,
    *,
    expected: Expected | None = None,
    backup: Path | None = None,
) -> Update:
    """Apply *edit* to the document at *path*, judged against what is on disk now.

    The file is read here, so a caller that decided from an earlier read — over the network, say —
    does not overwrite what changed meanwhile: the fresh text is what is rewritten, and a body edit
    saved in between survives. With *expected* the fresh frontmatter must still be what the caller
    decided on, else the update is refused; a document already at the target (`status` and `pr`
    after the edit) is returned unchanged first, since someone else got there. With *backup* the
    bytes just read are saved to `<backup>/<kind>/<name>` before the replace, so the copy is exactly
    the version that was edited.
    """
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return Update(str(path), Outcome.REFUSED, f"cannot read: {exc}")
    parsed = core.workspace_docs.parse(kind, text, name=path.name)
    if parsed.meta is None:
        return Update(str(path), Outcome.REFUSED, "; ".join(p.message for p in parsed.problems))
    if expected is not None and _changed_meanwhile(parsed.meta, expected, edit):
        return Update(str(path), Outcome.REFUSED, "changed since it was read; left as it is")
    new = _rewritten(text, edit, parsed.meta)
    problems = core.workspace_docs.parse(kind, new, name=path.name).problems
    if problems:
        return Update(str(path), Outcome.REFUSED, "; ".join(p.message for p in problems))
    if new == text:
        return Update(str(path), Outcome.UNCHANGED)
    saved = backup / kind.value / path.name if backup is not None else None
    try:
        if saved is not None:
            backup_bytes(raw, saved)
        replace_text(path, new)
    except OSError as exc:
        # A copy of a version that was never replaced would block a retry (exclusive create).
        if saved is not None and not isinstance(exc, FileExistsError):
            saved.unlink(missing_ok=True)
        return Update(str(path), Outcome.REFUSED, f"cannot write: {exc}")
    return Update(str(path), Outcome.UPDATED)


def _merged_pr(meta: core.workspace_docs.DocMeta, edit: Edit) -> str | None:
    if edit.pr is None:
        return meta.pr
    given = [part.strip() for part in str(edit.pr).split(",") if part.strip()]
    if not (edit.append_pr and len(meta.branches) > 1 and meta.prs):
        return ", ".join(given)
    combined = list(meta.prs) + [p for p in given if p not in meta.prs]
    return ", ".join(combined)


def _changed_meanwhile(meta: core.workspace_docs.DocMeta, expected: Expected, edit: Edit) -> bool:
    """Whether *meta* is neither what was *expected* nor already at the target of *edit*.

    A document already at the target was moved by someone else to where this was heading, which is
    not a conflict; the rewrite then changes nothing and the caller sees UNCHANGED.
    """
    target_status = edit.status if edit.status is not None else meta.status
    target_pr = _merged_pr(meta, edit)
    if (meta.status, meta.pr) == (target_status, target_pr):
        return False
    return (meta.status, meta.branch, meta.pr) != (expected.status, expected.branch, expected.pr)


def _rewritten(text: str, edit: Edit, meta: core.workspace_docs.DocMeta) -> str:
    """*text* with `status` and `pr` set in its frontmatter block, which the caller has seen is valid."""
    lines = text.splitlines(keepends=True)
    eol = "\r\n" if lines[0].endswith("\r\n") else "\n"
    end = next(i for i, line in enumerate(lines[1:], 1)
               if line.rstrip() == core.workspace_docs.FRONTMATTER_DELIMITER)
    wanted = {}
    if edit.status is not None:
        wanted["status"] = edit.status.value
    if edit.pr is not None:
        pr_val = _merged_pr(meta, edit)
        assert pr_val is not None
        wanted["pr"] = pr_val
    for key, value in wanted.items():
        index = next((i for i in range(1, end) if lines[i].partition(":")[0] == key), None)
        if index is None:
            lines.insert(end, f"{key}: {value}{eol}")
            end += 1
        else:
            lines[index] = f"{key}: {value}{eol}"
    return "".join(lines)


def _same_entry(left: Path, right: Path) -> bool:
    try:
        return os.path.samestat(os.lstat(left), os.lstat(right))
    except OSError:
        return False


def _link_and_unlink(tmp_path: Path, path: Path, dest: Path) -> None:
    os.link(tmp_path, dest)
    tmp_path.unlink()
    try:
        path.unlink()
    except OSError:
        dest.unlink()
        raise


def _replace_then_rename(tmp_path: Path, path: Path, dest: Path) -> None:
    """Write through *path*, then rename it to *dest*.

    *path* and *dest* differ only by case. On a case-insensitive filesystem they
    are the same directory entry, so linking *tmp_path* onto *dest* raises
    FileExistsError (EEXIST). Replace the bytes first, then rename; Darwin and
    APFS accept a same-file case change.
    """
    core.serde.replace_file(tmp_path, path)
    os.rename(path, dest)


def replace_text(path: Path, text: str, dest: Path | None = None, mtime: int | float | None = None) -> None:
    """Write *text* over *path* (or *dest*) through a sibling temp file, keeping the file's mode."""
    dest = path if dest is None else dest
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        shutil.copymode(path, tmp)
        if mtime is not None:
            os.utime(tmp, (mtime, mtime))
        if dest == path:
            core.serde.replace_file(tmp_path, path)
        elif (
            path.parent == dest.parent
            and path.name.casefold() == dest.name.casefold()
            and _same_entry(path, dest)
        ):
            _replace_then_rename(tmp_path, path, dest)
        else:
            _link_and_unlink(tmp_path, path, dest)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def backup_stamp() -> str:
    """`<UTC time to the second>-<pid>`, naming one run's backup directory.

    The process id keeps two runs in one second apart: a backup never replaces a copy already there.
    """
    return f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{os.getpid()}"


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


def backup_bytes(data: bytes, dest: Path) -> None:
    """Write *data* to *dest*, refusing to replace a copy already there."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "xb") as f:
        f.write(data)
