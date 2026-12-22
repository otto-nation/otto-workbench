"""Getting one round's summary onto the PR without shrinking the record.

The publish decision and the two paths that reach it: the fix pass posting at
the end of a round, and `--finish` re-rendering from state once a deferred
tracking issue exists. Both build the same body through `pr.summary_render` and
both come through `publish_summary`, which is where the record is protected —
a row the published comments hold and this render cannot account for is carried
forward rather than overwritten, and an Action cell a person rewrote is kept.

Whether to edit the existing comment or post a fresh one is decided here too,
because it changes what the round is allowed to leave out: an edit rewrites its
target wholesale, a fresh post replaces nothing. `pr.summary_rounds` does that
arithmetic; this hands it the decision.

A review cycle posts `Review Comments Addressed` comments as it goes. A round
nobody has spoken over since the last one edits that comment in place; a round a
reviewer has commented, reviewed, or replied below posts a new one, because an
edit notifies nobody. A comment covers its own round rather than the whole PR.
A thread quiet since the round that published it is left in that comment and
counted in a note. A footer links every earlier summary, so the newest comment
is the entry point to the whole record. Re-classification is read as an outcome,
not as cell text — one outcome has several wordings, so a round that only
re-words a cell changes nothing (`pr.summary_rounds`). A cell somebody rewrote
by hand states no outcome at all. An edit is the case that can destroy a row:
the comment is read before the edit and any row this run cannot account for is
carried forward verbatim, counted as `N carried over`, and logged. An edit never
drops a row it is the only comment holding.
"""

# ceiling: the immediate path and the --finish re-render are kept in one module
# because they share the publish rule and the warning that guards it, and a
# reader asking "how does a summary reach the PR" should see both answers
# together. Past that they overlap little: one is handed a live RoundContent,
# the other rebuilds one from the state file and reconciles a commit first.
# Upgrade trigger: once either path grows an import the other has no use for, or
# this file trips the source size cap, split the --finish half into
# `summary_finish.py` and leave the publish rule here.

# doc-group: publishing

from __future__ import annotations

import functools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import core.log
import core.markdown
import core.publishing
from git.land import CommitStatus
import pr.attribution
import pr.comments
import pr.history_rewrite
import pr.published_record
import pr.settlement
import pr.state
import pr.summary_model
import pr.summary_render
import pr.summary_replies
import pr.summary_rounds
import pr.summary_row
import pr.summary_scope
from pr.fix import FixOutcome, ItemOutcome
from pr.summary_render import SUMMARY_MARKER
from pr.thread_models import CommentItem, PRReport, ReportThread

def _warn_unattributed_fixes(
    fixed: Sequence[CommentItem],
    cp: pr.attribution.CommitPushResult,
    folded: set[str] | None = None,
    history: pr.attribution.AddressingHistory | None = None,
    threads_by_id: dict[str, ReportThread] | None = None,
) -> None:
    """Say so when rows claim fixes that no commit accounts for.

    The contradiction is caught rather than rendered silently: the summary goes
    out under the operator's name, and a row that asserts both halves is a claim
    about their branch that nothing in the run supports.

    This describes the table about to be published, so it counts that table's
    rows and no others. Two things follow, and both were once wrong here:

    - `folded` drops the entries the renderer will fold into a thread's row.
      They reach no reader, so counting them describes a list nobody sees and
      reads as a larger attribution problem than the branch has.
    - A row `summary_row.settled_outside_the_pass` recognises is not counted. The resolver
      declines to cite it, which is why it used to be, but the cell it renders
      is a specific claim about where the fix went — the work is on the branch,
      in a commit this run cannot name. Nothing about it contradicts itself, and
      the warning's own wording ("without a claim") never fitted it. What is
      left is the case the warning exists for: a row asserting a fix with
      nothing on the branch to show for it.

    The second half is asked through the same predicate the renderer asks, and
    of the record rather than of the rendered cell — the count and the rows
    under it are two readings of one answer and must not be able to disagree.
    `history` is passed on for the same reason: a row the table resolves to a
    commit is attributed, and counting it here would report an attribution
    problem the reader cannot see. Asking both of the same row costs one line
    lookup, not two — `history` memoizes on the location a row cites, which is
    why the caller hands over the instance the table will use rather than
    letting each build its own.

    An unpushed commit is not this either: the work is committed and the row
    says so, it is only the link that has to wait.
    """
    if pr.attribution.commit_unpushed(cp.status):
        return
    folded = folded or set()
    threads_by_id = threads_by_id or {}
    orphans = [
        e for e in fixed
        if e.id not in folded
        and not pr.attribution.attribute_commit(e, cp, history, threads_by_id.get(e.id)).cited
        and not pr.summary_row.settled_outside_the_pass(e, cp)
    ]
    if not orphans:
        return
    core.log.warn(
        f"{len(orphans)} fixed row(s) have no commit to attribute them to "
        f"(commit status: {cp.status}) — rendering them without a claim"
    )


