"""One row of the summary table: its cells, and the Action cell that grades it.

A row is built as cells and rendered from them, in two steps rather than one.
The cells are what the row's identity is derived from — see
`summary_model.row_key_from_cells` — so a caller that needs both takes the
cells once and gets a row and a key that cannot disagree. Rendering straight to
markdown and reading the key back out of it is what this shape replaces.

The Action cell is the graded half of the row. Which cell a thread earns is
decided here; what the cell *says* belongs to `summary_model.ActionCell`, which
is the one declaration the builders below write and the parse side reads back
out of the published comment. A builder names a member or calls one of its two
formatters, and never spells a wording of its own — a wording with no member
behind it reads as hand-written, and freezes its row at whatever the published
comment already said.
"""

# doc-group: publishing

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import core.markdown
from git.land import CommitStatus
import pr.attribution
import pr.permalinks
import pr.published_record
import pr.summary_model
from pr.fix import FixOutcome
from pr.summary_model import ActionCell
from pr.thread_models import CommentItem, ReportThread


def fixed_status_text(
    cp: pr.attribution.CommitPushResult, repo: str, host: str = "",
) -> str:
    """Human-readable status for fixed threads in the summary table."""
    if cp.sha and cp.status == CommitStatus.PUSHED:
        return ActionCell.fixed_in(cp.sha, repo, host)
    if cp.status == CommitStatus.NO_CHANGES:
        # "A fix was applied" and "nothing was committed" contradict each other,
        # and which half is wrong is not knowable from here — a hook may have
        # rejected the commit, or the edit may have been a no-op. Publishing the
        # confident reading ("no commit needed") over a rejected commit asserts
        # more than is known, so the cell states only what is certain.
        return ActionCell.UNATTRIBUTED
    if cp.status == CommitStatus.COMMIT_FAILED:
        return ActionCell.COMMIT_FAILED
    if cp.status == CommitStatus.RECONCILED:
        if cp.sha:
            return ActionCell.addressed_in(cp.sha, repo, host)
        return ActionCell.UNATTRIBUTED
    # Both callers refuse to render an unpushed commit, so these four are not
    # reachable today. They are spelled out anyway: the fallback below reads as
    # "not done yet", which would be a false claim about a commit that exists
    # and is only waiting to be published.
    if cp.status == CommitStatus.PUSH_HELD:
        return ActionCell.PUSH_HELD
    if cp.status == CommitStatus.PUSH_FAILED:
        return ActionCell.PUSH_FAILED
    if cp.status == CommitStatus.PUSH_LOST:
        return ActionCell.PUSH_LOST
    if cp.status == CommitStatus.PUSH_UNVERIFIED:
        return ActionCell.PUSH_UNVERIFIED
    return ActionCell.PENDING


def settled_outside_the_pass(entry: CommentItem, cp: pr.attribution.CommitPushResult) -> bool:
    """Whether this fixed row's work landed where the running pass cannot name it.

    Two ways that happens and one cell for both. The record says so — reconciled
    at drain time, or recorded by the operator with `--settle` — or the branch
    does, HEAD having moved past the fix snapshot onto a commit no reviewer can
    be sent to.

    Asked by the renderer and by the warning that counts what the renderer is
    about to publish, so the table and the count beneath it cannot disagree
    about which rows assert a fix the branch does not account for. The warning
    used to compare the rendered cell text, which made a reworded cell a silent
    change to what gets warned about.
    """
    return pr.attribution.handled_outside(entry) or cp.status == CommitStatus.RECONCILED


def fixed_status_for(
    entry: CommentItem,
    cp: pr.attribution.CommitPushResult,
    repo: str,
    history: pr.attribution.AddressingHistory | None = None,
    thread: ReportThread | None = None,
    host: str = "",
) -> str:
    """Status cell for one fixed row, rendering what `attribution.attribute_commit` allows.

    The row asks the resolver which commit carries it and renders that answer;
    it does not reach past the resolver for a SHA. Falling through to the
    pass-level text is only correct when the resolver says the pass's own
    commit is the whole story for this row — otherwise that text credits the
    running pass for work landed in an earlier round, or by an operator across
    several commits it cannot tell apart.

    `history` is what lets the row be told apart in that last case. Without it
    the cell reads the same as before; the thread reply has always passed one,
    so a table built without it contradicts the reply posted beside it.
    """
    attributed = pr.attribution.attribute_commit(entry, cp, history, thread)
    if attributed.cited:
        # Only the cited cell carries the hedge. The others already withhold the
        # claim for a different reason — they cannot name a commit at all — and
        # stacking a second caveat on those would say less, not more.
        return ActionCell.fixed_in(
            attributed.sha, repo, host, verified=entry.verified,
            answer=entry.answer)
    # A row settled outside the pass landed in a commit this run could not
    # resolve. That is true of the row whatever the running pass did, so it is
    # answered before the pass-level text gets a say.
    if settled_outside_the_pass(entry, cp):
        # Do not reach past the resolver for entry.commit_sha: when that field
        # is set and attributed.sha is empty, attribute_commit withheld the SHA
        # because it is unpushed. Citing it here would 404.
        return ActionCell.with_answer(ActionCell.UNATTRIBUTED, entry.answer)
    if attributed.claim is pr.attribution.CommitClaim.PASS:
        return ActionCell.with_answer(
            fixed_status_text(cp, repo, host), entry.answer)
    return ActionCell.with_answer(ActionCell.UNATTRIBUTED, entry.answer)


