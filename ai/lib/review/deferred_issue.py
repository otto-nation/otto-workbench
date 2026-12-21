"""The tracking issue a fix pass owes the threads it deferred.

A deferred thread is a reviewer's finding that nobody has answered and nobody
has fixed. The PR carries no record of it once the round closes, so this files
one: an issue listing every deferred thread, linked from a reply on each. What
makes it worth a module rather than a function is the failure mode — nothing
gets filed and the threads have no home — which is silent in four distinct
ways, and `IssueResult` exists so each of them reaches `pr status` instead of
only the trail.

Layer 6, beside `review.issue`, which owns issue creation and the
`CreatedIssue`/`IssueDelivery`/`IssueResult` vocabulary this reads. That
dependency is the whole reason this is not at layer 4 with the rest of the
comment pass: everything else it touches is `pr` (4) or below, so if those
types ever moved down, this module would follow them rather than stay.

What is not here: who decides a thread is deferred (`pr.triage`, `fix.comments`),
how the replies pointing at the issue are written (`pr.thread_replies`), and the
summary comment that renders the same deferral as a row
(`pr.summary_render`) — see `finalize_deferred` for the one ordering
dependency between that surface and this one.

`--track THREAD_ID` is repeatable and selects which deferred threads get filed;
`--track-all` selects every one and overrides any `--track` ids passed alongside
it (`TRACK_ALL`). Neither is implied by `--finish`. A thread is deferred because
the fix pass ran out of budget, not because anyone decided to postpone it, and
filing it posts a reply under the PR author's name saying a reviewer's finding
was triaged and postponed — so the selection is the user's, per thread. A
`--finish` logs the deferral ids it left unfiled (`report_unfiled_deferrals`),
whether the selection was empty or partial. Naming an id that is not a deferred
thread is an error rather than a silent skip (`validate_track`).

The team key is read from config alone (`issues.team`) — never inferred from the
branch. A provider that keys issues by team with that unset is recorded the same
way as a tracker that cannot create issues: owed while the gate is open, a
non-event on a draft run. The remedy is `otto-workbench config set issues.team
TEAM --project`.
"""

# doc-group: publishing

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import config.workbench_config
from config.workbench_config import IssueProvider
import core.log
import core.markdown
import core.publishing
from core.trail import Trail
import pr.context
import pr.follow_ups
import pr.permalinks
import pr.state
import pr.target
import pr.thread_replies
from pr.fix import FixOutcome
from pr.thread_models import CommentItem, ReportThread
import review.issue
from review.issue import CreatedIssue, IssueDelivery, IssueResult

# The columns of the tracking issue's table. Three, not the summary comment's
# four: this table is written and never read back, so it carries what a person
# needs to triage the backlog rather than what a parser needs to recover a row.
_TABLE_COLUMNS = ("Thread", "File", "Reason")


class TrackAll(frozenset):
    """Sentinel for --track-all: every id is selected.

    A frozenset subclass rather than a truthy string so `t.id in track` reads
    the same for the ordinary per-thread case and this one.
    """

    def __contains__(self, item) -> bool:
        return True

    def __bool__(self) -> bool:
        # Inherited from frozenset, this would be False: the instance holds no
        # elements. It selects every id, so reporting itself as empty is the
        # opposite of the truth for anyone who asks.
        return True


TRACK_ALL = TrackAll()


# The outcomes that leave a thread for someone to pick up. A deferral is a
# thread the pass put off and a needs-a-person is one it read and handed on;
# both end the cycle with work outstanding and nothing in the tracker, which is
# what filing exists to fix.
#
# DECLINED is deliberately absent. A decline is a judgement that the suggestion
# is not work — `run_fix_pass` drops declined findings from its work set on the
# same reasoning — so filing one would reopen as a backlog entry the thing the
# review just closed.
FILABLE_OUTCOMES = (FixOutcome.DEFERRED, FixOutcome.NEEDS_HUMAN)


def deferred_outcomes(state: pr.state.PRState) -> list:
    """Every outcome that left a thread outstanding, whatever became of it since.

    One reading of the record for the three questions asked of it — which
    threads to validate `--track` against, which to file, and which to report
    as unfiled. Spelled out at each site instead, the filter is three copies of
    one rule about what is filable, and the one that drifts is the one whose
    surface nobody was looking at.
    """
    return [o for o in state.fix.fix.items if o.outcome in FILABLE_OUTCOMES]


