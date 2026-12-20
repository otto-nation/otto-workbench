"""What a fix pass did, in terms no one domain owns.

Three fix passes run in this workbench — reviewer comments, CI failures, and
review findings — and each one used to record its result differently: one wrote
typed thread outcomes into state, one wrote checkbox counts, one rewrote
checkboxes inside the review markdown. The types here are the shape all three
settle on. A pass records one :class:`ItemOutcome` per item it was handed and
one :class:`FixRecord` per run, and every domain carries a record because
:class:`~pr.domains.Domain` declares the field — so a domain that gains a fix
pass gains somewhere to record it by declaring nothing.

This module is below the domains rather than beside them: ``pr.domains`` imports
it, and what it imports back — :class:`~land.CommitStatus`, the vocabulary a
landing reports in — comes from ``land``, which sits below both. That is what
lets the record hang off the base class without the domains and the vocabulary
they are written in forming a cycle.

Not every member of :class:`FixOutcome` is a verdict a pass reached. An item can
turn out to have been settled somewhere else entirely — a thread the reviewer
resolved on the forge, a row the operator closed by hand — and the vocabulary
says so rather than calling it a fix, because a resolved thread covers a
reviewer who was answered, who agreed to defer, or who withdrew the point as
readily as one whose code changed. Two predicates on the enum,
:attr:`FixOutcome.counts_as_fixed` and :attr:`FixOutcome.may_cite_a_commit`, are
where that reading lives, so a tally and a commit attribution ask the vocabulary
instead of each re-listing the members it should believe.
:class:`SettledBy` records the other half — who reached the outcome, which is
what tells the pass's own work from a reconciliation or an operator's say-so.

The CI and comment passes both write one, through :mod:`fix.engine` — the
shared pipeline all three now run on, and the thing that produces the
:class:`ItemOutcome` list a record is assembled from. Running on the engine is
not the same as recording through these types: the review-findings pass
re-renders the review document from its outcomes rather than writing a record
at all.
"""

# doc-group: pr-state

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace as dataclass_replace
from datetime import datetime, timezone
from enum import StrEnum

from git.land import CommitStatus

# The git trailer a fix pass's commit carries, naming how the repo's checks
# ended — a `fix.suite.SuiteStatus` value. Here rather than in `fix.suite`
# because `batch` reads it back and sits on a layer that may not import `fix`.
CHECKS_TRAILER = "Fix-Checks"

# The trailer values that leave a pass's claims unverified: a red run, a
# timeout, a command that could not start, a green run over a tree holding
# files the commit leaves out, a green run whose checks rewrote tracked files
# that were then restored, or a red run whose every failure was red before
# the pass. `tests/fix_checks_trailer_test.py`
# fails if this drifts from `fix.suite.SuiteStatus`.
UNVERIFIED_CHECKS = frozenset({"red", "timed_out", "error", "partial", "preexisting"})

# The hedge an unverified fix carries, wherever one is reported. A fix pass
# edits code and then says so; whether the edit works is a separate claim, and
# one nothing establishes unless the verify gate ran and reached a verdict.
# Saying "fixed" for both is what turns an ordinary wrong guess into a
# retraction, because the reader closes the item on the strength of a claim
# nobody checked.
#
# Here, beside `ItemOutcome.verified`, rather than in the module that first
# printed it: a PR reply, a commit body and a review document all report the
# same tri-state about the same gate, and a reader who has learned the phrase
# on one should meet it unchanged on the others. `pr.thread_replies` re-exports
# it under its old name, which is what its own callers and tests still use.
UNVERIFIED_NOTE = "Not verified automatically"

# What opens the answer a reviewer's question gets, on the thread reply and in
# the summary row alike. One spelling, owned beside the field it introduces, so
# the two surfaces cannot word the same answer differently.
ANSWER_PREFIX = "Answer:"

# The same hedge mid-sentence, for a surface that parenthesises it rather than
# opening a sentence with it. Spelled out rather than `.lower()`-ed at the call
# site: a future wording carrying a proper noun or an acronym — "Not verified by
# CI" — would come back mangled from the transform, and silently.
UNVERIFIED_NOTE_INLINE = "not verified automatically"


