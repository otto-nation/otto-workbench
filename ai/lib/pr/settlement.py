"""How a review thread ends when the fix pass is not what ended it.

Shared settlement vocabulary and GitHub reconciliation. Reconciliation asks
GitHub what became of the threads a snapshot still calls unsettled — a reply of
ours naming the verdict, a resolve button pressed by someone else — and
rewrites the rows GitHub contradicts. The grade of the evidence is the central
rule: a standing reply of ours names a verdict and supports FIXED, a resolve
button on its own settles the thread without saying anybody fixed anything and
supports only SETTLED_ELSEWHERE. Getting that wrong publishes a false claim
about someone's code.

The operator's manual `--settle` path lives in `pr.settle` and shares the
outcome sets and item formatters defined here. What is not in either module:
the summary that renders these endings, the replies that announce them, and the
argparse layer that spells `--settle`.
"""

# doc-group: publishing

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping

import core.log
import core.text
import pr.comments
import pr.comments_fix
import pr.permalinks
import pr.state
import pr.summary_model
import pr.thread_replies
from pr.comments_state import ThreadState
from pr.fix import (
    RECONCILED_REASON, REVIEW_REPLY_REASON, FixOutcome, FixRecord, ItemOutcome,
    SettledBy, decision_stamp,
)
from pr.thread_models import (
    CommentItem, CommentSourceKind, PRReport, ReportThread, finding_location,
)


# The terminal outcomes --settle can record. Each is one of the three the
# closeout knows how to reply to, which is the whole point of recording one: the
# thread rejoins the ordinary path instead of staying open for the life of the
# PR. DEFERRED is deliberately absent — it is already reachable, through
# --track, and it says work is still owed rather than settled.
SETTLE_OUTCOMES = (
    FixOutcome.FIXED,
    FixOutcome.DISMISSED,
    FixOutcome.ALREADY_ADDRESSED,
)

# What `--as` accepts. `addressed` is the operator-facing name; the persisted
# outcome string is still `already_addressed`, and that spelling remains a
# valid `--as` so existing invocations still parse.
SETTLE_AS = {
    "fixed": FixOutcome.FIXED,
    "dismissed": FixOutcome.DISMISSED,
    "addressed": FixOutcome.ALREADY_ADDRESSED,
    "already_addressed": FixOutcome.ALREADY_ADDRESSED,
}


def settle_label(kind: FixOutcome) -> str:
    """The `--as` name an operator reads, for logs.

    The persisted outcome string for an addressed row is still
    `already_addressed`; the operator-facing name is not.
    """
    if kind is FixOutcome.ALREADY_ADDRESSED:
        return "addressed"
    return kind.value

# The outcomes a later run re-checks against GitHub before republishing them.
# Each records work someone still owes, and each has an ending the tool never
# sees — an operator who fixes the thread by hand, a reviewer who accepts the
# answer and resolves it. DECLINED sits here for the same reason NEEDS_HUMAN
# does: the pass handed the thread to a person, so a person settling it is the
# expected ending rather than the exception. This is also the set --settle
# offers when an id it was given matches nothing: reconciliation infers those
# endings from GitHub, and --settle is how the operator states one outright.
UNSETTLED_OUTCOMES = (
    FixOutcome.DEFERRED,
    FixOutcome.NEEDS_HUMAN,
    FixOutcome.DECLINED,
)

# The id in a permalink back to a top-level comment. Capturing, unlike
# `summary_model.ITEM_ANCHOR_RE`, because the id is the whole point here — the
# two differ in what they extract, not in what they recognise, so both build
# their alternation from the kinds rather than restating it.
_SOURCE_ANCHOR_RE = re.compile(
    r"#(?:" + "|".join(re.escape(a) for a in CommentSourceKind.anchors()) + r")-(\d+)")


