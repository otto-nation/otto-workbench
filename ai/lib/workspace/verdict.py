"""What GitHub's pull requests on a document's branches say about one plan or spec: the decision table.

`decide(meta, doc_date, pulls, truncated, default_base)` is a pure function from one document's
frontmatter and the pull requests on its branches to a `Decision`: a `Verdict`, the reason in words,
and the `workspace.update.Edit` to write, or None when the evidence settles nothing to write.
Everything it cannot settle is reported, never written.

A document ships once every recorded PR is merged into the default branch and every listed branch is
covered by a merged PR's `head_ref`. It stays `in-progress` while any recorded PR is open.
`closed-unmerged` if any recorded PR closed unmerged. `ambiguous` when another PR is open on a
branch or any listed branch still lacks a merged PR.

With a recorded `pr` (`N`, or several):

| GitHub says | Verdict | Write |
|---|---|---|
| every recorded PR merged into the default branch, every listed branch covered, no other PR open | shipped | `status: shipped` |
| recorded PRs merged but another is open, or into another base, or a listed branch lacks a merged PR | ambiguous | none |
| any recorded PR open | in-progress | `status: in-progress`, if it was draft or approved |
| any recorded PR closed unmerged | closed-unmerged | none |
| a recorded PR is not among the branches' PRs | conflict (ambiguous if the page was full) | none |

With no `pr` recorded:

| GitHub says | Verdict | Write |
|---|---|---|
| no PR | no-pr | none |
| only closed-unmerged PRs | closed-unmerged | none |
| a full page | ambiguous | none |
| exactly one open and none merged | in-progress | `status: in-progress`, `pr` |
| exactly one merged into the default branch and none open, merged after the document was written | shipped | `status: shipped`, `pr` |
| several merged covering every listed branch, none open | shipped | `status: shipped`, `pr` |
| that one merged PR, but the document is undated or the PR merged before it, or into another base | ambiguous | none |
| two or more open, or open and merged, or two or more merged that do not cover every listed branch | ambiguous | none |

"After the document was written" is `merged_at`'s date no earlier than `doc_date` (`DocMeta.created`,
or the legacy filename date when absent) minus one day (`merged_at` is UTC and the filename local).
A PR that merged before the document existed cannot be its delivery, and this stops a reused branch
name from shipping a new plan. It is tested on `merged_at`, not `created_at`: a long-lived PR is
opened long before the document that later describes it. An open PR is live work, so it needs no
such test. A prefix that is not a real calendar date is undated.

Public: `Verdict`, `Decision`, `decide`.
"""

# doc-group: platform

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum

import core.workspace_docs
import workspace.update
from core.workspace_docs import Status
from gh.branch_prs import PullState, PullSummary

_DATE_CHARS = 10
_SLACK = timedelta(days=1)


class Verdict(StrEnum):
    SHIPPED = "shipped"
    IN_PROGRESS = "in-progress"
    NO_PR = "no-pr"
    CLOSED_UNMERGED = "closed-unmerged"
    AMBIGUOUS = "ambiguous"
    CONFLICT = "conflict"


@dataclass(frozen=True)
class Decision:
    """The verdict, why, and the edit it settles (None when there is nothing to write)."""

    verdict: Verdict
    reason: str
    edit: workspace.update.Edit | None = None


def _day(stamp: str | None) -> date | None:
    """The calendar date at the front of *stamp* (a filename date or a UTC timestamp), else None."""
    try:
        return date.fromisoformat((stamp or "")[:_DATE_CHARS])
    except ValueError:
        return None


def _ship(pull: PullSummary, pr: int | None) -> Decision:
    return Decision(Verdict.SHIPPED, f"#{pull.number} merged",
                    workspace.update.Edit(status=Status.SHIPPED, pr=pr))


def _all_branches_covered(meta: core.workspace_docs.DocMeta, pulls: list[PullSummary]) -> bool:
    if len(meta.branches) <= 1:
        return True
    covered = {p.head_ref for p in pulls}
    return all(b in covered for b in meta.branches)


