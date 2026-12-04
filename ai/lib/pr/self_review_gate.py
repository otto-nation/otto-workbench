"""The verdict type and callable contract for whether a self-review covers HEAD.

`SelfReviewVerdict` is what a gate returns; `SelfReviewGate` is a callable
from a HEAD sha to that verdict. `pr create` takes the callable so this
layer never reads the review pipeline.
"""

# doc-group: publishing

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

# User-facing reason when the review file is absent. `--skip-review` is the
# existing "user said skip" path only in this case; a review that exists but
# does not cover HEAD is a refuse, even with a reason.
NO_REVIEW_YET = "no self-review yet"


@dataclass(frozen=True)
class SelfReviewVerdict:
    """Whether a self-review covers a commit, and why."""

    covered: bool
    reason: str
    review_file: str = ""
    reviewed_through: str = ""
    review_exists: bool = False


SelfReviewGate = Callable[[str], SelfReviewVerdict]