class FixOutcome(StrEnum):
    """What became of one item a fix pass was handed.

    The union of what the three passes distinguish today, which is wider than
    any one of them: the comment pass separates a reviewer who must answer from
    a reviewer who was already answered, the CI pass has kinds it declines to
    attempt at all, and the findings pass lets the agent argue a finding is
    wrong rather than merely hard.

    The five values the comment pass persisted under its own vocabulary keep
    their exact strings, so an outcome that pass wrote before the two were
    folded together reads back as the member of the same name here.
    """

    # The pass changed code for this item.
    FIXED = "fixed"
    # The pass tried and could not — the item is still owed.
    DEFERRED = "deferred"
    # Not a code change: it needs an answer from a person.
    NEEDS_HUMAN = "needs_human"
    # Judged not to apply. Nothing is owed.
    DISMISSED = "dismissed"
    # The code already does what the item asks. Nothing is owed.
    ALREADY_ADDRESSED = "already_addressed"
    # Never attempted: the pass excludes items of this kind on sight.
    SKIPPED = "skipped"
    # Attempted and argued against — the agent's position is that the item is
    # wrong, not that the fix is hard. Distinct from DISMISSED, which is the
    # triage step's call before any agent looked.
    DECLINED = "declined"
    # Settled on the forge by evidence no stronger than the thread being
    # resolved. Resolution covers answered, deferred and declined-by-the-reviewer
    # as readily as fixed, so this is not a claim that anything was fixed: it is
    # not this pass's work, and no commit is known to carry it.
    SETTLED_ELSEWHERE = "settled_elsewhere"

    @property
    def counts_as_fixed(self) -> bool:
        """Whether a tally of fixed work may include this item.

        Every pass counts its fixes and every surface reports that count, so the
        question is asked from six places and has to have one answer. Only FIXED
        is a fix: the settled members mean nobody owes anything, which is not the
        same as the pass having changed code.
        """
        return self is FixOutcome.FIXED

    @property
    def may_cite_a_commit(self) -> bool:
        """Whether a commit SHA may be attached to this item and shown for it.

        A named SHA is the tree the row points the reviewer at. FIXED cites the
        commit that carried the change; ALREADY_ADDRESSED cites the tree that
        already satisfies the comment (HEAD, or `--commit`). Outcomes that are
        not a claim about code — dismissed, deferred, a question — have none.
        """
        return self in (FixOutcome.FIXED, FixOutcome.ALREADY_ADDRESSED)


class SettledBy(StrEnum):
    """Who decided an item's outcome — the pass, or something outside it.

    The provenance every surface asks about before it credits the running pass's
    commit with an item's fix. It is recorded as a field rather than inferred
    from the reason text because the reason is prose written for a person: a
    renderer matching on it is one rewording away from crediting a commit for
    work that commit does not contain.
    """

    # The fix pass now running decided this item.
    PASS = "pass"
    # Reconciled against the forge after the fact: the pass recorded one thing
    # and the thread showed another.
    RECONCILIATION = "reconciliation"
    # The operator settled it by hand and told the CLI so.
    OPERATOR = "operator"


# Prose stamped on an outcome the fix pass never landed, for the person reading
# the summary row. It says nothing to the code: what keeps the pass's commit —
# and the row's own line history — from being credited is
# `SettledBy.RECONCILIATION`, recorded beside it.
#
# Distinct from CommitStatus.RECONCILED, which `history_rewrite.reconciled_commit`
# reports for a branch that moved past the fix snapshot — this reason accompanies
# snapshot reconciliation against GitHub instead. The two "reconciled" names are
# not the same mechanism.
RECONCILED_REASON = "reconciled: handled outside the fix pass"

# Prose for an outcome the operator settled by hand and told the CLI about with
# --settle, recorded beside `SettledBy.OPERATOR`.
#
# The two provenances are kept apart because they are different evidence.
# Reconciliation is the tool inferring a settlement from what GitHub shows; this
# is the operator stating one. Only the second can be trusted for a thread
# nobody has replied to yet, which is exactly the thread --settle exists for.
SETTLED_REASON = "settled: recorded by hand"
REVIEW_REPLY_REASON = "settled: answered in review reply"


