"""High-level posting orchestration for review-post.

Handles chunked review submission, reclassification after LineResolutionError,
dry-run display, and post-tracking metadata.
"""

# doc-group: publishing

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from enum import StrEnum
from pathlib import Path

import gh.client
import core.proc
import review.dedup
import review.format
import review.render
import gh.pr_reads
from pr.domains import ReviewVerdict
from review.notes import NotePlacement
from review.record import ReviewRecord
from review.store import StoredReview
from review.verdict import resolve_comment_verdict

import core.log
from gh.client import LineResolutionError
from pr.state import PostedAs, PostEvent, PostTracking, post_event_for_github_state
from gh.pr_data import PRData
from review.types import Finding, ReviewMeta
from core.serde import load_file as serde_load_file, to_dict as serde_to_dict, write_json as serde_write_json
from review.paths import FILENAME_POST_SESSION


class ReviewEvent(StrEnum):
    """What a posted review says on GitHub, as `--publish` spells it."""

    COMMENT = "comment"
    APPROVE = "approve"
    REQUEST_CHANGES = "request_changes"

    @property
    def github(self) -> str:
        """The `event` GitHub's review API takes."""
        return self.value.upper()

    @property
    def post_event(self) -> PostEvent:
        """The outcome `post.jsonl` records for it."""
        return {
            ReviewEvent.COMMENT: PostEvent.COMMENT,
            ReviewEvent.APPROVE: PostEvent.APPROVE,
            ReviewEvent.REQUEST_CHANGES: PostEvent.REQUESTED_CHANGES,
        }[self]


# What `--publish` takes besides an event: let the review's own verdict choose
# one. Opt-in, because it changes what is posted on another person's PR and an
# approve can satisfy branch protection.
PUBLISH_VERDICT = "verdict"

PUBLISH_CHOICES = (*(e.value for e in ReviewEvent), PUBLISH_VERDICT)

_VERDICT_EVENTS = {
    ReviewVerdict.APPROVE: ReviewEvent.APPROVE,
    ReviewVerdict.CHANGES_REQUESTED: ReviewEvent.REQUEST_CHANGES,
    ReviewVerdict.NEEDS_DISCUSSION: ReviewEvent.COMMENT,
}


def event_for_verdict(verdict: ReviewVerdict | None, *, own_pr: bool) -> ReviewEvent:
    """The event a verdict publishes as.

    A review that states no verdict (a self-review, an incomplete run) and one
    on the reviewer's own PR publish as a comment: GitHub refuses an approve or
    a request for changes from a PR's author, and a review that cannot vouch
    for anything must not approve.
    """
    if verdict is None or own_pr:
        return ReviewEvent.COMMENT
    return _VERDICT_EVENTS[verdict]


def resolve_publish(
    requested: str, stored: StoredReview, pr_data: PRData | None,
) -> ReviewEvent:
    """The event `requested` (one of `PUBLISH_CHOICES`) publishes as.

    `--publish verdict` is read off the verdict the posted body states (a declined
    finding does not block) and the PR's author; every other value is the event it names. Without `pr_data` (a dry
    run) the PR's author is unknown and the review is taken to be on another
    person's PR.
    """
    if requested != PUBLISH_VERDICT:
        return ReviewEvent(requested)
    verdict = resolve_comment_verdict(stored.record, stored.meta)
    own_pr = (
        pr_data is not None and bool(pr_data.viewer_login)
        and pr_data.author.lower() == pr_data.viewer_login.lower()
    )
    event = event_for_verdict(verdict, own_pr=own_pr)
    core.log.info(
        f"--publish verdict: {verdict.prose if verdict else 'no verdict'}"
        f"{' on your own PR' if own_pr else ''} → {event.value}")
    return event


def publish_event(args) -> ReviewEvent | None:
    """The event `review-post` should publish as, or None to leave a draft.

    A namespace without the attribute, or with it empty, is a draft. `verdict`
    is not an event: `resolve_publish` turns it into one before the namespace
    reaches here.
    """
    value = getattr(args, "publish", None)
    if not value:
        return None
    return ReviewEvent(value)


