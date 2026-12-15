"""Tests for keeping review-submitting bot review bodies and overflow issue comments."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import batch.plan
import pr.comments
import pr.owed_feedback
import pr.published_record
from batch.model import Step
from gh.pr_data import PRData
from pr.owed_feedback import OwedFeedback, answered_review_body_ids, owed_feedback


_MAXIMUS_OVERFLOW_BODY = (
    "**27 additional finding(s)** could not be attached to a diff line:\n\n"
    "**`doc-external/content/docs/overview.mdx:14`**\n\n"
    "**[must-fix]** Broken mermaid block."
)


def _review(
    database_id: int, login: str, *, state: str = "COMMENTED",
    body: str = "Summary", typename: str = "Bot",
    minimized_reason: str | None = None,
    submitted_at: str = "2026-12-14T10:00:00Z",
) -> dict:
    return {
        "databaseId": database_id,
        "state": state,
        "body": body,
        "minimizedReason": minimized_reason,
        "submittedAt": submitted_at,
        "lastEditedAt": None,
        "author": {"login": login, "__typename": typename},
    }


def _comment(
    database_id: int, login: str, body: str, *, typename: str = "Bot",
    created_at: str = "2026-12-14T10:01:00Z",
) -> dict:
    return {
        "databaseId": database_id,
        "body": body,
        "createdAt": created_at,
        "lastEditedAt": None,
        "author": {"login": login, "__typename": typename},
    }


def _pr_data(*, reviews=(), issue_comments=(), review_threads=()) -> PRData:
    return PRData(
        viewer_login="me", head_sha="abc123", head_ref="feat/x", base_ref="main",
        reviews=list(reviews),
        issue_comments=list(issue_comments),
        review_threads=list(review_threads),
    )


def test_review_bot_overflow_issue_comment_kept_even_with_zero_threads():
    """Maximus-shaped leftover comment is kept when that bot submitted a review,
    even if every inline comment 422d and there are zero review threads.
    Non-reviewing bots (codecov, dependabot) stay dropped.
    """
    pd = _pr_data(
        reviews=[
            _review(6302727311, "maximus-reviewer[bot]", body="## Review summary"),
        ],
        issue_comments=[
            _comment(7627817714, "maximus-reviewer[bot]", _MAXIMUS_OVERFLOW_BODY),
            _comment(7627817715, "codecov[bot]", "Coverage remained at 91%"),
            _comment(7627817716, "dependabot[bot]", "Rebase me"),
        ],
    )

    issues = pd.non_self_issue_comments("me", extra_logins=())
    assert [c["id"] for c in issues] == [7627817714]
    assert issues[0]["body"] == _MAXIMUS_OVERFLOW_BODY

    bodies = pd.review_body_comments("me", extra_logins=())
    assert [c["id"] for c in bodies] == [6302727311]

    # Same contract through fetch_issue_comments / fetch_review_body_comments
    assert [c["id"] for c in pr.comments.fetch_issue_comments("o/r", 5943, "me", pd)] == [
        7627817714
    ]
    assert [c["id"] for c in pr.comments.fetch_review_body_comments("o/r", 5943, "me", pd)] == [
        6302727311
    ]


def test_review_bot_with_empty_review_body_still_keeps_overflow_issue_comment():
    pd = _pr_data(
        reviews=[_review(10, "coderabbitai", body="", typename="Bot")],
        issue_comments=[_comment(20, "coderabbitai", "Additional findings outside diff")],
    )
    assert pd.review_body_comments("me", extra_logins=()) == []
    assert [c["id"] for c in pd.non_self_issue_comments("me", extra_logins=())] == [20]


def test_user_typed_review_bot_kept_only_when_it_submitted_a_review():
    """Built-in User-typed review bots (e.g. gemini-code-assist) follow the same rule."""
    no_review = _pr_data(
        issue_comments=[_comment(1, "gemini-code-assist", "status ping", typename="User")],
    )
    assert no_review.non_self_issue_comments("me", extra_logins=()) == []

    with_review = _pr_data(
        reviews=[_review(2, "gemini-code-assist", body="Summary", typename="User")],
        issue_comments=[_comment(1, "gemini-code-assist", "Overflow finding", typename="User")],
    )
    assert [c["id"] for c in with_review.non_self_issue_comments("me", extra_logins=())] == [1]
    assert [c["id"] for c in with_review.review_body_comments("me", extra_logins=())] == [2]


def test_empty_body_approved_bot_review_does_not_keep_issue_comments():
    empty_approve = _pr_data(
        reviews=[
            _review(1, "github-actions", state="APPROVED", body=""),
            _review(2, "github-actions-ws", state="APPROVED", body="   \n"),
        ],
        issue_comments=[
            _comment(11, "github-actions", "CI passed"),
            _comment(12, "github-actions-ws", "CI passed"),
        ],
    )
    assert empty_approve.non_self_issue_comments("me", extra_logins=()) == []
    assert owed_feedback(empty_approve, set(), None, bot_logins=()) == OwedFeedback()

    substantive_approve = _pr_data(
        reviews=[_review(3, "review-bot", state="APPROVED", body="LGTM after checks")],
        issue_comments=[_comment(13, "review-bot", "Overflow finding")],
    )
    assert [c["id"] for c in substantive_approve.non_self_issue_comments(
        "me", extra_logins=(),
    )] == [13]
    assert owed_feedback(
        substantive_approve, set(), None, bot_logins=(),
    ) == OwedFeedback(review_bodies=1, issue_comments=1)

    commented = _pr_data(
        reviews=[_review(4, "review-bot", state="COMMENTED", body="")],
        issue_comments=[_comment(14, "review-bot", "Overflow finding")],
    )
    assert [c["id"] for c in commented.non_self_issue_comments("me", extra_logins=())] == [14]
    assert owed_feedback(commented, set(), None, bot_logins=()) == OwedFeedback(
        issue_comments=1,
    )


def test_dismissed_pending_or_minimized_bot_review_does_not_keep_issue_comments():
    pd = _pr_data(
        reviews=[
            _review(1, "bot-dismissed", state="DISMISSED", body="old"),
            _review(2, "bot-pending", state="PENDING", body="draft"),
            _review(3, "bot-minimized", state="COMMENTED", body="spam", minimized_reason="SPAM"),
        ],
        issue_comments=[
            _comment(11, "bot-dismissed", "leftover"),
            _comment(12, "bot-pending", "leftover"),
            _comment(13, "bot-minimized", "leftover"),
        ],
    )
    assert pd.review_body_comments("me", extra_logins=()) == []
    assert pd.non_self_issue_comments("me", extra_logins=()) == []


def test_owed_feedback_and_standup_bot_toggle_cover_review_bots():
    pd = _pr_data(
        reviews=[_review(6302727311, "maximus-reviewer", body="## Review summary")],
        issue_comments=[
            _comment(7627817714, "maximus-reviewer", _MAXIMUS_OVERFLOW_BODY),
            _comment(7627817715, "codecov", "Coverage 91%"),
        ],
    )

    assert owed_feedback(pd, set(), None, bot_logins=()) == OwedFeedback(
        review_bodies=1, issue_comments=1,
    )
    # Standup (include_bot_threads=False) ignores bot feedback across all three kinds.
    assert owed_feedback(
        pd, set(), None, include_bot_threads=False, bot_logins=(),
    ) == OwedFeedback()


def test_answered_review_body_ids_tracks_replies_to_bot_reviews():
    reply_body = pr.published_record.mark_reply_block("6302727311", "Addressed.")
    pd = _pr_data(
        reviews=[_review(6302727311, "maximus-reviewer", body="## Summary")],
        issue_comments=[
            _comment(
                9001, "me", f"summary\n\n{reply_body}",
                typename="User",
                created_at="2026-12-14T11:00:00Z",
            ),
        ],
    )
    assert answered_review_body_ids(pd, extra_logins=()) == {6302727311}
    assert answered_review_body_ids(pd, extra_logins=(), include_review_bots=False) == set()


def test_batch_plan_schedules_comments_for_review_bot_overflow_without_threads(monkeypatch):
    monkeypatch.setattr(
        batch.plan.config.workbench_config,
        "load_config_or_default",
        lambda: SimpleNamespace(
            review=SimpleNamespace(once_except=[]),
            github=SimpleNamespace(bot_logins=[]),
        ),
    )
    monkeypatch.setattr(batch.plan, "pr_state", lambda repo_dir, branch: None)
    monkeypatch.setattr(batch.plan, "_review_file", lambda repo, branch: Path("/nonexistent"))

    node = {
        "number": 5943, "title": "t", "isDraft": False, "headRefName": "b",
        "headRefOid": "sha", "mergeStateStatus": "CLEAN",
        "repository": {"nameWithOwner": "o/a"},
        "reviewThreads": {"nodes": []},
        "reviews": {"nodes": [
            _review(6302727311, "maximus-reviewer", body=""),
        ]},
        "comments": {"nodes": [
            _comment(7627817714, "maximus-reviewer", _MAXIMUS_OVERFLOW_BODY),
            _comment(7627817715, "codecov", "Coverage 91%"),
        ]},
    }
    data = {"viewer": {"login": "me"}, "search": {"nodes": [node]}}
    rows = batch.plan.rows_from_search(
        data, {"o/a": "/repos/a"}, steps=frozenset({Step.COMMENTS}),
    )
    assert len(rows) == 1
    assert rows[0].needs[Step.COMMENTS].needed is True
    assert "1 unanswered PR comment" in rows[0].needs[Step.COMMENTS].reason
