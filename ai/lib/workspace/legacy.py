"""What a plan or spec written before the frontmatter contract says about itself.

`propose(kind, text, spec_names, archived)` reads the top of such a document and answers the frontmatter it
would be given: a `status`, and for a plan the `spec` it names. Pure — text in, `Proposal` out.

Only evidence counts. A `Status:` line whose first word is `draft`, `approved`, `accepted`,
`superseded` or `parked` is believed, unless the rest of the line also says the work was done
(`approved; implemented on branch x`), in which case the two disagree and neither is trusted. Anything
else — no status line, or one that opens with other words — is `parked`: the one status that claims
neither open work nor finished work. `shipped` and `in-progress` are never proposed, since the
contract wants a branch (and a PR) for them and a legacy document gives none that can be relied on.

A document in `archive/` is not live work, so a `draft` or `approved` it says of itself is not believed there:
it is `parked`, the status an archived document with nothing better to say gets.

A plan's `spec` is taken from its `Spec:` line only when exactly one filename on that line is a
spec that exists; a line naming none, or several, or a path outside the workspace, sets nothing.

Public: `Basis`, `Proposal`, `propose`.
"""

# doc-group: platform

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass
from enum import Enum

import core.workspace_docs
from core.workspace_docs import ARCHIVABLE, Kind, Status

# A status or spec line sits in the opening block; deeper than this it is prose about something else.
_HEAD_LINES = 30
_LABEL = r"^[\s>*_-]*\**{label}\**\s*[:：](.*)$"
_STATUS_LINE = re.compile(_LABEL.format(label="status"), re.IGNORECASE)
_SPEC_LINE = re.compile(_LABEL.format(label="spec"), re.IGNORECASE)
_SPEC_FILE = re.compile(r"[\w.\-]+\.md")
_LEADING_WORD = re.compile(r"[a-z]+")

_BY_WORD = {
    "draft": Status.DRAFT,
    "approved": Status.APPROVED,
    "accepted": Status.APPROVED,
    "superseded": Status.SUPERSEDED,
    "parked": Status.PARKED,
}

# Work said to be finished, unless the word is negated ("not implemented", "nothing implemented").
_DONE = re.compile(
    r"(?<!not )(?<!nothing )(?<!never )(?<!yet )(?<!no code )(?<!not been )\b(implemented|shipped|merged|completed?|done)\b",
    re.IGNORECASE,
)


class Basis(Enum):
    """Why a document got its status."""

    STATUS_LINE = "status line"
    CONFLICT = "status line says the work is done"
    UNCLEAR = "status line not recognised"
    NO_STATUS = "no status line"
    ARCHIVED = "archived, so not live"


@dataclass(frozen=True)
class Proposal:
    """The frontmatter to add; *quote* is the status text the basis rests on, empty when there is none."""

    status: Status
    basis: Basis
    quote: str
    spec: str | None = None


def propose(kind: Kind, text: str, spec_names: Collection[str], archived: bool = False) -> Proposal:
    """The frontmatter for the legacy document *text* of *kind*; *spec_names* are the specs that exist.

    *archived* is whether the document sits in `archive/`, where only a status that is not live is kept.
    """
    found = _proposal(kind, text, spec_names)
    if archived and found.status not in ARCHIVABLE:
        return Proposal(Status.PARKED, Basis.ARCHIVED, found.quote, found.spec)
    return found


def _proposal(kind: Kind, text: str, spec_names: Collection[str]) -> Proposal:
    head = text.removeprefix("\ufeff").splitlines()[:_HEAD_LINES]
    spec = _spec(head, spec_names) if kind is Kind.PLAN else None
    quote = _status_text(head)
    if quote is None:
        return Proposal(Status.PARKED, Basis.NO_STATUS, "", spec)
    status = _BY_WORD.get(_first_word(quote))
    if status is None:
        return Proposal(Status.PARKED, Basis.UNCLEAR, quote, spec)
    if status in (Status.DRAFT, Status.APPROVED) and _DONE.search(quote):
        return Proposal(Status.PARKED, Basis.CONFLICT, quote, spec)
    return Proposal(status, Basis.STATUS_LINE, quote, spec)


def _status_text(head: list[str]) -> str | None:
    for line in head:
        found = _STATUS_LINE.match(line)
        if found:
            return found.group(1).strip().strip("*_ `").strip()
    return None


def _first_word(text: str) -> str:
    found = _LEADING_WORD.match(text.lower())
    return found.group(0) if found else ""


def _resolve_spec_name(raw: str, spec_names: Collection[str], by_canonical: dict[str, str]) -> str | None:
    if raw in spec_names:
        return raw
    canon = core.workspace_docs.normalize_name(raw)[0]
    if canon in spec_names:
        return canon
    return by_canonical.get(canon)


def _spec(head: list[str], spec_names: Collection[str]) -> str | None:
    by_canonical = {core.workspace_docs.normalize_name(s)[0]: s for s in spec_names}
    for line in head:
        found = _SPEC_LINE.match(line)
        if not found:
            continue
        named = {resolved for raw in _SPEC_FILE.findall(found.group(1))
                 if (resolved := _resolve_spec_name(raw, spec_names, by_canonical)) is not None}
        if len(named) == 1:
            return next(iter(named))
    return None

