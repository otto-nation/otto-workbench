"""Tests for gh.pr_data: the PRData dataclass, its helpers, and fetch_pr_data."""

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from core.proc import CmdResult
from gh.pr_data import PRData, fetch_pr_data, is_bot_author
from gh.pr_pages import GQL_COMMITS_LIMIT, GQL_REVIEWS_LIMIT, GQL_THREAD_COMMENTS_LIMIT
from pr_pages_support import _GQL_FAILED, _make_thread, _review_threads_node


# ── Fixtures ─────────────────────────────────────────────────────────────────

def _make_review(
    database_id=1, state="APPROVED", body="", login="alice",
    minimized_reason=None, submitted_at="2026-01-01T00:00:00Z",
    typename=None,
):
    r = {
        "databaseId": database_id,
        "state": state,
        "body": body,
        "submittedAt": submitted_at,
        "author": {"login": login},
    }
    if typename is not None:
        r["author"]["__typename"] = typename
    if minimized_reason is not None:
        r["minimizedReason"] = minimized_reason
    return r


def _make_thread_comment(
    comment_id="PRC_1", database_id=100, login="alice",
    body="comment text", created_at="2026-01-01T00:00:00Z",
):
    return {
        "id": comment_id,
        "databaseId": database_id,
        "author": {"login": login},
        "body": body,
        "createdAt": created_at,
    }


def _make_issue_comment(
    database_id=200, login="bob", body="issue comment",
    created_at="2026-01-01T00:00:00Z",
):
    return {
        "databaseId": database_id,
        "author": {"login": login},
        "body": body,
        "createdAt": created_at,
    }


def _make_commit(oid="abc123", message_headline="feat: something"):
    return {"commit": {"oid": oid, "messageHeadline": message_headline}}


def _make_pr_data(**overrides):
    defaults = {
        "viewer_login": "bot-user",
        "head_sha": "abc123def456",
        "head_ref": "feat/my-branch",
        "base_ref": "main",
        "reviews": [],
        "review_threads": [],
        "issue_comments": [],
        "commits": [],
    }
    defaults.update(overrides)
    return PRData(**defaults)


# ── PRData construction ──────────────────────────────────────────────────────

class TestPRDataConstruction:
    def test_basic_fields(self):
        pd = _make_pr_data()
        assert pd.viewer_login == "bot-user"
        assert pd.head_sha == "abc123def456"
        assert pd.head_ref == "feat/my-branch"
        assert pd.base_ref == "main"

    def test_empty_lists_by_default(self):
        pd = PRData(viewer_login="x", head_sha="a", head_ref="b", base_ref="c")
        assert pd.reviews == []
        assert pd.review_threads == []
        assert pd.issue_comments == []
        assert pd.commits == []


# ── pending_review_id ─────────────────────────────────────────────────────────

class TestPendingReviewId:
    def test_no_reviews(self):
        assert _make_pr_data().pending_review_id is None

    def test_no_pending(self):
        pd = _make_pr_data(reviews=[_make_review(state="APPROVED")])
        assert pd.pending_review_id is None

    def test_pending_found(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=42, state="PENDING"),
            _make_review(database_id=99, state="APPROVED"),
        ])
        assert pd.pending_review_id == 42

    def test_pending_zero_id_returns_none(self):
        pd = _make_pr_data(reviews=[
            {"databaseId": 0, "state": "PENDING", "author": {"login": "x"}},
        ])
        assert pd.pending_review_id is None


# ── bot_reviews_visible ──────────────────────────────────────────────────────