def _round_history(
    content: pr.summary_model.RoundContent,
    wt_path: Path | None,
) -> pr.attribution.AddressingHistory:
    """The history this render resolves rows against, memoized for the whole render.

    One instance per render rather than one per question: `history` memoizes on
    the location a row cites, and `git log -L` is a process per location, so
    handing the same instance to the table and to the post-reconcile warning
    costs one lookup instead of two.

    The comment timestamps are read off the same round the table is built from,
    so a decomposed item's row can be dated against the comment it was cut out
    of. Without them every such row reads as predating the review, because the
    only other thing that dates a row is a review thread and an item has none.
    """
    return pr.attribution.AddressingHistory(
        wt_path,
        pr.summary_rounds.comment_timestamps(
            content.issue_comments, content.review_body_comments),
    )


def newest_reviewer_activity(report: PRReport) -> str:
    """The newest review or review comment on the PR that is not ours.

    Our own is excluded because the fix pass replies to threads before it
    publishes, and a run that counted its own replies would find the summary
    answered every single round.  An unknown login counts as somebody else's,
    the same way `ReportThread.my_login` reads "cannot tell" as not ours.

    Issue-level comments are not read here. `find_marker_comments` already lists
    them to locate the summary, so `MarkerComment.newest_other_at` covers them
    off that listing — and covers the bot comments the report filters out,
    which bury a summary as surely as a human's do.
    """
    mine = report.my_login.lower()
    stamps = [
        v.get("submitted_at", "") for v in report.verdicts
        if not mine or (v.get("user") or "").lower() != mine
    ]
    stamps += [
        c.get("createdAt", "")
        for thread in report.threads for c in thread.comments
        if not mine or ((c.get("author") or {}).get("login") or "").lower() != mine
    ]
    return max((s for s in stamps if s), default="")


def _answered_since(existing: pr.comments.MarkerComment, activity_at: str) -> bool:
    """Whether anything was said on the PR below the published summary.

    Editing is invisible: GitHub leaves the comment where it was posted and
    notifies nobody.  So an edit is only honest while the summary is still the
    last word — once a reviewer has answered below it, the round's outcome
    would land in a comment the reader has already scrolled past, and the round
    posts a fresh summary instead.

    A target with no timestamp keeps the in-place edit rather than guessing.
    The lookup could not read when the comment was posted, and guessing "buried"
    there would append a duplicate summary on every round for the life of the PR.
    """
    if not existing.comment_id or not existing.created_at:
        return False
    return max(existing.newest_other_at, activity_at) > existing.created_at


def _earlier_rounds(
    marked: pr.comments.MarkerHistory, target_id: int | None,
) -> list[pr.summary_rounds.SummaryRound]:
    """The summary comments this round's footer links back to, oldest first.

    ``target_id`` is the comment being edited, left out because a comment
    linking itself tells the reader nothing. A fresh post names no target and
    links every one of them.
    """
    return [
        pr.summary_rounds.SummaryRound(number, c.url)
        for number, c in enumerate(marked.comments, 1)
        if c.url and (target_id is None or c.comment_id != target_id)
    ]


