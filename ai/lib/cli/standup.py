"""JSON inventory of the current user's PRs in one GitHub org.

Open PRs that still owe a reply (`pr.owed_feedback.comments_need`) go in
`needs_reply`. The classifier is the same one `pr batch` and `pr comments` use.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

import gh.client
import pr.owed_feedback

WAITING = "waiting_on_review"
APPROVED = "approved_not_merged"
BLOCKED = "ci_or_conflicts"
DRAFT = "still_draft"
LANDED = "landed"
NEEDS_REPLY = "needs_reply"
BUCKETS = (LANDED, NEEDS_REPLY, WAITING, APPROVED, BLOCKED, DRAFT)

_FAIL = frozenset({"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED"})
_PENDING = frozenset({"PENDING", "QUEUED", "IN_PROGRESS", "EXPECTED", "?"})
_OPEN_JSON = (
    "number,title,isDraft,mergeable,mergeStateStatus,"
    "reviewDecision,url,additions,deletions,"
    "author,latestReviews,comments"
)
_BOT_LOGINS = frozenset({"linear", "gemini-code-assist", "github-actions"})
_APPROVED_REVIEW = frozenset({"APPROVED"})
_COMMENT_REVIEW = frozenset({"COMMENTED", "CHANGES_REQUESTED"})
_SEARCH_OPEN_JSON = "number,repository"
# gh search prs has no additions field; asking for it fails the whole search.
_SEARCH_MERGED_JSON = "number,title,url,repository,closedAt"
_ROLLUP_JSON = "statusCheckRollup"
_PENDING_ROLLUP = [{"name": "statusCheckRollup", "state": "PENDING"}]
_CONFLICT_MERGEABLE = frozenset({"CONFLICTING", "DIRTY"})
_OPEN_BUCKETS = frozenset({WAITING, APPROVED, BLOCKED, DRAFT, NEEDS_REPLY})

# ceiling: standup has no checkout list, so comments_need runs with state=None
# (no seen/settled record). Upgrade once standup is given checkouts the way
# the board is, and pass pr.state like batch.plan does.
_OWED_SEARCH = """
query($q: String!, $after: String) {
  viewer { login }
  search(query: $q, type: ISSUE, first: %(page)d, after: $after) {
    pageInfo { hasNextPage endCursor }
    nodes { ... on PullRequest {
      number
      repository { nameWithOwner }
      %(fields)s
    } }
  }
}
""" % {
    "page": pr.owed_feedback.COMMENTS_SEARCH_PAGE,
    "fields": pr.owed_feedback.COMMENTS_NODE_FIELDS,
}


class FetchError(Exception):
    """GitHub did not answer; not the same as an empty result."""


def build_parser() -> argparse.ArgumentParser:
    """The standup parser, for `main` and for rendering usage."""
    parser = argparse.ArgumentParser(
        prog="standup",
        description="JSON inventory of the current user's PRs in one GitHub org",
    )
    parser.add_argument("--org", help="GitHub org (default: owner of the cwd repo)")
    parser.add_argument("--days", type=int, default=7, help="merged-since window")
    parser.add_argument("--cwd", default=None, help="repo used to resolve --org")
    return parser


def resolve_org(cwd: str | None, org: str | None) -> str | None:
    """Owner login for *org*, or the cwd repo's owner."""
    if org:
        return org
    view = gh.client.json_out("repo", "view", "--json", "owner", cwd=cwd, default=None)
    if not isinstance(view, dict):
        return None
    owner = view.get("owner") or {}
    login = owner.get("login") if isinstance(owner, dict) else None
    return login if isinstance(login, str) and login else None


def resolve_author() -> str:
    """gh login, or ``@me`` when the token cannot read /user."""
    return gh.client.login() or "@me"


def ci_fail_names(rollup: object) -> list[str]:
    """Check names whose conclusion is a failure. Empty when CI is green or absent."""
    names: list[str] = []
    for check in _checks(rollup):
        name = _fail_name(check)
        if name:
            names.append(name)
    return names


def ci_pending(rollup: object) -> bool:
    """True when any check is still running or unreported."""
    return any(_conclusion(check) in _PENDING for check in _checks(rollup))