def settled_ids(
    record: FixRecord, comments_by_thread: Mapping[str, list[dict]], my_login: str,
) -> set[str]:
    """The ids whose recorded outcome still settles them, so nothing owes them a look.

    The one answer to "is this thread settled?" for every reader that asks it:
    triage leaves these out of its round, the fix pass never hands them to the
    agent, and `pr batch` does not count them as feedback owed. Before there
    was one, the planner read the record and triage read only GitHub — so a
    thread settled by `--settle`, or by a fix round whose reply a hold kept
    back, still looked unanswered and was re-triaged, re-fixed, and its
    recorded outcome replaced.

    Settled means a terminal outcome (`SETTLE_OUTCOMES`) that nobody has
    spoken against since: a reply or an edit by anyone but us after the
    outcome's `decided_at` reopens it, because that is a conversation the
    decision never read. A thread with no comments listed for it has nothing
    to reopen it.

    An outcome with no `decided_at` — one recorded before the field existed —
    is never settled. The record's `updated_at` is no substitute: it is the
    time of a write that came after the decision, so a reply in between would
    read as already answered. A needless second look costs an agent pass, and
    the triage it gets stamps the outcome; a false close loses the reviewer's
    demand.
    """
    settled: set[str] = set()
    for outcome in record.items:
        if not outcome.id or outcome.outcome not in SETTLE_OUTCOMES:
            continue
        if not outcome.decided_at:
            continue
        comments = comments_by_thread.get(outcome.id, [])
        if comments and pr.comments.spoken_since(comments, my_login, outcome.decided_at):
            continue
        settled.add(outcome.id)
    return settled


def _our_verdict(thread: ReportThread) -> FixOutcome | None:
    """Which outcome the newest reply of ours on this thread names, if any.

    Newest first, same principle `thread_replies.has_hand_written_reply` and
    `thread_replies.our_last_reply_id` apply to our standing reply: whatever we
    said most recently is what stands, whatever an earlier comment of ours
    claimed. A person who typed "Fixed: ..." early and later walked it back
    with "Actually, still broken" does not have the thread read as fixed just
    because a verdict appears somewhere in the history.

    Two tests, and the author half is the load-bearing one. What counts as a
    verdict is `thread_replies.verdict_kind`, which accepts a wording a person
    typed as well as one of our templates — and a wording a person typed is a
    wording a reviewer can type too. Reading theirs as ours would settle the
    thread on the strength of the complaint.

    Our login is the thread's own `my_login`, the same field the reply upsert
    decides edit-vs-post from. Without one there is no telling the two apart, so
    only the templates count: those are ours by construction, since nothing but
    this tool writes them.

    The root is excluded from the author check but not from the template
    check: on self-review the root is our own review point rather than an
    answer to one, so a hand-typed opening there ("Fixed casing is
    inconsistent") must not read as our verdict just because `my_login`
    matches its author. A template opening never has that ambiguity — nothing
    but this tool writes one, and the root is always the reviewer's original
    comment, never ours.
    """
    login = (thread.my_login or "").lower()
    comments = thread.comments
    for index in range(len(comments) - 1, -1, -1):
        comment = comments[index]
        body = str(comment.get("body", ""))
        # A template is ours by construction, so it needs no author; anything
        # else has to carry our login before its wording is read as a verdict,
        # and the root is excluded from that check since the root is never
        # ours.
        if index == 0 and not body.startswith(pr.thread_replies.HANDLED_REPLY_PREFIXES):
            continue
        author = ((comment.get("author") or {}).get("login") or "").lower()
        ours = body.startswith(pr.thread_replies.HANDLED_REPLY_PREFIXES) or (
            bool(login) and author == login
        )
        if not ours:
            continue
        return pr.thread_replies.verdict_kind(body)
    return None


def settlement_for(thread: ReportThread | None) -> FixOutcome | None:
    """What GitHub shows became of this thread, or None when it shows nothing.

    Two grades of evidence, and which one it is decides what may be claimed. A
    standing reply of ours — applied, already addressed, dismissed, or the same
    verdict a person typed in their own words — names the ending outright, so
    the thread reads as whichever of those it named however its resolve button
    stands. What makes a wording ours is the login behind it, and which
    outcome it names is `_our_verdict`.

    Resolution on its own names nothing of the sort. The button covers a
    reviewer who was answered, who deferred the point, or who withdrew it, as
    readily as one whose fix landed, so it settles the thread without saying
    anybody fixed anything: SETTLED_ELSEWHERE. Both grades disqualify the thread
    from being reported as deferred, which is what this is asked for; only a
    reply naming FIXED is a fix.
    """
    if not thread:
        return None
    verdict = _our_verdict(thread)
    if verdict is not None:
        return verdict
    if thread.is_resolved or thread.state in (ThreadState.RESOLVED, ThreadState.ADDRESSED):
        return FixOutcome.SETTLED_ELSEWHERE
    return None


