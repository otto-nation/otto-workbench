"""Standup bucket classification — no GitHub."""

from cli.standup import (
    APPROVED_WITH_COMMENTS,
    APPROVED,
    CI_FAILURES,
    COMMENTS_NEEDING_ADDRESS,
    CONFLICTS,
    CONFLICTS_AND_CI_FAILURES,
    DRAFT,
    DRAFT_WITH_COMMENTS,
    READY_FOR_RE_REVIEW,
    READY_FOR_REVIEW,
    bucket_open,
    ci_fail_names,
    ci_pending,
    item_from_merged,
    item_from_open,
)


def _pr(**overlay):
    body = {
        "number": 1,
        "title": "t",
        "url": "https://github.com/o/r/pull/1",
        "isDraft": False,
        "mergeable": "MERGEABLE",
        "reviewDecision": "REVIEW_REQUIRED",
        "additions": 10,
        "deletions": 2,
        "statusCheckRollup": [{"name": "Unit", "conclusion": "SUCCESS"}],
    }
    body.update(overlay)
    return body


def test_ready_for_review_when_mergeable_green_not_approved():
    assert bucket_open(_pr()) == READY_FOR_REVIEW


def test_draft_wins_over_conflicts():
    assert bucket_open(_pr(isDraft=True, mergeable="CONFLICTING")) == DRAFT


def test_draft_with_owed_is_its_own_bucket():
    assert bucket_open(_pr(isDraft=True), owed=True) == DRAFT_WITH_COMMENTS


def test_draft_without_owed_stays_still_draft():
    assert bucket_open(_pr(isDraft=True), owed=False) == DRAFT


def test_approved_ci_red_is_ci_failures():
    assert bucket_open(_pr(
        reviewDecision="APPROVED",
        statusCheckRollup=[{"name": "Unit", "conclusion": "FAILURE"}],
    )) == CI_FAILURES


def test_conflicts_are_conflicts():
    assert bucket_open(_pr(mergeable="CONFLICTING")) == CONFLICTS


def test_dirty_mergeable_is_conflicts():
    assert bucket_open(_pr(mergeable="DIRTY")) == CONFLICTS


def test_unknown_mergeable_is_not_conflicts():
    assert bucket_open(_pr(mergeable="UNKNOWN")) == READY_FOR_REVIEW


def test_failing_check_is_ci_failures():
    assert bucket_open(_pr(
        statusCheckRollup=[{"name": "Lint", "conclusion": "FAILURE"}],
    )) == CI_FAILURES


def test_pending_check_is_not_ci_failures():
    assert bucket_open(_pr(
        statusCheckRollup=[{"name": "Unit", "state": "IN_PROGRESS"}],
    )) == READY_FOR_REVIEW


def test_conflicts_and_ci_failures_together():
    assert bucket_open(_pr(
        mergeable="CONFLICTING",
        statusCheckRollup=[{"name": "Lint", "conclusion": "FAILURE"}],
    )) == CONFLICTS_AND_CI_FAILURES


def test_ci_fail_names_skips_success():
    assert ci_fail_names([
        {"name": "Unit", "conclusion": "SUCCESS"},
        {"name": "Lint", "conclusion": "FAILURE"},
    ]) == ["Lint"]


def test_ci_fail_names_normalises_lowercase_conclusions():
    assert ci_fail_names([
        {"name": "Lint", "conclusion": "failure"},
        {"name": "Unit", "conclusion": "timed_out"},
    ]) == ["Lint", "Unit"]


def test_ci_fail_names_uses_shared_failure_conclusions():
    assert ci_fail_names([
        {"name": "Timed", "conclusion": "TIMED_OUT"},
        {"name": "Stale", "conclusion": "STALE"},
        {"name": "Startup", "conclusion": "STARTUP_FAILURE"},
        {"name": "Required", "conclusion": "ACTION_REQUIRED"},
        {"name": "Cancelled", "conclusion": "CANCELLED"},
    ]) == ["Timed", "Stale", "Startup", "Required"]