def publish_summary(
    repo: str, pr_number: int, build_body: Callable[..., str | pr.summary_render.RenderedSummary],
    activity_at: str = "", folded: frozenset[str] = frozenset(),
    folded_texts: frozenset[str] = frozenset(),
    reply_keys: frozenset[str] = frozenset(),
    force_reply_keys: frozenset[str] = frozenset(),
    known_reply_keys: frozenset[str] = frozenset(),
    warn_fixed: Callable[[tuple[CommentItem, ...]], None] | None = None,
) -> str | None:
    """Publish the round without shrinking the record the PR already holds.

    `build_body(carried_over=..., scope=..., chain=...)` renders from local
    state. It is called again when the published comments hold rows this render
    must not write — rows it did not cover at all, and rows a person edited —
    because those rows have to reach the reader through the same
    body: the counts line and the table are one artifact, not two.

    ``folded`` is passed through to `summary_scope.carried_over_rows` rather
    than read off the body this renders. Only the caller has the typed entries
    the fold was decided from, and reading the File cell markdown instead is
    one the renderer is free to drop the line from. ``folded_texts`` is the
    same for the items the fold reached on text, which have no location at all.

    The comment is edited in place while nothing has been said below it, and
    posted fresh once something has — see `_answered_since`. Which one
    it is decides how much of the record this body has to carry. An edit
    replaces its target, so every row that target holds is re-rendered or
    carried forward. A fresh comment replaces nothing: the earlier rounds stay
    where they were posted, so this one describes its own round and links back
    to them — see `summary_rounds.RoundScope` and `_earlier_rounds`.

    A lookup that fails outright carries nothing: `MarkerHistory.comments` is
    empty, so this cannot tell comments it could not read from a PR that has
    none. Everything is then rendered and `post_issue_comment` posts rather than
    patching, on the standing trade that a duplicate comment beats a lost
    update — the earlier rounds stay readable in the comments this run could
    not reach.

    An edit that would take the comment past GitHub's size limit is posted
    fresh instead. That is the same trade the answered path makes: the rows the
    target holds stay where they were published, and this round links back to
    them. Only a body too large even scoped to its own round is refused, loudly,
    since GitHub would refuse it anyway.

    The review-body reply blocks under the table get the same protection.
    ``reply_keys`` is the set this round has a reply for
    (`summary_replies.reply_block_keys`); an edit keeps a block on its target
    that a person rewrote, or that answers a review outside that set, verbatim.
    ``force_reply_keys`` names the reviews an explicit `--reply` just answered,
    whose hand-edited block that answer replaces. ``known_reply_keys``
    (`summary_replies.known_reviews`) names the reviews this round holds items
    for, whose dismissal-only block outside ``reply_keys`` was withdrawn rather
    than written elsewhere, and is dropped instead of carried.
    """
    marked = pr.comments.find_marker_comments(repo, pr_number, SUMMARY_MARKER)
    existing = marked.newest
    answered = _answered_since(existing, activity_at)
    reconcile = functools.partial(
        _reconcile, marked, build_body=build_body, folded=folded,
        folded_texts=folded_texts, reply_keys=reply_keys, force_reply_keys=force_reply_keys,
        known_reply_keys=known_reply_keys)
    reconciled = reconcile(answered)
    overflowed = not answered and len(reconciled.body) > GITHUB_COMMENT_LIMIT
    if overflowed:
        core.log.warn(
            f"Editing the published summary in place would make it "
            f"{len(reconciled.body)} characters, over GitHub's {GITHUB_COMMENT_LIMIT} "
            "— posting a fresh one scoped to this round instead"
        )
        answered = True
        reconciled = reconcile(answered)
    if len(reconciled.body) > GITHUB_COMMENT_LIMIT:
        core.log.error(
            f"This round's summary is {len(reconciled.body)} characters, over "
            f"GitHub's {GITHUB_COMMENT_LIMIT} even scoped to this round — not posting it"
        )
        return None
    if warn_fixed is not None:
        warn_fixed(reconciled.fixed_rows)
    for row in reconciled.held:
        core.log.warn(
            f"Keeping the hand-written row {_row_label(row.published)}: "
            f"{pr.summary_scope.row_action_cell(row.published)!r} — this round would have "
            f"rendered {pr.summary_scope.row_action_cell(row.replaced_by)!r}"
        )
    if reconciled.carried:
        core.log.warn(
            f"Published summary has {reconciled.carried} row(s) this run cannot account "
            "for — carrying them forward rather than dropping them"
        )
    for block in reconciled.replies.held:
        core.log.warn(
            f"Keeping the hand-edited reply to {pr.summary_replies.block_label(block)} — "
            "answer it again with `pr comments --reply` to replace it"
        )
    if reconciled.replies.carried:
        core.log.warn(
            f"Published summary has {len(reconciled.replies.carried)} review reply "
            "block(s) this round does not render — carrying them forward rather "
            "than dropping them"
        )
    for block in reconciled.replies.withdrawn:
        core.log.info(
            f"Dropping the dismissal block for {pr.summary_replies.block_label(block)} — "
            "its dismissals were withdrawn"
        )
    if answered:
        if not overflowed:
            core.log.info(
                "The published summary has been answered since it was posted — "
                "posting a fresh one scoped to this round rather than editing a "
                "comment nobody will re-read"
            )
        return pr.comments.post_issue_comment(repo, pr_number, reconciled.body)
    return pr.comments.post_issue_comment(
        repo, pr_number, reconciled.body, marker=SUMMARY_MARKER, existing=existing,
    )