def _comment_stamp(comment: dict) -> str:
    """When this issue comment last changed: its edit stamp, else its created stamp."""
    # ceiling: a reply block is dated by its whole comment's edit stamp, so an
    # unrelated in-place edit of the summary comment can un-stale an older block
    # whose review body was edited after we answered. Upgrade trigger: once the
    # review-reply marker carries a per-block stamp, date each block by it.
    return str(comment.get("last_edited_at") or comment.get("created_at") or "")


def _reply_block_stale(
    comment_stamp: str, review_id: str, review_written_at: Mapping[str, str],
) -> bool:
    """Whether this comment predates the review's latest write, so its block is stale."""
    written = review_written_at.get(review_id)
    return not comment_stamp or not written or comment_stamp < written


def _record_standing_replies(
    answered: dict[str, FixOutcome | None],
    body: str,
    stamp: str,
    written_at: Mapping[str, str],
) -> None:
    """Record SETTLED_ELSEWHERE for each standing reply block in ``body``."""
    for block in pr.published_record.published_reply_blocks(body):
        if not pr.published_record.has_reply_text(block):
            continue
        if _reply_block_stale(stamp, block.key, written_at):
            continue
        answered[block.key] = FixOutcome.SETTLED_ELSEWHERE


def answered_comment_sources(
    outcomes: list[ItemOutcome],
    repo: str, pr_number: int, my_login: str,
    review_written_at: Mapping[str, str] | None = None,
) -> dict[str, FixOutcome]:
    """Which outcome our standing reply on the PR reports for each source comment.

    A decomposed comment item has no review thread, so `settlement_for`
    has nothing to read for one: the item is a fragment of a top-level comment,
    and a top-level comment carries no thread of its own. What it does carry is
    a reply of ours further down the PR citing its permalink — the same evidence
    a thread reply is, on the only surface the source has — or a marked
    `review-reply` block answering that review, which grades as
    SETTLED_ELSEWHERE (never FIXED) so a prose answer cannot claim a code fix.

    Costs one listing, and only when the snapshot holds an unsettled item that
    such a reply could settle.

    Keyed per anchor rather than unioned, so a later comment of ours can
    retract or revise what an earlier one claimed about the same source: the
    listing is chronological, so the last comment to touch a given anchor is
    the one that decides it, same as `_our_verdict` reading a thread newest-first.
    Generated summary comments never run the raw-anchor loop: their table and
    question bullets cite every review they mention, and `verdict_kind` of a
    summary is always None, so that loop would retract the reply block the same
    comment (or an earlier one) just recorded. Reply blocks with operator prose
    (`has_reply_text`) still settle their review from a summary comment.
    """
    if not any(
        o.outcome in UNSETTLED_OUTCOMES and pr.permalinks.comment_item_source(o).ok
        for o in outcomes
    ):
        return {}
    if not my_login:
        # Without a login there is no telling our reply from the reviewer
        # restating their own point, and reading theirs as an answer would
        # settle the item on the strength of the complaint.
        core.log.warn(
            "Cannot identify our own comments — leaving comment items unreconciled"
        )
        return {}
    mine = my_login.lower()
    written_at = review_written_at or {}
    # include_self, because the reply being looked for is ours and the listing
    # drops our own comments by default.
    answered: dict[str, FixOutcome | None] = {}
    for comment in pr.comments.fetch_issue_comments(
        repo, pr_number, my_login, include_self=True,
    ):
        if str(comment.get("user", "")).lower() != mine:
            continue
        body = str(comment.get("body", ""))
        stamp = _comment_stamp(comment)
        _record_standing_replies(answered, body, stamp, written_at)
        if pr.published_record.SUMMARY_MARKER in body:
            continue
        anchors = [
            m.group(1)
            for m in _SOURCE_ANCHOR_RE.finditer(
                pr.published_record.strip_reply_blocks(body))
        ]
        if not anchors:
            continue
        # Safe to accept a hand-typed verdict here without a second author
        # test: the login check above already dropped every comment but ours,
        # and the early return above refuses to run at all without a login.
        # `verdict_kind`, not `names_a_verdict`: the caller has to tell FIXED
        # apart from DISMISSED and ALREADY_ADDRESSED, not merely know one was named.
        verdict = pr.thread_replies.verdict_kind(body)
        for anchor in anchors:
            answered[anchor] = verdict
    return {anchor: verdict for anchor, verdict in answered.items() if verdict is not None}


