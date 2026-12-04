"""The verdict type and callable contract for whether a self-review covers HEAD.

`SelfReviewVerdict` is what a gate returns; `SelfReviewGate` is a callable
from a HEAD sha to that verdict. `pr create` takes the callable so this
layer never reads the review pipeline.
"""

# doc-group: publishing

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from config.github_owners import parse_owner
from config.workbench_config import ConfigValueError

# User-facing reason when the review file is absent. `--skip-review` is the
# existing "user said skip" path only in this case. A review that exists but
# does not cover HEAD is a refuse only for owners in ``review.once_except``.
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


def coverage_required(repo: str, once_except: Sequence[str]) -> bool:
    """True when this repo still requires a covering self-review SHA.

    *repo* is ``owner/name`` or ``host/owner/name``. Owners listed in
    *once_except* keep the covering-SHA gate; everywhere else one
    self-review per PR is enough. An empty or unparsable *repo* is
    strict, so a caller that did not name the owner cannot skip. A
    malformed *once_except* entry is strict too (fail closed).
    """
    parts = [p for p in (repo or "").split("/") if p]
    if len(parts) == 2:
        owner_spec = parts[0]
    elif len(parts) == 3:
        owner_spec = f"{parts[0]}/{parts[1]}"
    else:
        return True
    try:
        parsed = parse_owner(owner_spec)
    except ConfigValueError:
        return True
    excepted = []
    for spec in once_except:
        try:
            excepted.append(parse_owner(spec))
        except ConfigValueError:
            return True
    return parsed in excepted