# ── Constants ───────────────────────────────────────────────────────────────

DEFAULT_CHUNK_SIZE = 30
INTER_CHUNK_DELAY = 30

_CHUNK_PATTERN = re.compile(r"\*\(continued — part (\d+)/(\d+)\)\*")


# ── Chunking ────────────────────────────────────────────────────────────────

def _chunk_comments(
    inline_comments: list[dict], chunk_size: int,
) -> list[list[dict]]:
    """Split inline comments into chunks of at most chunk_size."""
    if not inline_comments or len(inline_comments) <= chunk_size:
        return [inline_comments]
    return [
        inline_comments[i:i + chunk_size]
        for i in range(0, len(inline_comments), chunk_size)
    ]


def _handle_chunk_failure(
    chunk_num: int, total_chunks: int, prior_results: list[dict],
) -> None:
    """Log chunk failure details and exit."""
    core.log.error(f"Failed to post chunk {chunk_num}/{total_chunks}")
    if prior_results:
        posted_ids = [r.get("id", "?") for r in prior_results]
        core.log.warn(f"Partial post: chunks 1-{chunk_num - 1} succeeded (review IDs: {posted_ids})")
    sys.exit(1)


# ── Chunked review posting ──────────────────────────────────────────────────

def _post_chunked_review(
    repo: str, pr: str, commit_id: str,
    body_text: str, inline_comments: list[dict],
    chunk_size: int,
    pr_data: PRData | None = None,
    *,
    publish: ReviewEvent | None = None,
) -> list[dict]:
    """Post a review, chunking if the comment count exceeds chunk_size.

    Chunked reviews are published immediately because GitHub only allows one
    PENDING review per user at a time. Every chunk but the last is a comment;
    the last carries *publish*, or COMMENT when chunking a draft-less post.
    The event is sent only when publishing, or on chunks.
    """
    chunks = _chunk_comments(inline_comments, chunk_size)
    is_chunked = len(chunks) > 1
    results: list[dict] = []

    pending = gh.pr_reads._check_existing_pending(repo, pr, pr_data)
    if pending.review_id:
        core.log.warn(f"Deleting existing PENDING review #{pending.review_id}")
        gh.client.api(
            f"repos/{repo}/pulls/{pr}/reviews/{pending.review_id}", method="DELETE")
    elif not pending.looked:
        # Not the same as "there is no pending review": GitHub allows one per
        # user, so posting into an unanswered check is how a run collides with
        # a pending review it could not see.
        core.log.warn(
            "Could not check for an existing PENDING review — if this posts a "
            "duplicate, that unanswered check is why")

    for i, chunk in enumerate(chunks):
        chunk_num = i + 1
        total_chunks = len(chunks)

        payload: dict = {"commit_id": commit_id}

        if i == 0:
            payload["body"] = body_text
        else:
            payload["body"] = f"*(continued — part {chunk_num}/{total_chunks})*"

        if chunk:
            payload["comments"] = chunk

        if is_chunked or publish is not None:
            # GitHub reports a reviewer's latest review as their state, so only
            # the chunk posted last carries the event; the rest are comments.
            last = i == len(chunks) - 1
            event = publish or ReviewEvent.COMMENT
            payload["event"] = event.github if last else ReviewEvent.COMMENT.github

        if is_chunked:
            core.log.info(f"Posting chunk {chunk_num}/{total_chunks} ({len(chunk)} comments)...")
        else:
            core.log.info(f"Posting review ({len(chunk)} inline)...")

        result = gh.client.api_json(
            f"repos/{repo}/pulls/{pr}/reviews",
            method="POST",
            input_text=json.dumps(payload, ensure_ascii=False),
        )

        if result is None:
            _handle_chunk_failure(chunk_num, total_chunks, results)

        results.append(result)

        if not is_chunked:
            continue
        core.log.info(f"  Chunk {chunk_num}/{total_chunks} posted: #{result.get('id', '?')}")
        if i < len(chunks) - 1:
            core.log.info(f"  Waiting {INTER_CHUNK_DELAY}s before next chunk...")
            time.sleep(INTER_CHUNK_DELAY)

    return results


