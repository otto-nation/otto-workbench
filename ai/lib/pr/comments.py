"""PR comments lifecycle tracking.

Handles thread lifecycle state computation and GitHub data fetching for the
pr-threads skill. The ledger those threads are recorded in, and the file it
lives in, belong to `pr.comments_state`.

A thread's lifecycle state is what decides whether the run may report itself
done. `--post` is a request, not a guarantee: if triage routes any thread to
`needs_human` — contested, conflicting, a question, or needs discussion —
the fix pass *holds* publishing for the rest of the process, and the
hold outranks `--post`. Nothing reopens it (see `publishing`). The
published summary does not name that outcome as a table status.

The fixes still get applied and still get committed. What waits is everything
that asserts the work is done: the push, the `Fixed in <sha>` replies, the
thread resolutions, and the summary. The commit sits locally with status
`push_held`, and `--finish --post` is what sends it:

```bash
pr comments --fix --post   # commits; holds the push, one thread is contested
# read the thread, answer the reviewer
pr comments --finish --post   # pushes, then drains the replies and the summary
```

Until that second command runs, the queue sits in state and the PR shows
nothing — an undelivered summary is indistinguishable from a run that had
nothing to say. `pr status` names it (`⚠ closeout owed: summary + 15 replies`)
and counts it as a merge blocker, so the hold survives the session that created
it.

This exists because threads are triaged independently. A reviewer saying "the
root cause you describe does not exist" removes that one thread from the
fixable set and leaves the pass free to fix, push, and report success on
everything else — 8 individually-real fixes pushed to a branch that had already
been superseded.

The halt is deliberately blunt: any open thread, not just a premise-invalidating
one. Telling those apart is the hard classification problem, and the cost of
being wrong is asymmetric — a needless hold costs one extra command, while a
missed one costs a pushed commit and a reply claiming work is done. Running
`--fix` and `--finish` in the same invocation does not defeat it: the discussion
is still open at both points, so the hold applies to both. Combining them works
and closes out that run's deferred set only once each handed-back thread has an
answer on GitHub — `--finish` refuses the summary until then. The discussion is
supposed to happen in between. `--finish` is a second invocation on purpose.

`--fix` triages threads, applies mechanical fixes, and resolves the verified
ones. It withholds the summary comment whenever threads need human input,
because the summary is meant to describe a finished conversation. `--finish`
closes out what `--fix` held back: replies on threads whose commit had not yet
been pushed, a tracking issue for the threads named by `--track`, and the
summary comment. See `review.closeout` and `review.deferred_issue`.

An edited comment is read again. A comment an earlier triage already read is
dropped from triage decomposition. It is recorded only once that triage
succeeded, so a failed triage leaves it to the next run, and it is keyed on the
comment id *and* the time its body was last edited: an edit keeps the id and
does not move the comment, so a reviewer who rewrites a comment to add a demand
would otherwise have it silently discarded as already handled. The stamp is
GitHub's `lastEditedAt`, null until the first edit. The issue-comment REST path
has no such field and reconstructs it from `updated_at`, collapsing
`updated_at == created_at` to the same empty stamp so the two fetch paths agree
about an untouched comment. `fetch_review_body_comments` takes `PRData` as
required: the reviews REST payload carries no edit stamp at all, and a path
that silently degrades a correctness check is gone rather than kept as a
fallback. A state file written before the stamps existed reads as "nothing
seen" and re-reports one round's comments — a false unseen is noise once, a
false seen loses a reviewer's words for good. The same edit reopens a *thread*:
`_rewritten_since_my_reply` turns an `addressed` thread into `ambiguous` when
anyone other than us rewrote after our last word, compared against the time we
last spoke (our own later edit does not reopen; a resolved thread stays
resolved).
"""

# doc-group: publishing

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import gh.client
import core.log
import core.publishing
from pr.comments_state import ThreadRecord, ThreadState
from core.proc import CmdResult
from gh.pr_data import PRData, configured_bot_logins, is_bot_author, is_reply_wrapper_review
from gh.pr_pages import ThreadSet, fetch_review_threads
from core.text import relative_time


# ── Thread lifecycle states ────────────────────────────────────────────────

