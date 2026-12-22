"""What a set of counts means, and the review a run without an agent writes.

The policy layer over `review.document`: the verdict is derived from the
findings, status and mode (`resolve_review_verdict` takes a record and meta),
how that reads in one generated line (`verdict_line`), and the Summary a
mechanically merged review carries when no synthesis agent produced one.

Kept apart from the document itself because the document is a shape and this is
a judgement — a stored review reads the same way whatever this module decides.

A review where no group reported — every agent failed, so its header says
`status: error` — states no verdict: its empty tally means nothing was read,
not that nothing was found. On review.md the generated line closes the Summary
with `NO_RUN_VERDICT`; `pr review` exits 1 once it has shown and recorded it.
A partial run states only a blocking verdict (none in place of Approve) and
exits 0, since the surviving findings are real. Incomplete coverage does the
same: a PR review whose File Triage or requested focus is unfinished cannot
vouch, so Approve is withheld and the line names the gaps. A blocking verdict
stands, with a coverage tail. A self-review states none:
`resolve_review_verdict` and `verdict_line` both consult `_is_self_review`.
"""

# doc-group: pipeline

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import replace

from core.phases import Mode
from pr.domains import ReviewStatus, ReviewVerdict
from review.document import ReviewDocument
from review.record import Disposition, ReviewRecord
from review.types import CoverageGap, CoverageGapKind, ReviewMeta, SEVERITIES, SEVERITY_MUST, SEVERITY_SHOULD
from core.text import plural


def open_counts(doc: ReviewDocument | None) -> dict[str, int]:
    """How many outstanding findings of each severity `doc` declares, zeroed when absent.

    The one place a review that was never written is read as one that found
    nothing. A caller reporting counts has no separate answer for absent — a
    listing prints zeroes either way — so the substitution is made once here
    rather than restated at every reader.
    """
    if doc is None:
        return {s.key: 0 for s in SEVERITIES}
    return doc.open_counts


def declined_counts(doc: ReviewDocument | None) -> dict[str, int]:
    """How many of `open_counts`' findings are declined, by severity key, zeroed when absent.

    A subset of `open_counts` by construction — both read `ReviewRecord.unfixed` —
    so a declined finding is one the ledger still counts, never one it dropped.
    """
    tally: Counter[str] = Counter()
    if doc is not None and doc.record is not None:
        tally.update(f.severity for f in doc.record.unfixed if f.disposition is Disposition.DECLINED)
    return {s.key: tally[s.key] for s in SEVERITIES}


def counts_prose(counts: dict[str, int]) -> str:
    """A tally read out as prose — `2 must-fix, 1 nit` — or "" when it is empty.

    Severities in the order `SEVERITIES` declares them, and one the review has
    none of is left out rather than written as a zero. A caller that needs a
    sentence when the tally is empty writes that sentence itself.
    """
    return ", ".join(f"{counts[s.key]} {s.label}" for s in SEVERITIES if counts.get(s.key))


# What a partial run with nothing blocking open states. An incomplete run
# cannot vouch that nothing blocks.
PARTIAL_VERDICT = (
    "Review incomplete: part of this review did not run, so it cannot vouch "
    "that nothing blocks. See Agent Failures for what was not assessed."
)

# What a run where no group reported states. Distinct from `PARTIAL_VERDICT`
# because "part of this review" understates a run with nothing in it.
NO_RUN_VERDICT = (
    "No part of this review ran. See Agent Failures for why."
)

# The sentence a partial run's blocking verdict ends with.
PARTIAL_NOTE = (
    "Review incomplete: see Agent Failures for what was not assessed."
)

# What a would-approve run with unfinished coverage states instead of Approve.
COVERAGE_WITHHELD = "Approve withheld — incomplete coverage: {gaps}."

# The sentence a blocking verdict with unfinished coverage ends with.
COVERAGE_NOTE = "Coverage incomplete: {gaps}."


_MAX_NAMES = 5

def _named(subjects: Sequence[str]) -> str:
    if len(subjects) <= _MAX_NAMES:
        return ", ".join(subjects)
    shown = subjects[:_MAX_NAMES]
    more = len(subjects) - _MAX_NAMES
    return f"{', '.join(shown)} and {more} more"