def format_blockers(
    mergeable: str,
    fail: list[str],
    pending: bool,
    merge_state: str,
    review: str = "",
) -> str:
    """Standup suffix for an open PR; empty when nothing blocks merge."""
    parts: list[str] = []
    if mergeable in _CONFLICT_MERGEABLE:
        parts.append("conflicts")
    elif mergeable == "UNKNOWN":
        parts.append("mergeability unknown")
    parts.extend(fail)
    if pending:
        parts.append("pending")
    if merge_state == "BEHIND":
        parts.append("behind")
    elif (
        merge_state == "BLOCKED"
        and review == "APPROVED"
        and not parts
    ):
        parts.append("blocked")
    return ", ".join(parts)


def format_people(logins: list[str]) -> str:
    """Comma-separated logins; empty when nobody human spoke."""
    return ", ".join(logins)


def bucket_open(pr: dict[str, Any], *, owed: bool = False) -> str:
    """Which standup section an open PR belongs in."""
    rollup = pr.get("statusCheckRollup")
    return _bucket_open(
        bool(pr.get("isDraft")),
        pr.get("reviewDecision") or "",
        pr.get("mergeable") or "",
        ci_fail_names(rollup),
        ci_pending(rollup),
        owed,
    )


def _bucket_open(
    is_draft: bool,
    review: str,
    mergeable: str,
    fail: list[str],
    pending: bool,
    owed: bool = False,
) -> str:
    if is_draft:
        return DRAFT
    blocked = mergeable in _CONFLICT_MERGEABLE or mergeable == "UNKNOWN" or fail or pending
    if blocked:
        return APPROVED if review == "APPROVED" else BLOCKED
    if owed:
        return NEEDS_REPLY
    if review == "APPROVED":
        return APPROVED
    return WAITING


def item_from_open(
    pr: dict[str, Any], repo: str, owed: str = "",
) -> dict[str, Any]:
    """JSON row for an open PR."""
    rollup = pr.get("statusCheckRollup")
    fail = ci_fail_names(rollup)
    pending = ci_pending(rollup)
    mergeable = pr.get("mergeable") or ""
    merge_state = pr.get("mergeStateStatus") or ""
    return {
        "number": pr.get("number"),
        "title": pr.get("title") or "",
        "url": pr.get("url") or "",
        "repo": repo,
        "additions": pr.get("additions") or 0,
        "deletions": pr.get("deletions") or 0,
        "isDraft": bool(pr.get("isDraft")),
        "mergeable": mergeable,
        "mergeStateStatus": merge_state,
        "reviewDecision": pr.get("reviewDecision") or "",
        "fail": fail,
        "pending": pending,
        "blockers": format_blockers(
            mergeable, fail, pending, merge_state, pr.get("reviewDecision") or "",
        ),
        "owed": owed,
        "approved_by": format_people(_approvers(pr)),
        "commented_by": format_people(_commenters(pr)),
        "bucket": _bucket_open(
            bool(pr.get("isDraft")),
            pr.get("reviewDecision") or "",
            mergeable,
            fail,
            pending,
            bool(owed),
        ),
    }


def item_from_merged(pr: dict[str, Any]) -> dict[str, Any]:
    """JSON row for a recently merged PR (search payload)."""
    repository = pr.get("repository") or {}
    repo = _merged_repo(repository)
    return {
        "number": pr.get("number"),
        "title": pr.get("title") or "",
        "url": pr.get("url") or "",
        "repo": repo,
        "additions": pr.get("additions"),
        "deletions": pr.get("deletions"),
        "closedAt": pr.get("closedAt") or "",
        "bucket": LANDED,
    }