# ── Post tracking ───────────────────────────────────────────────────────────

def write_post_tracking(review_file: str, entry: PostTracking):
    """Write a post tracking entry alongside the review file."""
    post_file = Path(review_file).parent / "post.jsonl"
    try:
        serde_write_json(post_file, serde_to_dict(entry))
    except OSError as e:
        core.log.warn(f"Failed to write post tracking ({post_file}): {e}")


# ── Reclassification after line-resolution failure ──────────────────────────

def _reclassify_and_retry(
    args: argparse.Namespace,
    inline: list[Finding], body_findings: list[Finding],
    commit_id: str, chunk_size: int, severity_filter: set[str],
    pr_data: PRData | None = None,
    *, record: ReviewRecord, meta: ReviewMeta,
    publish: ReviewEvent | None = None,
    notes: NotePlacement | None = None,
) -> tuple[list[dict], list[Finding], list[Finding], str, list[dict]]:
    """Re-fetch diff and reclassify findings after a LineResolutionError.

    Inline questions and verified notes are re-anchored against the fresh diff
    with the findings, and rejoin the body when inline posting is given up on.
    `notes` is None when none were placed, and `record` is the body's record.

    Returns (inline_comments, inline, body_findings, body_text, results).
    """
    placement = notes or NotePlacement.empty(record)
    core.log.warn("Inline comments could not be resolved — re-fetching diff and retrying")
    fresh_diff = gh.pr_reads._get_diff(args.repo, args.pr)
    all_findings = list(inline) + [
        f for f in body_findings if f.classification != review.format.CLASS_SKIPPED
    ]
    for f in all_findings:
        f.classification = ""
        f.full_path = ""
        f.skip_reason = ""

    new_inline, new_file_level, new_skipped = review.format.classify_findings(
        all_findings, fresh_diff,
    )
    skipped_body = [f for f in body_findings if f.classification == review.format.CLASS_SKIPPED]
    new_body = new_file_level + new_skipped + skipped_body

    fresh_notes = placement.reanchor(fresh_diff)
    if new_inline or fresh_notes.placed:
        core.log.info(f"Reclassified: {len(new_inline)} inline, {len(new_body)} body")
        new_inline_comments = (
            review.format.format_inline_comments(new_inline) + fresh_notes.comments)
        new_body_text = review.render.comment_body(
            fresh_notes.record, new_body, has_inline=bool(new_inline),
            severity_filter=severity_filter, meta=meta,
        )
        try:
            results = _post_chunked_review(
                args.repo, args.pr, commit_id,
                new_body_text, new_inline_comments,
                chunk_size, publish=publish,
            )
            return new_inline_comments, new_inline, new_body, new_body_text, results
        except LineResolutionError:
            core.log.warn("Retry still failed — demoting all to body-level")

    new_body = list(inline) + list(body_findings)
    new_body_text = review.render.comment_body(
        placement.full, new_body, has_inline=False, severity_filter=severity_filter,
        meta=meta,
    )
    results = _post_chunked_review(
        args.repo, args.pr, commit_id,
        new_body_text, [],
        chunk_size, publish=publish,
    )
    return [], [], new_body, new_body_text, results


# ── Orphaned chunk detection ──────────────────────────────────────────────

def _place_in_chunk_set(
    chunk_sets: list[tuple[int, dict[int, int]]], part: int, total: int, review_id: int,
) -> None:
    """Place a chunk part into an existing set or create a new one."""
    for cs_total, cs_parts in chunk_sets:
        if cs_total == total and part not in cs_parts:
            cs_parts[part] = review_id
            return
    chunk_sets.append((total, {part: review_id}))