def gaps_prose(gaps: Sequence[CoverageGap]) -> str:
    """The coverage clause the verdict line names, or "" when there are no gaps.

    At most five subjects are listed, then "and N more".
    """
    untriaged = [g.subject for g in gaps if g.kind == CoverageGapKind.UNTRIAGED]
    focus = [g.subject for g in gaps if g.kind == CoverageGapKind.FOCUS_UNASSESSED]
    parts: list[str] = []
    if untriaged:
        n = len(untriaged)
        noun = "file" if n == 1 else "files"
        parts.append(f"no triage entry for {n} changed {noun} ({_named(untriaged)})")
    for subject in focus:
        parts.append(f"requested focus {subject} not assessed")
    return "; ".join(parts)


def _is_self_review(meta: ReviewMeta) -> bool:
    return meta.mode is Mode.SELF


def resolve_review_verdict(record: ReviewRecord, meta: ReviewMeta) -> ReviewVerdict | None:
    """The verdict a review states, from its findings, how its run ended and its mode.

    None for a self-review (advisory: nothing to approve or block) and for a run
    `meta.status` records as error (nothing ran, so its empty tally is not a clean
    one). Otherwise any open must-fix asks for changes and any open should-fix needs
    discussion, a partial run included: the blockers it found are real. Nothing open
    approves, except on a partial run, which states none — an incomplete run cannot
    vouch for the absence of findings. Incomplete coverage (`meta.coverage_gaps`)
    withholds Approve the same way: the review cannot vouch that every required
    file and requested focus was assessed. Open is `ReviewRecord.unfixed`: only a
    fixed finding closes. Nothing an agent wrote is read.
    """
    if _is_self_review(meta) or meta.status is ReviewStatus.ERROR:
        return None
    counts = record.open_counts
    verdict = ReviewVerdict.from_counts(counts[SEVERITY_MUST], counts[SEVERITY_SHOULD])
    # A partial run may have left files unread: the blockers it found stand, but it
    # cannot vouch that nothing blocks.
    if verdict is ReviewVerdict.APPROVE and meta.status is ReviewStatus.PARTIAL:
        return None
    if verdict is ReviewVerdict.APPROVE and meta.coverage_gaps:
        return None
    return verdict


def _rationale(record: ReviewRecord) -> str:
    blocking = [f for f in record.unfixed if f.severity in (SEVERITY_MUST, SEVERITY_SHOULD)]
    if not blocking:
        return "No must-fix or should-fix finding is open."
    declined = Counter(f.severity for f in blocking if f.disposition is Disposition.DECLINED)
    still = Counter(f.severity for f in blocking if f.disposition is not Disposition.DECLINED)
    parts = [f"{counts_prose(still)} open"] if still else []
    parts += [f"{counts_prose(declined)} declined, still counted"] if declined else []
    return "; ".join(parts) + "."


def verdict_line(record: ReviewRecord, meta: ReviewMeta) -> str:
    """The one line review.md and `pr status` state the verdict in; "" for a self-review.

    `**Verdict: Needs discussion.** 1 should-fix open.` — the rationale counts rather
    than naming IDs, because record IDs restart each round. An error run,
    and a partial run with nothing blocking open, say why they state none; a partial
    run's blocking verdict says the review is incomplete. Incomplete coverage
    withholds Approve and names the gaps; a blocking verdict keeps its line and
    takes a coverage tail. The GitHub comment uses `comment_verdict_line`.
    """
    if _is_self_review(meta):
        return ""
    if meta.status is ReviewStatus.ERROR:
        return f"**No verdict.** {NO_RUN_VERDICT}"
    verdict = resolve_review_verdict(record, meta)
    gaps = gaps_prose(meta.coverage_gaps)
    coverage_tail = f" {COVERAGE_NOTE.format(gaps=gaps)}" if gaps else ""
    if verdict is None:
        if meta.status is ReviewStatus.PARTIAL:
            return f"**No verdict.** {PARTIAL_VERDICT}{coverage_tail}"
        if gaps:
            return f"**No verdict.** {COVERAGE_WITHHELD.format(gaps=gaps)}"
        return f"**No verdict.** {PARTIAL_VERDICT}"
    tail = f" {PARTIAL_NOTE}" if meta.status is ReviewStatus.PARTIAL else ""
    return f"**Verdict: {verdict.prose}.** {_rationale(record)}{tail}{coverage_tail}"