# GitHub refuses an issue comment body longer than this, counted in characters.
GITHUB_COMMENT_LIMIT = 65_536


@dataclass(frozen=True)
class _Reconciled:
    """A rendered summary body, and what it kept that this round did not write."""

    body: str
    held: list[pr.summary_model.HeldRow]
    carried: int
    replies: pr.summary_replies.KeptReplies = pr.summary_replies.KeptReplies()
    fixed_rows: tuple[CommentItem, ...] = ()


def _unpack_render(
    result: str | pr.summary_render.RenderedSummary,
) -> pr.summary_render.RenderedSummary:
    if isinstance(result, pr.summary_render.RenderedSummary):
        return result
    return pr.summary_render.RenderedSummary(body=result)


def _reconcile(
    marked: pr.comments.MarkerHistory, answered: bool, *,
    build_body: Callable[..., str | pr.summary_render.RenderedSummary],
    folded: frozenset[str], folded_texts: frozenset[str],
    reply_keys: frozenset[str], force_reply_keys: frozenset[str],
    known_reply_keys: frozenset[str],
) -> _Reconciled:
    """Render the round, then re-render around the rows it must not write.

    Held rows are resolved before carried ones, and the carry-forward set is
    then computed against the identity body — open questions as table rows,
    the way `emit` used to write them — so a published question row is held
    or dropped rather than carried *and* listed under Questions.

    The reply blocks to keep are known before the first render — they depend
    only on the target and the reply set — so every render carries them.
    `kept_replies` is only passed when there are some, as `hand_held` is.
    """
    existing = marked.newest
    scope = pr.summary_rounds.round_scope(marked, answered)
    replies = pr.summary_replies.kept_replies(
        existing.body, answered, reply_keys, scope.elsewhere_reply_keys, force_reply_keys,
        known_reply_keys)
    render = functools.partial(
        build_body,
        scope=scope,
        chain=_earlier_rounds(marked, None if answered else existing.comment_id),
        **({"kept_replies": replies.blocks} if replies.blocks else {}),
    )
    identity = _unpack_render(render(carried_over=[], questions_as_rows=True)).body
    hand_held = pr.summary_scope.hand_written_rows(marked.bodies, identity)
    rendered = _unpack_render(render(carried_over=[], hand_held=hand_held))
    # Only against the comment being replaced. A row on any other summary
    # comment is still published there, and lifting it into this one would
    # restate the round the chain already carries. Matching uses the identity
    # body so a question this round accounts for is not treated as lost.
    carried = pr.summary_scope.carried_over_rows(
        "" if answered else existing.body, identity, scope.elsewhere_keys, folded,
        folded_texts)
    if carried:
        rendered = _unpack_render(render(carried_over=carried, hand_held=hand_held))
    return _Reconciled(
        rendered.body, hand_held, len(carried), replies, rendered.fixed_rows,
    )


def _row_label(row: str) -> str:
    """A published row named for a log line: its Thread cell and its anchor.

    The key a row is matched on is a hash, which tells the operator nothing, so
    the line names the row the way they would find it in the comment.
    """
    line = pr.published_record.unmarked(row)
    cells = core.markdown.row_cells(line)
    label = repr(core.markdown.plain_cell(cells[0])) if cells else repr(line)
    anchor = (pr.summary_model.THREAD_ANCHOR_RE.search(line)
              or pr.summary_model.ITEM_ANCHOR_RE.search(line))
    return f"{label} ({anchor.group(0)})" if anchor else label


