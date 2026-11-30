"""Where a review loop stands, and when it stops paying for another automatic fix.

A review does not know it is one round of several: each `pr review --self --fix`
publishes a sidecar and forgets the loop. This module owns the one answer to
"was that round clean" and the one count of how long the loop has gone without
one, so `_publish` stamps it, the fix pass reads it, and no writer path keeps
its own definition.

The count is a streak, not a round number. A branch that converges keeps
resetting it, so only a loop that fixes and comes back with more is stopped.
"""

# doc-group: pipeline

from __future__ import annotations

from dataclasses import dataclass

from pr.domains import ReviewStatus
from review.types import (
    SEVERITY_MUST, SEVERITY_SHOULD, CoverageGap, ReviewMeta, RoundState,
)

# Consecutive non-clean rounds after which the automatic fix pass stops. Three
# is `self-review/SKILL.md` § Three Rounds Means the Review Is Not Seeing the
# Defect: a third round that still finds work is evidence the fixes are
# treating symptoms. One constant, so the prose cites the mechanism, not a number.
ROUND_CAP = 3

# The severities a round must be free of to be clean. Nits and idioms never
# decide it: a loop that cannot stop for a nit would never converge.
_BLOCKING = (SEVERITY_MUST, SEVERITY_SHOULD)


@dataclass(frozen=True)
class FixGate:
    """Whether the next automatic fix pass may run, and why not."""

    allowed: bool = True
    reason: str = ""


def is_clean(
    status: ReviewStatus | None, open_counts: dict[str, int],
    coverage_gaps: tuple[CoverageGap, ...],
) -> bool:
    """Whether a round found nothing it was asked to act on.

    Completed, no open must-fix or should-fix, and no coverage gap. Anything
    that did not complete — partial, failed, or a status added later — is never
    clean: nothing ran to completion, so its empty tally is not a verdict.
    `open_counts` is `ReviewRecord.open_counts`, the reading the verdict takes,
    so a declined or skipped finding is open here as it is there.
    """
    if status not in (None, ReviewStatus.COMPLETED):
        return False
    return not coverage_gaps and not any(open_counts.get(k, 0) for k in _BLOCKING)


def next_round(prior: ReviewMeta, *, clean: bool, same_head: bool) -> RoundState:
    """The state of the round being published, from the sidecar the last round left.

    A clean round resets the streak. Otherwise it grows by one when the prior
    round landed a fix commit, which is what makes this a loop of fix passes;
    a prior round that fixed nothing — a review-only run, or work a person did
    by hand — leaves it where it was, never below 1.

    *same_head* is a review of the commit the prior round already reviewed: a
    re-run, a recovery, a sweep. It adds no round and grows no streak, because
    nothing new was fixed or found. It can still turn clean, and does reset.
    """
    before = prior.rounds
    if before is None:
        return RoundState(number=1, clean=clean, streak=0 if clean else 1)
    if same_head:
        return RoundState(number=before.number, clean=clean,
                          streak=0 if clean else max(before.streak, 1))
    if clean:
        return RoundState(number=before.number + 1, clean=True, streak=0)
    streak = before.streak + 1 if prior.fix_commit_sha else max(before.streak, 1)
    return RoundState(number=before.number + 1, streak=streak)


def fix_gate(state: RoundState | None) -> FixGate:
    """Whether the fix pass may run on a review published at `state`.

    A review with no recorded state, which is a sidecar written before the
    field, is never held back.
    """
    if state is None or state.streak < ROUND_CAP:
        return FixGate()
    return FixGate(False, (
        f"Round {state.number}: the review has not come back clean for {state.streak} "
        "rounds in a row, so no automatic fix pass runs. Audit the whole subsystem "
        "yourself, fix it by hand and re-review; a clean round re-arms the fix pass."))