def filed_this_run(state: pr.state.PRState, track) -> frozenset[str]:
    """Ids this `--finish` just filed, so the summary treats them as answered.

    `report.threads` was fetched before `finalize_deferred` posted the
    "Needs a person: … Tracked in" replies, so GitHub as the renderer sees it
    still shows those threads unanswered. Only when an issue actually landed
    (`deferred_issue_id` set and not still pending) are the tracked ids an
    answer this run produced.
    """
    if not state.fix.deferred_issue_id or state.fix.deferred_issue_pending:
        return frozenset()
    return frozenset(o.id for o in deferred_outcomes(state) if o.id in track)


def validate_track(state: pr.state.PRState, track) -> bool:
    """False once it has said that --track named a thread that is not deferred.

    A typo'd id would otherwise be indistinguishable from a thread the tool
    chose not to file, and the user would read "filed nothing" as agreement.

    Runs against an empty snapshot too. An empty selection has no unknown ids
    and says nothing, so the guard costs an ordinary no-op run no noise while
    still catching the id that could never have matched.

    Reports rather than exits, matching `pr.settlement.settle_targets`: the
    caller owns the exit, so nothing here can end a process that called this
    in passing. The complaint is logged here rather than by the caller, which
    is why the callers that forward the `False` up — `finalize_deferred`,
    `closeout.finish_deferred_work` — log nothing themselves: the id that was
    wrong is known here and nowhere above.
    """
    if track is TRACK_ALL:
        return True
    unknown = set(track) - {o.id for o in deferred_outcomes(state)}
    if not unknown:
        return True
    core.log.error(f"--track named threads that are not outstanding: {sorted(unknown)}")
    return False


def finalize_deferred(
    state: pr.state.PRState,
    ctx: pr.context.ResolvedContext,
    threads_by_id: dict,
    trail: Trail | None = None,
    *,
    track=frozenset(),
) -> bool:
    """Create tracking issue and post deferred replies for threads named by --track.

    False once it has reported a `--track` id naming no deferred thread, having
    written nothing: the caller turns that into the exit status.

    Mutates `state` and leaves the save to the caller, which mutates the same
    object either side of this call. Reading the file again here and saving
    that copy would drop whatever the caller had already written.

    The issue id and url written at the end are read two ways, and the second
    is easy to miss: `pr.summary_publish.render_deferred_summary` renders the
    tracking-issue link into the summary comment's deferred rows, reading
    `state.fix.deferred_issue_id`/`_url` off the same in-memory object. It runs
    immediately after this in `--finish`, so **the summary's link exists only
    because this ran first**. Reordering the two, or giving the summary its own
    copy of the state, drops the link with nothing failing.

    `track` defaults to selecting nothing. Filing a thread on the tracking
    issue posts a reply, under the PR author's name, saying a reviewer's
    finding was triaged and postponed — a deferral is a decision someone makes
    per thread, never the fallback disposition for whatever a fix pass failed
    to fix.
    """
    # Validation precedes the empty-snapshot return rather than following it.
    # An id naming no deferred thread is an operator asking for something that
    # cannot happen, and an empty snapshot is the one case where nothing else
    # would say so — filing nothing there is indistinguishable from success.
    # The ordinary no-op stays silent on its own: no `--track` selects nothing,
    # so there is no unknown id to report.
    if not validate_track(state, track):
        return False

    if not state.fix.fix.items:
        return True

    # `reason` carries why the thread was held back, and it is the only column
    # in the tracking issue that distinguishes an agent that gave up from a
    # decision anyone made — so the outcome's reason lands there rather than in
    # the `reasoning` the reply templates read.
    deferred = [
        CommentItem.from_outcome(o, state.fix.reviewers.get(o.id, ""))
        for o in deferred_outcomes(state)
        if o.id in track
    ]
    if not deferred or not ctx.pr_number:
        return True

    result = create_or_update_deferred_issue(
        deferred, ctx.repo, ctx.pr_number, threads_by_id,
        ctx, state.fix.deferred_issue_id, trail,
        state.fix.deferred_issue_url,
    )
    issue = result.issue

    if issue.id:
        pr.thread_replies.post_deferred_replies(
            deferred, threads_by_id, ctx.repo, ctx.pr_number,
            issue.id, issue.url, ctx.require_worktree(), ctx.host,
            # A CommentItem is built from an outcome and does not carry one, so
            # the reply templates cannot tell a deferral from a thread handed to
            # a person without being told.
            outcomes={o.id: o.outcome for o in deferred_outcomes(state)},
        )

    state.fix.deferred_issue_id = issue.id
    state.fix.deferred_issue_url = issue.url
    # An issue that was owed and did not get filed leaves these threads pointing
    # at something that does not exist. The trail records that too, but nobody
    # reads the trail to decide whether a PR is safe to merge — they read
    # `pr status`, which reads this.
    state.fix.deferred_issue_pending = result.owed

    if issue.id:
        _record_in_ledger(state, ctx, issue, len(deferred), trail)
    return True


