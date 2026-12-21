"""JSON inventory of the current user's PRs in one GitHub org.

Open PRs are classified into distinct buckets using the shared `pr` / `gh`
classifiers: `pr.owed_feedback.comments_need` for owed feedback
(`comments_needing_address`, or `approved_with_comments` once approved), `_CONFLICT_MERGEABLE` for merge conflicts
(`conflicts`), and `gh.run_reads.FAILURE_CONCLUSIONS` + `pr.ci_need.FAILED`
for CI failures (`ci_failures`, `conflicts_and_ci_failures`).
`mergeable == "UNKNOWN"` is neither a conflict nor a blocker.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import gh.client
import gh.pr_data
import gh.run_reads
import pr.ci_need
import pr.owed_feedback
import pr.state
import pr.target

LANDED = "landed"
READY_FOR_REVIEW = "ready_for_review"
READY_FOR_RE_REVIEW = "ready_for_re_review"
COMMENTS_NEEDING_ADDRESS = "comments_needing_address"
CONFLICTS = "conflicts"
CI_FAILURES = "ci_failures"
CONFLICTS_AND_CI_FAILURES = "conflicts_and_ci_failures"
APPROVED = "approved_not_merged"
APPROVED_WITH_COMMENTS = "approved_with_comments"
DRAFT = "still_draft"
DRAFT_WITH_COMMENTS = "still_draft_with_comments"
BUCKETS = (
    LANDED,
    READY_FOR_REVIEW,
    READY_FOR_RE_REVIEW,
    COMMENTS_NEEDING_ADDRESS,
    CONFLICTS,
    CI_FAILURES,
    CONFLICTS_AND_CI_FAILURES,
    APPROVED,
    APPROVED_WITH_COMMENTS,
    DRAFT_WITH_COMMENTS,
    DRAFT,
)

_FAIL = frozenset(c.upper() for c in gh.run_reads.FAILURE_CONCLUSIONS) | pr.ci_need.FAILED
_PENDING = pr.ci_need.RUNNING | frozenset({"QUEUED", "IN_PROGRESS", "?"})
_OPEN_JSON = (
    "number,title,isDraft,mergeable,mergeStateStatus,"
    "reviewDecision,url,additions,deletions,"
    "author,latestReviews,comments"
)
_APPROVED_REVIEW = frozenset({"APPROVED"})
_COMMENT_REVIEW = frozenset({"COMMENTED", "CHANGES_REQUESTED"})
_DISMISSED_REVIEW = frozenset({"DISMISSED"})
_SEARCH_OPEN_JSON = "number,repository"
# gh search prs has no additions field; asking for it fails the whole search.
_SEARCH_MERGED_JSON = "number,title,url,repository,closedAt"
_ROLLUP_JSON = "statusCheckRollup"
_PENDING_ROLLUP = [{"name": "statusCheckRollup", "state": "PENDING"}]
_CONFLICT_MERGEABLE = frozenset({"CONFLICTING", "DIRTY"})
_OPEN_BUCKETS = frozenset(b for b in BUCKETS if b != LANDED)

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


@dataclass(frozen=True)
class _PrFeedback:
    owed: str = ""
    bot_logins: frozenset[str] = frozenset()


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


def has_conflicts(mergeable: str) -> bool:
    """Whether GitHub reports merge conflicts — never treats UNKNOWN as conflicting."""
    return mergeable in _CONFLICT_MERGEABLE


def format_blockers(
    mergeable: str,
    fail: list[str],
    pending: bool,
    merge_state: str,
    review: str = "",
) -> str:
    """Standup suffix for an open PR; empty when nothing blocks merge."""
    parts: list[str] = []
    if has_conflicts(mergeable):
        parts.append("conflicts")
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


def bucket_open(
    pr: dict[str, Any],
    *,
    owed: bool = False,
    bot_logins: frozenset[str] = frozenset(),
) -> str:
    """Which standup section an open PR belongs in."""
    rollup = pr.get("statusCheckRollup")
    review = pr.get("reviewDecision") or ""
    mergeable = pr.get("mergeable") or ""
    return _bucket_open(
        bool(pr.get("isDraft")),
        review,
        has_conflicts(mergeable),
        ci_fail_names(rollup),
        owed,
        _has_human_review(pr, review, bot_logins=bot_logins),
    )


def _bucket_open(
    is_draft: bool,
    review: str,
    conflicts: bool,
    fail: list[str],
    owed: bool = False,
    has_human_review: bool = False,
) -> str:
    if is_draft:
        return DRAFT_WITH_COMMENTS if owed else DRAFT
    if owed and review != "APPROVED":
        return COMMENTS_NEEDING_ADDRESS
    if conflicts and fail:
        return CONFLICTS_AND_CI_FAILURES
    if conflicts:
        return CONFLICTS
    if fail:
        return CI_FAILURES
    if review == "APPROVED":
        return APPROVED_WITH_COMMENTS if owed else APPROVED
    if has_human_review:
        return READY_FOR_RE_REVIEW
    return READY_FOR_REVIEW


def item_from_open(
    pr: dict[str, Any],
    repo: str,
    owed: str = "",
    *,
    bot_logins: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """JSON row for an open PR."""
    rollup = pr.get("statusCheckRollup")
    fail = ci_fail_names(rollup)
    pending = ci_pending(rollup)
    mergeable = pr.get("mergeable") or ""
    merge_state = pr.get("mergeStateStatus") or ""
    review = pr.get("reviewDecision") or ""
    approvers = _approvers(pr, bot_logins)
    commenters = _commenters(pr, bot_logins)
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
        "reviewDecision": review,
        "fail": fail,
        "pending": pending,
        "blockers": format_blockers(
            mergeable, fail, pending, merge_state, review,
        ),
        "owed": owed,
        "approved_by": format_people(approvers),
        "commented_by": format_people(commenters),
        "bucket": _bucket_open(
            bool(pr.get("isDraft")),
            review,
            has_conflicts(mergeable),
            fail,
            bool(owed),
            _has_human_review(
                pr,
                review,
                approvers=approvers,
                commenters=commenters,
                bot_logins=bot_logins,
            ),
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


def _has_human_review(
    pr: dict[str, Any],
    review: str = "",
    *,
    approvers: list[str] | None = None,
    commenters: list[str] | None = None,
    bot_logins: frozenset[str] = frozenset(),
) -> bool:
    """Whether any non-author human has reviewed or commented on *pr*."""
    if review == "CHANGES_REQUESTED":
        return True
    if approvers is None:
        approvers = _approvers(pr, bot_logins)
    if approvers:
        return True
    if commenters is None:
        commenters = _commenters(pr, bot_logins)
    if commenters:
        return True
    return bool(
        _logins(pr.get("latestReviews"), _skip_logins(pr, bot_logins), _DISMISSED_REVIEW)
    )


def _approvers(
    pr: dict[str, Any],
    bot_logins: frozenset[str] = frozenset(),
) -> list[str]:
    skip = _skip_logins(pr, bot_logins)
    return _logins(pr.get("latestReviews"), skip, _APPROVED_REVIEW)


def _commenters(
    pr: dict[str, Any],
    bot_logins: frozenset[str] = frozenset(),
) -> list[str]:
    skip = _skip_logins(pr, bot_logins)
    skip.update(login.lower() for login in _approvers(pr, bot_logins))
    comments = _logins(pr.get("comments"), skip, None)
    skip.update(login.lower() for login in comments)
    comments.extend(_logins(pr.get("latestReviews"), skip, _COMMENT_REVIEW))
    return comments


def _skip_logins(
    pr: dict[str, Any],
    bot_logins: frozenset[str] = frozenset(),
) -> set[str]:
    skip = {login.lower() for login in bot_logins}
    author = _author_login(pr.get("author"))
    if author:
        skip.add(author.lower())
    return skip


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
        author = entry.get("author")
        login = _author_login(author)
        key = login.lower()
        if not login or key in seen or gh.pr_data.is_bot_author(author):
            continue
        seen.add(key)
        out.append(login)
    return out


def _author_login(author: object) -> str:
    if isinstance(author, dict):
        login = author.get("login") or ""
        return login if isinstance(login, str) else ""
    return author if isinstance(author, str) else ""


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
    return str(value).upper()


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


def _node_bot_logins(node: dict[str, Any]) -> frozenset[str]:
    bots: set[str] = set()
    for field in ("reviews", "comments"):
        section = node.get(field)
        entries = section.get("nodes") if isinstance(section, dict) else None
        bots.update(_bot_logins_in(entries))
    return frozenset(bots)


def _bot_logins_in(entries: object) -> set[str]:
    if not isinstance(entries, list):
        return set()
    out: set[str] = set()
    for entry in entries:
        author = entry.get("author") if isinstance(entry, dict) else None
        if not isinstance(author, dict) or author.get("__typename") != "Bot":
            continue
        login = _author_login(author)
        if login:
            out.add(login.lower())
    return out


def _local_state(repo: str, branch: object) -> pr.state.PRState | None:
    """The saved `pr comments` state for *repo*'s *branch*, None when there is none.

    Read from the same target directory `pr comments` writes, keyed by the
    search node's slug and head ref, so standup shares the seen record the
    other surfaces consult. No saved file (another machine, never triaged)
    leaves every top-level comment unseen.
    """
    if not isinstance(branch, str) or not branch:
        return None
    repo_key = pr.target.repo_key_for_slug(repo)
    if not repo_key:
        return None
    return pr.state.load_state(pr.target.target_dir(repo_key, branch))


def _feedback_by_pr(org: str) -> dict[tuple[str, int], _PrFeedback]:
    """(repo, number) → owed summary and GraphQL Bot logins for open PRs."""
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
    out: dict[tuple[str, int], _PrFeedback] = {}
    configured = gh.pr_data.configured_bot_logins()
    for node in nodes:
        number = node.get("number")
        repo = ((node.get("repository") or {}).get("nameWithOwner") or "")
        if not isinstance(number, int) or not isinstance(repo, str) or not repo:
            continue
        owed = pr.owed_feedback.comments_need(
            node, viewer, _local_state(repo, node.get("headRefName")),
            include_bot_threads=True, bot_logins=configured,
            require_published=True,
        )
        bots = _node_bot_logins(node) | configured
        if owed.owed or bots:
            out[(repo, number)] = _PrFeedback(
                owed=owed.describe() if owed.owed else "",
                bot_logins=bots,
            )
    return out


def _needs_ci(pr: dict[str, Any]) -> bool:
    return not pr.get("isDraft")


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
    feedback_by_pr = _feedback_by_pr(org) if hits else {}
    rows: list[dict[str, Any]] = []
    for repo, numbers in sorted(_group_open_hits(hits).items()):
        rows.extend(_list_open_repo(repo, author, set(numbers), feedback_by_pr))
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
    feedback_by_pr: dict[tuple[str, int], _PrFeedback],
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
        row = _open_row(pull, repo, want, feedback_by_pr)
        if row is not None:
            rows.append(row)
    return rows


def _open_row(
    pull: object, repo: str, want: set[int],
    feedback_by_pr: dict[tuple[str, int], _PrFeedback],
) -> dict[str, Any] | None:
    if not isinstance(pull, dict) or pull.get("number") not in want:
        return None
    number = pull.get("number")
    feedback = (
        feedback_by_pr.get((repo, number), _PrFeedback())
        if isinstance(number, int)
        else _PrFeedback()
    )
    row = item_from_open(
        _with_rollup(pull, repo),
        repo,
        owed=feedback.owed,
        bot_logins=feedback.bot_logins,
    )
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
            "--merged-at", f">={_iso_utc(since)}",
            "--sort", "updated",
            "--limit", "100",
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


def _iso_utc(stamp: datetime) -> str:
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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