def test_ci_pending_reads_state_when_conclusion_missing():
    assert ci_pending([{"name": "Unit", "state": "PENDING"}])


def test_item_from_open_carries_bucket_and_fail():
    row = item_from_open(_pr(
        statusCheckRollup=[{"name": "Lint", "conclusion": "FAILURE"}],
        mergeable="MERGEABLE",
    ), "o/r")
    assert row["bucket"] == CI_FAILURES
    assert row["fail"] == ["Lint"]
    assert row["blockers"] == "Lint"
    assert row["repo"] == "o/r"


def test_item_from_open_ready_for_review_has_empty_blockers():
    row = item_from_open(_pr(), "o/r")
    assert row["bucket"] == READY_FOR_REVIEW
    assert row["blockers"] == ""
    assert row["approved_by"] == ""
    assert row["commented_by"] == ""


def test_item_from_open_blockers_conflicts():
    row = item_from_open(_pr(mergeable="CONFLICTING"), "o/r")
    assert row["bucket"] == CONFLICTS
    assert row["blockers"] == "conflicts"


def test_item_from_open_blockers_unknown_mergeable_omitted():
    row = item_from_open(_pr(mergeable="UNKNOWN"), "o/r")
    assert row["bucket"] == READY_FOR_REVIEW
    assert row["blockers"] == ""


def test_item_from_open_blockers_unknown_mergeable_keeps_ci():
    row = item_from_open(_pr(
        mergeable="UNKNOWN",
        statusCheckRollup=[{"name": "Lint", "conclusion": "FAILURE"}],
    ), "o/r")
    assert row["fail"] == ["Lint"]
    assert row["bucket"] == CI_FAILURES
    assert row["blockers"] == "Lint"


def test_item_from_open_blockers_pending():
    row = item_from_open(_pr(
        statusCheckRollup=[{"name": "Unit", "state": "IN_PROGRESS"}],
    ), "o/r")
    assert row["pending"] is True
    assert row["bucket"] == READY_FOR_REVIEW
    assert row["blockers"] == "pending"


def test_item_from_open_blockers_behind():
    row = item_from_open(_pr(mergeStateStatus="BEHIND"), "o/r")
    assert row["mergeStateStatus"] == "BEHIND"
    assert row["blockers"] == "behind"


def test_item_from_open_approved_blocked_merge_state():
    row = item_from_open(_pr(
        reviewDecision="APPROVED",
        mergeStateStatus="BLOCKED",
    ), "o/r")
    assert row["bucket"] == APPROVED
    assert row["blockers"] == "blocked"


def test_item_from_open_unapproved_blocked_merge_state_has_empty_blockers():
    row = item_from_open(_pr(mergeStateStatus="BLOCKED"), "o/r")
    assert row["bucket"] == READY_FOR_REVIEW
    assert row["blockers"] == ""


def test_item_from_open_approved_blocked_does_not_duplicate_other_blockers():
    row = item_from_open(_pr(
        reviewDecision="APPROVED",
        mergeStateStatus="BLOCKED",
        mergeable="CONFLICTING",
    ), "o/r")
    assert row["bucket"] == CONFLICTS
    assert row["blockers"] == "conflicts"


def test_item_from_open_blockers_combines_in_order():
    row = item_from_open(_pr(
        mergeable="CONFLICTING",
        mergeStateStatus="BEHIND",
        statusCheckRollup=[
            {"name": "Lint", "conclusion": "FAILURE"},
            {"name": "Unit", "state": "IN_PROGRESS"},
        ],
    ), "o/r")
    assert row["bucket"] == CONFLICTS_AND_CI_FAILURES
    assert row["blockers"] == "conflicts, Lint, pending, behind"


def test_item_from_open_approved_ci_red_is_ci_failures():
    row = item_from_open(_pr(
        reviewDecision="APPROVED",
        statusCheckRollup=[{"name": "Unit", "conclusion": "FAILURE"}],
        latestReviews=[{"author": {"login": "alice"}, "state": "APPROVED"}],
    ), "o/r")
    assert row["bucket"] == CI_FAILURES
    assert row["blockers"] == "Unit"
    assert row["approved_by"] == "alice"