def post_fix_summary(
    content: pr.summary_model.RoundContent,
    cp: pr.attribution.CommitPushResult,
    repo: str,
    pr_number: int,
    threads_by_id: dict[str, ReportThread],
    has_comment_items: bool = False,
    head_sha: str = "",
    activity_at: str = "",
    wt_path: Path | None = None,
    history: pr.attribution.AddressingHistory | None = None,
    host: str = "",
) -> str | None:
    """Post summary issue comment to the PR. Returns the comment URL or None."""
    if not content.has_content:
        return None
    history = history or _round_history(content, wt_path)
    url = publish_summary(repo, pr_number, functools.partial(
        pr.summary_render.render_summary,
        content, cp, repo, pr_number, threads_by_id,
        has_comment_items=has_comment_items,
        head_sha=head_sha,
        wt_path=wt_path,
        history=history,
        host=host,
    ), activity_at=activity_at,
        folded=pr.summary_model.folded_locations(content, threads_by_id),
        folded_texts=pr.summary_model.folded_restatements(content, threads_by_id),
        # ceiling: no `known_reply_keys` here — `known_reviews` reads
        # `by_outcome`, which on a live pass holds only what it touched, so a
        # withdrawn dismissal stays carried until a `--finish` re-renders from
        # the whole record. The blocks themselves already render from it
        # (`record_items`). Upgrade trigger: once a stale dismissal block
        # surviving a live edit is reported, read `known_reviews` off
        # `record_items` and pass it here.
        reply_keys=pr.summary_replies.reply_block_keys(content),
        warn_fixed=lambda rows: _warn_unattributed_fixes(
            rows, cp, None, history, threads_by_id))
    if url:
        core.log.info(f"Posted fix summary: {url}")
    elif core.publishing.enabled():
        core.log.error("failed to post fix summary")
    return url


def summary_still_owed(
    content: pr.summary_model.RoundContent, commit_status: str, has_unaccounted: bool,
) -> bool:
    """Whether this round has a fix summary the PR has not been told about.

    Discussion that is still open, a commit that never reached the remote, or
    threads this pass could not account for all make the summary premature, so
    it has to be rendered again later whatever went out. Otherwise the round
    owes a summary exactly when it has one to render, which is
    `summary_model.RoundContent.has_content` — not the outcomes this pass produced. A round
    settled entirely as `already_addressed`, by the agent or by `--settle`,
    renders a full table while producing neither a fix nor a dismissal, and a
    clause naming only those two buckets closes it out with the published
    comment still holding the previous round's rows.

    Whether the summary then went out is not asked here: the caller pairs this
    with `summary_url is None`, so a draft that printed the table and a post the
    API refused both leave it owed without this reading the publishing gate.

    A hand-written Action cell does not retire the render this owes, and is not
    read here. The question is whether local state still has something to say,
    and it does: the thread is recorded as `needs_human` either way, and the
    render that answers this is now the one that preserves the cell. Reading the
    published comment from here would cost a second listing per run to change
    nothing but which of two harmless renders happens.
    """
    if content.of(FixOutcome.DEFERRED) or content.needs_a_person or has_unaccounted:
        return True
    if pr.attribution.commit_unpushed(commit_status):
        return True
    return content.has_content


def post_or_defer_summary(
    content: pr.summary_model.RoundContent,
    cp: pr.attribution.CommitPushResult,
    repo: str,
    pr_number: int,
    threads_by_id: dict[str, ReportThread],
    has_comment_items: bool = False,
    head_sha: str = "",
    activity_at: str = "",
    wt_path: Path | None = None,
    host: str = "",
) -> str | None:
    """Post summary immediately or defer to state when discussion is pending.

    Returns the comment URL if posted, None if deferred or nothing to post.
    When deferred, the summary is re-rendered from FixSummary during --finish.
    """
    if pr.attribution.commit_unpushed(cp.status):
        core.log.info("Deferred fix summary — commit not on the remote, will post after push lands")
        return None

    if not content.needs_a_person and not content.of(FixOutcome.DEFERRED):
        return post_fix_summary(
            content, cp, repo, pr_number, threads_by_id,
            has_comment_items=has_comment_items,
            head_sha=head_sha,
            activity_at=activity_at,
            wt_path=wt_path,
            host=host,
        )

    core.log.info("Deferred fix summary — will render from state on --finish")
    return None


