"""Choose rebase vs merge-main for catching a branch up with its base.

The update-branch skill used to run this in bash, where a failed ``gh`` became
"no PR". This module never treats UNKNOWN as NO_PR: that status holds.
"""

# doc-group: platform

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

import core.proc
from core.errors import OperatorError
import git.client
import git.topology
import pr.context

from . import lease as rebase_lease
from . import pr_snapshot as rebase_pr_snapshot
from .pr_snapshot import LookupStatus, PRSnapshot


class Strategy(StrEnum):
    """Caller override, or auto for the mechanical ranking."""

    AUTO = "auto"
    REBASE = "rebase"
    MERGE = "merge"


class Action(StrEnum):
    """What ``pr update`` will do, or that it must stop."""

    REBASE = "rebase"
    MERGE = "merge"
    HOLD = "hold"


@dataclass(frozen=True)
class UpdateFacts:
    """Inputs the chooser reads. Gathered once; choose never talks to git or gh."""

    snapshot: PRSnapshot
    default_branch: str
    merge_commits_from_trunk: bool
    remote_sha: str = ""
    resolved_base: str = ""
    target_ref: str = ""
    # None when the lease could not be resolved (remote ref exists with no
    # pre-fetch tip); "" is lease.CREATES_THE_REF; a SHA is the pre-fetch tip.
    lease_expect: str | None = ""
    remembered_tip: str = ""


@dataclass(frozen=True)
class UpdatePlan:
    """The frozen decision ``--plan`` prints and execute runs."""

    action: Action
    base: str
    hold_reason: str = ""
    remote_sha: str = ""
    lookup: LookupStatus = LookupStatus.UNKNOWN
    pr_number: int = 0
    pr_url: str = ""
    target_ref: str = ""
    lease_expect: str | None = ""
    remembered_tip: str = ""

    def as_json(self) -> dict[str, object]:
        """JSON object for stdout."""
        payload: dict[str, object] = {
            "status": self.action.value,
            "base": self.base,
            "lookup": self.lookup.value,
        }
        if self.hold_reason:
            payload["reason"] = self.hold_reason
        if self.remote_sha:
            payload["remote_sha"] = self.remote_sha
        if self.pr_number:
            payload["pr"] = self.pr_number
        if self.pr_url:
            payload["url"] = self.pr_url
        if self.target_ref:
            payload["target_ref"] = self.target_ref
        if self.lease_expect:
            payload["lease_expect"] = self.lease_expect
        return payload


def choose(facts: UpdateFacts, strategy: Strategy = Strategy.AUTO) -> UpdatePlan:
    """Pick rebase, merge, or hold. Never infers NO_PR from a failed lookup.

    A non-default PR base with review activity HOLDs ``ambiguous_base``:
    that is either a stack (rebase onto the parent) or a release branch
    (merge-main), and the command will not guess.
    """
    snap = facts.snapshot
    base = facts.resolved_base or snap.base_ref or facts.default_branch
    common = dict(base=base, remote_sha=facts.remote_sha, lookup=snap.lookup,
                  pr_number=snap.number, pr_url=snap.url,
                  target_ref=facts.target_ref, lease_expect=facts.lease_expect,
                  remembered_tip=facts.remembered_tip)

    if snap.lookup is LookupStatus.UNKNOWN:
        return UpdatePlan(action=Action.HOLD, hold_reason="unknown_pr", **common)
    if snap.lookup is LookupStatus.FOUND and snap.state == rebase_pr_snapshot.MERGED:
        return UpdatePlan(action=Action.HOLD, hold_reason="pr_merged", **common)
    if snap.lookup is LookupStatus.FOUND and snap.state == rebase_pr_snapshot.CLOSED:
        return UpdatePlan(action=Action.HOLD, hold_reason="pr_closed", **common)

    if strategy is Strategy.REBASE:
        if facts.merge_commits_from_trunk:
            return UpdatePlan(action=Action.HOLD, hold_reason="rebase_with_merges",
                              **common)
        return UpdatePlan(action=Action.REBASE, **common)
    if strategy is Strategy.MERGE:
        return UpdatePlan(action=Action.MERGE, **common)

    if facts.merge_commits_from_trunk:
        return UpdatePlan(action=Action.MERGE, **common)

    if (snap.lookup is LookupStatus.FOUND and snap.base_ref
            and snap.base_ref != facts.default_branch):
        if snap.review_activity:
            return UpdatePlan(action=Action.HOLD, hold_reason="ambiguous_base",
                              **common)
        return UpdatePlan(action=Action.REBASE, **common)

    if snap.lookup is LookupStatus.FOUND and snap.review_activity:
        return UpdatePlan(action=Action.MERGE, **common)

    return UpdatePlan(action=Action.REBASE, **common)


def gather(cwd: str, ctx: pr.context.ResolvedContext, *,
           fetch: bool = True, onto: str | None = None) -> UpdateFacts:
    """One snapshot read plus the git facts the chooser needs.

    ``fetch=False`` is ``--plan``: existing origin refs, no remote-tracking write.

    The remote tip is remembered *before* the fetch so a colleague's push
    pulled in by that fetch cannot satisfy the lease we later push under.
    ``onto`` overrides the target ref verbatim; otherwise it is
    ``origin/<resolved_base>``.
    """
    remembered = rebase_lease.remembered_tip(cwd, ctx.branch)
    if fetch:
        fetched = git.client.run("fetch", "origin", "--prune", cwd=cwd)
        if not fetched.ok:
            raise OperatorError(core.proc.failure_message(
                "git fetch origin failed", fetched))
        resolved = rebase_lease.resolve(cwd, ctx.branch, remembered)
        lease_expect: str | None = resolved.expect if resolved is not None else None
    else:
        lease_expect = remembered
    snapshot = rebase_pr_snapshot.fetch(cwd, ctx)
    default = git.topology.default_branch(cwd)
    base = pr.context.base_branch(ctx, known=snapshot.base_ref or "", cwd=cwd)
    target_ref = onto if onto else f"origin/{base}"
    merges = git.client.lines(
        "log", "--merges", "--format=%H", f"{target_ref}..HEAD", cwd=cwd,
    )
    remote_sha = git.client.out("rev-parse", f"origin/{ctx.branch}", cwd=cwd)
    return UpdateFacts(
        snapshot=snapshot,
        default_branch=default,
        merge_commits_from_trunk=bool(merges),
        remote_sha=remote_sha,
        resolved_base=base,
        target_ref=target_ref,
        lease_expect=lease_expect,
        remembered_tip=remembered,
    )
