"""Post one review file to its PR: parse, check positions, and post as a PENDING review.

`run_post` is the flow `review-post` runs: read the review document and its
sidecar, resolve the PR's refs and diff, drop findings already posted,
classify the rest as inline or body comments, and post them in chunks — or
print the plan on a dry run. `cli.review_post` is the command over this; the
posting mechanics are `review.posting`, inline comments `review.format`'s,
the body `review.render.comment_body`'s.
"""

# doc-group: publishing

from __future__ import annotations

import argparse

# Most of what follows is never referenced in this file. The names are re-exported
# so a test can reach them at `review_post.<name>` and patch one, which the proxy
# installed in `cli.review_post` forwards to the module that actually defines it.
# An import an editor calls unused is therefore load-bearing — deleting it
# silently turns the patch it serves into a no-op.
import git.client
import core.log
from review.dedup import dedup_against_posted
from review.document import ReviewDocument, covers
from core.text import plural
from review.types import ReviewMeta
from review.format import (
    CLASS_FILE_LEVEL, CLASS_INLINE,
    classify_findings, format_inline_comment, format_inline_comments,
    resolve_permalinks,
)
from review.notes import place_notes, resolve_verified_threads
from review.render import comment_body
from gh.pr_data import fetch_pr_data
from gh.pr_reads import (
    _get_diff,
)
from review.posting import (
    PUBLISH_VERDICT, ReviewEvent, _post_and_track, _print_dry_run, publish_event,
    resolve_publish,
)
from review.store import read_review


def head_moved(recorded_sha: str | None, head_sha: str) -> bool:
    """Whether *head_sha* is a different commit than the one recorded."""
    return bool(recorded_sha) and not covers(recorded_sha, head_sha)


def event_refusal(
    event: ReviewEvent | None, review_sha: str | None, head_sha: str,
) -> str | None:
    """Error text when a non-comment event would speak for unread commits."""
    if event is None or event is ReviewEvent.COMMENT or not head_moved(review_sha, head_sha):
        return None
    return (
        f"Refusing --publish {event.value}: the review was written against "
        f"{git.client.abbrev(review_sha)} and the PR is now at "
        f"{git.client.abbrev(head_sha)}. Re-run the review, or post it as a comment."
    )


