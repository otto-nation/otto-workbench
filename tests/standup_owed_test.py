"""Standup gatherer owed-comment search — GitHub calls are faked."""

import json
from datetime import datetime, timezone

import pytest

import gh.client
from cli.standup import gather, main
from core.proc import CmdResult

_NOW = datetime(2026, 11, 23, tzinfo=timezone.utc)


def _open_green_json_out(*args, **_kw):
    if args[:2] == ("search", "prs") and "--merged" in args:
        return []
    if args[:2] == ("search", "prs"):
        return [{"number": 1, "repository": {"nameWithOwner": "acme/r"}}]
    if args[:2] == ("pr", "list"):
        return [{
            "number": 1,
            "title": "open one",
            "url": "https://github.com/acme/r/pull/1",
            "isDraft": False,
            "mergeable": "MERGEABLE",
            "reviewDecision": "REVIEW_REQUIRED",
            "additions": 8,
            "deletions": 1,
        }]
    if args[:2] == ("pr", "view"):
        return {"statusCheckRollup": [{"name": "Unit", "conclusion": "SUCCESS"}]}
    return []


def _gql_search(nodes, *, has_next=False, cursor=None, viewer="me"):
    payload = {"data": {
        "viewer": {"login": viewer},
        "search": {
            "pageInfo": {"hasNextPage": has_next, "endCursor": cursor},
            "nodes": list(nodes),
        },
    }}
    return CmdResult(stdout=json.dumps(payload))


@pytest.fixture(autouse=True)
def _empty_owed_search(monkeypatch):
    monkeypatch.setattr(gh.client, "graphql", lambda *a, **k: _gql_search([]))


def _thread_node(number=1, repo="acme/r", **overlay):
    node = {
        "number": number,
        "repository": {"nameWithOwner": repo},
        "headRefOid": "h",
        "headRefName": "b",
        "baseRefName": "main",
        "reviewThreads": {"nodes": [{"id": "T1", "isResolved": False}]},
        "reviews": {"nodes": []},
        "comments": {"nodes": []},
    }
    node.update(overlay)
    return node


def test_gather_bot_only_thread_is_comments_needing_address(monkeypatch):
    monkeypatch.setattr(gh.client, "json_out", _open_green_json_out)
    monkeypatch.setattr(
        gh.client, "graphql",
        lambda *a, **k: _gql_search([_thread_node(
            reviewThreads={"nodes": [{
                "id": "T1", "isResolved": False,
                "comments": {"nodes": [
                    {"author": {"login": "codecov", "__typename": "Bot"},
                     "createdAt": "2026-01-01T00:00:00Z"},
                ]},
            }]},
        )]),
    )
    payload = gather("acme", "ada", 7, now=_NOW)
    rows = payload["buckets"]["comments_needing_address"]
    assert [r["number"] for r in rows] == [1]
    assert rows[0]["owed"] == "1 unresolved thread"
    assert payload["buckets"]["ready_for_review"] == []


def test_gather_configured_user_bot_thread_is_comments_needing_address(
    monkeypatch,
):
    monkeypatch.setattr(
        "gh.pr_data.configured_bot_logins", lambda: frozenset({"renovate"}),
    )
    monkeypatch.setattr(gh.client, "json_out", _open_green_json_out)
    monkeypatch.setattr(
        gh.client, "graphql",
        lambda *a, **k: _gql_search([_thread_node(
            reviewThreads={"nodes": [{
                "id": "T1", "isResolved": False,
                "comments": {"nodes": [
                    {"author": {"login": "renovate", "__typename": "User"},
                     "createdAt": "2026-01-01T00:00:00Z"},
                ]},
            }]},
        )]),
    )
    payload = gather("acme", "ada", 7, now=_NOW)
    rows = payload["buckets"]["comments_needing_address"]
    assert [r["number"] for r in rows] == [1]


