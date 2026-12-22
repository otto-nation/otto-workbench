"""The summary comment's body: the table, its notes, and the sections under it.

One round of the fix pass, rendered as the comment a reviewer reads. The table
is built row by row from the round's buckets, and the counts above it are
derived from the rows that actually reached it rather than from the buckets —
a row left to an earlier comment is not counted here, or the header would
describe a table the reader cannot see.

What is not here: how one row's cells are built (`pr.summary_row`), what a row's
identity is (`summary_model.row_key_from_cells`), which rows this round may omit
(`pr.summary_rounds`), and how the finished body reaches GitHub
(`pr.summary_publish`).

The counts vocabulary is `pr.comments_fix`'s — `count_line` prints the same line
on the state dashboard, and a reword in one surface must not change the other.
"""

# doc-group: publishing

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import core.markdown
import core.text
import git.client
import pr.attribution
import pr.comments_fix
import pr.permalinks
import pr.published_record
import pr.summary_model
import pr.summary_replies
import pr.summary_rounds
import pr.summary_row
from pr.fix import FixOutcome
from pr.thread_models import CommentItem, ReportThread

SUMMARY_MARKER = pr.published_record.SUMMARY_MARKER
QUESTIONS_HEADING = "### Questions"


@dataclass(frozen=True)
class RenderedSummary:
    """One rendered summary body paired with the fixed rows that reached its table.

    Returning the shown fixed entries alongside the markdown keeps the
    unattributed-fix warning bound to the exact rows this round emitted —
    after folding, `RoundScope` filtering, and hand-held row preservation —
    without re-deriving row identity in a second module.
    """

    body: str
    fixed_rows: tuple[CommentItem, ...] = ()


@dataclass(frozen=True)
class _QuestionBullet:
    """An open question paired with the hashed key `RoundScope` tracks it by."""

    entry: CommentItem
    key: str

# Re-exported rather than defined here: `pr.settlement` names a thread the same
# way and sits below this module, so the one implementation lives in `core.text`
# and this name stays the spelling the raw-comment sections below already use.
summarize_comment_body = core.text.summarize_comment_body


