"""What a PR is owed an answer for — the one definition `pr comments`, `pr batch`
and standup share.

Owed feedback is three things: review threads triage would still classify
(not RESOLVED or ADDRESSED, and nobody has settled); visible review bodies from
someone else that carry text and are neither pending, dismissed, nor minimized
(`PRData.review_body_comments`); and PR comments from someone else excluding
non-reviewing bots (`PRData.non_self_issue_comments`, which keeps comments from
bots that submitted a visible review on this PR). Passing
``include_bot_threads=False`` (standup) drops bot-only feedback across all
three kinds. The two top-level kinds are then filtered through the seen record a successful triage writes
(`CommentsSummary.seen_*`), keyed on comment id *and* edit stamp, once any
items triage decomposed from them are settled and their summary is published. A
review body is also answered when GitHub shows it so (`answered_review_body_ids`):
a reply the viewer published, or a later approval from the same reviewer — read
off the PR itself, so another machine's answer counts.

`pr comments` flags what triage may skip with `mark_seen`; `pr batch` and
standup both call `comments_need` over a search node so they cannot disagree
with `pr comments` about what is owed. Both read seen-ness through `is_seen`,
so the planner cannot skip a review body that `pr comments` would decompose,
nor plan a step for one it would drop.

The default `comments_need` contract matches `pr comments` triage: locally
settled threads stay settled even when `replies_pending`, and seen top-level
comments stay seen even when `summary_deferred` or an item is unsettled.
`require_published=True` (standup) additionally treats unpublished closeout
and unsettled decomposed items as still owed.
"""

# doc-group: publishing

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import TYPE_CHECKING

import gh.pr_pages
import pr.published_record
from gh.pr_data import PRData, configured_bot_logins, is_bot_author
from pr.comments import compute_thread_state
from pr.comments_state import ThreadState

if TYPE_CHECKING:
    # Type-only: `pr.domains` renders an `OwedFeedback` on the status line, so
    # it imports this module and a runtime import back would be a cycle.
    # `pr.state` imports domains, so comments_need takes PRState only as a hint.
    from pr.domains import CommentsSummary
    from pr.state import PRState

# Newest comments on each thread — `settlement.settled_ids` and
# `_thread_is_bot_only`. Nested under reviewThreads, so GitHub prices it per
# thread.
# ceiling: a reply older than a thread's newest five comments, posted after
# the thread was settled, leaves the PR with no comments owed; a human-started
# thread with five or more subsequent bot/viewer comments also falls off this
# window and looks bot-only in standup. Raise this once a thread is seen to
# carry that much traffic between two plans.
THREAD_COMMENTS = 5

# GitHub 502s a request that runs past about ten seconds; each PR's nested
# threads cost about a quarter of a second.
# ceiling: lower if a 10-PR comments search 502s; raise only if pages are
# fast and round-trips dominate.
COMMENTS_SEARCH_PAGE = 10

# ceiling: reviewThreads first:100 is unpaginated; page it if a PR has >100
# threads. A PR whose only unanswered feedback is older than its newest 100
# reviews or PR comments is invisible here; page them, as `pr comments` does,
# once a PR carries that much top-level traffic.
COMMENTS_NODE_FIELDS = f"""
  headRefOid
  headRefName
  baseRefName
  reviewThreads(first: {gh.pr_pages.GQL_THREADS_LIMIT}) {{
    nodes {{ id isResolved comments(last: {THREAD_COMMENTS}) {{
      nodes {{ createdAt lastEditedAt author {{ login __typename }} }} }} }}
  }}
  reviews(last: {gh.pr_pages.GQL_REVIEWS_LIMIT}) {{
    nodes {{ databaseId state body minimizedReason submittedAt lastEditedAt author {{ login __typename }} }}
  }}
  comments(last: {gh.pr_pages.GQL_ISSUE_COMMENTS_LIMIT}) {{ nodes {{ databaseId body createdAt lastEditedAt author {{ login __typename }} }} }}
""".rstrip("\n") + "\n"