class TestBotReviewsVisible:
    def test_empty(self):
        assert _make_pr_data().bot_reviews_visible("bot") == []

    def test_filters_by_login(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="bot", state="APPROVED"),
            _make_review(database_id=2, login="human", state="APPROVED"),
        ])
        result = pd.bot_reviews_visible("bot")
        assert len(result) == 1
        assert result[0]["id"] == 1

    def test_case_insensitive_login(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="Bot-User", state="APPROVED"),
        ])
        assert len(pd.bot_reviews_visible("bot-user")) == 1

    def test_excludes_pending_dismissed(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="bot", state="PENDING"),
            _make_review(database_id=2, login="bot", state="DISMISSED"),
            _make_review(database_id=3, login="bot", state="APPROVED"),
        ])
        result = pd.bot_reviews_visible("bot")
        assert len(result) == 1
        assert result[0]["id"] == 3

    def test_excludes_minimized(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="bot", state="APPROVED", minimized_reason="outdated"),
        ])
        assert pd.bot_reviews_visible("bot") == []

    def test_null_author(self):
        pd = _make_pr_data(reviews=[
            {"databaseId": 1, "state": "APPROVED", "author": None, "body": "x"},
        ])
        assert pd.bot_reviews_visible("bot") == []


# ── bot_inline_comments ──────────────────────────────────────────────────────

class TestBotInlineComments:
    def test_empty(self):
        assert _make_pr_data().bot_inline_comments("bot") == []

    def test_flattens_threads(self):
        pd = _make_pr_data(review_threads=[
            _make_thread(path="a.py", comments=[
                _make_thread_comment(login="bot", body="fix this"),
                _make_thread_comment(login="human", body="why?"),
            ]),
            _make_thread(path="b.py", comments=[
                _make_thread_comment(login="bot", body="also this"),
            ]),
        ])
        result = pd.bot_inline_comments("bot")
        assert len(result) == 2
        assert result[0] == {"path": "a.py", "body": "fix this"}
        assert result[1] == {"path": "b.py", "body": "also this"}

    def test_case_insensitive(self):
        pd = _make_pr_data(review_threads=[
            _make_thread(comments=[
                _make_thread_comment(login="Bot-User", body="x"),
            ]),
        ])
        assert len(pd.bot_inline_comments("bot-user")) == 1


# ── bot_review_bodies ────────────────────────────────────────────────────────

class TestBotReviewBodies:
    def test_empty(self):
        assert _make_pr_data().bot_review_bodies("bot") == []

    def test_returns_non_empty_bodies(self):
        pd = _make_pr_data(reviews=[
            _make_review(login="bot", body="review text"),
            _make_review(login="bot", body=""),
            _make_review(login="human", body="other review"),
        ])
        result = pd.bot_review_bodies("bot")
        assert result == ["review text"]


# ── reviewer_verdicts ────────────────────────────────────────────────────────

class TestReviewerVerdicts:
    def test_empty(self):
        assert _make_pr_data().reviewer_verdicts() == []

    def test_latest_per_user(self):
        pd = _make_pr_data(reviews=[
            _make_review(login="alice", state="CHANGES_REQUESTED", submitted_at="2026-01-01T00:00:00Z"),
            _make_review(login="alice", state="APPROVED", submitted_at="2026-01-02T00:00:00Z"),
            _make_review(login="bob", state="COMMENTED", submitted_at="2026-01-01T00:00:00Z"),
        ])
        result = sorted(pd.reviewer_verdicts(), key=lambda v: v["user"])
        assert len(result) == 2
        assert result[0] == {"user": "alice", "state": "APPROVED", "submitted_at": "2026-01-02T00:00:00Z"}
        assert result[1] == {"user": "bob", "state": "COMMENTED", "submitted_at": "2026-01-01T00:00:00Z"}

    def test_excludes_pending(self):
        pd = _make_pr_data(reviews=[
            _make_review(login="alice", state="PENDING"),
        ])
        assert pd.reviewer_verdicts() == []

    def test_skips_own_empty_commented_reply_wrappers(self):
        pd = _make_pr_data(reviews=[
            _make_review(login="Me", state="COMMENTED", body=""),
            _make_review(login="bob", state="COMMENTED", body=""),
        ])
        assert [v["user"] for v in pd.reviewer_verdicts("me")] == ["bob"]

    def test_keeps_own_review_with_body_or_verdict(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="me", state="COMMENTED", body="note",
                         submitted_at="2026-01-01T00:00:00Z"),
            _make_review(database_id=2, login="me", state="APPROVED", body="",
                         submitted_at="2026-01-02T00:00:00Z"),
        ])
        assert [v["state"] for v in pd.reviewer_verdicts("me")] == ["APPROVED"]
        only_note = _make_pr_data(reviews=[
            _make_review(login="me", state="COMMENTED", body="note"),
        ])
        assert [v["state"] for v in only_note.reviewer_verdicts("me")] == ["COMMENTED"]