def _find_orphaned_chunks(bot_reviews: list[dict]) -> list[int]:
    """Find review IDs from incomplete chunk sets.

    Only marks INCOMPLETE chunk sets — if all N/M parts exist, the
    prior post was complete and should not be struck through.
    Separate sets handle multiple runs with the same chunk count.
    """
    # Collect chunk parts into sets: [(total, {part: review_id})]
    chunk_sets: list[tuple[int, dict[int, int]]] = []
    for rev in bot_reviews:
        m = _CHUNK_PATTERN.search(rev["body"])
        if not m:
            continue
        part, total = int(m.group(1)), int(m.group(2))
        _place_in_chunk_set(chunk_sets, part, total, rev["id"])

    # Part 1 is the main body (no chunk pattern), so a complete
    # set has total-1 continuation chunks.
    orphaned_ids = []
    for total, parts in chunk_sets:
        if len(parts) < total - 1:
            orphaned_ids.extend(parts.values())
    return orphaned_ids


def _mark_orphan_review(repo: str, pr: str, review_id: int) -> None:
    """Mark a single orphaned chunk review as duplicate."""
    body = {"body": "~~Duplicate — review reposted due to prior partial post.~~"}
    r = gh.client.api(
        f"repos/{repo}/pulls/{pr}/reviews/{review_id}",
        method="PUT",
        input_text=json.dumps(body, ensure_ascii=False),
    )
    if not r.ok:
        core.log.warn(core.proc.failure_message(
            f"Failed to mark review #{review_id} as duplicate", r))


def _mark_orphaned_reviews(repo: str, pr: str, orphaned_ids: list[int]) -> None:
    """Mark orphaned chunk reviews as duplicates."""
    core.log.warn(f"Marking {len(orphaned_ids)} orphaned chunk reviews as duplicates: {orphaned_ids}")
    for rid in orphaned_ids:
        _mark_orphan_review(repo, pr, rid)


# ── Main post + track ───────────────────────────────────────────────────────