def render_summary(
    content: pr.summary_model.RoundContent,
    cp: pr.attribution.CommitPushResult,
    repo: str,
    pr_number: int,
    threads_by_id: dict[str, ReportThread],
    deferred_issue_id: str = "",
    deferred_issue_url: str = "",
    has_comment_items: bool = False,
    head_sha: str = "",
    carried_over: list[str] | None = None,
    hand_held: list[pr.summary_model.HeldRow] | None = None,
    wt_path: Path | None = None,
    history: pr.attribution.AddressingHistory | None = None,
    scope: pr.summary_rounds.RoundScope | None = None,
    chain: list[pr.summary_rounds.SummaryRound] | None = None,
    host: str = "",
    kept_replies: Mapping[str, str] | None = None,
    questions_as_rows: bool = False,
) -> RenderedSummary:
    """Build the markdown body and record which fixed rows reached its table.

    ``carried_over`` holds rows lifted verbatim from the published comment that
    this render cannot account for — see `summary_scope.carried_over_rows`. They are already
    rendered, so they are re-emitted as-is rather than round-tripped through an
    entry the state file does not have. Each already carries its marker: a row
    off a comment written before markers existed is stamped as it is lifted —
    see `summary_scope.PublishedRow.lifted`.

    ``hand_held`` holds rows this render *can* account for and still must not
    write: the Action cell was rewritten by hand — see `summary_scope.hand_written_rows`.
    Each one is re-emitted in the position its entry would have taken, and the
    entry behind it is dropped from the header counts, because a row reading
    ``Superseded`` under a header that still counted it (``1 declined``, or a
    ``### Questions`` bullet for the same thread) reopens the question the hand
    edit closed.

    ``wt_path`` is what lets a satisfied row say who satisfied it: the branch
    is the only place the answer lives. Without it every such row falls back to
    the pre-existing reading, which is what a render with no tree to read can
    honestly claim.

    ``history`` is that reading, and a caller that has already taken it should
    pass it rather than let one be built here. It is a memo over `git log -L`,
    which costs a process per location, and the caller with one in hand is the
    one that just asked the same question of the same rows — the warning ahead
    of this render. Passing it cannot change an answer, only avoid paying for
    it twice.

    ``scope`` is which of the entries this body may leave to an earlier summary
    comment — see `summary_rounds.RoundScope`, whose default covers everything. ``chain`` is
    the footer that makes leaving them out safe to read: every summary comment
    already on the PR, linked in order.

    ``kept_replies`` is the review-body reply blocks lifted verbatim off the
    comment being edited, by review id — see `summary_replies.kept_replies`.
    They render in the `### Replies to review comments` section beside the
    blocks ``scope`` says this round writes, below every other section and
    above the footer.

    ``questions_as_rows`` is the identity pass `_reconcile` runs so
    `hand_written_rows` / `carried_over_rows` can match a published table row
    against the question this render now writes as a bullet. Open questions
    go through `emit` the way they used to, and that body is never posted.
    """
    carried_over = carried_over or []
    scope = scope or pr.summary_rounds.RoundScope()
    chain = chain or []
    issue_comments = content.issue_comments
    review_body_comments = content.review_body_comments
    sources_at = pr.summary_rounds.comment_timestamps(issue_comments, review_body_comments)
    held_by_key = {row.key: row.published for row in hand_held or []}
    # Ahead of the counts, not just the rows: a count with no row under it is a
    # claim the table cannot show the reader.
    folded = pr.summary_model.folded_item_ids(content, threads_by_id)

    def unfolded(*outcomes: FixOutcome) -> list[CommentItem]:
        return [e for e in content.of(*outcomes) if e.id not in folded]

    fixed = unfolded(FixOutcome.FIXED)
    already_addressed = unfolded(FixOutcome.ALREADY_ADDRESSED)
    dismissed = unfolded(FixOutcome.DISMISSED)
    settled_elsewhere = unfolded(FixOutcome.SETTLED_ELSEWHERE)
    open_questions = unfolded(FixOutcome.NEEDS_HUMAN)
    declined = unfolded(FixOutcome.DECLINED)
    deferred = unfolded(FixOutcome.DEFERRED)

    rows: list[str] = []
    held: list[str] = []
    # Row keys this render left to an earlier summary comment, not entries — the
    # two lists below feed the notes under the table, and are unrelated to the
    # SETTLED_ELSEWHERE bucket above.
    settled_earlier: list[str] = []
    open_earlier: list[str] = []
    # The fix commit is the tree the table describes; fall back to the reviewed
    # head when nothing was committed, then to HEAD of the worktree so an
    # addressed row always has a SHA to cite.
    link_sha = cp.sha or head_sha
    if not link_sha and wt_path is not None:
        link_sha = git.client.head_sha(short=True, cwd=wt_path) or ""
    deferred_status = pr.summary_model.ActionCell.deferred(
        deferred_issue_id, deferred_issue_url)

    def emit(
        entry: CommentItem, status: str, sha: str, bucket: FixOutcome,
        *, open_thread: bool = False,
    ) -> bool:
        """Append this entry's row, or the published one a human rewrote.

        Returns whether the entry's own classification reached the table, which
        is what the header counts count — the counts are derived from the rows
        rather than from the buckets so the two cannot disagree.

        A row an earlier summary comment already carries is left to that comment
        rather than restated — see `summary_rounds.RoundScope`. ``open_thread`` does not exempt
        a row from that test: an open question is as hard to find as one row
        among forty-three as it is one round back, and exempting the bucket is
        what turned the newest summary into the whole history again. It says
        which count reports the row when it is left out, because "settled" is
        the wrong word for a question still owed an answer.

        The entry's provenance goes to the scope with the outcome, because the
        floor on a decayed fix claim has to let an operator's settlement through
        — see `summary_rounds._decayed`. This is the frame that holds the entry,
        so it is the one that can answer.
        """
        cells = pr.summary_row.row_cells_for(
            entry, status, threads_by_id, repo, pr_number, sha, wt_path, host)
        # Prefer the bucket this render chose over `entry.outcome`: an
        # in-response already-addressed row publishes as FIXED so replay
        # compares FIXED to FIXED rather than suppressing a wording change.
        outcome = bucket
        marked = pr.summary_row.marked_row(cells, status, outcome)
        key = marked.key
        if not scope.covers(
            key, pr.summary_rounds.entry_activity_at(entry, threads_by_id, sources_at),
            outcome, entry.settled_by,
        ):
            (open_earlier if open_thread else settled_earlier).append(key)
            return False
        published = held_by_key.get(key)
        if published is None:
            rows.append(marked.line)
            return True
        rows.append(published)
        held.append(published)
        return False

    # Resolved once for the whole table: the count and the row it belongs to
    # are two renderings of one answer, and a count that disagreed with its own
    # rows would be the same contradiction in a smaller font.
    #
    # `sources_at` reaches the resolver as well as the round scope: a decomposed
    # item has no thread, so the comment it was cut from is the only surface
    # that can date the point it makes.
    history = history or pr.attribution.AddressingHistory(wt_path, sources_at)
    addressed_framings = [
        history.framing(e, threads_by_id.get(e.id)) for e in already_addressed
    ]

    # Built as lists, not generators, so the row-emitting side effect always
    # runs to completion before the count is taken — a later swap to a
    # short-circuiting aggregate over these lists cannot skip an entry.
    shown_fixed = [
        e for e in fixed
        if emit(
            e,
            pr.summary_row.fixed_status_for(
                e, cp, repo, history, threads_by_id.get(e.id), host),
            pr.attribution.attribute_commit(
                e, cp, history, threads_by_id.get(e.id)).sha or link_sha,
            FixOutcome.FIXED,
        )
    ]
    fixed_count = len(shown_fixed)
    # The cited SHA is the tree that satisfies the comment: an operator's
    # `--commit` when they named one, otherwise the same HEAD the file cell
    # permalinks against. Line history is not asked.
    addressed_shown = [
        (framing, emit(
            e,
            pr.summary_row.addressed_status_for(
                framing, sha=e.commit_sha or link_sha, repo=repo, host=host,
                verified=e.verified),
            e.commit_sha or link_sha,
            FixOutcome.FIXED if framing.in_response else FixOutcome.ALREADY_ADDRESSED,
        ))
        for e, framing in zip(already_addressed, addressed_framings, strict=True)
    ]
    # A satisfied row a commit made true after the review is a fix, and counts
    # as one. Only the rows whose code predates the comment are "already".
    fixed_count += sum(1 for f, shown in addressed_shown if shown and f.in_response)
    addressed_count = sum(
        1 for f, shown in addressed_shown if shown and not f.in_response
    )
    dismissed_count = sum([
        emit(e, pr.summary_model.ActionCell.DISMISSED, link_sha, FixOutcome.DISMISSED) for e in dismissed
    ])
    # Its own count, kept out of the fixed one. The row reports that the thread
    # is no longer owed, which is all its evidence supports: GitHub's resolve
    # button covers a reviewer who was answered or who withdrew the point as
    # readily as one whose fix landed. No SHA is named — resolution is not a
    # claim about the tree.
    settled_count = sum([
        emit(e, pr.summary_model.ActionCell.OUTSIDE_THE_PASS, link_sha,
             FixOutcome.SETTLED_ELSEWHERE)
        for e in settled_elsewhere
    ])
    declined_count = sum([
        emit(e, pr.summary_model.ActionCell.DECLINED, link_sha,
             FixOutcome.DECLINED, open_thread=True)
        for e in declined
    ])
    shown_questions: list[_QuestionBullet] = []
    for entry in open_questions:
        if questions_as_rows:
            emit(
                entry, pr.summary_model.HumanReason.prose_for(entry.reason),
                link_sha, FixOutcome.NEEDS_HUMAN, open_thread=True)
            continue
        status = pr.summary_model.HumanReason.prose_for(entry.reason)
        cells = pr.summary_row.row_cells_for(
            entry, status, threads_by_id, repo, pr_number, link_sha,
            wt_path, host)
        marked = pr.summary_row.marked_row(
            cells, status, FixOutcome.NEEDS_HUMAN)
        if not scope.covers(
            marked.key,
            pr.summary_rounds.entry_activity_at(
                entry, threads_by_id, sources_at),
            FixOutcome.NEEDS_HUMAN, entry.settled_by,
        ):
            open_earlier.append(marked.key)
            continue
        published = held_by_key.get(marked.key)
        if published is not None:
            rows.append(published)
            held.append(published)
            continue
        shown_questions.append(_QuestionBullet(entry, marked.key))
    deferred_count = sum([
        emit(e, deferred_status, link_sha, FixOutcome.DEFERRED) for e in deferred
    ])
    rows.extend(carried_over)
    held_count = len(held)
    carried_count = len(carried_over)

    table = ["## Review Comments Addressed", ""]
    # The verdict wordings and their separator belong to `pr.comments_fix`,
    # which prints the same line on the state dashboard. Two of the counts
    # below name no verdict — a row a human rewrote and a row carried over
    # from a round this checkout cannot account for — so they are passed as
    # extras rather than invented as outcomes no fix pass can produce.
    extras = []
    if held_count:
        extras.append(f"{held_count} hand-written")
    if carried_count:
        extras.append(f"{carried_count} carried over")
    table.append(pr.comments_fix.count_line({
        FixOutcome.FIXED: fixed_count,
        FixOutcome.ALREADY_ADDRESSED: addressed_count,
        FixOutcome.DISMISSED: dismissed_count,
        FixOutcome.SETTLED_ELSEWHERE: settled_count,
        FixOutcome.DEFERRED: deferred_count,
        FixOutcome.DECLINED: declined_count,
    }, extras))
    table.append("")

    if rows:
        table.append(pr.summary_model.TABLE_HEADER)
        table.append(pr.summary_model.TABLE_DIVIDER)
        table.extend(rows)
        table.append("")

    table.extend(_render_questions(
        shown_questions, threads_by_id, repo, pr_number, host))

    table.extend(_table_note(
        held_count, "row", "kept as published — the Action cell was written by "
        "hand, so this round did not re-render it."))
    table.extend(_table_note(
        carried_count, "row", "carried over from an earlier round that this "
        "checkout's state file does not cover."))
    table.extend(_table_note(
        len(open_earlier), "thread", "still open and awaiting an answer — raised "
        "in an earlier round and quiet since, left as published there rather than "
        "restated here."))
    table.extend(_table_note(
        len(settled_earlier), "thread", "settled in an earlier round and quiet "
        "since — left as published there rather than restated here."))

    replies = pr.summary_replies.render_reply_section(
        content, scope, kept_replies or {}, repo, pr_number, host)
    parts = [SUMMARY_MARKER, pr.published_record.FORMAT_MARKER]
    # A replies-only publish — `pr comments --reply` before any fix pass ran —
    # has no row, no question, and no note to put under the heading, and an
    # empty heading over an empty count line reads as a table lost. A round
    # with no replies keeps it: that is the "nothing to say" summary every
    # round has posted.
    if rows or shown_questions or open_earlier or settled_earlier or not replies:
        parts.extend(table)

    if not has_comment_items:
        parts.extend(_render_raw_comment_sections(review_body_comments, issue_comments))

    parts.extend(replies)

    parts.extend(_render_round_chain(chain))

    return RenderedSummary(body="\n".join(parts), fixed_rows=tuple(shown_fixed))