def entry_settlement(
    entry: CommentItem,
    threads_by_id: dict[str, ReportThread],
    answered_sources: dict[str, FixOutcome],
    handled_locations: dict[str, FixOutcome],
) -> FixOutcome | None:
    """What GitHub shows became of this snapshot row, or None when nothing did.

    Two kinds of row reach here. A review thread carries its own evidence and is
    read directly. A comment item has none to carry — looking its synthetic id
    up among review threads can only ever miss — so it is settled either by its
    source comment having been answered, or by a review thread saying the same
    thing about the same line being settled: triage decomposes a top-level
    comment without knowing which of its points an inline thread already covers.

    An item settled through a thread inherits that thread's grade rather than
    being promoted: the evidence is the thread's, so the claim it supports is
    too. An answered source inherits the verdict `answered_sources` names for
    it — FIXED, DISMISSED, or ALREADY_ADDRESSED — rather than being promoted to
    FIXED regardless of which one it was, the same evidence a thread reply is.
    """
    thread = threads_by_id.get(entry.id)
    if thread:
        return settlement_for(thread)
    source = pr.permalinks.comment_item_source(entry)
    if not source.ok:
        return None
    verdict = answered_sources.get(source.id)
    if verdict is not None:
        # A review-reply block answers open questions, not deferred code work
        # the operator may still --track.
        if (verdict is FixOutcome.SETTLED_ELSEWHERE
                and entry.outcome not in pr.summary_model.NEEDS_A_PERSON):
            return None
        return verdict
    return handled_locations.get(finding_location(entry))


def settle_review_body_questions(record: FixRecord, review_id: str) -> list[str]:
    """Flip NEEDS_A_PERSON items cut from this review to SETTLED_ELSEWHERE.

    A review-body `--reply` answers the open questions of that review without
    claiming a code fix and without consuming DEFERRED items the operator may
    still `--track`. Returns the flipped item ids in snapshot order.
    """
    flipped: list[str] = []
    for item in record.items:
        if item.outcome not in pr.summary_model.NEEDS_A_PERSON:
            continue
        source = pr.permalinks.comment_item_source(item)
        if source.type is not CommentSourceKind.REVIEW_BODY or source.id != review_id:
            continue
        item.outcome = FixOutcome.SETTLED_ELSEWHERE
        item.settled_by = SettledBy.OPERATOR
        item.reason = REVIEW_REPLY_REASON
        item.decided_at = decision_stamp()
        item.commit_sha = ""
        flipped.append(item.id)
    return flipped


def settled_locations(
    threads_by_id: dict[str, ReportThread],
) -> dict[str, FixOutcome]:
    """Each code location a settled thread occupies, and how it was settled.

    Keyed by `finding_location`, so a decomposed comment item restating an
    inline thread can find it. A location two settled threads share takes the
    better-evidenced of the two: a reply naming the verdict outranks a resolve
    button that names nothing.
    """
    located: dict[str, FixOutcome] = {}
    for thread in threads_by_id.values():
        settlement = settlement_for(thread)
        key = finding_location(thread)
        if not settlement or not key:
            continue
        if settlement.counts_as_fixed or key not in located:
            located[key] = settlement
    return located


def thread_outcome(
    thread: ReportThread, outcome: FixOutcome, settled_by: SettledBy, reason: str,
) -> ItemOutcome:
    """A snapshot row taken from a PR thread the fix pass never recorded."""
    root = thread.comments[0] if thread.comments else {}
    return ItemOutcome(
        id=thread.id,
        outcome=outcome,
        decided_at=decision_stamp(),
        settled_by=settled_by,
        reason=reason,
        summary=core.text.summarize_comment_body(str(root.get("body", ""))),
        file=thread.file,
        line=thread.line or 0,
    )