def edit_stamp(comment: dict) -> str:
    """When this comment's body was last rewritten, or "" if never.

    One spelling for the helpers below, so the key they record and the key
    they compare against cannot come to disagree about which field dates a
    comment.
    """
    return comment.get("last_edited_at", "") or ""


def is_seen(comment: dict, prior: dict[int, str]) -> bool:
    """Whether the last triage read *this* text of *comment*.

    Seen means this text was read, not that this comment id was: an edit keeps
    the id, so matching on id alone treats a rewritten comment as handled. A
    reviewer who edits a comment to add a demand is asking for something, and
    that is the case an id-only record loses.

    A comment absent from `prior` is unseen, which is also how a state file
    written before the stamps existed reads. That direction is deliberate: a
    false unseen re-reports something once, a false seen drops it for good.
    """
    cid = comment.get("id")
    return cid is not None and cid in prior and prior[cid] == edit_stamp(comment)


def mark_seen(comments: list[dict], prior: dict[int, str]) -> None:
    """Flag each comment the last round already read, in place.

    `triage.collect_unseen_comments` drops a comment flagged seen before an
    agent ever reads it; see `is_seen` for what counts.
    """
    for c in comments:
        c["seen"] = is_seen(c, prior)


def seen_record(comments: list[dict]) -> dict[int, str]:
    """What this round read, for the next round to compare against.

    A comment with no id is left out rather than recorded under one. Both
    builders take the id from `databaseId`, which GraphQL can omit, and the key
    type here is `int`: a `None` key serialises to the JSON string `"null"`,
    which `serde` then refuses to coerce back on load, so `load_state`
    discards the whole file as unreadable. Under the former `list[int]` shape
    the bad entry cost one dropped field; under this one it would cost every
    verdict, round and outcome the PR had accumulated.
    """
    return {c["id"]: edit_stamp(c) for c in comments if c.get("id") is not None}


def _written_at(edited: str | None, first: str | None) -> str:
    """When a review or comment last changed: its edit stamp, else its first one."""
    return edited or first or ""


def _reply_stamps(pr_data: PRData) -> dict[str, str]:
    """Review id → when the viewer last wrote a reply block for it."""
    me = pr_data.viewer_login.lower()
    if not me:
        return {}
    replied: dict[str, str] = {}
    for comment in pr_data.issue_comments:
        if ((comment.get("author") or {}).get("login") or "").lower() != me:
            continue
        stamp = _written_at(comment.get("lastEditedAt"), comment.get("createdAt"))
        keys = [b.key for b in pr.published_record.published_reply_blocks(
            comment.get("body") or "") if b.key]
        for key in keys:
            replied[key] = max(stamp, replied.get(key, ""))
    return replied


def _approval_stamps(pr_data: PRData) -> dict[str, str]:
    """Reviewer login (lower-cased) → when they last approved."""
    approved: dict[str, str] = {}
    for review in pr_data.reviews:
        if review.get("state") != "APPROVED" or review.get("minimizedReason"):
            continue
        login = ((review.get("author") or {}).get("login") or "").lower()
        if login:
            approved[login] = max(review.get("submittedAt") or "", approved.get(login, ""))
    return approved


def answered_review_body_ids(
    pr_data: PRData, extra_logins: Collection[str] | None = None,
    *, include_review_bots: bool = True,
) -> set[int]:
    """The review bodies GitHub already shows answered, whatever this machine recorded.

    Two things answer a review body, both read off *pr_data* alone so that
    `pr comments`, `pr batch`, the board and standup agree without a shared
    state file:

    - a reply block for the review (`pr-comments:review-reply k=<id>`) in a
      comment the viewer wrote, written on or after the review's latest write.
      Only the viewer's own comments count: anyone can paste a marker.
    - an `APPROVED` review from the same reviewer submitted strictly after the
      review body's latest write. Another reviewer's approval answers nothing
      of theirs, and an edit to the body after the approval re-opens it.
    """
    # ceiling: a reply block is dated by its whole comment's edit stamp, so an
    # unrelated in-place edit of the summary comment can clear a later-edited
    # review body whose block was not rewritten. Upgrade trigger: once the
    # review-reply marker carries a per-block stamp, date each block by it.
    replied = _reply_stamps(pr_data)
    approved = _approval_stamps(pr_data)
    answered: set[int] = set()
    for review in pr_data.review_body_comments(
            pr_data.viewer_login, extra_logins=extra_logins,
            include_review_bots=include_review_bots):
        if review.get("id") is None:
            continue
        written = _written_at(review["last_edited_at"], review["submitted_at"])
        if not written:
            continue
        key = str(review["id"])
        if (key in replied and replied[key] >= written) \
                or approved.get(review["user"].lower(), "") > written:
            answered.add(review["id"])
    return answered