def test_item_from_open_approved_conflicts_are_conflicts():
    row = item_from_open(_pr(
        reviewDecision="APPROVED",
        mergeable="CONFLICTING",
        latestReviews=[{"author": {"login": "alice"}, "state": "APPROVED"}],
    ), "o/r")
    assert row["bucket"] == CONFLICTS
    assert row["blockers"] == "conflicts"
    assert row["approved_by"] == "alice"


def test_item_from_open_approved_by_from_latest_reviews():
    row = item_from_open(_pr(
        reviewDecision="APPROVED",
        latestReviews=[
            {"author": {"login": "alice"}, "state": "APPROVED"},
            {"author": {"login": "bob"}, "state": "APPROVED"},
        ],
    ), "o/r")
    assert row["bucket"] == APPROVED
    assert row["approved_by"] == "alice, bob"
    assert "@" not in row["approved_by"]


def test_item_from_open_commenters_from_comments_and_reviews():
    row = item_from_open(_pr(
        comments=[{"author": {"login": "carol"}}],
        latestReviews=[
            {"author": {"login": "dave"}, "state": "CHANGES_REQUESTED"},
            {"author": {"login": "erin"}, "state": "COMMENTED"},
        ],
    ), "o/r")
    assert row["bucket"] == READY_FOR_RE_REVIEW
    assert row["commented_by"] == "carol, dave, erin"
    assert row["approved_by"] == ""


def test_item_from_open_drops_bots_and_author():
    row = item_from_open(_pr(
        author={"login": "ada"},
        comments=[
            {"author": {"login": "ada"}},
            {"author": {"login": "linear"}},
            {"author": {"login": "dependabot[bot]"}},
            {"author": {"login": "gemini-code-assist"}},
            {"author": {"login": "github-actions"}},
            {"author": {"login": "zoe"}},
        ],
        latestReviews=[
            {"author": {"login": "copilot[bot]"}, "state": "APPROVED"},
            {"author": {"login": "alice"}, "state": "APPROVED"},
        ],
    ), "o/r")
    assert row["approved_by"] == "alice"
    assert row["commented_by"] == "zoe"
    assert row["bucket"] == READY_FOR_RE_REVIEW


def test_item_from_open_drops_graphql_bot_typename():
    row = item_from_open(_pr(
        comments=[{"author": {"login": "codecov", "__typename": "Bot"}}],
        latestReviews=[
            {"author": {"login": "codecov", "__typename": "Bot"}, "state": "COMMENTED"},
        ],
    ), "o/r")
    assert row["commented_by"] == ""
    assert row["bucket"] == READY_FOR_REVIEW


def test_item_from_open_drops_gh_list_is_bot():
    row = item_from_open(_pr(
        comments=[{"author": {"login": "codecov", "is_bot": True}}],
        latestReviews=[
            {"author": {"login": "codecov", "is_bot": True}, "state": "COMMENTED"},
        ],
    ), "o/r")
    assert row["commented_by"] == ""
    assert row["bucket"] == READY_FOR_REVIEW


def test_item_from_open_bot_logins_drop_login_only_authors():
    row = item_from_open(
        _pr(comments=[{"author": {"login": "codecov"}}]),
        "o/r",
        bot_logins=frozenset({"codecov"}),
    )
    assert row["commented_by"] == ""
    assert row["bucket"] == READY_FOR_REVIEW


def test_item_from_open_commenters_exclude_approvers():
    row = item_from_open(_pr(
        comments=[{"author": {"login": "alice"}}],
        latestReviews=[
            {"author": {"login": "alice"}, "state": "APPROVED"},
            {"author": {"login": "bob"}, "state": "COMMENTED"},
        ],
    ), "o/r")
    assert row["approved_by"] == "alice"
    assert row["commented_by"] == "bob"
    assert row["bucket"] == READY_FOR_RE_REVIEW