_ACK_WORDS = {"done", "lgtm", "looks good", "thanks", "thank you", "fixed", "nice", "great", "sounds good", "perfect", "agreed", "makes sense"}
_ACK_EMOJI = {"👍", "✅", ":thumbsup:", ":white_check_mark:"}
_PUSHBACK_WORDS = {"still", "but", "however", "actually", "i think we should", "not quite", "doesn't address"}

ACK_MAX_LEN = 100


def is_acknowledgment(body: str) -> bool:
    """Check if a reply body looks like an acknowledgment."""
    lower = body.lower().strip()
    if len(lower) > ACK_MAX_LEN:
        return False
    for word in _ACK_WORDS:
        if word in lower:
            return True
    for emoji in _ACK_EMOJI:
        if emoji in body:
            return True
    return False


def is_pushback(body: str) -> bool:
    """Check if a reply body looks like pushback."""
    lower = body.lower().strip()
    for word in _PUSHBACK_WORDS:
        if word in lower:
            return True
    if "?" in body and len(lower) > 10:
        return True
    return False


def last_comment_is_mine(comments: list[dict], my_login: str) -> bool:
    """Whether our own comment is the last one on the thread.

    The authorship half of ADDRESSED, on its own. `compute_thread_state`
    answers RESOLVED before it ever looks at who spoke last, so a caller that
    needs "nobody has answered us yet" — the reply upsert — has to ask this
    rather than read a lifecycle state that folds resolution into the answer.
    """
    if not comments or not my_login:
        return False
    last_author = (comments[-1].get("author") or {}).get("login", "") or ""
    return last_author.lower() == my_login.lower()


def _instant(stamp: str | None) -> datetime | None:
    """An ISO stamp as a comparable instant, or None when it cannot be read.

    Thread comments arrive as raw GraphQL nodes, so the keys here are camelCase
    (`createdAt`, `lastEditedAt`) rather than the snake_case the normalised
    issue-comment dicts carry.
    """
    try:
        return datetime.fromisoformat((stamp or "").replace("Z", "+00:00"))
    except (AttributeError, ValueError, TypeError):
        return None


def _rewritten_since_my_reply(comments: list[dict], my_login: str) -> bool:
    """Whether anyone edited their comment after our last word on the thread.

    An edit posts nothing and moves nothing, so a thread whose reviewer rewrote
    their comment to add a demand still ends with our reply and still reads as
    ADDRESSED — and an ADDRESSED thread is grade SETTLED_ELSEWHERE, closed out
    and never triaged. The added demand is not merely missed, it is recorded as
    answered.

    Compared against the time we last spoke, not against the whole thread: a
    reviewer who fixed a typo in their comment *before* we answered was already
    answered, and reopening that would reopen every thread with a tidied
    comment in it.

    "When we last spoke" counts our own edits, and it has to. We answer a
    thread whose last comment is ours by *patching* that comment — see
    `thread_replies.upsert_thread_reply`, which PATCHes whenever we already
    have a reply, which in this state we always do. A PATCH moves
    `lastEditedAt` and leaves `createdAt` where it was, so reading only
    `createdAt` here would freeze our side at the original reply and leave the
    reviewer's edit permanently "after" it: the thread would re-enter triage
    every round forever, never settling, burning an agent pass each time.
    Taking our edits into account does not let us reopen anything — our own
    stamp only ever moves the bar we are compared against.

    Timestamps are compared as instants, not as strings. GitHub's GraphQL
    `DateTime` is uniformly `...Z` today, so lexical order happens to work, but
    it breaks in both directions the moment a differently-spelled stamp reaches
    here: `+00:00` sorts below `Z` for the same instant (a false reopen), and a
    fractional second sorts below a bare `Z` (a *missed* rewrite, which loses
    the reviewer's demand).

    A comment with no stamp on either side cannot be placed, so it does not
    count as a rewrite — the same direction the rest of this change takes, since
    a false reopen is noise and a false close loses the demand.
    """
    my_login_lower = my_login.lower()

    def mine(comment: dict) -> bool:
        return (comment.get("author") or {}).get("login", "").lower() == my_login_lower

    my_last = max(
        (t for c in comments if mine(c)
         for t in (_instant(c.get("createdAt")), _instant(c.get("lastEditedAt")))
         if t is not None),
        default=None,
    )
    if my_last is None:
        return False
    return any(
        (edited := _instant(c.get("lastEditedAt"))) is not None and edited > my_last
        for c in comments if not mine(c)
    )