class Handoff(StrEnum):
    """Why a staged pass sent (or nearly sent) an item to a person.

    Unset on every outcome a stage-less pass writes, so a state file from
    before this existed loads as "not staged". The strings are persisted;
    renaming a member is a silent data loss there.
    """

    PLAN_NEEDS_HUMAN = "plan_needs_human"
    PLAN_DECLINED = "plan_declined"
    PLAN_ADVISED = "plan_advised"
    PLAN_INVALID = "plan_invalid"
    PLAN_FAILED = "plan_failed"
    VERIFY_BROKEN = "verify_broken"
    AGENT_HANDBACK = "agent_handback"
    TRIAGE_FALSIFIED = "triage_falsified"


class Escalation(StrEnum):
    """What the one escalation pass did with an item.

    Unset when escalation did not run. Persisted strings, same rule as
    :class:`Handoff`.
    """

    RESOLVED = "resolved"
    CONFIRMED = "confirmed"
    FALSIFIED = "falsified"
    UNANSWERED = "unanswered"


@dataclass
class ItemOutcome:
    """What one fix pass did about one item.

    Carries only what every pass can answer. A reviewer login, a CI job name, a
    finding's severity belong to the item as the domain fetched it, not to the
    record of what happened to it, so they stay on the domain — see
    `FixSummary.reviewers`, which keys the comment pass's logins by outcome id
    rather than widening this type with a field two of the three passes would
    leave empty.

    The default is DEFERRED rather than FIXED because a record assembled from a
    tracking file the agent left untouched must read as work still owed. An
    outcome nobody set is not evidence that anything was fixed, and defaulting
    the other way turns a fix pass that crashed into one that claims the item.
    """

    id: str = ""
    outcome: FixOutcome = FixOutcome.DEFERRED
    # Who reached that outcome. Defaults to the pass, which is what every
    # outcome written before this field existed was — a state file that predates
    # it reads back as the pass's own work, which is what it recorded.
    settled_by: SettledBy = SettledBy.PASS
    summary: str = ""
    # Why, in the words the surface reporting this prints. On a FIXED entry it
    # is the test evidence the fix box asks for — the test that fails without
    # the change, or why the change needs none.
    #
    # Two things read it on a fixed row. `rebase.prepush._outcome_line` puts it
    # in the fix commit's body, which lands verbatim on the default branch under
    # squash-merge; and `fix.engine._verify_item` shows it to the verify gate as
    # a claim to check. The PR reply and the summary table still cite `summary`
    # and the commit rather than this.
    reason: str = ""
    file: str = ""
    line: int = 0
    # The commit that landed this item's fix. Per-outcome rather than per-pass:
    # a record accumulates across rounds, so one envelope SHA would relabel
    # every earlier round's work with the latest round's commit.
    commit_sha: str = ""
    # The tree `line` was read in, carried so a later round can tell whether the
    # anchor still points at the code the item meant. Empty reads as "cannot
    # anchor" rather than as "anchor is current".
    read_sha: str = ""
    # Where in the tree triage checked the verdict, which is not where GitHub
    # anchored the thread: the anchor is the line the reviewer wrote against,
    # and the evidence is the line whose history answers "when did this become
    # true?". `attribution.AddressingHistory` prefers the second, so a record
    # that dropped it asked `git log -L` at one line in the round that published
    # and at another in the round that replayed — different line, different
    # commit, and a row published as a fix came back reworded as one that needed
    # no action. Empty is "triage cited nothing", which falls back to the anchor.
    evidence_file: str = ""
    evidence_line: int = 0
    # Whether something was run against the changed path and passed. Three
    # states, because two would conflate the case the gate exists to surface
    # with the case that predates it:
    #
    #   None  — nobody asked. The gate did not run, and this pass claims no
    #           more and no less than it did before the gate existed.
    #   False — the gate ran and could not establish the fix works. This is the
    #           one a surface hedges on: it is a fix nobody could exercise, not
    #           a fix known to be broken (a falsified fix is demoted out of
    #           FIXED entirely and never reaches a record as one).
    #   True  — something ran against the changed path and passed.
    #
    # Defaulting to None rather than False is what keeps every row a gate-less
    # pass renders worded as it always was. Hedging those would put a caveat on
    # every fix on every PR, which trains the reader to skip the caveat on the
    # rows that earned one.
    verified: bool | None = None
    # ``UNVERIFIED_NOTE`` below is the phrase every surface spells this state
    # with — it lives beside the field rather than in one surface's module so a
    # second reader does not have to import a publishing module to say it.
    # What the gate ran and what came of it, in the words a reply prints. Set
    # whether or not the gate could reach a verdict, since "no runnable check"
    # is the part an operator needs to see on an unverified row.
    verify_detail: str = ""
    # When this outcome was decided, as an ISO stamp — the conversation it was
    # decided against is everything on the thread up to here. A settled outcome
    # stays out of the next triage round only until someone else speaks on the
    # thread after this instant; see `settlement.settled_ids`. Empty on an
    # outcome written before the field existed, which is never settled: no
    # instant here says what conversation it answered.
    decided_at: str = ""
    # Staged-pass provenance. All defaulted so a state file written before
    # them loads as "the pass did not stage". `plan_path` is local-only —
    # plans are never posted publicly.
    handoff: Handoff | None = None
    escalation: Escalation | None = None
    escalation_note: str = ""
    plan_path: str = ""
    # What the fix pass tells a reviewer who asked a question, in the agent's
    # words: the position taken, not the edit that carries it. Empty for an
    # item that asked nothing. Persisted with the outcome because `--finish`
    # renders the reply and the summary row out of state, not out of the pass.
    answer: str = ""