def run_post(trail, args, repo, sidecar: ReviewMeta, review_path) -> int:
    severity_filter = set(args.severity.upper().split(","))
    stored = read_review(review_path)
    if stored is None:
        core.log.error(f"{review_path} predates review.json — run `pr review` again")
        return 1

    review_sha = stored.meta.head_sha or None
    doc = ReviewDocument.from_stored(stored)
    declared = doc.findings
    core.log.info(f"Parsed {len(declared)} findings from review file")
    trail.info("parse_findings", f"parsed {len(declared)} findings",
               data={"total": len(declared), "review_sha": review_sha})

    # A finding whose box the fix pass ticked is resolved, and posting it asks a
    # reviewer to look at work that is already done. Dropped outright rather than
    # stated in the body, which is where a *declined* finding goes: a decline is a
    # judgement someone may still want to read, a fix is nothing left to say.
    # `open_findings` is the document's own reading of which is which.
    all_findings = doc.open_findings
    fixed = len(declared) - len(all_findings)
    if fixed:
        core.log.info(f"Excluded {fixed} finding{plural(fixed)} the fix pass already resolved")
    trail.decision(
        "filter_fixed",
        f"kept {len(all_findings)} of {len(declared)} findings",
        reason="a checked finding is resolved and has nothing to post",
        data={"kept": len(all_findings), "excluded": fixed},
    )

    findings = [f for f in all_findings if f.severity in severity_filter]
    filtered = len(all_findings) - len(findings)
    if filtered:
        core.log.info(f"Filtered to {len(findings)} findings (excluded {filtered} by severity)")
    trail.decision(
        "filter_severity",
        f"kept {len(findings)} of {len(all_findings)} findings",
        reason=f"severity filter: {args.severity}",
        data={"kept": len(findings), "excluded": filtered, "filter": args.severity},
    )

    # No findings is not nothing to post. The summary, the verdict and the
    # static-analysis section are the review too, and a caller that approves
    # on the strength of this post submits the pending review it leaves —
    # returning here left none, so the approval went out with an empty body.
    # The one review that genuinely has nothing to say is caught below, off the
    # body it would have posted.
    if not findings:
        core.log.info("No findings to comment on")

    head_sha = sidecar.head_sha
    head_ref = sidecar.head_ref
    base_ref = sidecar.base_ref
    pr_data = None
    if not args.dry_run:
        pr_data = fetch_pr_data(repo, args.pr)
        head_sha = pr_data.head_sha
        head_ref = head_ref or pr_data.head_ref
        base_ref = base_ref or pr_data.base_ref
    else:
        head_sha = head_sha or review_sha or "dry-run"

    # review_sha may be None; covers() cannot take it, so guard first.
    sha_drifted = head_moved(review_sha, head_sha)
    if sha_drifted:
        core.log.warn(
            f"Review was written against {git.client.abbrev(review_sha)}, "
            f"PR HEAD is now {git.client.abbrev(head_sha)}")
        core.log.info("Re-verifying positions against current diff")
        trail.info(
            "sha_drift",
            f"review SHA {git.client.abbrev(review_sha) or '?'} "
            f"!= HEAD {git.client.abbrev(head_sha) or '?'}",
            data={"review_sha": review_sha, "head_sha": head_sha},
        )

    # Approving or requesting changes speaks for commits the review never read.
    # A comment still posts on drift, re-placed against the current diff.
    #
    # `--publish verdict` is settled to the event it maps to here, once, so the
    # rest of the flow reads an ordinary one — on a copy, not the caller's
    # namespace.
    if getattr(args, "publish", None) == PUBLISH_VERDICT:
        chosen = resolve_publish(PUBLISH_VERDICT, stored, pr_data)
        args = argparse.Namespace(**{**vars(args), "publish": chosen.value})
    event = publish_event(args)
    refusal = None if args.dry_run else event_refusal(event, review_sha, head_sha)
    if refusal:
        core.log.error(refusal)
        trail.decision("post_mode", "refused", reason="event on a drifted review",
                       data={"event": None if event is None else event.value})
        return 1

    if args.dry_run:
        core.log.info("Fetching diff for classification...")
    diff_text = _get_diff(repo, args.pr)
    # `classify_findings` calls its third list "skipped", but nothing in it is
    # left unposted: a path outside the diff and a declined finding both still
    # go in the body, they just cannot anchor to a line. Named for where they
    # land so the count below cannot be read as findings that never reached
    # the PR.
    inline, file_level, body_only = classify_findings(findings, diff_text)
    core.log.info(
        f"Classified: {len(inline)} inline, {len(file_level)} file-level, "
        f"{len(body_only)} body-only (path not in diff, or declined)")
    trail.info("classify_findings",
               f"{len(inline)} inline, {len(file_level)} file-level, {len(body_only)} body-only",
               data={"inline": len(inline), "file_level": len(file_level),
                     "body_only": len(body_only)})

    # A duplicate is the one finding that is genuinely not posted. It is kept
    # apart from `body_only` on purpose: the body renders every finding it is
    # handed, so a duplicate that joined that list would be dropped from the
    # inline comments and then posted again in the summary.
    duplicates = []
    all_postable = inline + file_level
    if not args.dry_run and all_postable:
        kept, duplicates = dedup_against_posted(all_postable, repo, args.pr, pr_data)
        if duplicates:
            core.log.info(f"Skipped {len(duplicates)} findings duplicating existing comments")
            inline = [f for f in kept if f.classification == CLASS_INLINE]
            file_level = [f for f in kept if f.classification == CLASS_FILE_LEVEL]
        trail.info("dedup", f"removed {len(duplicates)} duplicate findings",
                   data={"deduped": len(duplicates), "kept": len(kept)})

    body_findings = file_level + body_only

    findings_for_links = inline + body_findings
    resolve_permalinks(findings_for_links, repo, diff_text, head_ref, base_ref,
                       sidecar.host)

    # Questions and verified notes that anchor to the diff become inline threads
    # of their own; the body is rendered from the record without them.
    notes = place_notes(stored.record, diff_text, repo, args.pr, pr_data,
                        dry_run=args.dry_run)
    inline_comments = format_inline_comments(inline) + notes.comments
    body_text = comment_body(
        notes.record, body_findings,
        has_inline=len(inline) > 0, severity_filter=severity_filter,
        meta=stored.meta,
    )

    if not inline_comments and not body_text:
        core.log.warn("Nothing to post: no findings and no review body")
        trail.decision("post_mode", "nothing to post",
                       reason="no findings and every section is empty")
        return 0

    commit_id = head_sha
    chunk_size = args.chunk_size

    if args.dry_run:
        trail.decision("post_mode", "dry-run mode", reason="--dry-run flag set")
        payload = {
            "commit_id": commit_id,
            "body": body_text,
        }
        if inline_comments:
            payload["comments"] = inline_comments
        _print_dry_run(payload, inline, body_findings, body_only, chunk_size)
        return 0

    trail.decision("post_mode", "posting to GitHub",
                   reason="not dry-run",
                   data={"inline_count": len(inline_comments), "has_body": bool(body_text)})
    # One idempotent sweep before anything new is posted: last round's [Verified]
    # threads are done with, and this round's are not yet on the PR to be swept.
    resolve_verified_threads(repo, pr_data)
    return _post_and_track(
        args, inline_comments, body_text,
        inline, body_findings, duplicates,
        commit_id, head_sha, chunk_size, severity_filter, pr_data,
        review_sha=review_sha or head_sha, sha_drifted=sha_drifted,
        record=stored.record, meta=stored.meta, notes=notes,
    )