def build_summary_body(
    content: pr.summary_model.RoundContent,
    cp: pr.attribution.CommitPushResult,
    repo: str,
    pr_number: int,
    threads_by_id: dict[str, ReportThread],
    deferred_issue_id: str = "",
    deferred_issue_url: str = "",
    has_comment_items: bool = False,
    head_sha: str = "",
    carried_over: list[str] | None = None,
    hand_held: list[pr.summary_model.HeldRow] | None = None,
    wt_path: Path | None = None,
    history: pr.attribution.AddressingHistory | None = None,
    scope: pr.summary_rounds.RoundScope | None = None,
    chain: list[pr.summary_rounds.SummaryRound] | None = None,
    host: str = "",
    kept_replies: Mapping[str, str] | None = None,
    questions_as_rows: bool = False,
) -> str:
    """Build the markdown body for the fix summary comment."""
    return render_summary(
        content, cp, repo, pr_number, threads_by_id,
        deferred_issue_id=deferred_issue_id,
        deferred_issue_url=deferred_issue_url,
        has_comment_items=has_comment_items,
        head_sha=head_sha,
        carried_over=carried_over,
        hand_held=hand_held,
        wt_path=wt_path,
        history=history,
        scope=scope,
        chain=chain,
        host=host,
        kept_replies=kept_replies,
        questions_as_rows=questions_as_rows,
    ).body