def spoken_since(comments: list[dict], my_login: str, stamp: str) -> bool:
    """Whether anyone but us posted or edited a comment on the thread after *stamp*.

    The question a settled thread is reopened on: a decision recorded at
    *stamp* answered the conversation up to then, and a reviewer who has
    replied — or rewritten their comment — since is owed a fresh look.

    Both of a comment's stamps count, for the reason `_rewritten_since_my_reply`
    gives: an edit posts nothing, and a demand added by one would otherwise
    read as answered. Compared as instants, for the same reason.

    A *stamp* that cannot be read places nothing, so every thread reads as
    spoken on — reopening is the direction that loses no demand. Our own
    comments never count: the reply that announces a settlement must not
    undo it.
    """
    since = _instant(stamp)
    if since is None:
        return True
    mine = my_login.lower()
    theirs = [
        c for c in comments
        if not mine or ((c.get("author") or {}).get("login") or "").lower() != mine
    ]
    return any(
        (at := _instant(c.get(key))) is not None and at > since
        for c in theirs for key in ("createdAt", "lastEditedAt")
    )


def answered_since(comments: list[dict], my_login: str, stamp: str) -> bool:
    """Whether we posted or edited a non-root comment on the thread after *stamp*.

    Needs a non-empty *my_login*: an empty one cannot tell our comment from the
    reviewer's, so the thread reads as unanswered.

    The question a handed-back thread is published on: a NEEDS_HUMAN or DECLINED
    outcome is the pass handing the thread to a person, and the summary may name
    that outcome only once something of ours on the thread backs it. The root is
    the reviewer's original comment, never our answer, so index 0 does not count
    even when we authored it (self-review).

    Both of a comment's stamps count, compared as instants, for the same reasons
    `spoken_since` gives. An empty or unreadable *stamp* treats any non-root
    comment of ours as an answer — there is no decision time to be after. An
    empty login cannot tell our comment from the reviewer's, so the thread
    reads as unanswered.
    """
    if not my_login:
        return False
    mine = my_login.lower()
    since = _instant(stamp)
    ours = [
        c for c in comments[1:]
        if ((c.get("author") or {}).get("login") or "").lower() == mine
    ]
    if since is None:
        return bool(ours)
    return any(
        (at := _instant(c.get(key))) is not None and at > since
        for c in ours for key in ("createdAt", "lastEditedAt")
    )


def compute_thread_state(
    comments: list[dict],
    is_resolved: bool,
    my_login: str,
) -> ThreadState:
    """Compute the lifecycle state of a thread from its comments.

    Returns one of: new, addressed, verified, contested, resolved, ambiguous.

    An unresolved thread someone rewrote after our reply is AMBIGUOUS rather
    than ADDRESSED: our answer is older than the text it answers, so whether it
    still answers it is exactly the question a person has to look at.
    """
    if is_resolved:
        return ThreadState.RESOLVED

    if not comments:
        return ThreadState.NEW

    my_login_lower = my_login.lower()
    last_comment = comments[-1]

    has_my_reply = any(
        (c.get("author") or {}).get("login", "").lower() == my_login_lower
        for c in comments
    )

    if not has_my_reply:
        return ThreadState.NEW

    if last_comment_is_mine(comments, my_login):
        if _rewritten_since_my_reply(comments, my_login):
            return ThreadState.AMBIGUOUS
        return ThreadState.ADDRESSED

    # Reviewer replied after me — classify the reply
    body = last_comment.get("body", "")
    if is_acknowledgment(body):
        return ThreadState.VERIFIED
    if is_pushback(body):
        return ThreadState.CONTESTED
    return ThreadState.AMBIGUOUS


# ── GitHub data fetching ───────────────────────────────────────────────────

GRAPHQL_RESOLVE = """
mutation($threadId: ID!) {
  resolveReviewThread(input: {threadId: $threadId}) {
    thread { isResolved }
  }
}
"""


