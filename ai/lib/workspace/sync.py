"""Move the plans and specs of one workspace to the status their pull requests settle.

`sync_container(container, backup_dir)` lists the live documents of the container's workspace,
asks GitHub once per distinct branch (`gh.branch_prs`), decides each document on its own
(`workspace.verdict`), and either reports what it would write (`backup_dir` None: a dry run) or writes
it through `workspace.update.update_doc`. A plan and its spec on one branch cost one call but are
decided one document at a time, so a `parked` sibling is never dragged along.

Only a document that is live (not archived), has valid frontmatter, a status of `draft`, `approved` or
`in-progress` and a real branch is asked about; the rest make no call. An invalid document is not
eligible and is the lister's to report.

Nothing a lookup could not settle is turned into an answer. A lookup that fails leaves its documents
undecided and counted as failed (`ChangeState.FAILED`); a failure that says the next call would fail too
(`gh.branch_prs.LookupStatus.STOP`) leaves every remaining document undecided and sets `stopped`, so
the caller stops asking other repositories; a repository-level error ends this repository only.

Public: `ChangeState`, `DocChange`, `ContainerSync`, `sync_container`.
"""

# doc-group: platform

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import core.workspace_docs
import gh.branch_prs
import git.topology
import workspace.listing
import workspace.origin
import workspace.update
import workspace.verdict
from core.workspace_docs import Status
from workspace.verdict import Verdict

_LIVE = frozenset({Status.DRAFT, Status.APPROVED, Status.IN_PROGRESS})


class ChangeState(StrEnum):
    # The evidence settled nothing to write; the verdict says why.
    REPORTED = "reported"
    # A dry run: this is what would be written.
    WOULD_UPDATE = "would update"
    UPDATED = "updated"
    # The document was already at the target when it was re-read.
    UNCHANGED = "unchanged"
    # The write was refused: the document changed since it was read, or its text is not valid.
    REFUSED = "refused"
    # The lookup that would have decided it failed.
    FAILED = "failed"


@dataclass(frozen=True)
class DocChange:
    """What happened to one eligible document; `verdict` is None when its lookup failed."""

    repo: str
    kind: core.workspace_docs.Kind
    name: str
    path: str
    status: Status
    verdict: Verdict | None
    reason: str
    state: ChangeState
    edit: workspace.update.Edit | None = None


@dataclass(frozen=True)
class ContainerSync:
    """What one container's sync did. `skipped` says why a repository with eligible documents was not asked."""

    repo: str
    changes: tuple[DocChange, ...] = ()
    skipped: str = ""
    # Set when a failure says the next call would fail too; the caller should stop asking.
    stopped: str = ""
    # Files in the workspace that could not be read.
    unreadable: int = 0


def _eligible(doc: workspace.listing.Doc) -> bool:
    meta = doc.meta
    return meta is not None and meta.status in _LIVE and meta.has_branch


def _change(doc: workspace.listing.Doc, verdict: Verdict | None, reason: str, state: ChangeState,
            edit: workspace.update.Edit | None = None) -> DocChange:
    assert doc.meta is not None
    return DocChange(doc.repo, doc.kind, doc.name, doc.path, doc.meta.status, verdict, reason, state, edit)


def _failed(docs: list[workspace.listing.Doc], reason: str) -> list[DocChange]:
    return [_change(doc, None, reason, ChangeState.FAILED) for doc in docs]


def _write(doc: workspace.listing.Doc, decision: workspace.verdict.Decision, backup_dir: Path | None) -> DocChange:
    edit, meta = decision.edit, doc.meta
    assert edit is not None and meta is not None
    if backup_dir is None:
        return _change(doc, decision.verdict, decision.reason, ChangeState.WOULD_UPDATE, edit)
    expected = workspace.update.Expected(meta.status, meta.branch, meta.pr)
    result = workspace.update.update_doc(Path(doc.path), doc.kind, edit, expected=expected, backup=backup_dir)
    state = {
        workspace.update.Outcome.UPDATED: ChangeState.UPDATED,
        workspace.update.Outcome.UNCHANGED: ChangeState.UNCHANGED,
        workspace.update.Outcome.REFUSED: ChangeState.REFUSED,
    }[result.outcome]
    reason = f"{decision.reason}; {result.reason}" if result.reason else decision.reason
    return _change(doc, decision.verdict, reason, state, edit)