def _render_questions(
    questions: list[_QuestionBullet],
    threads_by_id: dict[str, ReportThread],
    repo: str,
    pr_number: int,
    host: str,
) -> list[str]:
    # ceiling: bullets are scoped across rounds via `published_question_keys`,
    # but `summary_scope.carried_over_rows` only carries table rows on an
    # in-place edit from a checkout missing local state. Upgrade trigger: if a
    # cross-checkout in-place edit is reported to drop a foreign question
    # bullet, carry marked question bullets alongside `carried_over_rows`.
    if not questions:
        return []
    lines = [QUESTIONS_HEADING, ""]
    for question in questions:
        cell = pr.permalinks.thread_cell(
            question.entry, threads_by_id, repo, pr_number, host)
        lines.append(pr.published_record.mark_question(cell, question.key))
    lines.append("")
    return lines


def _table_note(count: int, noun: str, rest: str) -> list[str]:
    """A blockquote under the table for `count` rows, or nothing when it is zero.

    Every note the table carries reports rows the render left out of it, so they
    are one shape: a count, what was counted, and what became of them. The
    trailing blank keeps the notes separate paragraphs when several appear.
    """
    if not count:
        return []
    return [f"> {count} {noun}{core.text.plural(count)} {rest}", ""]


def _render_round_chain(chain: list[pr.summary_rounds.SummaryRound]) -> list[str]:
    """The footer linking every earlier summary comment on the PR, oldest first.

    What makes a scoped summary safe to read: the round it describes is the only
    one it holds, so the reader needs somewhere to go for the rest. Only the
    newest comment ever gains links — an edit notifies nobody, so rewriting the
    older comments to point forward would cost a request each and be seen by
    no one.
    """
    if not chain:
        return []
    links = " · ".join(f"[{r.number}]({r.url})" for r in chain)
    return ["---", "", f"**Earlier rounds:** {links}", ""]