def fetch_threads(
    owner: str, repo_name: str, pr_number: int,
    pr_data: PRData | None = None,
) -> ThreadSet:
    """Every review thread via GraphQL, and whether the walk finished.

    The completeness rides along rather than being dropped here: a caller that
    writes a thread ledger has to know whether a thread it cannot see is gone
    or merely unreached.
    """
    if pr_data is not None:
        return ThreadSet(pr_data.review_threads, pr_data.threads_complete)
    return fetch_review_threads(f"{owner}/{repo_name}", pr_number)


# ── GitHub writes ────────────────────────────────────────────────────────────

def _gh_post(endpoint: str, body: str, method: str = "POST") -> CmdResult:
    """Send *body* as a JSON `{"body": …}` payload to a gh api REST endpoint.

    The publishing gate lives here rather than in `gh.client`: it is a policy
    this module owns, and a transport that consulted it would gate every read
    in `ai/` on a flag about writes. A draft reports failure rather than
    success, because every "posted" counter downstream reads this result and
    nothing was posted.
    """
    if not core.publishing.enabled():
        core.publishing.draft(endpoint, body)
        return CmdResult(returncode=1, stderr=f"{endpoint} not published — publishing is off")
    r = gh.client.api(endpoint, method=method, input_text=json.dumps({"body": body}))
    if not r.ok and r.detail:
        core.log.error(f"gh api error: {r.detail}")
    return r


def _posted_url(r: CmdResult) -> str | None:
    """The `html_url` GitHub answered a write with, or None if it did not."""
    if not r.ok:
        return None
    try:
        return json.loads(r.stdout).get("html_url")
    except (json.JSONDecodeError, AttributeError, TypeError):
        return None


def post_thread_reply(
    repo: str, pr_number: int, comment_database_id: int, body: str,
) -> bool:
    """Post a reply to a review thread comment. Returns True on success."""
    endpoint = f"repos/{repo}/pulls/{pr_number}/comments/{comment_database_id}/replies"
    return _gh_post(endpoint, body).ok


def patch_thread_reply(repo: str, comment_database_id: int, body: str) -> bool:
    """Edit a review thread comment in place. Returns True on success.

    The counterpart to post_thread_reply, for the same reason
    _patch_issue_comment is the counterpart to post_issue_comment: a review
    cycle revisits the same thread, and a second reply saying something the
    first one contradicts is worse than no reply.  Unlike the issue-comment
    endpoint, this one is not PR-scoped — review comments are addressed by
    database ID alone.
    """
    return _gh_post(
        f"repos/{repo}/pulls/comments/{comment_database_id}", body, method="PATCH",
    ).ok


def update_pr_body(repo: str, pr_number: int, body: str) -> bool:
    """Replace a PR's description. Returns True when it reached GitHub.

    Routed through `_gh_post` rather than `gh pr edit` so the description is
    gated exactly like a reply: `_gh_post` asks `publishing` at the write, so
    there is no version of this call that publishes without `--post`. The
    endpoint's `body` field *is* the description, which is why the shared
    `{"body": …}` payload fits it unchanged.
    """
    return _gh_post(f"repos/{repo}/pulls/{pr_number}", body, method="PATCH").ok


def artifacts_dir(target_dir: Path) -> Path:
    """Where the comments fix pass writes what it produces.

    Under the run's target directory rather than the worktree, so nothing this
    pass writes can be picked up by a `git add` in a target repo that does not
    gitignore the path. One owner for the join, because the adapter and the
    closeout path both need to name it and a second spelling of it would send
    the two to different directories.
    """
    return target_dir / "pr-comments"


def threads_state_path(target_dir: Path) -> Path:
    """The review-thread ledger, beside the rest of the pass's bookkeeping.

    The last part of the worktree this tool treated as its own. A target repo
    that does not gitignore ``ignore/`` tracked it, and it is scratch state
    rather than anything a repo should hold.

    It is not simply another artifact, which is why it moved later than the
    rest: those are rewritten from scratch each run and this one is read across
    runs, so an existing file has to be carried to the new location rather than
    abandoned — ``ai/claude/migrations/20260915-pr-comments-state-root.sh``
    does that once per registered checkout.

    Under the run's target directory, so the ledger is keyed on what the run
    targets exactly like ``pr/state.json`` beside it: one worktree used for two
    branches in turn no longer has one file answering for both.
    """
    return artifacts_dir(target_dir) / "state.json"


