"""Give the plans and specs written before the frontmatter contract the block they lack.

`init_container(container, backup_dir)` finds every plan and spec in the container's workspace that
does not open with a frontmatter block (or lacks `created:` / has a legacy filename), archived ones
included, asks `workspace.legacy` what it can honestly say about it, and either reports that
(`backup_dir` None: a dry run, nothing read for writing) or updates the file. The block for a legacy
document is `status`, `branch: n/a`, `created`, and for a plan that names an existing spec, `spec`.

Before a file changes its original bytes are copied under `backup_dir`, because the workspace is
outside every checkout and git cannot give them back; a file that cannot be backed up is left as it
was. The new text and filename are judged by `core.workspace_docs.parse` before anything is written,
the contract the write guards enforce, and replaced atomically through `workspace.update.replace_text`.

Public: `Outcome`, `Result`, `init_container`.
"""

# doc-group: platform

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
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


def _target_names_in_dir(names: list[str]) -> dict[str, str]:
    taken = {name for name in names if core.workspace_docs.check_name(name) is None}
    result: dict[str, str] = {}
    for name in sorted(names):
        if name in taken:
            result[name] = name
            continue
        target, _ = core.workspace_docs.normalize_name(name)
        if target not in taken and core.workspace_docs.check_name(target) is None:
            taken.add(target)
            result[name] = target
        else:
            result[name] = name
    return result


def _target_names(docs: tuple[workspace.listing.Doc, ...]) -> dict[tuple[Kind, bool, str], str]:
    by_dir: dict[tuple[Kind, bool], list[str]] = {}
    for doc in docs:
        by_dir.setdefault((doc.kind, doc.archived), []).append(doc.name)
    mapping: dict[tuple[Kind, bool, str], str] = {}
    for (kind, archived), names in by_dir.items():
        for name, target in _target_names_in_dir(names).items():
            mapping[(kind, archived, name)] = target
    return mapping


def init_container(container: Path, backup_dir: Path | None) -> list[Result]:
    """One `Result` per document of *container*'s workspace that needs a block, `created`, or rename.

    With *backup_dir* None nothing is written and each result is `WOULD_ADD`. Otherwise each
    original is copied to `<backup_dir>/<kind>/<name>` (`<kind>/archive/<name>` for an archived one) and then replaced.
    """
    listing = workspace.listing.list_container(container, include_archived=True)
    targets = _target_names(listing.docs)
    spec_targets = {d.name: targets[(d.kind, d.archived, d.name)] for d in listing.docs if d.kind is Kind.SPEC}
    specs = frozenset(spec_targets.values())
    unreadable = [_unreadable(container, err) for err in listing.errors]
    docs = list(listing.docs)
    held: list[Result] = []
    if any(_in_specs(container, err.path) for err in listing.errors):
        # Without the specs listing a plan's `spec:` cannot be told, so no plan is written.
        held = [Result(d.repo, d.kind, d.path, Outcome.REFUSED, None, "specs/ unreadable; plan left as it was", True)
                for d in docs if d.kind is Kind.PLAN]
        docs = [d for d in docs if d.kind is not Kind.PLAN]
    results = [_one(doc, targets[(doc.kind, doc.archived, doc.name)], specs, spec_targets, backup_dir) for doc in docs]
    return unreadable + held + [r for r in results if r is not None]


def _in_specs(container: Path, path: str) -> bool:
    p = Path(path)
    specs_dir = container / core.workspace_docs.WORKSPACE_DIRNAME / Kind.SPEC.value
    return p == specs_dir or specs_dir in p.parents


def _unreadable(container: Path, err: workspace.listing.ReadError) -> Result:
    kind = Kind.SPEC if _in_specs(container, err.path) else Kind.PLAN
    return Result(container.name, kind, err.path, Outcome.REFUSED, None, f"cannot read: {err.message}", True)


def _created_for(name: str, mtime: int) -> str:
    _, extracted = core.workspace_docs.normalize_name(name)
    if extracted:
        return extracted
    return datetime.fromtimestamp(mtime, tz=timezone.utc).strftime("%Y-%m-%d")


def _parse_status_or_none(raw: str) -> core.workspace_docs.Status | None:
    try:
        return core.workspace_docs.Status(raw)
    except ValueError:
        return None


def _normalized_spec_value(raw: str, specs: frozenset[str], spec_targets: dict[str, str]) -> str:
    canon, _ = core.workspace_docs.normalize_name(raw)
    if raw in spec_targets:
        return spec_targets[raw]
    if canon in specs:
        return canon
    return raw