def test_gather_mixed_human_and_bot_thread_is_comments_needing_address(
    monkeypatch,
):
    monkeypatch.setattr(gh.client, "json_out", _open_green_json_out)
    monkeypatch.setattr(
        gh.client, "graphql",
        lambda *a, **k: _gql_search([_thread_node(
            reviewThreads={"nodes": [{
                "id": "T1", "isResolved": False,
                "comments": {"nodes": [
                    {"author": {"login": "alice", "__typename": "User"},
                     "createdAt": "2026-01-01T00:00:00Z"},
                    {"author": {"login": "codecov", "__typename": "Bot"},
                     "createdAt": "2026-01-02T00:00:00Z"},
                ]},
            }]},
        )]),
    )
    payload = gather("acme", "ada", 7, now=_NOW)
    rows = payload["buckets"]["comments_needing_address"]
    assert [r["number"] for r in rows] == [1]
    assert rows[0]["owed"] == "1 unresolved thread"


def test_gather_unresolved_thread_is_comments_needing_address(monkeypatch):
    monkeypatch.setattr(gh.client, "json_out", _open_green_json_out)
    monkeypatch.setattr(
        gh.client, "graphql",
        lambda *a, **k: _gql_search([_thread_node()]),
    )
    payload = gather("acme", "ada", 7, now=_NOW)
    rows = payload["buckets"]["comments_needing_address"]
    assert [r["number"] for r in rows] == [1]
    assert rows[0]["owed"] == "1 unresolved thread"
    assert payload["buckets"]["ready_for_review"] == []


def test_gather_draft_with_unresolved_thread_is_still_draft_with_comments(monkeypatch):
    calls = []

    def json_out(*args, **kw):
        calls.append(args[:2])
        out = _open_green_json_out(*args, **kw)
        if args[:2] == ("pr", "list"):
            out[0]["isDraft"] = True
        return out

    monkeypatch.setattr(gh.client, "json_out", json_out)
    monkeypatch.setattr(
        gh.client, "graphql",
        lambda *a, **k: _gql_search([_thread_node()]),
    )
    payload = gather("acme", "ada", 7, now=_NOW)
    rows = payload["buckets"]["still_draft_with_comments"]
    assert [r["number"] for r in rows] == [1]
    assert rows[0]["owed"] == "1 unresolved thread"
    assert payload["buckets"]["still_draft"] == []
    assert payload["buckets"]["comments_needing_address"] == []
    assert ("pr", "view") not in calls


def test_gather_approved_with_owed_is_approved_with_comments(monkeypatch):
    def fake_json_out(*args, **_kw):
        listed = _open_green_json_out(*args, **_kw)
        if args[:2] == ("pr", "list") and listed:
            listed[0]["reviewDecision"] = "APPROVED"
        return listed

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    monkeypatch.setattr(
        gh.client, "graphql",
        lambda *a, **k: _gql_search([_thread_node()]),
    )
    payload = gather("acme", "ada", 7, now=_NOW)
    assert [r["number"] for r in payload["buckets"]["approved_with_comments"]] == [1]
    assert payload["buckets"]["comments_needing_address"] == []
    assert payload["buckets"]["approved_not_merged"] == []


def test_gather_owed_wins_over_conflicts(monkeypatch):
    def fake_json_out(*args, **_kw):
        if args[:2] == ("search", "prs") and "--merged" in args:
            return []
        if args[:2] == ("search", "prs"):
            return [{"number": 1, "repository": {"nameWithOwner": "acme/r"}}]
        if args[:2] == ("pr", "list"):
            return [{
                "number": 1,
                "title": "conflict",
                "url": "https://github.com/acme/r/pull/1",
                "isDraft": False,
                "mergeable": "CONFLICTING",
                "reviewDecision": "REVIEW_REQUIRED",
                "additions": 1,
                "deletions": 0,
            }]
        if args[:2] == ("pr", "view"):
            return {"statusCheckRollup": [{"name": "Unit", "conclusion": "SUCCESS"}]}
        raise AssertionError(f"unexpected call {args}")

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    monkeypatch.setattr(
        gh.client, "graphql",
        lambda *a, **k: _gql_search([_thread_node()]),
    )
    payload = gather("acme", "ada", 7, now=_NOW)
    rows = payload["buckets"]["comments_needing_address"]
    assert [r["number"] for r in rows] == [1]
    assert rows[0]["owed"] == "1 unresolved thread"
    assert rows[0]["blockers"] == "conflicts"
    assert payload["buckets"]["conflicts"] == []