def adopt_settled_threads(
    state: pr.state.PRState, threads_by_id: dict[str, ReportThread],
) -> int:
    """Record the answered threads no round ever gave a disposition to. Returns the count.

    A thread whose last comment is ours is `ThreadState.ADDRESSED`, and
    `triage.run_triage` excludes those from the round — rightly, since
    re-triaging one regenerates a reply over the answer already standing. But
    nothing then picked it up: it reached no bucket, so it never became a row in
    the snapshot, so `reconcile_fix_snapshot` had nothing to rewrite and
    `resolve_fixed_threads` was never handed it. The thread stayed open for the
    life of the PR and no stage reported it.

    Graded through `settlement_for` rather than re-triaged, which is the
    read-only path that already answers this exact question. The grade decides
    what the row may claim: our reply naming a verdict supports FIXED, and the
    bare fact that we spoke last supports only SETTLED_ELSEWHERE.

    Idempotent by id: a thread already in the snapshot is skipped, so a second
    `--finish` adds nothing. `FixRecord.merge_into` cannot be relied on here —
    `_finish_deferred_work` mutates the record in place and saves it directly
    rather than folding it through `pr.state.apply`.

    Resolved threads are deliberately out of scope. `settlement_for` grades one
    SETTLED_ELSEWHERE too, but a resolved thread is collapsed on GitHub and the
    person who pressed the button has already said how it ended — adopting every
    one would add a permanent summary row per historical thread. The defect is
    the answered thread that is still open and reads exactly like an unanswered
    one.
    """
    recorded = {o.id for o in state.fix.fix.items if o.id}
    adopted = 0
    for thread in threads_by_id.values():
        if not thread.id or thread.id in recorded:
            continue
        if thread.is_resolved or thread.state is not ThreadState.ADDRESSED:
            continue
        settlement = settlement_for(thread)
        if settlement is None:
            continue
        state.fix.fix.items.append(thread_outcome(
            thread, settlement, SettledBy.RECONCILIATION, RECONCILED_REASON,
        ))
        # Only when GitHub named one — see `fix_state.reviewers_for`. An absent
        # key misses on lookup rather than asserting an anonymous reviewer.
        if thread.reviewer:
            state.fix.reviewers[thread.id] = thread.reviewer
        adopted += 1
    if adopted:
        core.log.info(f"Recorded {adopted} thread(s) answered outside the fix pass")
    return adopted


def reconcile_fix_snapshot(
    state: pr.state.PRState, threads_by_id: dict[str, ReportThread],
    answered_sources: dict[str, FixOutcome] | None = None,
) -> int:
    """Flip snapshot outcomes that GitHub contradicts. Returns the flip count.

    The snapshot records what one fix pass concluded, and `FixRecord.merge_into`
    accumulates it across rounds without ever expiring an outcome. Work done by
    hand in between never passes through it, so a thread fixed outside the tool
    stays DEFERRED forever. Publishing that is a false claim about someone's
    code, so GitHub is consulted before anything is written.

    NEEDS_HUMAN and DECLINED are the same problem under another name, and a
    worse case of it: both outcomes exist precisely because the pass handed the
    thread to the operator, so the operator settling it is the expected ending,
    not an exception. Reporting it as still awaiting discussion after it has
    been answered and pushed is the claim this is here to prevent.

    `answered_sources` is what GitHub said about the top-level comments behind
    the decomposed items — see `answered_comment_sources`. It defaults to
    nothing asked, which is the honest reading for a caller that consulted only
    the review threads.

    What each row flips *to* is graded by the evidence behind it, not fixed at
    FIXED — see `settlement_for`. A thread whose only evidence is the resolve
    button lands on SETTLED_ELSEWHERE, so it leaves the deferred bucket without
    being counted as work this cycle did or attributed to a commit.
    """
    answered_sources = answered_sources or {}
    handled_locations = settled_locations(threads_by_id)
    entries = [
        CommentItem.from_outcome(o, state.fix.reviewers.get(o.id, ""))
        for o in state.fix.fix.items
    ]
    covering = pr.summary_model.duplicate_thread_map(entries, threads_by_id)
    # What GitHub contradicts, decided here because it takes the review threads
    # this module fetched. The write itself belongs to the record that owns the
    # outcomes — see `FixRecord.reconcile`.
    settlements: dict[str, FixOutcome] = {}
    for outcome, entry in zip(state.fix.fix.items, entries):
        # `not outcome.id` never actually filters anything here — an id-less
        # entry already misses `threads_by_id` and fails to build a source in
        # `entry_settlement`, so `settlement` comes back None either way. Kept
        # to state the invariant explicitly, matching `FixRecord.reconcile`'s
        # own id-keyed contract, which is the one place it would otherwise go
        # unstated.
        if outcome.outcome not in UNSETTLED_OUTCOMES or not outcome.id:
            continue
        settlement = entry_settlement(
            entry, threads_by_id, answered_sources, handled_locations,
        )
        if settlement is None and outcome.id in covering:
            # The item is folded out of the table under its thread, so it ends
            # as the thread did — graded the same way, not left owed.
            settlement = settlement_for(threads_by_id[covering[outcome.id]])
        if settlement is not None:
            settlements[outcome.id] = settlement
    flipped = state.fix.fix.reconcile(settlements)
    if flipped:
        core.log.info(f"Reconciled {flipped} stale outcome(s) against GitHub")
    return flipped


