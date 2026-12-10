"""Tests for `gh.branch_prs`: the pull requests on one branch, and what each failure means.

Run against a real `gh` on PATH — a stub the test writes — so the endpoint the client asks for and the
number of subprocesses it spawns are what is asserted, not a patched return value. `calls.txt` is the
record.
"""

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import gh.branch_prs  # noqa: E402
import gh.client  # noqa: E402
from gh.branch_prs import LookupStatus, PullState  # noqa: E402

BRANCH = "isaac/fix/x"


def pull(number: int, *, state: str = "open", merged_at: str | None = None, base: str = "main") -> dict:
    return {
        "number": number, "state": state, "merged_at": merged_at, "created_at": "2026-12-01T10:00:00Z",
        "head": {"ref": BRANCH}, "base": {"ref": base},
    }


def says(stub_gh, body: str, *, code: int = 0, stream: str = "stdout", tmp_path: Path) -> Path:
    """A gh that prints *body* on *stream* and exits *code*."""
    payload = tmp_path / "payload.txt"
    payload.write_text(body)
    redirect = " >&2" if stream == "stderr" else ""
    return stub_gh(f"cat {payload}{redirect}\nexit {code}")


def lookups(calls: Path) -> list[str]:
    """The recorded calls that asked for pull requests, which is not the budget probe `arm` makes."""
    return [line for line in calls.read_text().splitlines() if "/pulls?" in line] if calls.exists() else []


def test_the_endpoint_is_one_rest_call_filtered_by_head_with_the_branch_encoded(stub_gh, tmp_path):
    calls = says(stub_gh, "[]", tmp_path=tmp_path)

    gh.branch_prs.lookup_branch("usemaximum/maximum", BRANCH)

    (call,) = calls.read_text().splitlines()
    assert "repos/usemaximum/maximum/pulls?state=all&head=usemaximum:isaac%2Ffix%2Fx&per_page=100" in call
    assert "graphql" not in call and "--paginate" not in call


def test_open_merged_and_closed_are_told_apart_by_merged_at(stub_gh, tmp_path):
    body = json.dumps([
        pull(1, state="open"),
        pull(2, state="closed", merged_at="2026-12-02T10:00:00Z"),
        pull(3, state="closed"),
    ])
    says(stub_gh, body, tmp_path=tmp_path)

    found = gh.branch_prs.lookup_branch("o/r", BRANCH)

    assert found.status is LookupStatus.ANSWER
    assert [(p.number, p.state) for p in found.pulls] == [
        (1, PullState.OPEN), (2, PullState.MERGED), (3, PullState.CLOSED)]
    assert found.pulls[1].merged_at == "2026-12-02T10:00:00Z"
    assert found.pulls[0].base_ref == "main" and found.pulls[0].head_ref == BRANCH


def test_a_full_page_is_truncated_and_a_short_one_is_not(stub_gh, tmp_path):
    says(stub_gh, json.dumps([pull(n) for n in range(1, 101)]), tmp_path=tmp_path)
    assert gh.branch_prs.lookup_branch("o/r", BRANCH).truncated

    says(stub_gh, json.dumps([pull(n) for n in range(1, 100)]), tmp_path=tmp_path)
    assert not gh.branch_prs.lookup_branch("o/r", BRANCH).truncated


def test_an_empty_answer_is_an_answer(stub_gh, tmp_path):
    says(stub_gh, "[]", tmp_path=tmp_path)
    found = gh.branch_prs.lookup_branch("o/r", BRANCH)
    assert (found.status, found.pulls) == (LookupStatus.ANSWER, ())