# ── non_self_issue_comments ──────────────────────────────────────────────────

class TestNonSelfIssueComments:
    def test_empty(self):
        assert _make_pr_data().non_self_issue_comments("me") == []

    def test_excludes_self(self):
        pd = _make_pr_data(issue_comments=[
            _make_issue_comment(database_id=1, login="me", body="my comment"),
            _make_issue_comment(database_id=2, login="reviewer", body="their comment"),
        ])
        result = pd.non_self_issue_comments("me")
        assert len(result) == 1
        assert result[0]["user"] == "reviewer"
        assert result[0]["id"] == 2

    def test_case_insensitive(self):
        pd = _make_pr_data(issue_comments=[
            _make_issue_comment(login="MyUser"),
        ])
        assert pd.non_self_issue_comments("myuser") == []

    def test_null_author(self):
        pd = _make_pr_data(issue_comments=[
            {"databaseId": 1, "author": None, "body": "ghost", "createdAt": "2026-01-01T00:00:00Z"},
        ])
        result = pd.non_self_issue_comments("me")
        assert len(result) == 1
        assert result[0]["user"] == ""


# ── review_body_comments ────────────────────────────────────────────────────

class TestReviewBodyComments:
    def test_empty(self):
        assert _make_pr_data().review_body_comments("me") == []

    def test_returns_non_self_reviews_with_body(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="reviewer", state="COMMENTED",
                         body="This PR overlaps with #2284"),
            _make_review(database_id=2, login="me", state="COMMENTED",
                         body="My own review"),
        ])
        result = pd.review_body_comments("me")
        assert len(result) == 1
        assert result[0]["id"] == 1
        assert result[0]["user"] == "reviewer"
        assert result[0]["body"] == "This PR overlaps with #2284"
        assert result[0]["state"] == "COMMENTED"

    def test_excludes_empty_body(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="reviewer", state="APPROVED", body=""),
            _make_review(database_id=2, login="reviewer", state="APPROVED", body="   "),
        ])
        assert pd.review_body_comments("me") == []

    def test_excludes_pending(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="reviewer", state="PENDING",
                         body="draft review"),
        ])
        assert pd.review_body_comments("me") == []

    def test_excludes_dismissed(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="reviewer", state="DISMISSED",
                         body="stale review"),
        ])
        assert pd.review_body_comments("me") == []

    def test_includes_bot_review_body_by_default(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="maximus-reviewer", state="COMMENTED",
                         body="## Review summary", typename="Bot"),
        ])
        result = pd.review_body_comments("me")
        assert [c["user"] for c in result] == ["maximus-reviewer"]
        assert pd.review_body_comments("me", include_review_bots=False) == []

    def test_excludes_minimized(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="reviewer", state="COMMENTED",
                         body="outdated", minimized_reason="outdated"),
        ])
        assert pd.review_body_comments("me") == []

    def test_case_insensitive_self_filter(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="MyUser", state="COMMENTED",
                         body="review text"),
        ])
        assert pd.review_body_comments("myuser") == []

    def test_null_author(self):
        pd = _make_pr_data(reviews=[
            {"databaseId": 1, "state": "COMMENTED", "body": "ghost review",
             "author": None, "submittedAt": "2026-01-01T00:00:00Z"},
        ])
        result = pd.review_body_comments("me")
        assert len(result) == 1
        assert result[0]["user"] == ""

    def test_includes_all_non_pending_states(self):
        pd = _make_pr_data(reviews=[
            _make_review(database_id=1, login="r", state="COMMENTED", body="a"),
            _make_review(database_id=2, login="r", state="APPROVED", body="b"),
            _make_review(database_id=3, login="r", state="CHANGES_REQUESTED", body="c"),
        ])
        result = pd.review_body_comments("me")
        assert len(result) == 3


