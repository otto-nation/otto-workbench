"""What the static checkers found, as data the review record stores.

`StaticViolation` is one finding of a checker and `CheckerResult` is one
checker's whole answer. Both are frozen and serialisable, because the review
record holds them: the `## Static Analysis` section is rendered from them
(`review.static_analysis.format_static_analysis`) and the fix pass writes what
it did about each onto the violation's own `disposition`, the same vocabulary a
finding carries.

This module is a leaf: it imports only `review.types`, so `review.record` can
hold the types without closing the cycle `review.static_analysis` would make
through `review.document`. `review.static_analysis` re-exports both names.
"""

# doc-group: findings

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from review.types import Disposition, disposition_annotation

# The prefix a static violation's id carries. It cannot be read as a finding:
# `review.artifacts`' ID pattern wants a severity key plus digits, and the `A`
# in `SA1` is not one — so the two work streams never claim each other's ids.
STATIC_ID_PREFIX = "SA"


@dataclass(frozen=True)
class StaticViolation:
    file: str
    line: int
    message: str
    context: str = ""
    # Assigned by `run_static_analysis` once every checker has answered, so the
    # numbering runs over the whole section rather than restarting per checker.
    # Empty on a violation built by hand, which is the tell that it never went
    # through that call and so is not addressable by the fix pass.
    id: str = ""
    # What became of it. OPEN until a fix pass answers it, or an earlier round's
    # decline is carried onto it (`review.static_analysis.mark_declined`).
    disposition: Disposition = Disposition.OPEN
    # Why it was declined or skipped; on an unverified fix, the gate's detail.
    reason: str = ""
    unverified: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "disposition", Disposition(self.disposition))

    def describe(self) -> str:
        """The one line this violation is reported under, location included.

        What the fix pass's commit body prints for it. A static violation has no
        prose body to take a first line from — the message *is* the whole claim —
        so the location has to be in the line or the row names nothing findable.
        """
        detail = f"{self.message} ({self.context})" if self.context else self.message
        return f"{self.file}:{self.line} — {detail}"

    @property
    def annotation(self) -> str:
        """The `*(…)*` the rendered line ends with, or "" when it ends with none."""
        return disposition_annotation(self.disposition, self.unverified, self.reason)

    @property
    def site(self) -> str:
        """What this violation is about, across rounds: a file and a function.

        `SA<n>` is a position in one rendering and means nothing in the next —
        fix the first of two violations and the survivor inherits `SA1`. So an
        outcome recorded against an id cannot be read back a round later, and
        anything that has to persist is keyed on this instead.

        Deliberately not the line number. A line moves whenever anything above
        it does, so keying on it would lose the identity on an unrelated edit,
        which is the failure mode this exists to avoid. A function is the unit
        the fix acts on anyway — flattening is per function — so two violations
        sharing a site are one piece of work and *should* share an identity.

        Hashed rather than stored whole so the value is a fixed width in a
        sidecar and carries no path for a reader to be tempted to parse.
        """
        return hashlib.sha256(
            f"{self.file}\x00{self.context}".encode()
        ).hexdigest()[:12]


@dataclass(frozen=True)
class CheckerResult:
    name: str
    violations: tuple[StaticViolation, ...]
    files_checked: int
    # Whether these violations are known to sit on lines the branch added.
    # False is "the whole file was measured", which is a fair report and not a
    # work list: `review.fix._static_items` takes nothing from an unscoped
    # result rather than asking an agent to flatten code the branch never
    # touched. Defaults False so a result built anywhere but `run_static_
    # analysis` — a test, a future caller — is treated as the unscoped kind.
    scoped_to_added: bool = False

    def __post_init__(self) -> None:
        # A list is accepted and stored as a tuple, so a hand-built result is
        # as immutable as one a checker returned.
        object.__setattr__(self, "violations", tuple(self.violations))