def _render_raw_comment_sections(
    review_body_comments: list[dict],
    issue_comments: list[dict],
) -> list[str]:
    """Render unseen comments as summary sections (fallback when items weren't decomposed).

    Each kind gets its own section, so the two lists are filtered apart here
    rather than read off `summary_model.RoundContent.unseen`. What must not drift is the
    predicate, not the partition: a comment this prints is one that made
    `has_content` true, and a round whose only content was an unread comment
    would otherwise publish a table with nothing under it.
    """
    parts: list[str] = []
    unseen_reviews = pr.summary_model.unseen_comments(review_body_comments)
    if unseen_reviews:
        parts.extend(["### Review-Level Comments", ""])
        parts.extend(_format_review_body_items(unseen_reviews))
        parts.append("")

    unseen_issue = pr.summary_model.unseen_comments(issue_comments)
    if unseen_issue:
        parts.extend(["### Discussion Comments", ""])
        parts.extend(_format_issue_comment_items(unseen_issue))
        parts.append("")

    return parts


def _format_review_body_items(comments: list[dict]) -> list[str]:
    lines = []
    for c in comments:
        user = c.get("user", "unknown")
        state = c.get("state", "")
        summary = summarize_comment_body(c.get("body", ""))
        state_badge = f" ({state})" if state else ""
        lines.append(f"- **@{user}**{state_badge}: {summary}")
    return lines


def _format_issue_comment_items(comments: list[dict]) -> list[str]:
    lines = []
    for c in comments:
        user = c.get("user", "unknown")
        summary = summarize_comment_body(c.get("body", ""))
        lines.append(f"- **@{user}**: {summary}")
    return lines
