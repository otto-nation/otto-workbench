"""Standup gatherer — GitHub calls are faked."""

import json
from datetime import datetime, timezone

import pytest

import gh.client
from cli.standup import gather, main, resolve_org
from core.proc import CmdResult

_NOW = datetime(2026, 11, 23, tzinfo=timezone.utc)


def _json_fields(args: tuple) -> str:
    if "--json" not in args:
        return ""
    return args[args.index("--json") + 1]


def test_resolve_org_prefers_flag():
    assert resolve_org("/tmp", "acme") == "acme"


def test_resolve_org_from_cwd_repo(monkeypatch):
    monkeypatch.setattr(
        gh.client, "json_out",
        lambda *a, **kw: {"owner": {"login": "acme"}},
    )
    assert resolve_org("/tmp/repo", None) == "acme"


def test_gather_buckets_open_and_recent_merges(monkeypatch):
    def fake_json_out(*args, **_kw):
        if args[:2] == ("search", "prs") and "--merged" in args:
            return [
                {
                    "number": 10,
                    "title": "old",
                    "url": "https://github.com/acme/r/pull/10",
                    "closedAt": "2026-01-01T00:00:00Z",
                    "repository": {"nameWithOwner": "acme/r"},
                },
                {
                    "number": 11,
                    "title": "fresh",
                    "url": "https://github.com/acme/r/pull/11",
                    "closedAt": "2026-11-20T12:00:00Z",
                    "repository": {"nameWithOwner": "acme/r"},
                },
            ]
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

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    payload = gather(
        "acme", "ada", 7,
        now=datetime(2026, 11, 23, tzinfo=timezone.utc),
    )
    assert [r["number"] for r in payload["buckets"]["ready_for_review"]] == [1]
    landed = payload["buckets"]["landed"]
    assert [r["number"] for r in landed] == [11]
    assert landed[0]["additions"] is None
    assert landed[0]["deletions"] is None


def test_main_fails_when_org_missing(monkeypatch, capsys):
    monkeypatch.setattr("cli.standup.resolve_org", lambda *_a, **_k: None)
    assert main(["--cwd", "/tmp"]) == 2
    assert "pass --org" in capsys.readouterr().err


def test_main_uses_at_me_when_login_blank(monkeypatch):
    monkeypatch.setattr("cli.standup.resolve_org", lambda *_a, **_k: "acme")
    monkeypatch.setattr(gh.client, "login", lambda: "")
    captured: dict = {}

    def fake_gather(org, author, days):
        captured["author"] = author
        return {"org": org, "author": author, "days": days, "buckets": {}}

    monkeypatch.setattr("cli.standup.gather", fake_gather)
    monkeypatch.setattr("cli.standup.json.dump", lambda *_a, **_k: None)
    assert main([]) == 0
    assert captured["author"] == "@me"


def test_gather_pr_list_omits_status_check_rollup(monkeypatch):
    seen: list[tuple] = []

    def fake_json_out(*args, **_kw):
        seen.append(args)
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

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    gather("acme", "ada", 7, now=_NOW)
    list_calls = [a for a in seen if a[:2] == ("pr", "list")]
    assert list_calls
    for args in list_calls:
        assert "statusCheckRollup" not in _json_fields(args).split(",")


def test_gather_buckets_failing_ci_from_pr_view(monkeypatch):
    def fake_json_out(*args, **_kw):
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
            return {
                "statusCheckRollup": [{"name": "Lint", "conclusion": "FAILURE"}],
            }
        return []

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    payload = gather("acme", "ada", 7, now=_NOW)
    blocked = payload["buckets"]["ci_failures"]
    assert [r["number"] for r in blocked] == [1]
    assert blocked[0]["fail"] == ["Lint"]


def test_gather_treats_missing_rollup_as_pending(monkeypatch):
    def fake_json_out(*args, **_kw):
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
            return None
        return []

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    payload = gather("acme", "ada", 7, now=_NOW)
    rows = payload["buckets"]["ready_for_review"]
    assert [r["number"] for r in rows] == [1]
    assert rows[0]["pending"] is True
    assert payload["buckets"]["ci_failures"] == []


def test_main_fails_when_pr_list_fails(monkeypatch, capsys):
    def fake_json_out(*args, **_kw):
        if args[:2] == ("search", "prs"):
            return [{"number": 1, "repository": {"nameWithOwner": "acme/big"}}]
        if args[:2] == ("pr", "list"):
            return None
        return []

    monkeypatch.setattr("cli.standup.resolve_org", lambda *_a, **_k: "acme")
    monkeypatch.setattr("cli.standup.resolve_author", lambda: "ada")
    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    assert main([]) == 2
    assert "acme/big" in capsys.readouterr().err


