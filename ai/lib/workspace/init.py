"""Give the plans and specs written before the frontmatter contract the block they lack.

`init_container(container, backup_dir)` finds every plan and spec in the container's workspace that
does not open with a frontmatter block, archived ones included, asks `workspace.legacy` what it can honestly say about it,
and either reports that (`backup_dir` None: a dry run, nothing read for writing) or prepends the
block. The block is `status`, `branch: n/a` and, for a plan that names an existing spec, `spec`.

A document that already opens with a block is never touched, valid or not: its block is something
the author wrote, and only a missing one can be added without overwriting it. Before a file changes
its original bytes are copied under `backup_dir`, because the workspace is outside every checkout and
git cannot give them back; a file that cannot be backed up is left as it was. The new text is judged
by `core.workspace_docs.parse` before it is written, the contract the write guards enforce, and
replaced atomically through `workspace.update.replace_text`.

Public: `Outcome`, `Result`, `init_container`.
"""

# doc-group: platform

from __future__ import annotations

import shutil
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import core.workspace_docs
import workspace.legacy
import workspace.listing
import workspace.update
from core.workspace_docs import Kind


class Outcome(Enum):
    ADDED = "added"
    WOULD_ADD = "would add"
    REFUSED = "refused"


@dataclass(frozen=True)
class Result:
    """What happened to one document; *reason* says why when it was refused."""

    repo: str
    kind: Kind
    path: str
    outcome: Outcome
    # None when the file could not be read, so nothing was proposed.
    proposal: workspace.legacy.Proposal | None
    reason: str = ""
    # True when the refusal is an I/O failure a later run may get past, not a fact about the content.
    retryable: bool = False


def init_container(container: Path, backup_dir: Path | None) -> list[Result]:
    """One `Result` per document of *container*'s workspace that has no frontmatter, in path order.

    With *backup_dir* None nothing is written and each result is `WOULD_ADD`. Otherwise each
    original is copied to `<backup_dir>/<kind>/<name>` (`<kind>/archive/<name>` for an archived one) and then replaced.
    """
    listing = workspace.listing.list_container(container, include_archived=True)
    specs = frozenset(d.name for d in listing.docs if d.kind is Kind.SPEC)
    unreadable = [_unreadable(container, err) for err in listing.errors]
    docs = list(listing.docs)
    held: list[Result] = []
    if any(_in_specs(container, err.path) for err in listing.errors):
        # Without the specs listing a plan's `spec:` cannot be told, so no plan is written.
        held = [Result(d.repo, d.kind, d.path, Outcome.REFUSED, None, "specs/ unreadable; plan left as it was", True)
                for d in docs if d.kind is Kind.PLAN]
        docs = [d for d in docs if d.kind is not Kind.PLAN]
    results = [_one(doc, specs, backup_dir) for doc in docs]
    return unreadable + held + [r for r in results if r is not None]


def _in_specs(container: Path, path: str) -> bool:
    p = Path(path)
    specs_dir = container / core.workspace_docs.WORKSPACE_DIRNAME / Kind.SPEC.value
    return p == specs_dir or specs_dir in p.parents


def _unreadable(container: Path, err: workspace.listing.ReadError) -> Result:
    kind = Kind.SPEC if _in_specs(container, err.path) else Kind.PLAN
    return Result(container.name, kind, err.path, Outcome.REFUSED, None, f"cannot read: {err.message}", True)


def _one(doc: workspace.listing.Doc, specs: frozenset[str], backup_dir: Path | None) -> Result | None:
    path = Path(doc.path)

    def result(outcome: Outcome, proposal: workspace.legacy.Proposal | None, reason: str = "") -> Result:
        return Result(doc.repo, doc.kind, doc.path, outcome, proposal, reason)

    try:
        raw = path.read_bytes()
    except OSError as exc:
        return Result(doc.repo, doc.kind, doc.path, Outcome.REFUSED, None, f"cannot read: {exc}", True)
    # Judged on the same lenient decode the lister uses, so a file it shows as lacking a block is
    # one this sees as lacking it; only writing needs the bytes to be valid UTF-8.
    text = raw.decode("utf-8", errors="replace")
    if not core.workspace_docs.lacks_frontmatter(text):
        return None
    proposal = workspace.legacy.propose(doc.kind, text, specs, doc.archived)
    try:
        original = raw.decode("utf-8")
    except UnicodeDecodeError:
        return result(Outcome.REFUSED, proposal, "not valid UTF-8; left as it was")
    new = _with_block(original, proposal)
    problems = core.workspace_docs.parse(doc.kind, new).problems
    if problems:
        return result(Outcome.REFUSED, proposal, "; ".join(p.message for p in problems))
    if backup_dir is None:
        return result(Outcome.WOULD_ADD, proposal)
    home = backup_dir / doc.kind.value
    saved = (home / core.workspace_docs.ARCHIVE_DIRNAME if doc.archived else home) / path.name
    try:
        _backup(path, saved)
    except OSError as exc:
        return Result(doc.repo, doc.kind, doc.path, Outcome.REFUSED, proposal, f"cannot back up: {exc}", True)
    try:
        workspace.update.replace_text(path, new)
    except OSError as exc:
        saved.unlink(missing_ok=True)
        return Result(doc.repo, doc.kind, doc.path, Outcome.REFUSED, proposal, f"cannot write: {exc}", True)
    return result(Outcome.ADDED, proposal)


def _with_block(original: str, proposal: workspace.legacy.Proposal) -> str:
    """*original* with the frontmatter block for *proposal* in front, in the file's own line ending."""
    bom = "\ufeff" if original.startswith("\ufeff") else ""
    body = original.removeprefix("\ufeff")
    first = body.splitlines(keepends=True)[:1]
    eol = "\r\n" if first and first[0].endswith("\r\n") else "\n"
    delimiter = core.workspace_docs.FRONTMATTER_DELIMITER
    fields = [f"status: {proposal.status.value}", f"branch: {core.workspace_docs.NOT_APPLICABLE}"]
    if proposal.spec:
        fields.append(f"spec: {proposal.spec}")
    block = eol.join([delimiter, *fields, delimiter]) + eol + eol
    return bom + block + body


def _backup(path: Path, dest: Path) -> None:
    """Copy *path* to *dest*, refusing to replace a copy already there."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        raise FileExistsError(f"{dest} already exists")
    shutil.copy2(path, dest)
