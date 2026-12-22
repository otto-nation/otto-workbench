"""Render the standup inventory as a Slack mrkdwn message.

`render` takes what `cli.standup.gather` returns and prints the standup skill's sections in
`BUCKETS` order, one line per PR: the title as a link, the diff size, then each non-empty
field of the row — `blockers`, `owed`, `approved_by`, `commented_by` — copied as the gatherer
wrote it. It lives in `cli`, not in the `slack` package, because the bucket names, their order
and the row fields belong to `cli.standup`.

The failing checks are already named in each row's `blockers` string, mixed unlabelled with
`conflicts`, `pending`, `behind` and `blocked`, in every open bucket (a draft's and an owed
PR's too). They are copied from there and never re-derived from `fail`: a second reading of
the same data would print every failing name twice, and would be a second owner of what
`cli.standup.format_blockers` decides.
"""

# doc-group: cli

from __future__ import annotations

from typing import Any

import cli.standup
import slack.mrkdwn

EMPTY_MESSAGE = "No open or landed PRs."

_HEADINGS = {
    cli.standup.LANDED: "Landed",
    cli.standup.READY_FOR_REVIEW: "Ready for review",
    cli.standup.READY_FOR_RE_REVIEW: "Ready for re-review",
    cli.standup.COMMENTS_NEEDING_ADDRESS: "Comments needing to be addressed",
    cli.standup.CONFLICTS: "Conflicts",
    cli.standup.CI_FAILURES: "CI failures",
    cli.standup.CONFLICTS_AND_CI_FAILURES: "Conflicts and CI failures",
    cli.standup.APPROVED: "Approved, not merged",
    cli.standup.APPROVED_WITH_COMMENTS: "Approved, with comments",
    cli.standup.DRAFT_WITH_COMMENTS: "Still draft, has comments",
    cli.standup.DRAFT: "Still draft (not ready)",
}


def _diff(row: dict[str, Any]) -> str:
    additions, deletions = row.get("additions"), row.get("deletions")
    if additions is None:
        return ""
    if deletions is None:
        return f"+{additions}"
    return f"+{additions}/\u2212{deletions}"


def _row_line(row: dict[str, Any]) -> str:
    parts = [slack.mrkdwn.link(row.get("url") or "", row.get("title") or ""), _diff(row)]
    parts.append(slack.mrkdwn.escape(row.get("blockers") or ""))
    parts.append(slack.mrkdwn.escape(row.get("owed") or ""))
    if row.get("approved_by"):
        parts.append("approved by " + slack.mrkdwn.escape(row["approved_by"]))
    if row.get("commented_by"):
        parts.append("comments: " + slack.mrkdwn.escape(row["commented_by"]))
    return "\u2022 " + " \u2014 ".join(part for part in parts if part)


def render(payload: dict[str, Any]) -> str:
    """The standup message for a `cli.standup.gather` payload; one fixed line when it holds no PR."""
    buckets = payload.get("buckets") or {}
    sections = []
    for name in cli.standup.BUCKETS:
        rows = buckets.get(name) or []
        if not rows:
            continue
        lines = [slack.mrkdwn.heading(_HEADINGS[name])]
        lines.extend(_row_line(row) for row in rows)
        sections.append("\n".join(lines))
    return "\n\n".join(sections) if sections else EMPTY_MESSAGE