def _record_in_ledger(
    state: pr.state.PRState,
    ctx: pr.context.ResolvedContext,
    issue,
    thread_count: int,
    trail: Trail | None,
) -> None:
    """Record the tracking issue in the branch's follow-up ledger.

    Beside the three `state.fix.deferred_issue_*` writes rather than instead of
    them: those have cycle-scoped merge semantics `FixSummary.merge_into` builds
    by hand, and they are what stops a second deferred round opening a duplicate
    issue. The ledger is the record of what this branch deferred; those three
    are the dedupe key for one aggregate issue. Neither is derived from the
    other, so both are written.

    Both trail ids are recorded. This runs inside `pr comments --finish`, which
    is usually a subprocess of something else, so the leaf invocation alone will
    not correlate the filing back to the command a person ran.
    """
    # str(), because `worktree_root` is legitimately None for a bare repo and
    # `load_issue_provider` resolves config relative to a path. A missing
    # worktree falls back to the machine-wide scope, which is the same answer
    # the filing itself just used.
    wt = str(ctx.worktree_root) if ctx.worktree_root else None
    provider = review.issue.load_issue_provider(wt).name
    try:
        ref = pr.follow_ups.IssueRef(
            provider=IssueProvider(provider), id=issue.id, url=issue.url,
        )
    except ValueError:
        # An unconfigured or unknown tracker filed nothing we can name. The
        # issue exists either way, so the omission is reported rather than
        # raised past a filing that already happened.
        core.log.warn(f"not recording follow-up {issue.id}: unknown provider {provider!r}")
        return
    entry = pr.follow_ups.FollowUp(
        ref=ref,
        title=f"deferred review comments — PR #{ctx.pr_number}",
        source=pr.follow_ups.FollowUpSource.PR_COMMENTS,
        filed_at=pr.state.now_iso(),
        head_sha=state.identity.head_sha,
        invocation=trail.invocation if trail else "",
        trail_root=trail.root if trail else "",
        reason=f"{thread_count} review thread(s) deferred rather than fixed",
    )
    pr.state.apply(state, pr.follow_ups.FollowUpDomain(
        entries=[entry], updated_at=pr.state.now_iso(),
    ))


@dataclass(frozen=True)
class FollowUpSpec:
    """One parsed `--follow-up` value."""
    ref_id: str
    title: str


def parse_follow_up_spec(spec: str) -> FollowUpSpec:
    """`ID` or `ID=TITLE` as `--follow-up` takes it. An empty id is refused by the caller."""
    ref_id, _, title = spec.partition("=")
    return FollowUpSpec(ref_id.strip(), title.strip())


def validate_follow_up_specs(specs, provider: IssueProvider | None = None) -> list[FollowUpSpec] | None:
    """The parsed `--follow-up` specs, or None once one names no issue."""
    parsed = []
    for spec in specs:
        item = parse_follow_up_spec(spec)
        if provider is IssueProvider.GITHUB:
            item = FollowUpSpec(item.ref_id.lstrip("#"), item.title)
        parsed.append(item)
    blank = [spec for spec, item in zip(specs, parsed) if not item.ref_id]
    if blank:
        core.log.error(f"--follow-up needs an issue id, got: {', '.join(repr(b) for b in blank)}")
        return None
    return parsed