def _plural(count: int, noun: str, plural: str) -> str:
    return f"{count} {noun if count == 1 else plural}"


@dataclass(frozen=True)
class OwedFeedback:
    """How much of each kind of feedback is still owed an answer."""

    threads: int = 0
    review_bodies: int = 0
    issue_comments: int = 0

    @property
    def owed(self) -> bool:
        return bool(self.threads or self.review_bodies or self.issue_comments)

    def describe(self) -> str:
        """Name what is owed — '1 unresolved thread, 2 unanswered review bodies' — or ""."""
        parts = []
        if self.threads:
            parts.append(_plural(self.threads, "unresolved thread", "unresolved threads"))
        if self.review_bodies:
            parts.append(_plural(self.review_bodies, "unanswered review body",
                                 "unanswered review bodies"))
        if self.issue_comments:
            parts.append(_plural(self.issue_comments, "unanswered PR comment",
                                 "unanswered PR comments"))
        return ", ".join(parts)


def _thread_is_bot_only(
    thread: dict, viewer: str, extra_logins: Collection[str],
) -> bool:
    """True when every non-viewer comment is from a bot, and at least one is.

    A thread stub with no comments is not bot-only: fixtures and truncated
    nodes would otherwise vanish from standup and from `pr batch` alike.
    """
    me = viewer.lower()
    others = []
    for comment in (thread.get("comments") or {}).get("nodes") or []:
        author = comment.get("author") or {}
        login = author.get("login", "") if isinstance(author, dict) else ""
        if me and isinstance(login, str) and login.lower() == me:
            continue
        others.append(author)
    return bool(others) and all(
        is_bot_author(author, extra_logins=extra_logins) for author in others
    )


def _thread_owed(
    thread: dict, settled: set[str], viewer: str, *,
    include_bot_threads: bool, extra_logins: Collection[str],
) -> bool:
    if thread.get("id") in settled:
        return False
    state = compute_thread_state(
        (thread.get("comments") or {}).get("nodes") or [],
        bool(thread.get("isResolved")), viewer,
    )
    if state in (ThreadState.RESOLVED, ThreadState.ADDRESSED):
        return False
    if not include_bot_threads and _thread_is_bot_only(
            thread, viewer, extra_logins):
        return False
    return True


def owed_feedback(
    pr_data: PRData, settled: set[str],
    seen: "CommentsSummary | None",
    *,
    include_bot_threads: bool = True,
    bot_logins: Collection[str] | None = None,
) -> OwedFeedback:
    """What `pr comments` would find to answer on the PR *pr_data* describes.

    *settled* is the thread ids a recorded fix outcome already settled, and
    *seen* the PR's saved comments summary — None when `pr comments` has never
    run, which leaves every top-level comment unseen. Reads `pr_data`'s review
    threads (``id``, ``isResolved``, comment nodes), reviews and issue comments.
    A thread whose last word is ours (ADDRESSED) is not owed, matching triage.
    Bot-only threads, bot review bodies, and review-bot issue comments stay
    owed unless *include_bot_threads* is false (standup).
    """
    seen_bodies = seen.seen_review_body_comments if seen is not None else {}
    seen_comments = seen.seen_issue_comments if seen is not None else {}
    me = pr_data.viewer_login
    extras = (
        configured_bot_logins() if bot_logins is None
        else frozenset(login.lower() for login in bot_logins)
    )
    answered = answered_review_body_ids(
        pr_data, extra_logins=extras, include_review_bots=include_bot_threads,
    )
    return OwedFeedback(
        threads=sum(1 for t in pr_data.review_threads if _thread_owed(
            t, settled, me, include_bot_threads=include_bot_threads,
            extra_logins=extras,
        )),
        review_bodies=sum(
            1 for c in pr_data.review_body_comments(
                me, extra_logins=extras,
                include_review_bots=include_bot_threads)
            if not is_seen(c, seen_bodies) and c["id"] not in answered),
        issue_comments=sum(
            1 for c in pr_data.non_self_issue_comments(
                me, extra_logins=extras,
                include_review_bots=include_bot_threads)
            if not is_seen(c, seen_comments)),
    )