def _decide_doc(doc: workspace.listing.Doc, lookups: dict[str, gh.branch_prs.PullLookup],
                default_base: str, backup_dir: Path | None) -> DocChange:
    meta = doc.meta
    assert meta is not None
    for branch in meta.branches:
        lookup = lookups[branch]
        if lookup.status is not gh.branch_prs.LookupStatus.ANSWER:
            return _change(doc, None, f"lookup of {branch} failed: {lookup.detail}", ChangeState.FAILED)
    seen: dict[int, gh.branch_prs.PullSummary] = {}
    truncated = False
    for branch in meta.branches:
        lookup = lookups[branch]
        truncated = truncated or lookup.truncated
        for pull in lookup.pulls:
            seen.setdefault(pull.number, pull)
    doc_date = meta.created or doc.derived.date
    decision = workspace.verdict.decide(meta, doc_date, tuple(seen.values()), truncated, default_base)
    if decision.edit is None:
        return _change(doc, decision.verdict, decision.reason, ChangeState.REPORTED)
    return _write(doc, decision, backup_dir)


def _distinct_branches(docs: list[workspace.listing.Doc]) -> list[str]:
    seen: dict[str, None] = {}
    for doc in docs:
        assert doc.meta is not None
        for branch in doc.meta.branches:
            seen.setdefault(branch, None)
    return list(seen)


def _branches_ready(doc: workspace.listing.Doc, lookups: dict[str, gh.branch_prs.PullLookup]) -> bool:
    assert doc.meta is not None
    ok = (gh.branch_prs.LookupStatus.ANSWER, gh.branch_prs.LookupStatus.BAD_RESPONSE)
    return all(b in lookups and lookups[b].status in ok for b in doc.meta.branches)


def _decide_or_fail(doc: workspace.listing.Doc, lookups: dict[str, gh.branch_prs.PullLookup],
                    default_base: str, backup_dir: Path | None, reason: str) -> DocChange:
    if _branches_ready(doc, lookups):
        return _decide_doc(doc, lookups, default_base, backup_dir)
    return _change(doc, None, reason, ChangeState.FAILED)


def sync_container(container: Path, backup_dir: Path | None) -> ContainerSync:
    """Decide, and with *backup_dir* write, every eligible document of *container*'s workspace.

    With *backup_dir* None nothing is written. Otherwise each original is saved under it just
    before it is replaced, and the directory is only created when something is.
    """
    listing = workspace.listing.list_container(container)
    unreadable = len(listing.errors)
    eligible = [doc for doc in listing.docs if _eligible(doc)]
    if not eligible:
        return ContainerSync(container.name, unreadable=unreadable)
    target = workspace.origin.repo_target(container)
    if not target.ok:
        return ContainerSync(container.name, skipped=target.reason, unreadable=unreadable)
    default_base = git.topology.default_branch(cwd=container)
    lookups: dict[str, gh.branch_prs.PullLookup] = {}
    for branch in _distinct_branches(eligible):
        lookup = gh.branch_prs.lookup_branch(target.slug, branch)
        lookups[branch] = lookup
        if lookup.status in (gh.branch_prs.LookupStatus.ANSWER, gh.branch_prs.LookupStatus.BAD_RESPONSE):
            continue
        reason = f"lookup of {branch} failed: {lookup.detail}"
        # A repository-level error or a stop: the next lookup would fail too, so what is left is undecided.
        changes = [_decide_or_fail(doc, lookups, default_base, backup_dir, reason) for doc in eligible]
        stopped = reason if lookup.status is gh.branch_prs.LookupStatus.STOP else ""
        return ContainerSync(container.name, tuple(changes), stopped=stopped, unreadable=unreadable)
    changes = [_decide_doc(doc, lookups, default_base, backup_dir) for doc in eligible]
    return ContainerSync(container.name, tuple(changes), unreadable=unreadable)