def test_gather_merged_search_omits_additions(monkeypatch):
    seen: list[tuple] = []

    def fake_json_out(*args, **_kw):
        seen.append(args)
        if args[:2] == ("search", "prs") and "--merged" in args:
            return []
        if args[:2] == ("search", "prs"):
            return []
        return []

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    gather("acme", "ada", 7, now=_NOW)
    merged = [a for a in seen if a[:2] == ("search", "prs") and "--merged" in a]
    assert merged
    assert "additions" not in _json_fields(merged[0]).split(",")


def test_main_fails_when_open_search_fails(monkeypatch, capsys):
    def fake_json_out(*args, **_kw):
        if args[:2] == ("search", "prs"):
            return None
        return []

    monkeypatch.setattr("cli.standup.resolve_org", lambda *_a, **_k: "acme")
    monkeypatch.setattr("cli.standup.resolve_author", lambda: "ada")
    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    assert main([]) == 2
    assert "search open PRs in acme" in capsys.readouterr().err


def test_main_fails_when_merged_search_fails(monkeypatch, capsys):
    def fake_json_out(*args, **_kw):
        if args[:2] == ("search", "prs") and "--merged" in args:
            return None
        if args[:2] == ("search", "prs"):
            return []
        return []

    monkeypatch.setattr("cli.standup.resolve_org", lambda *_a, **_k: "acme")
    monkeypatch.setattr("cli.standup.resolve_author", lambda: "ada")
    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    assert main([]) == 2
    assert "search merged PRs in acme" in capsys.readouterr().err


def test_gather_skips_pr_view_for_drafts_but_fetches_conflicts(monkeypatch):
    seen: list[tuple] = []

    def fake_json_out(*args, **_kw):
        seen.append(args)
        if args[:2] == ("search", "prs") and "--merged" in args:
            return []
        if args[:2] == ("search", "prs"):
            return [
                {"number": n, "repository": {"nameWithOwner": "acme/r"}}
                for n in (1, 2)
            ]
        if args[:2] == ("pr", "list"):
            return [
                {
                    "number": 1,
                    "title": "draft",
                    "url": "https://github.com/acme/r/pull/1",
                    "isDraft": True,
                    "mergeable": "MERGEABLE",
                    "reviewDecision": "",
                    "additions": 1,
                    "deletions": 0,
                },
                {
                    "number": 2,
                    "title": "conflict",
                    "url": "https://github.com/acme/r/pull/2",
                    "isDraft": False,
                    "mergeable": "CONFLICTING",
                    "reviewDecision": "REVIEW_REQUIRED",
                    "additions": 1,
                    "deletions": 0,
                },
            ]
        if args[:2] == ("pr", "view"):
            return {"statusCheckRollup": [{"name": "Unit", "conclusion": "SUCCESS"}]}
        raise AssertionError(f"unexpected call {args}")

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    payload = gather("acme", "ada", 7, now=_NOW)
    views = [a for a in seen if a[:2] == ("pr", "view")]
    assert len(views) == 1
    assert "2" in views[0]
    assert [r["number"] for r in payload["buckets"]["still_draft"]] == [1]
    assert [r["number"] for r in payload["buckets"]["conflicts"]] == [2]
    assert payload["buckets"]["conflicts"][0]["blockers"] == "conflicts"


def test_gather_conflicts_and_failing_ci(monkeypatch):
    def fake_json_out(*args, **_kw):
        if args[:2] == ("search", "prs") and "--merged" in args:
            return []
        if args[:2] == ("search", "prs"):
            return [{"number": 3, "repository": {"nameWithOwner": "acme/r"}}]
        if args[:2] == ("pr", "list"):
            return [{
                "number": 3,
                "title": "both",
                "url": "https://github.com/acme/r/pull/3",
                "isDraft": False,
                "mergeable": "CONFLICTING",
                "reviewDecision": "REVIEW_REQUIRED",
                "additions": 1,
                "deletions": 0,
            }]
        if args[:2] == ("pr", "view"):
            return {
                "statusCheckRollup": [{"name": "Lint", "conclusion": "FAILURE"}],
            }
        raise AssertionError(f"unexpected call {args}")

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    payload = gather("acme", "ada", 7, now=_NOW)
    rows = payload["buckets"]["conflicts_and_ci_failures"]
    assert [r["number"] for r in rows] == [3]
    assert rows[0]["fail"] == ["Lint"]
    assert rows[0]["blockers"] == "conflicts, Lint"
    assert payload["buckets"]["conflicts"] == []
    assert payload["buckets"]["ci_failures"] == []