def resolve_follow_up_specs(ctx, specs):
    """`(provider, parsed)` for `--follow-up` specs, or None after logging a refusal."""
    if validate_follow_up_specs(specs) is None:
        return None
    if not specs:
        return IssueProvider.GITHUB, []
    wt = str(ctx.worktree_root) if ctx.worktree_root else None
    provider = review.issue.load_issue_provider(wt).name
    try:
        provider_enum = IssueProvider(provider)
    except ValueError:
        core.log.error(f"--follow-up: unknown issue tracker {provider!r}; set issues.provider")
        return None
    parsed = validate_follow_up_specs(specs, provider_enum)
    if parsed is None:
        return None
    return provider_enum, parsed


def record_existing_follow_ups(
    state: pr.state.PRState,
    ctx: pr.context.ResolvedContext,
    specs,
    trail: Trail | None = None,
) -> bool:
    """Record issues that already exist as this branch's follow-ups.

    The ledger's only other writer files an issue of its own, so a follow-up
    that lives in a rollup someone else opened, or that was filed by hand, never
    reached the PR description. This is the same entry for it. False once a spec
    names no issue, having written nothing, so the caller turns it into the exit
    status.

    Mutates `state` and leaves the save to the caller, as `finalize_deferred`
    does.
    """
    resolved = resolve_follow_up_specs(ctx, specs)
    if resolved is None:
        return False
    provider_enum, parsed = resolved
    if not parsed:
        return True
    existing = {
        (e.ref.provider, e.ref.render()): e for e in state.follow_ups.entries
    }
    entries = []
    for item in parsed:
        ref_id, title = item.ref_id, item.title
        ref = pr.follow_ups.IssueRef(provider=provider_enum, id=ref_id)
        was = existing.get((provider_enum, ref.render()))
        if was is not None:
            ref = pr.follow_ups.IssueRef(provider=provider_enum, id=ref_id, url=was.ref.url)
        entries.append(pr.follow_ups.FollowUp(
            ref=ref,
            title=title or (was.title if was else "follow-up from PR review"),
            source=pr.follow_ups.FollowUpSource.PR_COMMENTS,
            filed_at=pr.state.now_iso(),
            head_sha=state.identity.head_sha,
            invocation=trail.invocation if trail else "",
            trail_root=trail.root if trail else "",
            reason="named with --follow-up at --finish",
        ))
    pr.state.apply(state, pr.follow_ups.FollowUpDomain(
        entries=entries, updated_at=pr.state.now_iso(),
    ))
    return True


def report_unfiled_deferrals(state: pr.state.PRState, track) -> None:
    """Name the deferrals nobody asked to file, so the omission is visible.

    Filing nothing is the correct default, but a silent nothing reads as "there
    was nothing to file". List the ids so the user can pass the ones they meant.

    Membership, not truthiness: a partial selection leaves the unnamed threads
    just as unfiled as no selection does, and they are the easiest ones to lose
    — the run reports success for the few that were named.

    Runs after `finalize_deferred` so a typo'd `--track` is reported by
    `validate_track` before this prints a list the operator would read as the
    whole story.
    """
    still = [o for o in deferred_outcomes(state) if o.id not in track]
    if not still:
        return
    core.log.info(
        f"{len(still)} deferred thread(s) not filed — pass --track <id> for "
        f"each one to track, or --track-all: {', '.join(o.id for o in still)}"
    )