def test_item_from_open_ci_red_still_shows_approvers():
    row = item_from_open(_pr(
        mergeable="CONFLICTING",
        statusCheckRollup=[{"name": "Lint", "conclusion": "FAILURE"}],
        latestReviews=[{"author": {"login": "alice"}, "state": "APPROVED"}],
    ), "o/r")
    assert row["bucket"] == CONFLICTS_AND_CI_FAILURES
    assert row["approved_by"] == "alice"
    assert row["blockers"] == "conflicts, Lint"


def test_changes_requested_without_owed_is_ready_for_re_review():
    assert bucket_open(_pr(reviewDecision="CHANGES_REQUESTED")) == READY_FOR_RE_REVIEW


def test_dismissed_human_review_is_ready_for_re_review():
    row = item_from_open(_pr(
        latestReviews=[{"author": {"login": "alice"}, "state": "DISMISSED"}],
    ), "o/r")
    assert row["bucket"] == READY_FOR_RE_REVIEW
    assert row["approved_by"] == ""
    assert row["commented_by"] == ""


def test_owed_waiting_is_comments_needing_address():
    assert bucket_open(_pr(), owed=True) == COMMENTS_NEEDING_ADDRESS


def test_owed_approved_green_is_approved_with_comments():
    assert bucket_open(_pr(reviewDecision="APPROVED"), owed=True) == APPROVED_WITH_COMMENTS


def test_owed_wins_over_conflicts():
    assert bucket_open(_pr(mergeable="CONFLICTING"), owed=True) == COMMENTS_NEEDING_ADDRESS


def test_approved_ci_red_wins_over_owed():
    assert bucket_open(_pr(
        reviewDecision="APPROVED",
        statusCheckRollup=[{"name": "Unit", "conclusion": "FAILURE"}],
    ), owed=True) == CI_FAILURES


def test_approved_conflicts_wins_over_owed():
    assert bucket_open(
        _pr(reviewDecision="APPROVED", mergeable="CONFLICTING"), owed=True) == CONFLICTS


def test_approved_conflicts_and_ci_red_wins_over_owed():
    assert bucket_open(_pr(
        reviewDecision="APPROVED",
        mergeable="CONFLICTING",
        statusCheckRollup=[{"name": "Unit", "conclusion": "FAILURE"}],
    ), owed=True) == CONFLICTS_AND_CI_FAILURES


def test_unapproved_owed_ci_red_is_comments_needing_address():
    assert bucket_open(_pr(
        statusCheckRollup=[{"name": "Unit", "conclusion": "FAILURE"}],
    ), owed=True) == COMMENTS_NEEDING_ADDRESS


def test_item_from_open_carries_owed_describe():
    row = item_from_open(_pr(), "o/r", owed="1 unresolved thread")
    assert row["bucket"] == COMMENTS_NEEDING_ADDRESS
    assert row["owed"] == "1 unresolved thread"
    assert row["blockers"] == ""


def test_item_from_open_owed_keeps_conflict_blockers():
    row = item_from_open(
        _pr(mergeable="CONFLICTING"), "o/r", owed="1 unanswered review body")
    assert row["bucket"] == COMMENTS_NEEDING_ADDRESS
    assert row["owed"] == "1 unanswered review body"
    assert row["blockers"] == "conflicts"


def test_item_from_open_empty_owed_stays_ready_for_review():
    row = item_from_open(_pr(), "o/r", owed="")
    assert row["bucket"] == READY_FOR_REVIEW
    assert row["owed"] == ""


def test_item_from_merged_reads_search_repo():
    row = item_from_merged({
        "number": 9,
        "title": "landed",
        "url": "https://github.com/o/r/pull/9",
        "additions": 4,
        "closedAt": "2026-11-20T00:00:00Z",
        "repository": {"nameWithOwner": "o/r"},
    })
    assert row["bucket"] == "landed"
    assert row["repo"] == "o/r"
    assert row["deletions"] is None