def _recorded(meta: core.workspace_docs.DocMeta, numbers: list[int], pulls: tuple[PullSummary, ...],
              truncated: bool, default_base: str) -> Decision:
    by_number = {p.number: p for p in pulls}
    missing = [n for n in numbers if n not in by_number]
    if missing:
        first = missing[0]
        if truncated:
            return Decision(Verdict.AMBIGUOUS, f"#{first} not found in a full page of pull requests")
        return Decision(Verdict.CONFLICT, f"#{first} is not a pull request of branch {meta.branch}")
    mine = [by_number[n] for n in numbers]
    closed_unmerged = [p for p in mine if p.state is PullState.CLOSED]
    if closed_unmerged:
        return Decision(Verdict.CLOSED_UNMERGED, f"#{closed_unmerged[0].number} was closed without merging")
    opened = [p for p in mine if p.state is PullState.OPEN]
    if opened:
        label = ", ".join(f"#{p.number}" for p in opened)
        verb = "is" if len(opened) == 1 else "are"
        if meta.status is Status.IN_PROGRESS:
            return Decision(Verdict.IN_PROGRESS, f"{label} {verb} open")
        return Decision(Verdict.IN_PROGRESS, f"{label} {verb} open",
                        workspace.update.Edit(status=Status.IN_PROGRESS))
    recorded_set = set(numbers)
    others = [p.number for p in pulls if p.state is PullState.OPEN and p.number not in recorded_set]
    wrong_base = next((p for p in mine if p.base_ref != default_base), None)
    if wrong_base is not None:
        return Decision(Verdict.AMBIGUOUS, f"#{wrong_base.number} merged into {wrong_base.base_ref}, not {default_base}")
    if others:
        return Decision(Verdict.AMBIGUOUS, f"#{mine[0].number} merged but #{others[0]} is open on the branch")
    if not _all_branches_covered(meta, mine):
        return Decision(Verdict.AMBIGUOUS, "not every listed branch has a merged PR")
    if len(mine) == 1:
        return _ship(mine[0], None)
    label = ", ".join(f"#{p.number}" for p in mine)
    return Decision(Verdict.SHIPPED, f"{label} merged", workspace.update.Edit(status=Status.SHIPPED))


def _ship_unrecorded(pull: PullSummary, doc_date: str | None, default_base: str) -> Decision:
    if pull.base_ref != default_base:
        return Decision(Verdict.AMBIGUOUS, f"#{pull.number} merged into {pull.base_ref}, not {default_base}")
    written, merged = _day(doc_date), _day(pull.merged_at)
    if written is None:
        return Decision(Verdict.AMBIGUOUS, f"#{pull.number} merged, but the document is undated")
    if merged is None or merged < written - _SLACK:
        return Decision(Verdict.AMBIGUOUS, f"#{pull.number} merged before the document was written")
    return _ship(pull, pull.number)


def _unrecorded(meta: core.workspace_docs.DocMeta, pulls: tuple[PullSummary, ...], truncated: bool,
                doc_date: str | None, default_base: str) -> Decision:
    if not pulls:
        return Decision(Verdict.NO_PR, "no pull request on the branch")
    opened = [p for p in pulls if p.state is PullState.OPEN]
    merged = [p for p in pulls if p.state is PullState.MERGED]
    if truncated:
        return Decision(Verdict.AMBIGUOUS, "a full page of pull requests; there may be more")
    if not opened and not merged:
        return Decision(Verdict.CLOSED_UNMERGED, "every pull request on the branch was closed without merging")
    if len(opened) == 1 and not merged:
        return Decision(Verdict.IN_PROGRESS, f"#{opened[0].number} is open",
                        workspace.update.Edit(status=Status.IN_PROGRESS, pr=opened[0].number))
    if len(merged) == 1 and not opened:
        if not _all_branches_covered(meta, merged):
            return Decision(Verdict.AMBIGUOUS, "not every listed branch has a merged PR")
        return _ship_unrecorded(merged[0], doc_date, default_base)
    if not opened and merged and len(meta.branches) > 1:
        if not _all_branches_covered(meta, merged):
            return Decision(Verdict.AMBIGUOUS, "not every listed branch has a merged PR")
        label = ", ".join(f"#{p.number}" for p in merged)
        prs = ", ".join(str(p.number) for p in merged)
        return Decision(Verdict.SHIPPED, f"{label} merged",
                        workspace.update.Edit(status=Status.SHIPPED, pr=prs))
    return Decision(Verdict.AMBIGUOUS, f"{len(opened)} open and {len(merged)} merged pull requests on the branch")


def decide(meta: core.workspace_docs.DocMeta, doc_date: str | None, pulls: tuple[PullSummary, ...],
           truncated: bool, default_base: str) -> Decision:
    """The verdict for the document *meta* describes, given the PRs on its branch.

    *doc_date* is the document's creation date (`DocMeta.created` or `Derived.date`), None when it has none;
    *default_base* is the repository's default branch, the only base a merge counts for.
    """
    if meta.pr is not None:
        return _recorded(meta, [int(p) for p in meta.prs], pulls, truncated, default_base)
    return _unrecorded(meta, pulls, truncated, doc_date, default_base)