def addressed_status_for(
    framing: pr.attribution.AddressedFraming,
    *,
    sha: str,
    repo: str,
    host: str = "",
    verified: bool | None = None,
) -> str:
    """Status cell for one satisfied row, in the framing its history earned.

    A row whose code became true after the review comment reports as a fix,
    because that is what it was — the same question the thread reply asks, read
    through the same resolver so the table and the reply cannot say different
    things about one thread. Both cells name a commit: the tree that satisfies
    the comment, not a line-history guess at who wrote the line.
    """
    if framing.in_response:
        if sha:
            return ActionCell.fixed_in(sha, repo, host, verified=verified)
        return ActionCell.UNATTRIBUTED
    if sha:
        return ActionCell.addressed_in(sha, repo, host, verified=verified)
    # No SHA to permalink. The opening is the cell; do not name HEAD unlinked.
    return ActionCell.ADDRESSED_IN


def row_cells_for(
    entry: CommentItem, status: str,
    threads_by_id: dict[str, ReportThread], repo: str, pr_number: int,
    head_sha: str = "",
    wt_path: Path | None = None,
    host: str = "",
) -> list[str]:
    """The cells of one summary table row, in column order.

    The file cell is a permalink whenever a SHA is known — every claim the table
    makes should be one line away from the code that backs it. The line anchor
    is kept only where it still holds in that SHA, on the same terms as a reply's
    link: see `permalinks.anchored_line`.

    Cells rather than a rendered row, because the row's identity is derived from
    them: `summary_model.row_key_from_cells` reads what this returns, and
    `render_row` turns the same list into markdown. A caller taking both gets an
    identity for the row it is actually publishing. The alternative this
    replaced — render, then parse the row back to recover its key — made every
    change to how a cell renders a silent change to row identity.

    ceiling: `status` is a plain `str`, so what the vocabulary guarantees is
    "every cell the builders in this module write opens with a registered
    opening", not "every cell the table carries does" — a caller can still pass
    a literal straight past `summary_model.ActionCell`. The sweep test over the
    builders is what closes that gap. Upgrade trigger: if a literal Action cell
    ever reaches a published table again, type this parameter as `ActionCell`
    so a bare string cannot be passed at all.
    """
    summary = pr.permalinks.thread_cell(entry, threads_by_id, repo, pr_number, host)
    reviewer = f"@{entry.reviewer}" if entry.reviewer else "—"
    if entry.file and head_sha:
        path = pr.permalinks.repo_path(entry.file, head_sha, wt_path)
        anchor = pr.permalinks.anchored_line(entry, path, entry.line, head_sha, wt_path)
        label = f"{path}:{anchor}" if anchor else path
        url = pr.permalinks.blob_permalink(repo, head_sha, path, anchor, host)
        file_loc = f"[`{label}`]({url})"
    elif entry.file and entry.line:
        file_loc = f"`{entry.file}:{entry.line}`"
    elif entry.file:
        file_loc = f"`{entry.file}`"
    else:
        file_loc = "—"
    return [summary, reviewer, file_loc, core.markdown.escape_cell(status)]


def render_row(cells: list[str]) -> str:
    """One summary row, from its cells.

    Kept apart from `row_cells_for` so the cells can be keyed before they are
    rendered. The rendering itself is `markdown.render_row`'s, beside the
    `row_cells` that reads it back — a row this writes is split by that
    splitter on the next round, so where the padding goes is one decision.
    """
    return core.markdown.render_row(cells)


@dataclass(frozen=True)
class MarkedRow:
    """A row as published, and the hashed key its marker declares."""

    line: str
    key: str


def record_for_cells(
    cells: list[str], outcome: FixOutcome | None,
) -> pr.published_record.RowRecord:
    """The record a row built from `cells` declares, keys hashed.

    The fold keys go on comment-item rows only, since only those can be folded
    into a thread row, and only one of them: an item with a line is folded on
    its location, and only an item with none falls back to its text — the same
    order `summary_scope.carried_over_rows` asks in.
    """
    row = " | ".join(cells)
    location = text_key = ""
    if pr.summary_model.ITEM_ANCHOR_RE.search(row):
        location = pr.published_record.fingerprint(
            pr.summary_model.location_from_cells(cells))
        if not location:
            text_key = pr.published_record.fingerprint(
                pr.summary_model.text_key_from_cells(cells))
    return pr.published_record.RowRecord(
        key=pr.published_record.fingerprint(pr.summary_model.row_key_from_cells(cells)),
        location=location,
        text_key=text_key,
        outcome=outcome,
    )


def marked_row(
    cells: list[str], status: str, outcome: FixOutcome | None = None,
) -> MarkedRow:
    """One row as it is published: rendered, and marked as ours.

    The key and the fold keys are derived from the cells before they become
    markdown, and written into the row so a later round reads them back instead
    of re-deriving them from text a person may have changed.

    `outcome` is the bucket that rendered the row. The Action cell is a
    citation (`Addressed in <sha>` / `Fixed in <sha>`) and several buckets
    share a wording, so the marker cannot be recovered from the cell text.
    """
    record = record_for_cells(
        cells, outcome if outcome is not None else pr.summary_model.action_outcome(status),
    )
    line = pr.published_record.mark_row(render_row(cells), record, ours=True)
    return MarkedRow(line, record.key)