def pr_body_draft(artifacts: Path) -> Path:
    """Where the fix agent leaves a PR description it was asked to rewrite.

    A reviewer comment is sometimes answered by editing the PR description
    rather than the code. That is a GitHub write, and every GitHub write in
    this tool waits for `--post`, so the agent writes the new description to a
    file and `deliver_pr_body` sends it through the gated client. Alongside
    the tracking file, so one directory holds everything a fix pass produced.

    ``artifacts`` is the pass's own directory rather than the worktree: this is
    the pass's bookkeeping, and a target repo that tracks the path it used to
    be written under would have it committed along with the fix.
    """
    return artifacts / "pr-description.md"


def deliver_pr_body(artifacts: Path, repo: str, pr_number: int) -> bool:
    """Send the PR description the fix agent drafted. True when still owed.

    The gate is not consulted here: `update_pr_body` asks `publishing` at the
    write, and reports the draft as a failure to deliver, so a run without
    `--post` leaves the file on disk for `--finish --post` to pick up. A caller
    that forgot to check would therefore still publish nothing.
    """
    draft_file = pr_body_draft(artifacts)
    if not draft_file.exists():
        return False
    body = draft_file.read_text().strip()
    if not body:
        # An empty draft would blank the description; discard it instead.
        draft_file.unlink()
        return False
    if not update_pr_body(repo, pr_number, body):
        return True
    core.log.info("Updated the PR description")
    draft_file.unlink()
    return False


@dataclass(frozen=True)
class MarkerComment:
    """The upsert target for a marked comment, as the lookup found it.

    ``found`` is whether the lookup itself succeeded, which is not the same
    question as whether a comment exists. A listing that errored must not read
    as "no prior comment": the caller would post a duplicate, and one that
    reconciles against ``body`` would conclude the published comment was empty
    and drop everything already in it.

    The timestamps answer whether the target is still the last word in the
    conversation, which the same listing already knows. An edit does not move a
    comment or notify anyone, so a caller whose comment has to be read needs to
    know whether anything was said below it. ``created_at`` is the marker's own
    place in the timeline — not ``updated_at``, which each edit bumps without
    moving the comment. ``newest_other_at`` is the newest issue comment that is
    not itself a marker comment, so an earlier round's superseded summary does
    not read as someone answering.

    ``updated_at`` answers the other question, and is not interchangeable with
    ``created_at``: when was ``body`` last written. A marker comment edited in
    place over several rounds carries rows for surfaces that did not exist when
    it was posted, so a caller asking "what does the record already hold" has to
    date the body rather than the comment. Reading ``created_at`` there makes
    every row added by an edit look newer than the summary carrying it.

    ``url`` is how a later comment links back to this one. A caller that spreads
    its record across several marker comments has to give the reader a way to
    walk the chain, and the listing already carries the link.
    """
    found: bool = False
    comment_id: int | None = None
    body: str = ""
    created_at: str = ""
    newest_other_at: str = ""
    url: str = ""
    updated_at: str = ""


@dataclass(frozen=True)
class MarkerHistory:
    """Every comment on a PR carrying one marker, oldest first.

    ``find_marker_comment`` answers "which comment do I edit", which is the whole
    question while a marker names a single comment. A caller that posts a new
    marker comment per round has two more: what the earlier rounds already
    published, and where a reader can find them. Both are answers this one
    listing already holds, so they are returned from it rather than paid for
    again.

    ``found`` is the listing's own success, carried for the same reason
    ``MarkerComment.found`` is: an errored listing must not read as a PR with no
    marker comments on it.
    """

    found: bool = False
    comments: tuple[MarkerComment, ...] = ()
    newest_other_at: str = ""

    @property
    def newest(self) -> MarkerComment:
        """The comment a marked upsert targets — the newest one, or an empty stand-in."""
        if self.comments:
            return self.comments[-1]
        return MarkerComment(found=self.found, newest_other_at=self.newest_other_at)

    @property
    def bodies(self) -> list[str]:
        """Every marker comment's body, oldest first."""
        return [c.body for c in self.comments]