def resolve_fixed_threads(
    fixed: list[CommentItem],
    threads_by_id: dict[str, ReportThread],
    repo: str = "",
) -> list[ThreadState]:
    """Resolve fixed threads on GitHub. Returns the bucket each one came from.

    *repo* is the ``OWNER/REPO`` the threads belong to, forwarded to
    ``pr.comments.resolve_thread`` for the owner boundary.

    Entries absent from threads_by_id are silently skipped — they are either
    comment items with synthetic IDs (ic-…/rb-…) that are not real review
    threads, or items added by callers for a different purpose.  Do not add
    comment items to `fixed` expecting them to be resolved here.

    An entry the verify gate could not establish (`verified is False`) is also
    skipped. The reply may still go out with the unverified hedge; resolving
    the thread is the claim that the ask is done, and a hedge is not that
    claim. `verified is None` is the gate never having run (`--no-verify`) and
    still resolves — same as before this guard.

    The prior buckets rather than a count, because every caller resolves threads
    after the persisted tally was written and has to tell it which buckets these
    left — see `CommentsSummary.move_to_resolved`.
    """
    priors: list[ThreadState] = []
    for entry in fixed:
        thread = threads_by_id.get(entry.id)
        if thread is None:
            continue
        if thread.is_resolved:
            continue
        if entry.verified is False:
            continue
        if pr.comments.resolve_thread(entry.id, repo=repo):
            # Written back so a second caller over the same report skips it. A
            # combined --fix --finish run resolves the already-addressed bucket
            # in the fix pass and drains it again in the closeout, off the same
            # thread objects; without this the guard above never fires and the
            # bucket is counted out of the tally twice.
            thread.is_resolved = True
            priors.append(thread.state)
    if priors:
        core.log.info(f"Resolved {len(priors)} fixed thread(s)")
    return priors


_FINDING_WIDTH = 80


def finding_line(summary: str) -> str:
    """The finding as one line, or empty when there is none.

    First line of `summary`, cut at `_FINDING_WIDTH` with a trailing ellipsis.
    The one owner of that cut: `quoted_finding` quotes it for the operator, and
    a review-body reply block names a dismissed item with it unquoted.
    """
    line = summary.splitlines()[0] if summary else ""
    if len(line) > _FINDING_WIDTH:
        line = line[:_FINDING_WIDTH - 1] + "…"
    return line


def quoted_finding(summary: str) -> str:
    """The finding as one quoted line, or empty when there is none.

    `finding_line`, in quotes. Every surface that names an item for the operator
    goes through this so a missing finding omits the quotes rather than printing
    empty ones.
    """
    line = finding_line(summary)
    return f'"{line}"' if line else ""


def report_answered_sources(
    record: FixRecord, report: PRReport, repo: str, pr_number: int,
) -> dict[str, FixOutcome]:
    """`answered_comment_sources` for the comments a report fetched.

    The review-body edit stamps come from the report, so every caller that asks
    which source comments are answered dates them the same way.
    """
    written_at = {
        str(c.get("id", "")): str(c.get("last_edited_at") or c.get("submitted_at") or "")
        for c in report.review_body_comments if c.get("id") is not None
    }
    return answered_comment_sources(
        record.items, repo, pr_number, report.my_login, review_written_at=written_at,
    )


def _handback_owed(
    outcome: ItemOutcome, entry: CommentItem, thread: ReportThread | None,
    folded: Collection[str], settled: Callable[[CommentItem], FixOutcome | None],
) -> bool:
    """Whether one handed-back outcome still owes an answer on GitHub.

    A comment item (no thread) is owed unless folded under a thread or
    `entry_settlement` — the question `reconcile_fix_snapshot` asks — finds
    GitHub showing it settled; an id that is neither a thread on the PR nor a
    comment item has left the report and owes nothing. A thread is owed until
    GitHub shows it settled or a reply of ours after `decided_at`.
    """
    if thread is None:
        return (pr.permalinks.comment_item_source(outcome).ok
                and outcome.id not in folded and settled(entry) is None)
    return settlement_for(thread) is None and not pr.comments.answered_since(
        thread.comments, thread.my_login, outcome.decided_at)