def gather(org: str, author: str, days: int, now: datetime | None = None) -> dict[str, Any]:
    """Open PRs plus merges in the last *days*, bucketed for the standup skill."""
    clock = now or datetime.now(timezone.utc)
    since = clock - timedelta(days=days)
    buckets: dict[str, list[dict[str, Any]]] = {name: [] for name in BUCKETS}
    for row in _open_items(org, author):
        buckets[row["bucket"]].append(row)
    for row in _merged_items(org, author, since):
        buckets[LANDED].append(row)
    return {
        "org": org,
        "author": author,
        "days": days,
        "buckets": buckets,
    }


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    org = resolve_org(args.cwd, args.org)
    if not org:
        print("standup: could not resolve GitHub org from cwd; pass --org", file=sys.stderr)
        return 2
    try:
        payload = gather(org, resolve_author(), args.days)
    except FetchError as exc:
        print(f"standup: {exc}", file=sys.stderr)
        return 2
    json.dump(payload, sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 0


def _approvers(pr: dict[str, Any]) -> list[str]:
    skip = _skip_logins(pr)
    return _logins(pr.get("latestReviews"), skip, _APPROVED_REVIEW)


def _commenters(pr: dict[str, Any]) -> list[str]:
    skip = _skip_logins(pr)
    skip.update(login.lower() for login in _approvers(pr))
    comments = _logins(pr.get("comments"), skip, None)
    skip.update(login.lower() for login in comments)
    comments.extend(_logins(pr.get("latestReviews"), skip, _COMMENT_REVIEW))
    return comments


def _skip_logins(pr: dict[str, Any]) -> set[str]:
    author = _author_login(pr.get("author"))
    return {author.lower()} if author else set()


def _logins(
    entries: object,
    skip: set[str],
    states: frozenset[str] | None,
) -> list[str]:
    if not isinstance(entries, list):
        return []
    out: list[str] = []
    seen = set(skip)
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if states is not None and (entry.get("state") or "") not in states:
            continue
        login = _author_login(entry.get("author"))
        key = login.lower()
        if not login or key in seen or _is_bot(login):
            continue
        seen.add(key)
        out.append(login)
    return out


def _author_login(author: object) -> str:
    if isinstance(author, dict):
        login = author.get("login") or ""
        return login if isinstance(login, str) else ""
    return author if isinstance(author, str) else ""


def _is_bot(login: str) -> bool:
    lower = login.lower()
    return lower.endswith("[bot]") or lower in _BOT_LOGINS


def _fail_name(check: dict[str, Any]) -> str | None:
    if _conclusion(check) not in _FAIL:
        return None
    name = check.get("name")
    if isinstance(name, str) and name:
        return name
    return None


def _checks(rollup: object) -> list[dict[str, Any]]:
    if not isinstance(rollup, list):
        return []
    return [c for c in rollup if isinstance(c, dict)]


def _conclusion(check: dict[str, Any]) -> str:
    value = check.get("conclusion") or check.get("state") or "?"
    return str(value)


def _merged_repo(repository: object) -> str:
    if not isinstance(repository, dict):
        return ""
    return str(repository.get("nameWithOwner") or "")


def _fetched(payload: object, what: str) -> list[Any]:
    if not isinstance(payload, list):
        raise FetchError(f"failed to {what}")
    return payload


def _graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
    result = gh.client.graphql(query, variables=variables)
    if not result.ok:
        detail = (result.stderr or result.stdout or "").strip() or "query failed"
        raise FetchError(f"failed to search owed comments: {detail}")
    payload = None
    try:
        payload = json.loads(result.stdout)
        messages = []
        if isinstance(payload, dict):
            messages = [
                e.get("message", "")
                for e in (payload.get("errors") or [])
                if isinstance(e, dict)
            ]
        detail = "; ".join(m for m in messages if m)
        if detail:
            raise FetchError(f"failed to search owed comments: {detail}")
        data = payload["data"]
        if not isinstance(data, dict):
            raise TypeError("data is not an object")
        return data
    except FetchError:
        raise
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        messages = []
        if isinstance(payload, dict):
            messages = [
                e.get("message", "")
                for e in (payload.get("errors") or [])
                if isinstance(e, dict)
            ]
        detail = "; ".join(m for m in messages if m) or str(exc)
        raise FetchError(f"failed to search owed comments: {detail}") from exc


def _owed_by_pr(org: str) -> dict[tuple[str, int], str]:
    """(repo, number) → `owed.describe()` for open PRs that still need a reply."""
    viewer = ""
    nodes: list[dict[str, Any]] = []
    after = None
    query = f"is:pr is:open author:@me archived:false org:{org}"
    while True:
        variables: dict[str, Any] = {"q": query}
        if after:
            variables["after"] = after
        data = _graphql(_OWED_SEARCH, variables)
        viewer = viewer or (data.get("viewer") or {}).get("login") or ""
        found = data.get("search") or {}
        nodes.extend(n for n in (found.get("nodes") or []) if isinstance(n, dict))
        page = found.get("pageInfo") or {}
        cursor = page.get("endCursor")
        if not page.get("hasNextPage") or not cursor or cursor == after:
            break
        after = cursor
    out: dict[tuple[str, int], str] = {}
    for node in nodes:
        number = node.get("number")
        repo = ((node.get("repository") or {}).get("nameWithOwner") or "")
        if not isinstance(number, int) or not isinstance(repo, str) or not repo:
            continue
        owed = pr.owed_feedback.comments_need(node, viewer, None)
        if owed.owed:
            out[(repo, number)] = owed.describe()
    return out


def _needs_ci(pr: dict[str, Any]) -> bool:
    if pr.get("isDraft"):
        return False
    mergeable = pr.get("mergeable") or ""
    return mergeable not in _CONFLICT_MERGEABLE


def _with_rollup(pr: dict[str, Any], repo: str) -> dict[str, Any]:
    if not _needs_ci(pr):
        return pr
    view = gh.client.pr_view(pr["number"], _ROLLUP_JSON, repo=repo)
    out = dict(pr)
    if not isinstance(view, dict) or "statusCheckRollup" not in view:
        out["statusCheckRollup"] = _PENDING_ROLLUP
        return out
    out["statusCheckRollup"] = view.get("statusCheckRollup")
    return out


def _open_items(org: str, author: str) -> list[dict[str, Any]]:
    hits = _fetched(
        gh.client.json_out(
            "search", "prs",
            "--owner", org,
            "--author", author,
            "--state", "open",
            "--limit", "100",
            "--json", _SEARCH_OPEN_JSON,
            default=None,
        ),
        f"search open PRs in {org}",
    )
    owed_by_pr = _owed_by_pr(org) if hits else {}
    rows: list[dict[str, Any]] = []
    for repo, numbers in sorted(_group_open_hits(hits).items()):
        rows.extend(_list_open_repo(repo, author, set(numbers), owed_by_pr))
    return rows


def _group_open_hits(hits: object) -> dict[str, list[int]]:
    by_repo: dict[str, list[int]] = defaultdict(list)
    if not isinstance(hits, list):
        return by_repo
    for hit in hits:
        parsed = _hit_repo_number(hit)
        if parsed is None:
            continue
        repo, number = parsed
        by_repo[repo].append(number)
    return by_repo


def _hit_repo_number(hit: object) -> tuple[str, int] | None:
    if not isinstance(hit, dict):
        return None
    repo = _repo_slug(hit)
    number = hit.get("number")
    if not repo or not isinstance(number, int):
        return None
    return repo, number


def _list_open_repo(
    repo: str, author: str, want: set[int],
    owed_by_pr: dict[tuple[str, int], str],
) -> list[dict[str, Any]]:
    listed = _fetched(
        gh.client.json_out(
            "pr", "list",
            "--repo", repo,
            "--author", author,
            "--state", "open",
            "--limit", "100",
            "--json", _OPEN_JSON,
            default=None,
        ),
        f"list open PRs in {repo}",
    )
    rows: list[dict[str, Any]] = []
    for pull in listed:
        row = _open_row(pull, repo, want, owed_by_pr)
        if row is not None:
            rows.append(row)
    return rows


def _open_row(
    pull: object, repo: str, want: set[int],
    owed_by_pr: dict[tuple[str, int], str],
) -> dict[str, Any] | None:
    if not isinstance(pull, dict) or pull.get("number") not in want:
        return None
    number = pull.get("number")
    owed = owed_by_pr.get((repo, number), "") if isinstance(number, int) else ""
    row = item_from_open(_with_rollup(pull, repo), repo, owed=owed)
    if row["bucket"] not in _OPEN_BUCKETS:
        return None
    return row


def _merged_items(org: str, author: str, since: datetime) -> list[dict[str, Any]]:
    hits = _fetched(
        gh.client.json_out(
            "search", "prs",
            "--owner", org,
            "--author", author,
            "--merged",
            "--limit", "50",
            "--json", _SEARCH_MERGED_JSON,
            default=None,
        ),
        f"search merged PRs in {org}",
    )
    rows: list[dict[str, Any]] = []
    for hit in hits:
        row = _merged_row(hit, since)
        if row is not None:
            rows.append(row)
    return rows


def _merged_row(hit: object, since: datetime) -> dict[str, Any] | None:
    if not isinstance(hit, dict):
        return None
    closed = hit.get("closedAt") or ""
    if not _on_or_after(str(closed), since):
        return None
    return item_from_merged(hit)


def _repo_slug(hit: dict[str, Any]) -> str:
    repository = hit.get("repository") or {}
    if not isinstance(repository, dict):
        return ""
    slug = repository.get("nameWithOwner") or ""
    return slug if isinstance(slug, str) else ""


def _on_or_after(closed_at: str, since: datetime) -> bool:
    if not closed_at:
        return False
    try:
        stamp = datetime.fromisoformat(closed_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp >= since