def _post_and_track(
    args: argparse.Namespace,
    inline_comments: list[dict], body_text: str,
    inline: list[Finding],
    body_findings: list[Finding], duplicates: list[Finding],
    commit_id: str, head_sha: str,
    chunk_size: int, severity_filter: set[str],
    pr_data: PRData | None = None,
    review_sha: str = "", sha_drifted: bool = False,
    *, record: ReviewRecord, meta: ReviewMeta,
    notes: NotePlacement | None = None,
) -> int:
    publish = publish_event(args)

    n_parts = len(_chunk_comments(inline_comments, chunk_size))
    if publish is None and n_parts > 1:
        core.log.error(
            f"This review needs {n_parts} parts; GitHub holds one draft "
            f"per reviewer, so it cannot be posted as a draft. Publish it: "
            f"pr review --post --publish comment"
        )
        return 1

    tracking = serde_load_file(
        PostTracking, Path(args.review_file).parent / FILENAME_POST_SESSION,
    )
    if tracking and tracking.pending and tracking.review_id:
        pending = gh.pr_reads._check_existing_pending(
            args.repo, args.pr, pr_data,
        )
        if pending.review_id == tracking.review_id and publish is None:
            core.log.info(
                f"This review is already a draft on GitHub "
                f"(#{tracking.review_id}). Publish it: "
                f"pr review --publish comment"
            )
            return 0
        if pending.review_id == tracking.review_id:
            core.log.error(
                f"This review is already a draft on GitHub "
                f"(#{tracking.review_id}) — publish it with: "
                f"pr review --publish {publish.value}"
            )
            return 1

    # Fetch bot reviews once for both dedup and orphan detection
    bot_reviews = review.dedup.fetch_bot_reviews(args.repo, args.pr, pr_data)
    if not bot_reviews.looked:
        # The dedup guard below matches against this list, so an unanswered
        # lookup reads as "nothing posted yet" and republishes the review.
        core.log.warn(
            "Could not read the bot's existing reviews — dedup has nothing to "
            "match against, so a repost here would not be caught")

    # Check for already-posted duplicate
    existing_ids = review.dedup.check_review_already_posted(
        bot_reviews.reviews, body_text)
    if existing_ids:
        core.log.warn(f"Review already posted (review IDs: {existing_ids})")
        if publish is not None:
            core.log.warn(
                f"Not applying --publish {publish.value}: "
                f"the review was already posted"
            )
        matched_ids = set(existing_ids)
        matched = [r for r in bot_reviews.reviews if r.get("id") in matched_ids]
        newest = matched[-1] if matched else {}
        status_event = (
            post_event_for_github_state(newest.get("state", "")) or PostEvent.COMMENT
        )
        write_post_tracking(args.review_file, PostTracking(
            posted_as=PostedAs.REVIEW.value, status=status_event.value,
            review_ids=list(existing_ids), commit_id=commit_id,
            submitted=True, chunk_count=len(existing_ids),
            review_sha=review_sha or head_sha, head_sha_at_post=head_sha,
        ))
        return 0

    orphaned_ids = _find_orphaned_chunks(bot_reviews.reviews)
    if orphaned_ids:
        _mark_orphaned_reviews(args.repo, args.pr, orphaned_ids)

    try:
        results = _post_chunked_review(
            args.repo, args.pr, commit_id,
            body_text, inline_comments,
            chunk_size, pr_data, publish=publish,
        )
    except LineResolutionError:
        inline_comments, inline, body_findings, body_text, results = _reclassify_and_retry(
            args, inline, body_findings,
            commit_id, chunk_size, severity_filter, pr_data,
            record=record, meta=meta, publish=publish, notes=notes,
        )

    if not results:
        return 0

    is_chunked = len(results) > 1
    review_ids = [r.get("id", 0) for r in results]
    submitted = publish is not None or is_chunked
    status_event = publish or ReviewEvent.COMMENT
    status = status_event.post_event.value if submitted else PostEvent.PENDING.value

    if is_chunked:
        core.log.info(f"All {len(results)} chunks posted (review IDs: {review_ids})")
    elif publish is not None:
        core.log.info(f"Review published: #{review_ids[0]}")
    else:
        core.log.info(f"Review created: #{review_ids[0]} (PENDING)")
        print()
        print("  Publish it:  pr review --publish comment")

    write_post_tracking(args.review_file, PostTracking(
        posted_as=PostedAs.REVIEW.value, status=status,
        review_ids=review_ids, commit_id=commit_id,
        inline_count=len(inline_comments),
        body_count=len(body_findings), skipped_count=len(duplicates),
        submitted=submitted, chunk_count=len(results),
        review_sha=review_sha or head_sha, head_sha_at_post=head_sha,
        sha_drifted=sha_drifted,
    ))
    return 0


# ── Dry-run display ─────────────────────────────────────────────────────────

def _print_dry_run(
    payload: dict, inline: list[Finding],
    body_findings: list[Finding], body_only: list[Finding],
    chunk_size: int,
):
    comments = payload.get("comments", [])
    chunks = _chunk_comments(comments, chunk_size)
    if len(chunks) > 1:
        core.log.info(f"Would post in {len(chunks)} chunks of <={chunk_size} comments")
        for i, chunk in enumerate(chunks):
            core.log.info(f"  Chunk {i + 1}: {len(chunk)} comments")

    print()
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    print()
    core.log.info(f"Inline: {', '.join(f.id for f in inline) or 'none'}")
    core.log.info(f"Body: {', '.join(f.id for f in body_findings) or 'none'}")
    # Placed in the body, not dropped: these are in `body_findings` above. Said
    # as such, because "Skipped" read as a finding that would never be posted.
    for f in body_only:
        core.log.info(f"Body-only {f.id}: {f.skip_reason} ({f.path})")