def post_issue_comment(
    repo: str, pr_number: int, body: str, marker: str = "",
    existing: MarkerComment | None = None,
) -> str | None:
    """Post an issue-level comment on a PR. Returns the comment URL or None.

    When marker is given, an existing comment containing it is edited in place
    instead of posting a new one.  Review cycles run several rounds; without
    this each round leaves its own partial summary behind.

    ``existing`` is that same lookup, already done. A caller that reconciles the
    new body against what is published has to read the comment before it can
    render, and paying for the listing twice would also let the two reads
    disagree about which comment is the target.
    """
    if marker:
        target = existing if existing is not None else find_marker_comment(repo, pr_number, marker)
        if target.comment_id:
            return _patch_issue_comment(repo, target.comment_id, body)
        if not target.found:
            # The lookup failed rather than came back empty, so an earlier
            # comment may exist. Posting a duplicate beats dropping the update.
            core.log.error("could not list PR comments — posting a new one instead of editing")
    endpoint = f"repos/{repo}/issues/{pr_number}/comments"
    return _posted_url(_gh_post(endpoint, body))


def find_marker_comment(repo: str, pr_number: int, marker: str) -> MarkerComment:
    """Find the newest issue comment containing marker.

    Paginated: the marker comment is posted on the first round of a review
    cycle, so on a busy PR it is the one most likely to fall off page one.
    """
    return find_marker_comments(repo, pr_number, marker).newest


def find_marker_comments(repo: str, pr_number: int, marker: str) -> MarkerHistory:
    """Find every issue comment containing marker, oldest first.

    The listing behind `find_marker_comment`, kept whole. One round's marked
    comment is the upsert target and the rest are the record it continues, and
    a caller that needs both would otherwise list the PR twice and let the two
    reads disagree about which comment is which.
    """
    pages = gh.client.api_json(
        f"repos/{repo}/issues/{pr_number}/comments?per_page=100",
        paginate=True, slurp=True,
    )
    if not isinstance(pages, list):
        return MarkerHistory()
    comments = [c for page in pages for c in page] if pages and isinstance(pages[0], list) else pages
    newest_other = max(
        (c.get("created_at", "") or "" for c in comments if marker not in (c.get("body") or "")),
        default="",
    )
    marked = tuple(
        MarkerComment(
            True, c.get("id"), c.get("body") or "",
            created_at=c.get("created_at", "") or "",
            newest_other_at=newest_other,
            url=c.get("html_url", "") or "",
            updated_at=c.get("updated_at", "") or "",
        )
        for c in comments if marker in (c.get("body") or "")
    )
    return MarkerHistory(found=True, comments=marked, newest_other_at=newest_other)


def _patch_issue_comment(repo: str, comment_id: int, body: str) -> str | None:
    """Edit an existing issue comment in place. Returns the comment URL or None."""
    return _posted_url(_gh_post(
        f"repos/{repo}/issues/comments/{comment_id}", body, method="PATCH",
    ))


def fetch_reviewer_verdicts(
    repo: str, pr_number: int,
    pr_data: PRData | None = None,
    my_login: str = "",
) -> list[dict]:
    """Fetch latest review verdict per reviewer, minus `my_login`'s reply wrappers."""
    if pr_data is not None:
        return pr_data.reviewer_verdicts(my_login)

    reviews = gh.client.api_json(f"repos/{repo}/pulls/{pr_number}/reviews?per_page=100", default=[])
    by_user: dict[str, dict] = {}
    for r in reviews:
        user = r.get("user", {}).get("login", "")
        submitted = r.get("submitted_at", "")
        state = r.get("state", "")
        if state == "PENDING":
            continue
        if is_reply_wrapper_review(user, state, r.get("body"), my_login):
            continue
        if user not in by_user or submitted > by_user[user]["submitted_at"]:
            by_user[user] = {"user": user, "state": state, "submitted_at": submitted}
    return list(by_user.values())


def _rest_edit_stamp(comment: dict) -> str:
    """A REST comment's last-edited stamp, in the GraphQL path's vocabulary.

    `""` for a comment never edited, so the two fetch paths agree. See the call
    site for why the equality check is the whole point.
    """
    created = comment.get("created_at", "") or ""
    updated = comment.get("updated_at", "") or ""
    return "" if updated == created else updated