@pytest.mark.parametrize("body", [
    "not json", "{}", '"x"', "null", '[{"number": 1}]', '[1]',
    json.dumps([{**pull(1), "number": True}]),
    json.dumps([{**pull(1), "state": ["open"]}]),
    json.dumps([{**pull(1), "merged_at": 5}]),
])
def test_a_malformed_response_fails_the_lookup_and_is_never_an_empty_answer(stub_gh, tmp_path, body):
    says(stub_gh, body, tmp_path=tmp_path)
    found = gh.branch_prs.lookup_branch("o/r", BRANCH)
    assert found.status is LookupStatus.BAD_RESPONSE
    assert found.pulls == () and found.detail


@pytest.mark.parametrize("said, code, expected", [
    ("gh: Not Found (HTTP 404)", 1, LookupStatus.REPO_ERROR),
    ('{"message":"Forbidden"}\ngh: Forbidden (HTTP 403)', 1, LookupStatus.REPO_ERROR),
    ("gh: Validation Failed (HTTP 422)", 1, LookupStatus.REPO_ERROR),
    ("gh: Bad credentials (HTTP 401)", 1, LookupStatus.STOP),
    ("gh: Too Many Requests (HTTP 429)", 1, LookupStatus.STOP),
    ("gh: Bad Gateway (HTTP 502)", 1, LookupStatus.STOP),
    ("gh: Service Unavailable (HTTP 503)", 1, LookupStatus.STOP),
    ("To get started with GitHub CLI, please run:  gh auth login", 4, LookupStatus.STOP),
    ("dial tcp: lookup api.github.com: no such host", 1, LookupStatus.STOP),
    ("", 1, LookupStatus.STOP),
    ("something nobody recognises (HTTP 418)", 1, LookupStatus.STOP),
    ("You have exceeded a secondary rate limit (HTTP 403)", 1, LookupStatus.STOP),
])
def test_every_failure_maps_to_a_class_and_none_returns_an_answer(stub_gh, tmp_path, said, code, expected):
    says(stub_gh, said, code=code, stream="stderr", tmp_path=tmp_path)

    found = gh.branch_prs.lookup_branch("o/r", BRANCH)

    assert found.status is expected
    assert found.pulls == () and found.detail


def test_a_missing_gh_stops_the_run(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert gh.branch_prs.lookup_branch("o/r", BRANCH).status is LookupStatus.STOP


def test_an_exhausted_primary_budget_latches_and_the_second_lookup_is_not_made(stub_gh, tmp_path):
    calls = says(stub_gh, "API rate limit exceeded for user ID 7399350.", code=1, stream="stderr", tmp_path=tmp_path)

    first = gh.branch_prs.lookup_branch("o/r", BRANCH)
    second = gh.branch_prs.lookup_branch("o/r", "other")

    assert (first.status, second.status) == (LookupStatus.STOP, LookupStatus.STOP)
    assert len(lookups(calls)) == 1


def test_a_secondary_limit_returns_after_one_call_with_no_sleep(stub_gh, tmp_path, monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(gh.client, "sleep", slept.append)
    calls = says(stub_gh, "You have exceeded a secondary rate limit", code=1, stream="stderr", tmp_path=tmp_path)

    found = gh.branch_prs.lookup_branch("o/r", BRANCH)

    assert found.status is LookupStatus.STOP
    assert len(lookups(calls)) == 1 and slept == []


def test_a_draft_pull_request_is_an_open_one(stub_gh, tmp_path):
    says(stub_gh, json.dumps([{**pull(4), "draft": True}]), tmp_path=tmp_path)
    (only,) = gh.branch_prs.lookup_branch("o/r", BRANCH).pulls
    assert only.state is PullState.OPEN


def test_head_filter_uses_the_slug_owner_so_fork_heads_are_not_asked_for(stub_gh, tmp_path):
    calls = says(stub_gh, "[]", tmp_path=tmp_path)

    lookup = gh.branch_prs.lookup_branch("upstream/repo", BRANCH)

    (call,) = calls.read_text().splitlines()
    assert "head=upstream:isaac%2Ffix%2Fx" in call and "fork" not in call
    assert lookup.pulls == ()