def _upgrade_existing_block(
    text: str, created: str, specs: frozenset[str], spec_targets: dict[str, str],
) -> tuple[str, workspace.legacy.Proposal] | None:
    lines = text.removeprefix("\ufeff").splitlines(keepends=True)
    if not lines or lines[0].rstrip() != core.workspace_docs.FRONTMATTER_DELIMITER:
        return None
    end = next((i for i, line in enumerate(lines[1:], 1)
                if line.rstrip() == core.workspace_docs.FRONTMATTER_DELIMITER), None)
    if end is None:
        return None
    eol = "\r\n" if lines[0].endswith("\r\n") else "\n"
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    has_created = False
    spec_val: str | None = None
    status_val: core.workspace_docs.Status | None = None
    invalid_status = False
    for i in range(1, end):
        key, sep, raw_val = lines[i].partition(":")
        k, v = key.strip(), raw_val.strip().strip("'\"")
        if sep and k == "created":
            has_created = True
        elif sep and k == "status":
            status_val = _parse_status_or_none(v)
            invalid_status = status_val is None
        elif sep and k == "spec":
            spec_val = _normalized_spec_value(v, specs, spec_targets)
            lines[i] = f"spec: {spec_val}{eol}"
    if status_val is None or invalid_status:
        return None
    if not has_created:
        insert_at = next((i + 1 for i in range(1, end) if lines[i].partition(":")[0].strip() == "branch"), end)
        lines.insert(insert_at, f"created: {created}{eol}")
    proposal = workspace.legacy.Proposal(status_val, workspace.legacy.Basis.STATUS_LINE, "", spec_val)
    return bom + "".join(lines), proposal


def _collision_result(doc: workspace.listing.Doc, current_name: str, target_name: str) -> Result | None:
    if core.workspace_docs.check_name(current_name) is None or target_name != current_name:
        return None
    wanted, _ = core.workspace_docs.normalize_name(current_name)
    return Result(doc.repo, doc.kind, doc.path, Outcome.REFUSED, None,
                  f"cannot rename: {wanted} is already taken", False)


def _one(doc: workspace.listing.Doc, target_name: str, specs: frozenset[str],
         spec_targets: dict[str, str], backup_dir: Path | None) -> Result | None:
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
    created = _created_for(path.name, doc.mtime)
    lacks = core.workspace_docs.lacks_frontmatter(text)
    if not lacks and core.workspace_docs.parse(doc.kind, text, name=path.name).ok and target_name == path.name:
        return _collision_result(doc, path.name, target_name)
    proposal: workspace.legacy.Proposal | None = None
    if lacks:
        proposal = workspace.legacy.propose(doc.kind, text, specs, doc.archived)
    try:
        original = raw.decode("utf-8")
    except UnicodeDecodeError:
        return result(Outcome.REFUSED, proposal, "not valid UTF-8; left as it was")
    if lacks:
        assert proposal is not None
        new = _with_block(original, proposal, created)
    else:
        upgraded = _upgrade_existing_block(original, created, specs, spec_targets)
        if upgraded is None:
            return None
        new, proposal = upgraded
        if new == original and target_name == path.name:
            return _collision_result(doc, path.name, target_name)
    problems = core.workspace_docs.parse(doc.kind, new, name=target_name).problems
    if problems:
        if not lacks and core.workspace_docs.check_name(path.name) is None:
            return None
        return Result(doc.repo, doc.kind, doc.path, Outcome.REFUSED, proposal,
                      "; ".join(p.message for p in problems), False)
    if backup_dir is None:
        return result(Outcome.WOULD_ADD, proposal)
    home = backup_dir / doc.kind.value
    saved = (home / core.workspace_docs.ARCHIVE_DIRNAME if doc.archived else home) / path.name
    try:
        workspace.update.backup_file(path, saved)
    except OSError as exc:
        return Result(doc.repo, doc.kind, doc.path, Outcome.REFUSED, proposal, f"cannot back up: {exc}", True)
    dest = path.parent / target_name
    try:
        workspace.update.replace_text(path, new, dest, doc.mtime)
    except OSError as exc:
        saved.unlink(missing_ok=True)
        return Result(doc.repo, doc.kind, doc.path, Outcome.REFUSED, proposal, f"cannot write: {exc}", True)
    return result(Outcome.ADDED, proposal)


def _with_block(original: str, proposal: workspace.legacy.Proposal, created: str) -> str:
    """*original* with the frontmatter block for *proposal* in front, in the file's own line ending."""
    bom = "\ufeff" if original.startswith("\ufeff") else ""
    body = original.removeprefix("\ufeff")
    first = body.splitlines(keepends=True)[:1]
    eol = "\r\n" if first and first[0].endswith("\r\n") else "\n"
    delimiter = core.workspace_docs.FRONTMATTER_DELIMITER
    fields = [
        f"status: {proposal.status.value}",
        f"branch: {core.workspace_docs.NOT_APPLICABLE}",
        f"created: {created}",
    ]
    if proposal.spec:
        fields.append(f"spec: {proposal.spec}")
    block = eol.join([delimiter, *fields, delimiter]) + eol + eol
    return bom + block + body