def comments_need(
    node: dict, viewer: str, state: "PRState | None",
    *,
    include_bot_threads: bool = True,
    bot_logins: Collection[str] | None = None,
    require_published: bool = False,
) -> OwedFeedback:
    """Whether `pr comments` would find feedback to answer on *node*'s PR.

    The answer is `owed_feedback`, read over a search node's threads, newest
    reviews and PR comments — the same subset `pr batch` plans from — so the
    planner, standup and `pr comments` cannot disagree about what is owed.
    Default (`require_published=False`) matches triage; `require_published=True`
    also owes unpublished closeout and unsettled top-level items.
    """
    data = PRData(
        viewer_login=viewer, head_sha=node.get("headRefOid", ""),
        head_ref=node.get("headRefName", ""), base_ref=node.get("baseRefName") or "",
        review_threads=(node.get("reviewThreads") or {}).get("nodes") or [],
        reviews=(node.get("reviews") or {}).get("nodes") or [],
        issue_comments=(node.get("comments") or {}).get("nodes") or [],
    )
    settled = (
        set()
        if require_published and state is not None and state.fix.replies_pending
        else _settled_from(state, data.review_threads, viewer)
    )
    return owed_feedback(
        data, settled,
        _seen_from(state, require_published=require_published),
        include_bot_threads=include_bot_threads, bot_logins=bot_logins,
    )


def _seen_from(
    state: "PRState | None", *, require_published: bool = False,
) -> "CommentsSummary | None":
    """The top-level comments *state* has both seen and settled."""
    if state is None or not require_published:
        return None if state is None else state.comments
    import dataclasses
    import pr.permalinks
    import pr.settlement
    from pr.thread_models import CommentSourceKind
    # ceiling: summary_deferred is PR-wide across accumulated FixRecord rounds,
    # so a later round's deferred summary temporarily over-reports already-
    # published earlier-round top-level comments as owed when require_published.
    # Upgrade trigger: once ItemOutcome tracks per-item publication, scope
    # held to items not yet published.
    held = state.fix.summary_deferred
    owed_reviews: set[int] = set()
    owed_comments: set[int] = set()
    for item in state.fix.fix.items:
        if not held and item.outcome not in pr.settlement.UNSETTLED_OUTCOMES:
            continue
        source = pr.permalinks.comment_item_source(item)
        if not source.id.isdigit():
            continue
        cid = int(source.id)
        if source.type is CommentSourceKind.REVIEW_BODY:
            owed_reviews.add(cid)
        elif source.type is CommentSourceKind.ISSUE_COMMENT:
            owed_comments.add(cid)
    if not owed_reviews and not owed_comments:
        return state.comments
    return dataclasses.replace(
        state.comments,
        seen_review_body_comments={
            k: v for k, v in state.comments.seen_review_body_comments.items()
            if k not in owed_reviews
        },
        seen_issue_comments={
            k: v for k, v in state.comments.seen_issue_comments.items()
            if k not in owed_comments
        },
    )


def _settled_from(
    state: "PRState | None", threads: list[dict], viewer: str,
) -> set[str]:
    """The threads *state* settles, by the rule `pr comments` triages on."""
    if state is None:
        return set()
    # Imported here: pr.settlement imports pr.state, which imports domains,
    # which imports this module.
    import pr.settlement
    comments = {
        t["id"]: (t.get("comments") or {}).get("nodes") or []
        for t in threads if t.get("id")
    }
    return pr.settlement.settled_ids(state.fix.fix, comments, viewer)