@dataclass(frozen=True)
class SummaryOutcome:
    """What became of one round's summary: where it went, and whether it is owed.

    The two questions are separate and the answer that matters is neither of
    them alone. `url` is where the comment landed, or None for a draft, a
    refusal, or a render the round declined to attempt. `owed` is whether local
    state still has something to say, which `summary_still_owed` decides from
    the round rather than from what went out.

    `deferred` is their conjunction, and it exists here because it was written
    out at four call sites that all had to agree — two building a `FixSummary`
    and two building a `CommentFixResult`. A round whose post succeeded owes
    nothing further; a round that printed its table to stderr, or whose post
    the API refused, is owed and `--finish` re-renders it. Spelled at each site
    instead, the pair drifts, and the drift is silent: the state file says the
    summary went out and the published comment holds the previous round's rows.
    """

    url: str | None
    owed: bool

    @property
    def deferred(self) -> bool:
        """Whether `--finish` still has this round's table to render."""
        return self.url is None and self.owed

    @property
    def recorded_url(self) -> str:
        """The url as the state file spells it — empty rather than None.

        `FixSummary.summary_url` is cycle-scoped and merges by truthiness, so an
        empty string reads as "this round posted nothing" and leaves the live
        comment's url standing. None would not survive the round trip.
        """
        return self.url or ""


def publish(
    content: pr.summary_model.RoundContent,
    cp: pr.attribution.CommitPushResult,
    repo: str,
    pr_number: int,
    threads_by_id: dict[str, ReportThread],
    report: PRReport,
    *,
    has_comment_items: bool,
    has_unaccounted: bool,
    head_sha: str,
    wt_path: Path | None = None,
    host: str = "",
) -> SummaryOutcome:
    """Render this round's summary and say what is still owed after it.

    The two halves asked together, because they are two readings of one round
    and the caller needs both. Asked apart, a caller can pair a post with the
    wrong round's debt — which is the shape the four hand-written conjunctions
    this replaces were one edit away from.

    The debt is computed before the post rather than after: it is a question
    about what this round has to say, not about whether saying it worked, and
    `SummaryOutcome.deferred` is where the two meet.
    """
    owed = summary_still_owed(content, cp.status, has_unaccounted)
    url = post_or_defer_summary(
        content, cp, repo, pr_number, threads_by_id,
        has_comment_items=has_comment_items,
        head_sha=head_sha,
        activity_at=newest_reviewer_activity(report),
        wt_path=wt_path,
        host=host,
    )
    return SummaryOutcome(url, owed)


def push_still_pending(state: pr.state.PRState) -> bool:
    """Whether the fix commit is on the branch but not yet on the remote.

    The condition `render_deferred_summary` logs "Push still pending" under.
    An orphaned SHA is not pending a push — it is not on the branch.
    """
    record = state.fix.fix
    if not (pr.attribution.commit_unpushed(record.commit_status) and record.commit_sha):
        return False
    wt_path = Path(state.identity.worktree_root) if state.identity.worktree_root else None
    return pr.attribution.landing_of(record, wt_path) is pr.attribution.FixLanding.UNPUSHED


@dataclass(frozen=True)
class DeferredRender:
    """What `--finish` (and `--reply rb-...`) did with the deferred summary.

    `url` is where the comment landed, or None when nothing was posted. A
    refusal, a push still pending, a draft, a summary nothing owes, and a post
    GitHub refused all leave `url` None; `refused` is the one that still owes
    an answer on a handed-back thread. Do not widen this to a tuple — a later
    field has to land here. `unanswered` is a tuple on a frozen dataclass, so
    it is fixed at construction.
    """

    url: str | None
    unanswered: tuple[ItemOutcome, ...] = ()

    @property
    def refused(self) -> bool:
        return bool(self.unanswered)


