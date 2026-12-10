"""The pull requests whose head is one branch, asked of GitHub's REST API.

`lookup_branch(slug, branch)` makes one `GET repos/<slug>/pulls?state=all&head=<owner>:<branch>`
call and answers with a `PullLookup`: every PR on that branch as a frozen `PullSummary`, or the
class of failure that stopped it. Open, merged and closed-unmerged are told apart by `merged_at`,
which is how GitHub says merged; a draft is an open PR, as everywhere else here.

`gh.landed.merged_pr` is not reused because it spends GraphQL (`pr view`) and returns one PR, so it
cannot see that a branch carries two. This one spends the REST `core` budget, one call per branch,
and never retries: `retry=False` means a secondary throttle comes back as an answer after a single
call, with no sleep, so a caller sweeping many branches decides whether to go on.

The failure mapping is complete on purpose, because `gh api` exits 1 for every HTTP error and for a
transport failure alike and the status survives only as `(HTTP NNN)` in stderr. A failure is never
turned into "no pull requests": that would read as "nothing is open" and let a caller write on it.

- `ANSWER`: a JSON list, however short. A full page (`PAGE_SIZE`) sets `truncated`.
- `BAD_RESPONSE`: gh exited cleanly but the body was not a list of pull requests. The lookup failed.
- `REPO_ERROR`: HTTP 403 (not a throttle), 404 or 422. A fact about this repository, so a caller may
  go on to the next repository.
- `STOP`: everything else — a latched budget, a timeout, no `gh`, no login, 401, 429, a throttle, a
  5xx, or a failure nobody here recognises. Calling again would not help, so a caller stops.

Public: `PAGE_SIZE`, `PullState`, `LookupStatus`, `PullSummary`, `PullLookup`, `lookup_branch`.
"""

# doc-group: platform

from __future__ import annotations

import json
import re
import urllib.parse
from dataclasses import dataclass
from enum import StrEnum

import core.proc
import gh.budget
import gh.client
from core.proc import CmdResult

PAGE_SIZE = 100

# `gh` exits 4 when there is no login to use.
_GH_UNAUTHENTICATED_RETURNCODE = 4

# Local verdicts, not answers from GitHub: the budget was latched, the call timed out, gh is
# missing, gh is not signed in. Each says the next call would fail the same way.
_STOP_RETURNCODES = frozenset({
    gh.budget.BUDGET_LATCHED_RETURNCODE,
    core.proc.TIMEOUT_RETURNCODE,
    gh.client.GH_MISSING_RETURNCODE,
    _GH_UNAUTHENTICATED_RETURNCODE,
})

# A forbidden that is not a throttle, a repository that is not there or not ours to read, and a
# rejected query: each describes this repository and nothing about the next.
_REPO_LEVEL_HTTP = frozenset({403, 404, 422})

_HTTP_STATUS_RE = re.compile(r"\(HTTP (\d{3})\)")


class PullState(StrEnum):
    OPEN = "open"
    MERGED = "merged"
    CLOSED = "closed"


class LookupStatus(StrEnum):
    ANSWER = "answer"
    BAD_RESPONSE = "bad-response"
    REPO_ERROR = "repo-error"
    STOP = "stop"


@dataclass(frozen=True)
class PullSummary:
    """One pull request on the branch; `merged_at` is None unless it merged."""

    number: int
    state: PullState
    head_ref: str
    base_ref: str
    created_at: str
    merged_at: str | None


@dataclass(frozen=True)
class PullLookup:
    """What the call to GitHub settled: the pulls when `status` is ANSWER, else why it did not."""

    status: LookupStatus
    pulls: tuple[PullSummary, ...] = ()
    # A full page came back, so there may be more pull requests than `pulls` holds.
    truncated: bool = False
    detail: str = ""


def lookup_branch(slug: str, branch: str) -> PullLookup:
    """Every pull request whose head is *branch* of the repository *slug* (`owner/name`).

    The `head` filter is `<slug owner>:<branch>`, so pull requests from forks (head owner differs)
    are not returned and read as no pull request.
    """
    owner = slug.partition("/")[0]
    head = urllib.parse.quote(f"{owner}:{branch}", safe=":")
    result = gh.client.api(f"repos/{slug}/pulls?state=all&head={head}&per_page={PAGE_SIZE}", retry=False)
    if not result.ok:
        return PullLookup(_classify_failure(result), detail=_detail(result))
    return _parse(result.stdout)


def _detail(result: CmdResult) -> str:
    said = result.detail or " ".join(result.stdout.split())
    return said[:core.proc.DETAIL_LIMIT] or f"gh exited {result.returncode}"


def _classify_failure(result: CmdResult) -> LookupStatus:
    said = result.combined_output
    if result.returncode in _STOP_RETURNCODES:
        return LookupStatus.STOP
    if gh.client.is_rate_limited(said) or gh.budget.is_budget_exhausted(said):
        return LookupStatus.STOP
    if gh.client.AUTH_FAILURE_RE.search(said):
        return LookupStatus.STOP
    status = _HTTP_STATUS_RE.search(said)
    if status and int(status.group(1)) in _REPO_LEVEL_HTTP:
        return LookupStatus.REPO_ERROR
    return LookupStatus.STOP


def _parse(stdout: str) -> PullLookup:
    try:
        data = json.loads(stdout)
    except (json.JSONDecodeError, TypeError):
        return PullLookup(LookupStatus.BAD_RESPONSE, detail="the response was not JSON")
    if not isinstance(data, list):
        return PullLookup(LookupStatus.BAD_RESPONSE, detail="the response was not a list")
    pulls: list[PullSummary] = []
    for item in data:
        pull = _summary(item)
        if pull is None:
            return PullLookup(LookupStatus.BAD_RESPONSE, detail="a pull request was missing a field")
        pulls.append(pull)
    return PullLookup(LookupStatus.ANSWER, tuple(pulls), truncated=len(data) >= PAGE_SIZE)


def _ref(item: dict, side: str) -> str | None:
    node = item.get(side)
    ref = node.get("ref") if isinstance(node, dict) else None
    return ref if isinstance(ref, str) else None


def _state(item: dict) -> PullState | None:
    if item.get("merged_at"):
        return PullState.MERGED
    state = item.get("state")
    return {"open": PullState.OPEN, "closed": PullState.CLOSED}.get(state) if isinstance(state, str) else None


def _summary(item: object) -> PullSummary | None:
    if not isinstance(item, dict):
        return None
    number, created, merged = item.get("number"), item.get("created_at"), item.get("merged_at")
    head, base, state = _ref(item, "head"), _ref(item, "base"), _state(item)
    if not isinstance(number, int) or isinstance(number, bool) or not isinstance(created, str):
        return None
    if head is None or base is None or state is None:
        return None
    if merged is not None and not isinstance(merged, str):
        return None
    return PullSummary(number, state, head, base, created, merged or None)