def test_gather_fetches_ci_when_mergeable_unknown(monkeypatch):
    views = 0

    def fake_json_out(*args, **_kw):
        nonlocal views
        if args[:2] == ("search", "prs") and "--merged" in args:
            return []
        if args[:2] == ("search", "prs"):
            return [{"number": 1, "repository": {"nameWithOwner": "acme/r"}}]
        if args[:2] == ("pr", "list"):
            return [{
                "number": 1,
                "title": "unknown merge",
                "url": "https://github.com/acme/r/pull/1",
                "isDraft": False,
                "mergeable": "UNKNOWN",
                "reviewDecision": "APPROVED",
                "additions": 1,
                "deletions": 0,
            }]
        if args[:2] == ("pr", "view"):
            views += 1
            return {
                "statusCheckRollup": [{"name": "Lint", "conclusion": "FAILURE"}],
            }
        return []

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    payload = gather("acme", "ada", 7, now=_NOW)
    assert views == 1
    rows = payload["buckets"]["ci_failures"]
    assert rows[0]["fail"] == ["Lint"]
    assert rows[0]["blockers"] == "Lint"
    assert payload["buckets"]["approved_not_merged"] == []


def test_gather_fetches_rollup_for_approved(monkeypatch):
    seen: list[tuple] = []

    def fake_json_out(*args, **_kw):
        seen.append(args)
        if args[:2] == ("search", "prs") and "--merged" in args:
            return []
        if args[:2] == ("search", "prs"):
            return [{"number": 2, "repository": {"nameWithOwner": "acme/r"}}]
        if args[:2] == ("pr", "list"):
            return [{
                "number": 2,
                "title": "approved",
                "url": "https://github.com/acme/r/pull/2",
                "isDraft": False,
                "mergeable": "MERGEABLE",
                "mergeStateStatus": "BEHIND",
                "reviewDecision": "APPROVED",
                "additions": 1,
                "deletions": 0,
            }]
        if args[:2] == ("pr", "view"):
            return {
                "statusCheckRollup": [{"name": "Lint", "conclusion": "FAILURE"}],
            }
        raise AssertionError(f"unexpected call {args}")

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    payload = gather("acme", "ada", 7, now=_NOW)
    assert any(a[:2] == ("pr", "view") for a in seen)
    failed = payload["buckets"]["ci_failures"]
    assert [r["number"] for r in failed] == [2]
    assert failed[0]["fail"] == ["Lint"]
    assert failed[0]["blockers"] == "Lint, behind"
    assert payload["buckets"]["approved_not_merged"] == []


def test_gather_pr_list_includes_merge_state_status(monkeypatch):
    seen: list[tuple] = []

    def fake_json_out(*args, **_kw):
        seen.append(args)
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
                "mergeStateStatus": "CLEAN",
                "reviewDecision": "REVIEW_REQUIRED",
                "additions": 8,
                "deletions": 1,
            }]
        if args[:2] == ("pr", "view"):
            return {"statusCheckRollup": [{"name": "Unit", "conclusion": "SUCCESS"}]}
        return []

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    gather("acme", "ada", 7, now=_NOW)
    list_calls = [a for a in seen if a[:2] == ("pr", "list")]
    assert list_calls
    for args in list_calls:
        assert "mergeStateStatus" in _json_fields(args).split(",")


def test_gather_pr_list_includes_reviews_and_comments(monkeypatch):
    seen: list[tuple] = []

    def fake_json_out(*args, **_kw):
        seen.append(args)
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
                "author": {"login": "ada"},
                "latestReviews": [
                    {"author": {"login": "alice"}, "state": "APPROVED"},
                ],
                "comments": [{"author": {"login": "carol"}}],
            }]
        if args[:2] == ("pr", "view"):
            return {"statusCheckRollup": [{"name": "Unit", "conclusion": "SUCCESS"}]}
        return []

    monkeypatch.setattr(gh.client, "json_out", fake_json_out)
    payload = gather("acme", "ada", 7, now=_NOW)
    list_calls = [a for a in seen if a[:2] == ("pr", "list")]
    assert list_calls
    for args in list_calls:
        fields = _json_fields(args).split(",")
        assert "latestReviews" in fields
        assert "comments" in fields
        assert "author" in fields
    row = payload["buckets"]["ready_for_re_review"][0]
    assert row["approved_by"] == "alice"
    assert row["commented_by"] == "carol"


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


def test_gather_approved_with_owed_is_comments_needing_address(monkeypatch):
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
    assert [r["number"] for r in payload["buckets"]["comments_needing_address"]] == [1]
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