def unanswered_handbacks(
    record: FixRecord,
    threads_by_id: Mapping[str, ReportThread],
    answered_now: Collection[str] = frozenset(),
    reviewers: Mapping[str, str] | None = None,
    answered_sources: Mapping[str, FixOutcome] | None = None,
) -> list[ItemOutcome]:
    """NEEDS_A_PERSON outcomes that still owe an answer on GitHub.

    A handed-back thread may appear in the summary only once something on the
    thread backs the outcome: a reply or edit of ours after `decided_at`, a
    settlement GitHub already shows, or an id this run answered after the
    report was fetched (`answered_now`). A comment item (`rb-`/`ic-` id) has no
    thread to carry that evidence, so it is owed unless the table folds it under
    a thread that covers it (the thread is gated in its own right) or
    `entry_settlement` finds it settled: its source comment answered in
    `answered_sources` (see `answered_comment_sources`), or a settled thread on
    the PR at its location, recorded in the snapshot or not. Sorted by id so
    the error that names them is stable.
    """
    threads = dict(threads_by_id)
    handled = settled_locations(threads)
    entries = [CommentItem.from_outcome(o, (reviewers or {}).get(o.id, "")) for o in record.items]
    folded = pr.summary_model.duplicate_thread_map(entries, threads)
    # The one question `reconcile_fix_snapshot` asks of a comment item.
    sources = dict(answered_sources or {})
    settled = lambda e: entry_settlement(e, threads, sources, handled)  # noqa: E731
    # Only outcomes handing the thread to a person are published as such, so
    # only they need a reply on the thread to back the summary.
    owed = [
        outcome for outcome, entry in zip(record.items, entries)
        if outcome.outcome in pr.summary_model.NEEDS_A_PERSON
        and outcome.id and outcome.id not in answered_now
        and _handback_owed(outcome, entry, threads.get(outcome.id), folded, settled)
    ]
    return sorted(owed, key=lambda item: item.id)


# The phrase `report_unanswered_handbacks` prints; `batch.outcomes` classifies on it.
UNANSWERED_HANDBACKS_MARKER = "have no answer on GitHub"


def report_unanswered_handbacks(owed: list[ItemOutcome]) -> None:
    """Name each handed-back thread that blocked the summary, and how to answer."""
    n = len(owed)
    lines = [
        f"The summary was not published — {n} thread(s) handed to a person "
        f"{UNANSWERED_HANDBACKS_MARKER},",
        "and the summary would report an outcome nothing on the thread backs:",
    ]
    for item in owed:
        lines.append(f"  {format_item_line(item)}")
    lines.extend([
        f"Answer each one, then re-run `{pr.comments_fix.CLOSEOUT_COMMAND}`:",
        "  pr comments --reply <id> --body-file <path> --post               "
        "answer a thread or rb-<review> in your own words",
        '  pr comments --settle <id> --as dismissed --reason "<why>"        '
        "the point does not apply",
        "  pr comments --settle <id> --as fixed|addressed [--commit <sha>]  "
        "the code handles it (pass --commit to cite the fix)",
        "  (an ic-<id> PR comment takes no --reply: --settle it, or post a "
        "PR comment opening with a verdict that cites its #issuecomment-<id>)",
        "  (a needs_human thread can instead be filed with "
        "--finish --post --track <id>)",
    ])
    if any(
        pr.permalinks.comment_item_source(item).type is CommentSourceKind.REVIEW_BODY
        for item in owed
    ):
        lines.append(
            "  (a --reply rb-<review> settles open rb-<review>-<n> items as "
            f'"{pr.summary_model.ActionCell.OUTSIDE_THE_PASS}" with no commit; '
            "for code fixes, run --settle <rb-id> --as fixed --commit <sha> first)"
        )
    core.log.error("\n".join(lines))


def format_item_line(item: ItemOutcome) -> str:
    """`<id>  <outcome>  "<finding>"`, plus the commit SHA when the item has one.

    `pr.settle.settle_targets` and a draft `--finish` print this when they ask
    the operator to name an item. The quoted finding comes from
    `quoted_finding`.
    """
    parts = [item.id, item.outcome.value]
    finding = quoted_finding(item.summary)
    if finding:
        parts.append(finding)
    if item.commit_sha:
        parts.append(item.commit_sha)
    return "  ".join(parts)