def fetch_issue_comments(
    repo: str, pr_number: int, my_login: str,
    pr_data: PRData | None = None,
    include_self: bool = False,
) -> list[dict]:
    """Fetch issue-level comments (general discussion). Returns non-self ones.

    ``my_login``'s own comments are dropped by default — the caller is normally
    reading what reviewers said, and our replies are noise in that.
    ``include_self`` keeps them, for the caller whose subject is our own
    standing reply on the PR rather than the review it answers.

    With ``pr_data``, comments from bots that submitted a visible review on
    this PR are kept (matching ``PRData.non_self_issue_comments``), while
    non-reviewing bots are dropped. Without ``pr_data`` (the REST path), no
    reviews are fetched so all bot comments are dropped.
    """
    if pr_data is not None:
        # `non_self_issue_comments` names the login to leave out, so naming no
        # login leaves nobody out. Kept here rather than at the call sites so
        # the sentinel has one home and one contract.
        return pr_data.non_self_issue_comments("" if include_self else my_login)

    extra_logins = configured_bot_logins()
    comments = gh.client.api_json(f"repos/{repo}/issues/{pr_number}/comments?per_page=100", default=[])
    result = []
    my_login_lower = my_login.lower()
    for c in comments:
        user_obj = c.get("user", {})
        user = user_obj.get("login", "")
        if not include_self and user.lower() == my_login_lower:
            continue
        if is_bot_author(user_obj, extra_logins=extra_logins):
            continue
        result.append({
            "id": c.get("id"),
            "user": user,
            "body": c.get("body", ""),
            "created_at": c.get("created_at", ""),
            # REST has no `lastEditedAt`, so it is reconstructed: `updated_at`
            # equals `created_at` until the first edit and moves with each one
            # after. The equality is what makes it a *last edited* stamp rather
            # than a modification time, and collapsing that case to "" is what
            # keeps this path agreeing with the GraphQL one, which sends null
            # for a comment nobody has edited. Without the collapse the two
            # paths record different stamps for the same untouched comment, and
            # a run that alternates between them re-reports it every round.
            "last_edited_at": _rest_edit_stamp(c),
        })
    return result


def fetch_review_body_comments(
    repo: str, pr_number: int, my_login: str, pr_data: PRData,
) -> list[dict]:
    """Review-level body comments — reviews carrying substantive body text.

    Top-level review bodies, distinct from inline code comments (review
    threads) and from issue-level discussion.

    ``pr_data`` is required rather than optional, which is the one thing worth
    explaining. This had a REST fallback for a caller holding no ``PRData``,
    and no such caller exists. Keeping it would have been worse than dead: the
    reviews REST payload carries no edit stamp — not ``lastEditedAt``, not even
    ``updated_at`` — so a run taking that path could not tell an edited review
    body from an untouched one, and would have reported a reviewer's added
    demand as already seen. A path that silently degrades a correctness check
    is not a fallback; the type now says the data is required and the caller
    that cannot supply it fails loudly instead.
    """
    return pr_data.review_body_comments(my_login)


def resolve_thread(thread_id: str, repo: str = "") -> bool:
    """Resolve a review thread on GitHub via GraphQL mutation.

    *repo* is the ``OWNER/REPO`` the thread belongs to, or ``HOST/OWNER/REPO``
    on Enterprise, for the owner boundary in ``gh.client``; without it the
    client checks the cwd's remotes.
    """
    if not core.publishing.enabled():
        core.publishing.draft(f"resolve thread {thread_id}")
        return False
    document = json.dumps({
        "query": GRAPHQL_RESOLVE,
        "variables": {"threadId": thread_id},
    })
    r = gh.client.graphql("", input_text=document, target_repo=repo)
    if not r.ok and r.detail:
        core.log.error(f"resolve thread {thread_id} failed: {r.detail}")
    return r.ok


# ── State sync ─────────────────────────────────────────────────────────────