def test_gather_owed_search_uses_org_and_comments_fields(monkeypatch):
    import pr.owed_feedback
    seen = []

    def fake_graphql(query, **kwargs):
        seen.append((query, kwargs.get("variables") or {}))
        return _gql_search([])

    monkeypatch.setattr(gh.client, "json_out", _open_green_json_out)
    monkeypatch.setattr(gh.client, "graphql", fake_graphql)
    gather("acme", "ada", 7, now=_NOW)
    assert seen, "owed search was not issued"
    query, variables = seen[0]
    assert pr.owed_feedback.COMMENTS_NODE_FIELDS in query
    assert "org:acme" in variables["q"]
    assert "author:@me" in variables["q"]


def test_main_fails_when_owed_search_fails(monkeypatch, capsys):
    monkeypatch.setattr("cli.standup.resolve_org", lambda *_a, **_k: "acme")
    monkeypatch.setattr("cli.standup.resolve_author", lambda: "ada")
    monkeypatch.setattr(gh.client, "json_out", _open_green_json_out)
    monkeypatch.setattr(
        gh.client, "graphql",
        lambda *a, **k: CmdResult(returncode=1, stderr="boom"),
    )
    assert main([]) == 2
    assert "owed" in capsys.readouterr().err.lower()


def test_main_fails_when_owed_search_payload_has_errors(monkeypatch, capsys):
    monkeypatch.setattr("cli.standup.resolve_org", lambda *_a, **_k: "acme")
    monkeypatch.setattr("cli.standup.resolve_author", lambda: "ada")
    monkeypatch.setattr(gh.client, "json_out", _open_green_json_out)
    payload = json.dumps({
        "data": {"viewer": None, "search": None},
        "errors": [{"message": "partial search failed"}],
    })
    monkeypatch.setattr(
        gh.client, "graphql",
        lambda *a, **k: CmdResult(stdout=payload),
    )
    assert main([]) == 2
    assert "partial search failed" in capsys.readouterr().err


def test_gather_owed_search_pages_until_done(monkeypatch):
    calls = []

    def fake_graphql(query, **kwargs):
        variables = kwargs.get("variables") or {}
        calls.append(variables.get("after"))
        if variables.get("after") is None:
            return _gql_search(
                [_thread_node(number=1)], has_next=True, cursor="c1",
            )
        return _gql_search([_thread_node(number=2)])

    def fake_json_out(*args, **_kw):
        if args[:2] == ("search", "prs") and "--merged" in args:
            return []
        if args[:2] == ("search", "prs"):
            return [
                {"number": 1, "repository": {"nameWithOwner": "acme/r"}},
                {"number": 2, "repository": {"nameWithOwner": "acme/r"}},
            ]
        if args[:2] == ("pr", "list"):
            return [
                {
                    "number": n,
                    "title": f"open {n}",
                    "url": f"https://github.com/acme/r/pull/{n}",
                    "isDraft": False,
                    "mergeable": "MERGEABLE",
                    "reviewDecision": "REVIEW_REQUIRED",
                    "additions": 1,
                    "deletions": 0,
                }
                for n in (1, 2)
            ]
        if args[:2] == ("pr", "view"):
            return {"statusCheckRollup": [{"name": "Unit", "conclusion": "SUCCESS"}]}
        return []

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    monkeypatch.setattr(gh.client, "graphql", fake_graphql)
    payload = gather("acme", "ada", 7, now=_NOW)
    assert calls == [None, "c1"]
    assert [r["number"] for r in payload["buckets"]["comments_needing_address"]] == [1, 2]


def test_gather_graphql_bot_login_is_not_human_review(monkeypatch):
    def fake_json_out(*args, **_kw):
        listed = _open_green_json_out(*args, **_kw)
        if args[:2] == ("pr", "list") and listed:
            listed[0]["comments"] = [{"author": {"login": "codecov"}}]
        return listed

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    monkeypatch.setattr(
        gh.client, "graphql",
        lambda *a, **k: _gql_search([_thread_node(
            reviewThreads={"nodes": []},
            comments={"nodes": [{
                "author": {"login": "codecov", "__typename": "Bot"},
            }]},
        )]),
    )
    payload = gather("acme", "ada", 7, now=_NOW)
    rows = payload["buckets"]["ready_for_review"]
    assert [r["number"] for r in rows] == [1]
    assert rows[0]["commented_by"] == ""
    assert payload["buckets"]["ready_for_re_review"] == []