# ── fetch_pr_data ────────────────────────────────────────────────────────────

class TestFetchPrData:
    def _graphql_response(self, **pr_overrides):
        pr = {
            "headRefOid": "sha123",
            "headRefName": "feat/test",
            "baseRefName": "main",
            "reviews": {"nodes": []},
            "reviewThreads": {"totalCount": 0, "nodes": []},
            "comments": {"nodes": []},
            "commits": {"nodes": []},
        }
        pr.update(pr_overrides)
        return json.dumps({
            "data": {
                "viewer": {"login": "bot-user"},
                "repository": {"pullRequest": pr},
            },
        })

    @patch("gh.client.graphql")
    def test_a_truncated_review_list_is_reported(self, mock_gql, capsys):
        """#1365: `reviews(last: N)` silently dropped the oldest reviews.

        Dedup matches against this list, so a bot review that fell off reads as
        a finding never posted and gets posted again.
        """
        mock_gql.return_value = CmdResult(0, self._graphql_response(
            reviews={"totalCount": GQL_REVIEWS_LIMIT + 7, "nodes": []},
        ))
        fetch_pr_data("owner/repo", "1")

        said = capsys.readouterr().err
        assert "reviews" in said
        assert "dedup can repost" in said

    @patch("gh.client.graphql")
    def test_a_truncated_commit_list_is_reported(self, mock_gql, capsys):
        mock_gql.return_value = CmdResult(0, self._graphql_response(
            commits={"totalCount": GQL_COMMITS_LIMIT + 3, "nodes": []},
        ))
        fetch_pr_data("owner/repo", "1")

        assert "drift count is a floor" in capsys.readouterr().err

    @patch("gh.client.graphql")
    def test_an_untruncated_connection_says_nothing(self, mock_gql, capsys):
        """The control: the warnings must not fire on an ordinary PR."""
        mock_gql.return_value = CmdResult(0, self._graphql_response(
            reviews={"totalCount": 2, "nodes": [{}, {}]},
            commits={"totalCount": 1, "nodes": [{}]},
        ))
        fetch_pr_data("owner/repo", "1")

        said = capsys.readouterr().err
        assert "only the newest" not in said

    @patch("gh.client.graphql")
    def test_basic_parse(self, mock_gql):
        mock_gql.return_value = CmdResult(0, self._graphql_response())
        pd = fetch_pr_data("owner/repo", "42")
        assert pd.viewer_login == "bot-user"
        assert pd.head_sha == "sha123"
        assert pd.head_ref == "feat/test"
        assert pd.base_ref == "main"
        mock_gql.assert_called_once()
        assert mock_gql.call_args.kwargs["variables"] == {
            "owner": "owner", "name": "repo", "pr": 42,
        }

    @patch("gh.client.graphql")
    def test_reviews_parsed(self, mock_gql):
        review = _make_review(database_id=10, login="alice", state="APPROVED")
        mock_gql.return_value = CmdResult(0, self._graphql_response(
            reviews={"nodes": [review]},
        ))
        pd = fetch_pr_data("owner/repo", "1")
        assert len(pd.reviews) == 1
        assert pd.reviews[0]["databaseId"] == 10

    @patch("gh.client.graphql")
    def test_threads_parsed(self, mock_gql):
        comment = _make_thread_comment(login="bot", body="fix this")
        thread = _make_thread(thread_id="PRT_1", path="a.py", comments=[comment])
        mock_gql.return_value = CmdResult(0, self._graphql_response(
            reviewThreads={"totalCount": 1, "nodes": [thread]},
        ))
        pd = fetch_pr_data("owner/repo", "1")
        assert len(pd.review_threads) == 1
        assert pd.review_threads[0]["path"] == "a.py"

    @patch("gh.client.graphql")
    def test_truncated_reviews_are_warned_about(self, mock_gql, capsys):
        """A short page of reviews is indistinguishable from a whole one.

        `reviews` is paged with `last:`, so the ones lost are the oldest — and
        an older bot review falling off is read by dedup as a finding never
        posted, which it then posts again. The warning is what makes that
        duplicate explicable.
        """
        review = _make_review(database_id=10, login="alice")
        mock_gql.return_value = CmdResult(0, self._graphql_response(
            reviews={"totalCount": 137, "nodes": [review]},
        ))
        fetch_pr_data("owner/repo", "1")
        err = capsys.readouterr().err
        assert "137" in err
        assert "reviews" in err

    @patch("gh.client.graphql")
    def test_complete_reviews_are_not_warned_about(self, mock_gql, capsys):
        """The warning must fire on truncation, not on every read."""
        review = _make_review(database_id=10, login="alice")
        mock_gql.return_value = CmdResult(0, self._graphql_response(
            reviews={"totalCount": 1, "nodes": [review]},
        ))
        fetch_pr_data("owner/repo", "1")
        assert "reviews" not in capsys.readouterr().err

    @patch("gh.client.graphql")
    def test_truncated_commits_are_warned_about(self, mock_gql, capsys):
        """The headlines feed the review prompt."""
        mock_gql.return_value = CmdResult(0, self._graphql_response(
            commits={"totalCount": 212, "nodes": [
                {"commit": {"oid": "deadbeef", "messageHeadline": "feat: x"}},
            ]},
        ))
        fetch_pr_data("owner/repo", "1")
        err = capsys.readouterr().err
        assert "212" in err
        assert "commits" in err

    @patch("gh.client.graphql")
    def test_graphql_failure_exits(self, mock_gql):
        mock_gql.return_value = _GQL_FAILED
        with pytest.raises(SystemExit):
            fetch_pr_data("owner/repo", "1")

    @patch("gh.client.graphql")
    def test_invalid_json_exits(self, mock_gql):
        mock_gql.return_value = CmdResult(0, "not json")
        with pytest.raises(SystemExit):
            fetch_pr_data("owner/repo", "1")

    @patch("gh.client.graphql")
    def test_a_thread_over_the_comment_limit_is_refetched_in_full(self, mock_gql):
        """The page size serves the p90 thread; the deep one earns a second call.

        This used to warn and hand the truncated thread on, which reaches dedup
        as a comment never posted and gets posted a second time.
        """
        thread = _make_thread(thread_id="PRT_1", path="big.py")
        thread["comments"]["totalCount"] = GQL_THREAD_COMMENTS_LIMIT + 2
        thread["comments"]["pageInfo"] = {"hasNextPage": True, "endCursor": "cc1"}
        extra = [
            {"id": "c98", "databaseId": 98, "author": {"login": "kgn"},
             "body": "later", "createdAt": "2026-01-01T00:00:00Z"},
            {"id": "c99", "databaseId": 99, "author": {"login": "kgn"},
             "body": "latest", "createdAt": "2026-01-02T00:00:00Z"},
        ]
        mock_gql.side_effect = [
            CmdResult(0, self._graphql_response(
                reviewThreads=_review_threads_node([thread]),
            )),
            CmdResult(0, json.dumps({"data": {"node": {"comments": {
                "totalCount": GQL_THREAD_COMMENTS_LIMIT + 2,
                "pageInfo": {"hasNextPage": False, "endCursor": None},
                "nodes": extra,
            }}}})),
        ]
        pd = fetch_pr_data("owner/repo", "1")
        got = pd.review_threads[0]["comments"]["nodes"]
        assert [c["databaseId"] for c in got][-2:] == [98, 99]
        assert pd.threads_complete

    @patch("gh.client.graphql")
    def test_a_failed_comment_refetch_marks_the_set_incomplete(self, mock_gql, capsys):
        """A refetch that fails must not read as a thread that was always short."""
        thread = _make_thread(thread_id="PRT_1", path="big.py")
        thread["comments"]["totalCount"] = GQL_THREAD_COMMENTS_LIMIT + 1
        thread["comments"]["pageInfo"] = {"hasNextPage": True, "endCursor": "cc1"}
        mock_gql.side_effect = [
            CmdResult(0, self._graphql_response(
                reviewThreads=_review_threads_node([thread]),
            )),
            _GQL_FAILED,
        ]
        pd = fetch_pr_data("owner/repo", "1")
        assert pd.threads_complete is False
        assert "big.py" in capsys.readouterr().err

    @patch("gh.client.graphql")
    def test_threads_beyond_the_first_page_are_fetched(self, mock_gql):
        page1 = _make_thread(thread_id="PRT_1", path="a.py")
        page2 = _make_thread(thread_id="PRT_2", path="b.py")
        mock_gql.side_effect = [
            CmdResult(0, self._graphql_response(
                reviewThreads=_review_threads_node([page1], has_next=True, cursor="cur1"),
            )),
            CmdResult(0, self._graphql_response(reviewThreads=_review_threads_node([page2]))),
        ]
        pd = fetch_pr_data("owner/repo", "1")
        assert [t["id"] for t in pd.review_threads] == ["PRT_1", "PRT_2"]
        assert mock_gql.call_args_list[1].kwargs["variables"]["endCursor"] == "cur1"