def decision_stamp() -> str:
    """The stamp `ItemOutcome.decided_at` takes for a decision made now."""
    return datetime.now(timezone.utc).isoformat()


@dataclass
class FixRecord:
    """One domain's fix pass, as state.

    Empty means no pass has run for this domain. That is why ``commit_status``
    is None rather than a member: NO_CHANGES is a pass that ran and found
    nothing to commit, which is a different answer from one that never ran.
    """

    items: list[ItemOutcome] = field(default_factory=list)
    commit_sha: str = ""
    commit_status: CommitStatus | None = None
    # The HEAD this record describes. Outcomes recorded against a commit that is
    # no longer checked out describe work that may since have been done, undone,
    # or superseded by hand, so a consumer reconciles before publishing.
    head_sha: str = ""
    updated_at: str = ""

    def merge_into(self, prior: "FixRecord") -> "FixRecord":
        """Fold this pass into what earlier rounds recorded.

        Outcomes accumulate keyed by id — a later pass supersedes an earlier
        outcome for the same item but never drops items it did not touch. A
        review cycle spans several rounds and the summary has to account for all
        of them, not just the most recent pass.

        An empty record is a round that said nothing about this domain rather
        than one that cleared it, so it folds to `prior` untouched. Without that,
        any command writing its own domain would blank the fix record beside it.
        """
        if self == FixRecord():
            return prior
        merged = {item.id: item for item in prior.items if item.id}
        # Entries without an id cannot be de-duplicated; keep them side by side
        # rather than collapsing every one onto the "" key.
        # ceiling: an id-less outcome is kept for every round it appears in, so a
        # long review cycle accumulates one entry per round with no way to tell
        # the repeats apart. Fix that by giving the pass's items ids — cap this
        # list only if a pass turns out to have items it genuinely cannot key.
        anonymous = [item for item in prior.items if not item.id]
        for item in self.items:
            if item.id:
                merged[item.id] = item
            else:
                anonymous.append(item)
        return dataclass_replace(self, items=list(merged.values()) + anonymous)

    def reconcile(self, settlements: Mapping[str, FixOutcome]) -> int:
        """Settle outcomes that GitHub has contradicted. Returns the flip count.

        The caller decides *which* items are stale and what each one settles
        to — that needs the review threads, which this type does not have and
        should not learn about. What belongs here is the write: an outcome, the
        hand that reached it, and the reason, set together so a row cannot end
        up settled by nobody or settled for no stated reason.

        Keyed by item id, so an id-less outcome is never reconciled. Those
        cannot be addressed individually anywhere else either — see the
        ceiling on ``merge_into``.
        """
        flipped = 0
        for item in self.items:
            settlement = settlements.get(item.id) if item.id else None
            if settlement is None:
                continue
            item.outcome = settlement
            item.settled_by = SettledBy.RECONCILIATION
            item.reason = RECONCILED_REASON
            item.decided_at = decision_stamp()
            flipped += 1
        return flipped
