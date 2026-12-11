"""Decide which prototype rounds a cleanup may delete, from what the plans and specs say about them.

A prototype is deleted only when the work it designed has landed. `classify(container, now)` reads
every plan and spec in the workspace, archived ones included, and sorts each prototype topic:

| Disposition | Meaning | Cleanup |
|---|---|---|
| `LIVE` | a draft, approved, in-progress or parked document names it | never deleted |
| `GRACE` | every document naming it has landed, but something in it was touched within `GRACE_DAYS` | kept for now |
| `LANDED` | every document naming it is `shipped` or `superseded`, and it is past the grace period | deleted |
| `UNREFERENCED` | no plan or spec names it | kept; reported once stale, deleted only when asked by age |

A topic is the only copy of its design, unlike a worktree whose branch still exists, so the
unreferenced case is never deleted on a timer: a document naming the topic in `prototypes:` is the
evidence the work is done, and nothing else is.

Unknown is not landed. If any plan or spec could not be read, `Sweep.unreadable` names it and the
caller deletes nothing in that repository, since an unreadable document may be the one that names a
topic as live.

`plan(sweep, now, age_days)` turns a sweep into the rounds to delete and the stale unreferenced topics
to warn about; it does no deleting. `workspace.prototypes.remove` deletes.

Public: `GRACE_DAYS`, `STALE_DAYS`, `Disposition`, `Topic`, `Sweep`, `Victim`, `Plan`, `classify`, `plan`.
"""

# doc-group: platform

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import core.workspace_docs
import workspace.listing
import workspace.prototypes
from core.workspace_docs import Status

# How long after the last write a landed topic is kept, so a prototype is not removed from under
# someone still reading it the day its work merges.
GRACE_DAYS = 7
# How long an unreferenced topic sits untouched before the cleanup starts naming it.
STALE_DAYS = 30
_SECONDS_PER_DAY = 86400
_LANDED = frozenset({Status.SHIPPED, Status.SUPERSEDED})


class Disposition(StrEnum):
    LIVE = "live"
    GRACE = "grace"
    LANDED = "landed"
    UNREFERENCED = "unreferenced"


@dataclass(frozen=True)
class Topic:
    """One prototype topic: its rounds and what the plans and specs say about it."""

    name: str
    rounds: tuple[workspace.prototypes.Round, ...]
    disposition: Disposition

    @property
    def touched(self) -> float:
        """The newest write anywhere in the topic."""
        return max(r.touched for r in self.rounds)


@dataclass(frozen=True)
class Sweep:
    """Every topic of one workspace, and the documents that could not be read."""

    topics: tuple[Topic, ...]
    unreadable: tuple[str, ...]


@dataclass(frozen=True)
class Victim:
    """A round to delete, and why."""

    round: workspace.prototypes.Round
    reason: str


@dataclass(frozen=True)
class Plan:
    """What a cleanup would delete, and which unreferenced topics it would only warn about."""

    victims: tuple[Victim, ...]
    stale_unreferenced: tuple[Topic, ...]


def _statuses_by_topic(container: Path) -> tuple[dict[str, list[Status]], list[str]]:
    listing = workspace.listing.list_container(container, include_archived=True)
    statuses: dict[str, list[Status]] = {}
    unreadable = [e.path for e in listing.errors]
    for doc in listing.docs:
        if doc.meta is None:
            unreadable.append(doc.path)
            continue
        for topic in doc.meta.prototype_topics:
            statuses.setdefault(topic, []).append(doc.meta.status)
    return statuses, unreadable


def _disposition(statuses: list[Status] | None, touched: float, now: float) -> Disposition:
    if not statuses:
        return Disposition.UNREFERENCED
    if not all(s in _LANDED for s in statuses):
        return Disposition.LIVE
    if touched >= now - GRACE_DAYS * _SECONDS_PER_DAY:
        return Disposition.GRACE
    return Disposition.LANDED


def classify(container: Path, now: float) -> Sweep:
    """Sort every prototype topic in *container*'s workspace; *now* is epoch seconds."""
    workspace_dir = container / core.workspace_docs.WORKSPACE_DIRNAME
    statuses, unreadable = _statuses_by_topic(container)
    by_topic: dict[str, list[workspace.prototypes.Round]] = {}
    for entry in workspace.prototypes.rounds(workspace_dir):
        by_topic.setdefault(entry.topic, []).append(entry)
    topics = tuple(
        Topic(name, tuple(rounds), _disposition(statuses.get(name), max(r.touched for r in rounds), now))
        for name, rounds in sorted(by_topic.items())
    )
    return Sweep(topics, tuple(unreadable))


def plan(sweep: Sweep, now: float, age_days: float | None) -> Plan:
    """The rounds to delete and the unreferenced topics to warn about.

    Landed topics go whole. Unreferenced topics go round by round, and only when *age_days* is given:
    a round untouched for that long. Without it, an unreferenced topic untouched for `STALE_DAYS` is
    named in `stale_unreferenced` and left alone. Live and grace topics are never touched.
    """
    victims: list[Victim] = []
    stale: list[Topic] = []
    for topic in sweep.topics:
        if topic.disposition is Disposition.LANDED:
            victims.extend(Victim(r, "landed") for r in topic.rounds)
        elif topic.disposition is Disposition.UNREFERENCED and age_days is not None:
            cutoff = now - age_days * _SECONDS_PER_DAY
            victims.extend(Victim(r, "stale") for r in topic.rounds if r.touched < cutoff)
        elif topic.disposition is Disposition.UNREFERENCED and topic.touched < now - STALE_DAYS * _SECONDS_PER_DAY:
            stale.append(topic)
    return Plan(tuple(victims), tuple(stale))