def render_deferred_summary(
    state: pr.state.PRState, report: PRReport, repo: str, pr_number: int,
    threads_by_id: dict[str, ReportThread], host: str = "",
    force_reply_keys: frozenset[str] = frozenset(),
    answered_now: frozenset[str] = frozenset(),
    answered_sources: Mapping[str, FixOutcome] | None = None,
) -> DeferredRender:
    """Re-render fix summary from state and post it.

    Called during --finish after the deferred tracking issue has been created
    and stored in state.fix.  Rebuilds the summary body from the recorded
    outcomes so the issue link renders inline — no string patching.
    Updates state.fix.summary_url and summary_deferred on success.

    Also how `pr comments --reply` publishes a review-body reply: it stores the
    reply, re-arms the summary, and calls this with the review in
    ``force_reply_keys`` — see `publish_summary`. `url` is None when a summary
    nothing owes, a push is still pending, a draft printed, a post GitHub
    refused, or a handed-back thread still has no answer on GitHub; the caller
    tells them apart by `refused` and whether `summary_deferred` is still set.

    A NEEDS_HUMAN or DECLINED review thread with no answer on GitHub since it
    was handed back refuses the post: the summary would report an outcome
    nothing on the thread backs. `answered_now` is the ids this run answered
    after `report.threads` was fetched (a tracking-issue reply, for example).
    `answered_sources` is the caller's own `report_answered_sources` when it
    already holds one for this run; None fetches it here.
    """
    fix = state.fix
    record = fix.fix
    if not fix.summary_deferred:
        return DeferredRender(None)

    owed = pr.settlement.unanswered_handbacks(
        record, threads_by_id, answered_now, fix.reviewers,
        pr.settlement.report_answered_sources(record, report, repo, pr_number)
        if answered_sources is None else answered_sources,
    )
    if owed:
        pr.settlement.report_unanswered_handbacks(owed)
        return DeferredRender(None, tuple(owed))

    wt_path = Path(state.identity.worktree_root) if state.identity.worktree_root else None

    # Only an unpushed recorded commit holds the summary. A refused commit with
    # no SHA still renders: the summary reports the failure rather than
    # claiming a fix, so there is nothing for it to wait on.
    status = record.commit_status
    held = bool(pr.attribution.commit_unpushed(status) and record.commit_sha)
    landing = (pr.attribution.landing_of(record, wt_path) if held
               else pr.attribution.FixLanding.LANDED)
    if landing is pr.attribution.FixLanding.UNPUSHED:
        core.log.info("Push still pending — keeping summary deferred")
        return DeferredRender(None)
    # An orphaned SHA is not pending a push; `follow_history_rewrite` has
    # already said it is no longer on the branch.
    if landing is not pr.attribution.FixLanding.LANDED:
        return DeferredRender(None)
    if held:
        status = CommitStatus.PUSHED
        # Same reason as the deferred-reply queue: only a run that actually
        # publishes may retire an unpushed status, or the queue is lost silently.
        if core.publishing.enabled():
            record.commit_status = status

    # A plain partition over every outcome, with nothing dropped: this renderer
    # is the only one --finish reaches, and the condition that routes here is
    # the presence of needs_human. Those threads are the Questions section
    # (and, for inline threads, the question reply), not table rows — omitting the
    # bucket would drop the items that took the most operator judgment.
    #
    # _finish_deferred_work reconciles the snapshot against GitHub before
    # calling this, so a thread settled outside the fix pass has already left
    # DEFERRED and NEEDS_HUMAN — for FIXED where our own reply names the
    # verdict, and for SETTLED_ELSEWHERE where the resolve button is the whole
    # of the evidence.
    #
    # The rows are entries again before any of it: the reviewer column, the
    # permalink and the fold key are all read off an entry, and rebuilding them
    # here is what leaves every renderer downstream with one type to handle.
    by_outcome: dict[FixOutcome, list[CommentItem]] = {}
    for o in record.items:
        by_outcome.setdefault(o.outcome, []).append(
            CommentItem.from_outcome(o, fix.reviewers.get(o.id, "")),
        )
    content = pr.summary_model.RoundContent(
        by_outcome=by_outcome,
        issue_comments=report.issue_comments,
        review_body_comments=report.review_body_comments,
        source_replies=fix.source_replies,
        record_items=pr.summary_model.record_entries(record.items, fix.reviewers),
    )

    cp = pr.history_rewrite.reconciled_commit(record, status, wt_path)
    history = _round_history(content, wt_path)
    url = publish_summary(repo, pr_number, functools.partial(
        pr.summary_render.render_summary,
        content, cp, repo, pr_number, threads_by_id,
        deferred_issue_id=fix.deferred_issue_id,
        deferred_issue_url=fix.deferred_issue_url,
        has_comment_items=fix.has_comment_items,
        head_sha=cp.sha or state.identity.head_sha,
        wt_path=wt_path,
        history=history,
        host=host,
    ), activity_at=newest_reviewer_activity(report),
        folded=pr.summary_model.folded_locations(content, threads_by_id),
        folded_texts=pr.summary_model.folded_restatements(content, threads_by_id),
        reply_keys=pr.summary_replies.reply_block_keys(content),
        force_reply_keys=force_reply_keys,
        known_reply_keys=pr.summary_replies.known_reviews(content),
        warn_fixed=lambda rows: _warn_unattributed_fixes(
            rows, cp, None, history, threads_by_id))
    if url:
        core.log.info(f"Posted deferred fix summary: {url}")
        fix.summary_posted(url)
    elif core.publishing.enabled():
        core.log.error("failed to post deferred fix summary")
    return DeferredRender(url)