def build_deferred_issue_body(
    deferred: list[CommentItem],
    repo: str,
    pr_number: int,
    threads_by_id: dict[str, ReportThread],
    host: str = "",
) -> str:
    """Build markdown description for the deferred threads tracking issue.

    Unlike the summary comment this body is written and never read back, so
    nothing here has to survive a round trip and the wordings carry no parse
    contract. The pipe escaping is still load-bearing for an ordinary reason: a
    reason or summary containing one would shift every later cell and render
    the backlog as a broken table.

    *host* is the forge to link the PR on; empty renders public GitHub, which is
    what this body carried before the parameter existed. It reaches the thread
    cells too, so a row's link and the heading above it name the same forge —
    an issue mixing the two would send a reader to a host the repo is not on.
    """
    pr_url = f"{pr.target.forge_base_url(host)}/{repo}/pull/{pr_number}"
    parts = [
        f"## Deferred Review Comments — [PR #{pr_number}]({pr_url})",
        "",
        core.markdown.render_row(list(_TABLE_COLUMNS)),
        core.markdown.table_divider(len(_TABLE_COLUMNS)),
    ]
    for entry in deferred:
        file_cell = f"`{entry.file}:{entry.line}`" if entry.file else "—"
        parts.append(core.markdown.render_row([
            pr.permalinks.thread_cell(entry, threads_by_id, repo, pr_number, host),
            file_cell,
            core.markdown.escape_cell(entry.reason or "—"),
        ]))
    parts.append("")
    return "\n".join(parts)


def update_deferred_issue(
    provider: str, issue_id: str, body: str, repo: str, opts: dict | None,
    cwd: str | Path | None = None, host: str = "",
) -> IssueResult:
    """Refresh the tracking issue that already exists for this cycle.

    Filed either way: an update that did not land leaves the issue stale rather
    than missing, so the deferred threads still have the home the closeout debt
    exists to insist on.

    ``cwd`` is the checkout the Linear body is judged against. ``None`` is
    the process cwd.
    """
    ok = review.issue.update_issue(
        provider, issue_id, body, repo=repo, opts=opts, cwd=cwd, host=host,
    )
    if not ok:
        core.log.error(f"Failed to update deferred issue {issue_id}")
        return IssueResult(IssueDelivery.FILED, CreatedIssue(id=issue_id))
    url = review.issue.get_issue_url(provider, issue_id)
    return IssueResult(IssueDelivery.FILED, CreatedIssue(id=issue_id, url=url))


def _no_team_key(
    provider: str, trail: Trail | None, *, publishing_open: bool,
) -> IssueResult:
    """Report a tracker this run cannot address, and say what it costs.

    A provider that keys issues by team with no team to name is a fourth route
    to the outcome the closeout debt exists to catch: nothing gets filed and the
    deferred threads have no home. So it is owed while the gate is open, and a
    non-event while it is shut — a draft run has failed at nothing it would
    otherwise have attempted.

    The key comes from configuration alone, so the remediation is one command
    and the message names it. Both wordings spell the command rather than the
    file: told only the key, a reader writes the config by hand under whatever
    name the worktree in front of them happens to use, while the command is
    what checks that name against the workbench doing the reading.
    """
    remedy = (
        f"run otto-workbench config set {config.workbench_config.ISSUE_TEAM_KEY} TEAM --project"
    )
    if not publishing_open:
        core.log.dim(
            f"No team key for {provider} issue creation — skipping;"
            f" to file these, {remedy}",
        )
        if trail:
            trail.info("deferred_issue", "skipped — no team key")
        return IssueResult(IssueDelivery.SKIPPED)

    core.log.error(
        f"No team key for {provider} — deferred tracking issue not filed;"
        f" {remedy}",
    )
    if trail:
        trail.error("deferred_issue", "no team key")
    return IssueResult(IssueDelivery.UNDELIVERED)