def test_is_bot_author_reads_typename_suffix_and_configured_logins():
    assert is_bot_author({"login": "codecov", "__typename": "Bot"})
    assert is_bot_author({"login": "codecov", "is_bot": True})
    assert is_bot_author({"login": "codecov", "type": "Bot"})
    assert is_bot_author({"login": "dependabot[bot]"})
    assert is_bot_author({"login": "linear", "__typename": "User"})
    assert is_bot_author({"login": "renovate", "__typename": "User"},
                         extra_logins=("Renovate",))
    assert not is_bot_author({"login": "alice", "__typename": "User"})
    assert not is_bot_author({"login": "renovate", "__typename": "User"})


def test_pr_data_comment_helpers_default_to_configured_bot_logins():
    pd = _make_pr_data(
        reviews=[
            _make_review(database_id=2, login="alice", state="COMMENTED",
                         body="looks good", typename="User"),
        ],
        issue_comments=[
            _make_issue_comment(database_id=10, login="renovate", body="bump"),
            _make_issue_comment(database_id=11, login="alice", body="hi"),
        ],
    )
    with patch("gh.pr_data.configured_bot_logins", return_value=frozenset({"renovate"})):
        issues = pd.non_self_issue_comments("me")
    assert [c["user"] for c in issues] == ["alice"]
    with patch("gh.pr_data.configured_bot_logins", return_value=frozenset({"renovate"})):
        issues = pd.non_self_issue_comments("me", extra_logins=())
    assert [c["user"] for c in issues] == ["renovate", "alice"]
    pd_with_bot_review = _make_pr_data(
        reviews=[
            _make_review(database_id=1, login="renovate", state="COMMENTED",
                         body="please bump", typename="User"),
            _make_review(database_id=2, login="alice", state="COMMENTED",
                         body="looks good", typename="User"),
        ],
    )
    with patch("gh.pr_data.configured_bot_logins", return_value=frozenset({"renovate"})):
        bodies = pd_with_bot_review.review_body_comments("me", include_review_bots=False)
    assert [c["user"] for c in bodies] == ["alice"]
    with patch("gh.pr_data.configured_bot_logins", return_value=frozenset({"renovate"})):
        bodies = pd_with_bot_review.review_body_comments(
            "me", extra_logins=(), include_review_bots=False)
    assert [c["user"] for c in bodies] == ["renovate", "alice"]