def test_gather_owed_search_stops_on_stuck_cursor(monkeypatch):
    calls = []

    def fake_graphql(query, **kwargs):
        variables = kwargs.get("variables") or {}
        calls.append(variables.get("after"))
        return _gql_search(
            [_thread_node()], has_next=True, cursor="c1",
        )

    monkeypatch.setattr(gh.client, "json_out", _open_green_json_out)
    monkeypatch.setattr(gh.client, "graphql", fake_graphql)
    payload = gather("acme", "ada", 7, now=_NOW)
    assert calls == [None, "c1"]
    assert [r["number"] for r in payload["buckets"]["comments_needing_address"]] == [1]


def _review_node(**overlay):
    review = {
        "databaseId": 11, "state": "COMMENTED", "body": "please rename x",
        "lastEditedAt": None, "author": {"login": "rev", "__typename": "User"},
    }
    review.update(overlay)
    return _thread_node(
        reviewThreads={"nodes": []}, reviews={"nodes": [review]},
        comments={"nodes": [{
            "databaseId": 21, "lastEditedAt": None,
            "author": {"login": "rev", "__typename": "User"},
        }]},
    )


def _save_seen(*, reviews, comments, repo="acme/r", branch="b"):
    import pr.state
    import pr.target
    state = pr.state.new_state(repo, branch, 1, "h", "/wt")
    state.comments.seen_review_body_comments = reviews
    state.comments.seen_issue_comments = comments
    key = pr.target.repo_key_for_slug(repo)
    pr.state.save_state(pr.target.target_dir(key, branch), state)


def _owed_rows(monkeypatch, node):
    monkeypatch.setattr(gh.client, "json_out", _open_green_json_out)
    monkeypatch.setattr(gh.client, "graphql", lambda *a, **k: _gql_search([node]))
    payload = gather("acme", "ada", 7, now=_NOW)
    return payload["buckets"]["comments_needing_address"]


def test_gather_without_local_state_reports_review_body_and_comment(monkeypatch):
    rows = _owed_rows(monkeypatch, _review_node())
    assert [r["owed"] for r in rows] == [
        "1 unanswered review body, 1 unanswered PR comment"]


def test_gather_local_seen_record_silences_answered_feedback(monkeypatch):
    _save_seen(reviews={11: ""}, comments={21: ""})
    assert _owed_rows(monkeypatch, _review_node()) == []


def test_gather_edit_after_seen_stamp_is_owed_again(monkeypatch):
    _save_seen(reviews={11: "2026-11-01T00:00:00Z"}, comments={21: ""})
    node = _review_node(lastEditedAt="2026-11-02T00:00:00Z")
    rows = _owed_rows(monkeypatch, node)
    assert [r["owed"] for r in rows] == ["1 unanswered review body"]


def test_gather_state_is_read_for_the_prs_own_branch(monkeypatch):
    _save_seen(reviews={11: ""}, comments={21: ""}, branch="other")
    rows = _owed_rows(monkeypatch, _review_node())
    assert [r["owed"] for r in rows] == [
        "1 unanswered review body, 1 unanswered PR comment"]


def test_gather_held_summary_keeps_seen_review_body_owed(monkeypatch):
    import pr.state
    import pr.target
    from pr.comments_fix import FixSummary
    from pr.fix import FixOutcome, FixRecord, ItemOutcome
    state = pr.state.new_state("acme/r", "b", 1, "h", "/wt")
    state.comments.seen_review_body_comments = {11: ""}
    state.comments.seen_issue_comments = {21: ""}
    state.fix = FixSummary(
        fix=FixRecord(items=[ItemOutcome(id="rb-11-0", outcome=FixOutcome.FIXED)]),
        summary_deferred=True,
    )
    key = pr.target.repo_key_for_slug("acme/r")
    pr.state.save_state(pr.target.target_dir(key, "b"), state)
    rows = _owed_rows(monkeypatch, _review_node())
    assert [r["owed"] for r in rows] == ["1 unanswered review body"]