def create_deferred_issue(
    provider: str,
    body: str,
    ctx: pr.context.ResolvedContext,
    repo: str,
    pr_number: int,
    opts: dict | None,
    trail: Trail | None,
    *,
    publishing_open: bool,
) -> IssueResult:
    # Kept for the tracker's own use rather than for the team key: Linear takes
    # it as `--parent`, so the tracking issue hangs off whatever issue the
    # branch names.
    parent_id = review.issue.extract_issue_id(provider, ctx.branch)
    # The team comes from configuration and nowhere else. Splitting it out of a
    # parent issue id made filing depend on what the run was invoked against
    # rather than on how the repo is configured, and assumed an id format that
    # `needs_team_key` deliberately keeps as a per-provider fact.
    team = (opts or {}).get("team", "")
    if not team and review.issue.needs_team_key(provider):
        return _no_team_key(provider, trail, publishing_open=publishing_open)

    title = f"fix(review): deferred review comments — PR #{pr_number}"
    result = review.issue.create_issue(
        provider, team, title, body, parent_id=parent_id, repo=repo, opts=opts,
        cwd=ctx.worktree_root if ctx.worktree_root else None,
        host=ctx.host,
    )
    if result.filed:
        if trail:
            trail.info(
                "deferred_issue",
                f"created {result.issue.id}",
                data={"url": result.issue.url},
            )
        return result
    if result.owed:
        core.log.error("Failed to create deferred tracking issue")
        if trail:
            trail.error("deferred_issue", "creation failed")
        return result

    # The publishing gate declined the write, which is the gate working. Saying
    # it failed here would put a spurious error in the closeout `pr status`
    # reads, on every draft run.
    core.log.dim("Deferred tracking issue not filed — publishing is off")
    if trail:
        trail.info("deferred_issue", "skipped — publishing off")
    return result


def create_or_update_deferred_issue(
    deferred: list[CommentItem],
    repo: str,
    pr_number: int,
    threads_by_id: dict[str, ReportThread],
    ctx: pr.context.ResolvedContext,
    existing_issue_id: str,
    trail: Trail | None,
    existing_issue_url: str = "",
) -> IssueResult:
    """Create or update the deferred threads tracking issue.

    Reports whether the issue was delivered, not only what it produced: the
    caller records an owed-and-unfiled issue in state, which is what puts it in
    front of `pr status` instead of leaving it in the trail alone.
    """
    if not deferred:
        return IssueResult(IssueDelivery.SKIPPED, CreatedIssue(id=existing_issue_id))

    worktree = str(ctx.require_worktree())
    publishing_open = core.publishing.enabled()
    # A draft run files nothing — create_issue gates on publishing.enabled() —
    # so asking which tracker to file to would be a question with no consequence.
    if publishing_open:
        provider_info = review.issue.ensure_issue_provider(worktree)
    else:
        provider_info = review.issue.load_issue_provider(worktree)
    if not provider_info.resolved:
        # ensure_issue_provider has already said why. The delivery is what the
        # caller records, and what `pr status` reads: with the gate open the
        # deferred threads are owed an issue nothing can file, while a draft run
        # has failed at nothing it would otherwise have attempted.
        if trail and publishing_open:
            trail.error("deferred_issue", "no issue tracker configured")
        elif trail:
            trail.info("deferred_issue", "skipped — no issue tracker configured")
        return IssueResult(
            IssueDelivery.UNDELIVERED if publishing_open else IssueDelivery.SKIPPED,
        )
    provider = provider_info.name

    # Before the issue is built rather than after it is filed: the body below
    # links the PR on the origin's forge while the filing goes to the tracker's,
    # so a disagreement between them is visible in what this call produces.
    #
    # `ctx.host` rather than a sidecar's, unlike `review-post`: this runs inside
    # the process that resolved the target, so the live remote is the freshest
    # answer available and no file has to carry it. The sidecar exists for the
    # one caller that cannot ask — a `review-post` spawned with a review file
    # and no remote — and reaching for it here would prefer a recorded answer
    # over a current one.
    mismatch = review.issue.warn_on_host_mismatch(
        provider, provider_info.options, ctx.host,
    )
    # Logged on an update too, not only on creation. A mismatch is a live
    # property of the configuration rather than an event at filing time, and the
    # run that acts on it is the one that needs telling — an operator reading
    # today's output should not have to find the run that first created the
    # issue to learn its links point at another instance.
    if mismatch and trail:
        trail.warn("deferred_issue", mismatch)

    body = build_deferred_issue_body(
        deferred, repo, pr_number, threads_by_id, ctx.host,
    )

    if existing_issue_id:
        updated = update_deferred_issue(
            provider, existing_issue_id, body, repo, provider_info.options,
            cwd=worktree, host=ctx.host,
        )
        return IssueResult(updated.delivery, CreatedIssue(
            id=updated.issue.id, url=updated.issue.url or existing_issue_url,
        ))

    return create_deferred_issue(
        provider, body, ctx, repo, pr_number, provider_info.options, trail,
        publishing_open=publishing_open,
    )