def sync_threads(
    fetched: ThreadSet,
    prior_threads: dict[str, ThreadRecord],
    my_login: str,
) -> dict[str, ThreadRecord]:
    """Each thread's record, as GitHub now shows it.

    Every field is taken fresh from the fetch; `prior_threads` matters only for
    a thread the fetch did not reach.

    Takes the `ThreadSet` rather than its list because absence means two
    different things. After a complete fetch, a thread that is not there was
    deleted, and dropping its record is how the ledger stays honest. After an
    incomplete one it was merely unreached, and dropping it would report a
    thread that is still open as gone — so the prior records are seeded first
    and the loop overwrites the ones actually seen. The next complete fetch
    reaps whatever is genuinely gone.

    A `ThreadSet` and not a `complete: bool = True` parameter: a defaulting
    flag is the argument a later call site forgets to pass, and forgetting it
    restores the loss silently.
    """
    result: dict[str, ThreadRecord] = {}
    if not fetched.complete:
        result.update(prior_threads)
    for thread in fetched.threads:
        comments = thread.get("comments", {}).get("nodes", [])
        first_comment = comments[0] if comments else {}
        result[thread["id"]] = ThreadRecord(
            state=compute_thread_state(
                comments, thread.get("isResolved", False), my_login),
            reviewer=(first_comment.get("author") or {}).get("login", ""),
            file=thread.get("path") or "",
            line=thread.get("line"),
        )
    return result


# ── Dashboard ──────────────────────────────────────────────────────────────

def render_dashboard(
    pr_number: int,
    threads: dict[str, ThreadRecord],
    verdicts: list[dict],
    issue_comments: list[dict],
    review_body_comments: list[dict] | None = None,
) -> str:
    """Render the status dashboard as a string."""
    review_body_comments = review_body_comments or []
    lines = [f"## PR #{pr_number} Review Status", ""]

    lines.append("Reviewers:")
    for v in sorted(verdicts, key=lambda x: x.get("submitted_at", ""), reverse=True):
        time_str = relative_time(v.get("submitted_at", ""))
        lines.append(f"  @{v['user']} — {v['state']} ({time_str})")
    lines.append("")

    counts = {state: 0 for state in ThreadState}
    for t in threads.values():
        counts[t.state] += 1
    total = len(threads)

    lines.append(f"Threads: {total} total")
    if counts[ThreadState.RESOLVED]:
        lines.append(f"  ✓ {counts[ThreadState.RESOLVED]} resolved")
    if counts[ThreadState.VERIFIED]:
        lines.append(f"  ✓ {counts[ThreadState.VERIFIED]} verified (ready to resolve)")
    if counts[ThreadState.ADDRESSED]:
        lines.append(f"  ⏳ {counts[ThreadState.ADDRESSED]} addressed (awaiting reviewer)")
    if counts[ThreadState.CONTESTED]:
        lines.append(f"  ⚠ {counts[ThreadState.CONTESTED]} contested (reviewer pushed back)")
    if counts[ThreadState.AMBIGUOUS]:
        lines.append(f"  ? {counts[ThreadState.AMBIGUOUS]} ambiguous (needs your input)")
    if counts[ThreadState.NEW]:
        lines.append(f"  → {counts[ThreadState.NEW]} new (unaddressed)")

    lines.extend(_dashboard_raw_comments(review_body_comments, issue_comments))
    lines.append("")

    blockers = [v["user"] for v in verdicts if v["state"] == "CHANGES_REQUESTED"]
    if blockers:
        lines.append(f"Blocking merge: {', '.join('@' + b for b in blockers)}")
    elif not any(v["state"] == "APPROVED" for v in verdicts):
        lines.append("Blocking merge: no approvals yet")
    lines.append("")

    return "\n".join(lines)


def _dashboard_raw_comments(
    review_body_comments: list[dict],
    issue_comments: list[dict],
) -> list[str]:
    """Render raw comment counts for the dashboard (fallback when items aren't available)."""
    lines: list[str] = []
    unseen_review = sum(1 for c in review_body_comments if not c.get("seen"))
    unseen_issue = sum(1 for c in issue_comments if not c.get("seen"))
    if review_body_comments:
        label = f"  📝 {len(review_body_comments)} review-level comments"
        if unseen_review:
            label += f" ({unseen_review} new)"
        lines.append(label)
    if issue_comments:
        label = f"  💬 {len(issue_comments)} discussion comments"
        if unseen_issue:
            label += f" ({unseen_issue} new)"
        lines.append(label)
    return lines
