"""Findings that point into the code the last fix commit just wrote.

A fix pass edits the lines a finding named, the next round reads them, and a
reviewer with nothing left to object to objects to the fix itself. Each round
then moves HEAD again. `churned_ids` recognises that case exactly and no wider:
a must-fix or should-fix this round raised for the first time, on a line the
prior round's fix commit changed, in a round that reviewed that commit as its
head.

Anything it cannot decide it leaves out. With no fix commit, a head that is not
that commit, or a diff git will not give, nothing is withheld, so the rule can
only hold back fix work and never hides a finding: a churned finding stays open
on the page for a person.
"""

# doc-group: pipeline

from __future__ import annotations

import re
from dataclasses import dataclass

import git.client
from review.document import covers
from review.record import ReviewRecord
from review.rounds import BLOCKING
from review.types import ReviewJob

_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
_NEW_FILE = re.compile(r"^\+\+\+ b/(.+)$")


@dataclass(frozen=True)
class ChangedLines:
    """The new-side line ranges one commit wrote, by file."""

    by_path: dict[str, tuple[range, ...]]

    def touches(self, path: str, first: int, last: int) -> bool:
        """Whether lines *first* to *last* of *path* overlap a range the commit wrote."""
        return any(first < r.stop and last >= r.start for r in self.by_path.get(path, ()))


def _written(text: str) -> range | None:
    """The new-side lines a hunk header writes; None for any other line or a deleting hunk."""
    m = _HUNK.match(text)
    if m is None:
        return None
    count = int(m.group(2)) if m.group(2) is not None else 1
    return range(int(m.group(1)), int(m.group(1)) + count) if count else None


def changed_lines(wt_path: str, sha: str) -> ChangedLines | None:
    """The lines *sha* wrote, or None when git cannot say.

    A hunk that only deletes writes no new-side line and is left out: nothing
    in the file now was put there by it.
    """
    diff = git.client.out("diff", "-U0", "--no-color", f"{sha}^", sha, cwd=wt_path, default="\0")
    if diff == "\0":
        return None
    found: dict[str, list[range]] = {}
    path = ""
    for text in diff.splitlines():
        if (m := _NEW_FILE.match(text)):
            path = m.group(1)
        elif text.startswith("+++ "):
            path = ""
        elif path and (written := _written(text)):
            found.setdefault(path, []).append(written)
    return ChangedLines({p: tuple(r) for p, r in found.items()})


def carried_churn(job: ReviewJob) -> tuple[str, ...]:
    """What this round's sidecar records as `ReviewMeta.churned`.

    The prior round's churned ids plus this round's (`job.new_churn`): a finding
    stays withheld while later rounds carry it, whichever head they reviewed.
    """
    previous = job.prior.meta.churned if job.prior else ()
    return tuple(sorted({*previous, *job.new_churn}))


def churned_ids(job: ReviewJob, record: ReviewRecord, prior: frozenset[str]) -> frozenset[str]:
    """The stable ids of this round's new must-fix and should-fix findings on the fix commit's own lines.

    *prior* is the prior round's ids (`review.convergence.prior_ids`), read
    while *record* still carries sids. Empty unless the prior round committed a
    fix and this round's head is that commit.
    """
    before = job.prior
    if before is None or not before.meta.fix_commit_sha:
        return frozenset()
    if not covers(before.meta.fix_commit_sha, job.pr.head_sha):
        return frozenset()
    pool = [f for f in record.findings
            if f.severity in BLOCKING and f.stable_id and f.path and f.line is not None
            and f.sid not in prior and f.stable_id not in prior]
    if not pool:
        return frozenset()
    written = changed_lines(job.wt_path, before.meta.fix_commit_sha)
    if written is None:
        return frozenset()
    return frozenset(f.stable_id for f in pool
                     if written.touches(f.path, f.line, f.end_line or f.line))