def _declined_as_fixed(record: ReviewRecord) -> ReviewRecord:
    return replace(record, findings=tuple(
        replace(f, disposition=Disposition.FIXED)
        if f.disposition is Disposition.DECLINED else f
        for f in record.findings
    ))


def resolve_comment_verdict(record: ReviewRecord, meta: ReviewMeta) -> ReviewVerdict | None:
    """The verdict the GitHub comment states; declined findings do not block Approve.

    `resolve_review_verdict` is the operator ledger — declined still counts. The
    GitHub body asks the author for work; a declined finding is not that.
    `--publish verdict` reads this function; the body's verdict line
    (`comment_verdict_line`) shares `_declined_as_fixed` with it.
    """
    return resolve_review_verdict(_declined_as_fixed(record), meta)


def comment_verdict_line(record: ReviewRecord, meta: ReviewMeta) -> str:
    """The verdict line the GitHub comment states, from `resolve_comment_verdict`'s record.

    `verdict_line` is the operator ledger — declined still counts, so a declined
    must-fix cannot become Approve on review.md or `pr status`.
    """
    return verdict_line(_declined_as_fixed(record), meta)


# What the Summary says when no synthesis agent wrote the review — the
# `summary_note` a caller of `build_mechanical_record` hands in. Each names why
# synthesis did not produce the document, because a reader who cannot tell a
# failed agent from one nobody asked to run reads the same review two ways.
FALLBACK_SUMMARY = "Synthesis agent failed — findings below are from individual group reviews."
SKIPPED_SUMMARY = "Synthesis skipped by --no-synthesis — findings below are from individual group reviews."
BUDGET_SUMMARY = (
    "Synthesis did not run — the cost budget was reached first. "
    "Findings below are from individual group reviews."
)
CLEAN_SUMMARY = "Synthesis did not run — no group reported a finding."
NO_CHANGES_SUMMARY = (
    "No agent ran — the author has committed nothing since the prior review. "
    "Its findings are carried forward below unchanged."
)
SETTLED_SUMMARY = (
    "Synthesis did not run — no group reported a new finding, and every prior "
    "finding was settled without it."
)


def _summary_lead(counts: dict[str, int], *, group_count: int, summary_note: str,
                  file_count: int, groups_reported: int | None) -> str:
    """The one-sentence scope and reason a mechanical Summary opens with."""
    total = sum(counts.values())
    count_summary = f"{total} finding{plural(total)}" if total else "No findings"
    # Nothing reported is not the same as nothing found, and the tally cannot
    # tell them apart: both are zero. Saying "No findings" for a run where
    # every group died is the review claiming a clean read of source no agent
    # opened — the one sentence a reader acts on before reaching the failures
    # table underneath it.
    if groups_reported == 0 and group_count:
        count_summary = "No group reported"
    # A run that grouped nothing states no scope. `group_count` of 0 is the path
    # that never reached the group phase at all, where "across 120 files in 0
    # groups" would report a surface this run did not look at.
    groups_seen = group_count if groups_reported is None else groups_reported
    group_scope = (
        f"{groups_seen} groups" if groups_seen == group_count
        else f"{groups_seen} of {group_count} groups"
    )
    if not group_count:
        scope = ""
    elif file_count:
        scope = f" across {file_count} file{plural(file_count)} in {group_scope}"
    else:
        scope = f" across {group_scope}"
    return f"{count_summary}{scope}. {summary_note}"


def build_mechanical_record(
    merged: ReviewRecord, *, group_count: int, summary_note: str,
    file_count: int = 0,
    groups_reported: int | None = None,
) -> ReviewRecord:
    """`merged` as a whole review no synthesis agent read.

    Text already on `merged.summary` (a verification drop note) follows the
    scope sentence, inside the Summary, which is where the text pipeline put it.
    """
    counts = merged.open_counts
    lead = _summary_lead(counts, group_count=group_count, summary_note=summary_note,
                         file_count=file_count, groups_reported=groups_reported)
    summary = f"{lead}\n\n{merged.summary}" if merged.summary else lead
    return replace(merged, summary=summary)
