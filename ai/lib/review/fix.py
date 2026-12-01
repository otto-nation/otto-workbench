"""Fix pass for review.

Runs after a review is written and `--fix` is set. `fix.engine` owns the
pipeline — the batching, the agent, the retry, the commit — and what stays here
is the three things only a review can answer: which findings are still open,
which files the pass is allowed to commit, and how the review document reads
once the agent has answered.

What the agent changed is a snapshot difference the engine takes on either side
of the run — see `fix.scope`. Only the paths that appear in the second snapshot
and not the first are attributed to the agent, so the pass neither commits nor
takes credit for whatever was already sitting in the worktree.

A snapshot git could not take reads as None rather than as an empty one.
Everything outside the difference goes uncommitted, so an unreadable worktree
spelled the same way as an unchanged one is how a pass reports success having
left the agent's fixes behind.

The agent answers on a tracking file, not on the review document. That document
is the deliverable — a reviewer reads it and a re-review reconciles against it —
and letting the agent edit it in place made the pass's evidence about itself the
same text it was editing: a box nobody ticked read as a skip, an annotation
phrased loosely read as no annotation at all, and the pass had to guess which
findings its own agent had touched. `record` re-renders the document from the
outcomes instead, so what it says is what the pass decided.

Every claimed fix goes to the verify gate before any of it is committed — see
`fix.verify`. A ticked `fixed` box is a claim that an edit was made, which is
not the claim the commit message and the re-rendered document then publish; the
gate is what tells the two apart, and a fix it falsifies lands as work still
owed rather than as done.

The commit always happens; the push waits for `--post`. `land` owns both, and
the split is its: a push puts the pass's work on a branch somebody else is
reading, while a commit reaches only the worktree the pass was pointed at.

That split assumes the worktree has one writer. It does not hold for a tree an
operator is editing at the same time — a pass that committed into one moved HEAD
under them and captured work they had just reverted. Nothing here can tell that
tree from any other: a dirty worktree is the ordinary case for a self-review,
and no fix pass on this machine has a terminal to be asked. What the pass does
leave is evidence — `trail` records the pre-existing dirt at `dirty_baseline`,
and every record carries who started the run.

It sits downstream of the pipeline rather than inside it — nothing here runs
during a review, and a fix pass needs only a finished review file to work from.
"""

# doc-group: findings

from __future__ import annotations

import sys
import textwrap
from dataclasses import replace
from pathlib import Path

from agent.diagnosis import Diagnosis, DiagnosisKind
import fix.engine
import fix.regression
import fix.scope
import fix.suite
import fix.tracking
import fix.types
import fix.verify
import core.log
import core.publishing
import git.client
import git.land
from core.phases import Phase
from pr.fix import UNVERIFIED_NOTE_INLINE, FixOutcome, ItemOutcome
from review.paths import phase_log_path, read_review_meta, write_review_meta
from review.convergence import FixCoverage, blob_of, fix_candidates, fix_coverage, mark_skips
from review.document import ReviewDocument
import review.fix_logs
from review.grammar import UNVERIFIED_TAIL_RE
from review.record import (
    Disposition, RecordFinding, ReviewRecord, defuse_first_line,
)
from review.static_analysis import (
    STATIC_ID_RE, CheckerResult, StaticViolation, all_violations,
)
from review.store import read_review, update_review
from review.retry import _has_output
from review.rounds import fix_gate
from review.types import Finding, FindingOrigin, FixInterruption, ReviewJob, severity_by_key
from core.trail import Trail

# The two outcomes that leave a finding open. A deferral is a finding the agent
# never reached and a `needs a person` is one it read and handed on, and the
# review document says the same thing about both: still unchecked, still there
# for the next round.
_STILL_OPEN = (FixOutcome.DEFERRED, FixOutcome.NEEDS_HUMAN)

# A deferral with no reason on a truncated pass is work the agent never reached,
# not a decline of auto-fix. Named so a reader of the commit body can tell.
_NOT_REACHED = "not reached (turn limit)"

# How many static violations one pass will take. Without a cap, a section that
# runs to hundreds of lines on a large diff — nesting alone does, which is why
# it renders collapsed — would spend the whole turn budget on mechanical edits
# and starve the findings beside it.
#
# Above the phase's own turns-per-item arithmetic, deliberately. `Phase.FIX`
# scales five turns an item to a cap of eighty, so a chunk of sixteen is what
# gets the full rate and twenty does not. A violation is cheaper than a finding
# by roughly that margin: the fix is a known shape (flatten the control flow)
# against a located line, with no premise to disprove first and no reviewer
# claim to weigh — which is most of what the five turns buy a finding. Sixteen
# would be the number if these cost what findings cost.
#
# The ones past the cap stay in the section unticked and unannotated, which is
# what the document should say about work nothing answered. A later round picks
# them up: the section is regenerated each review, and by then the fixed ones
# are gone.
#
# ceiling: a fixed cap rather than a share of the remaining turn budget, and one
# whose margin over sixteen is reasoned rather than measured. Upgrade when a
# pass is regularly truncating with findings unread — that is the cap competing
# with the findings for turns, which is the thing it exists to prevent.
_MAX_STATIC_ITEMS = 20

# The trailing half of a static item's section heading in the tracking file,
# where a finding carries its severity. These have no severity — a violation is
# not a reviewer's claim about importance — so the label says what the item is
# instead.
_STATIC_LABEL = "Static analysis"


def _static_body(violation: StaticViolation) -> str:
    """What the agent is shown for one violation.

    The measurement, and then the thing the template cannot say generically:
    that this claim is not a reviewer's opinion to be disproved. The fix
    template spends a section telling the agent to try to falsify its item's
    premise, which is right for a finding and wrong here — the depth was
    counted, and an agent invited to argue with it produces a decline instead of
    an early return.
    """
    where = f"{violation.context} " if violation.context else ""
    return (
        f"{violation.message} {where}".strip() + ".\n\n"
        "Measured by the nesting checker, not claimed by a reviewer: the depth "
        "is counted from the code and is not in question. Fix it by flattening "
        "the control flow — an early return, a guard clause, or an extracted "
        "helper — rather than by arguing the count."
    )


# The footer a pass gets when it claims no fixes and commits changes anyway.
# Only that combination: a pass with a fix in it has already explained why the
# tree moved, and listing the files under every ordinary summary would train the
# reader to skip the block that matters.
_UNCLAIMED_EDITS = (
    "\nThis pass reports no fixes but is committing changes to:\n{files}\n"
    "Nothing above claims this work. Read the diff before trusting the lines "
    "that say it was skipped."
)


def _truncated(stop: Diagnosis | None) -> bool:
    return stop is not None and stop.kind is DiagnosisKind.MAX_TURNS


def _skip_reason(outcome: ItemOutcome, truncated: bool) -> str:
    if outcome.reason:
        return outcome.reason
    if truncated and outcome.outcome is FixOutcome.DEFERRED:
        return _NOT_REACHED
    return "no auto-fix"


def _summary(outcomes: list[ItemOutcome], described: dict[str, str],
             changed: set[str] | None = None, *,
             stop: Diagnosis | None = None,
             suite: fix.suite.SuiteResult | None = None) -> str:
    """What the pass did, for the commit message and the operator's terminal.

    Three blocks, because the three answers are worth telling apart: a fix is
    work done, a skip is work the next round should pick up, and a decline is
    work nobody is going to do. `described` is the one line each id is reported
    under, by id — the tracking file records no description of its own, and the
    pass has two streams of work whose descriptions are read off different
    types, so the caller resolves them and this takes the result.

    `changed` is what the pass is about to commit, and it is here because this
    text is the only account of the pass most people read. The blocks describe
    outcomes; the commit carries files; attribution between them is by path and
    misses an agent that fixed a finding by editing its caller or its test. The
    footer states the files rather than claiming anything about them, which is
    the most this can honestly do and strictly more than the silence it replaces.

    `stop` is why the last attempt ended. A MAX_TURNS pass is named as truncated
    here so the commit body differs from a finished one without the trail.

    `suite` is what the repo's own checks said about the tree being committed,
    and it goes first because it is the line that decides how much of the rest
    to believe. A red run puts its failing output in the body: the commit is
    the artifact a reader reaches for weeks later, and a verdict with no
    evidence under it sends them back to re-run what the pass already ran.
    """
    lines: list[str] = []
    if _truncated(stop):
        lines.append(f"Pass truncated: {stop.message}")
    _suite_block(lines, suite)
    _block(lines, "Fixed:", [
        (o.id, _fixed_entry(described.get(o.id, ""), o))
        for o in outcomes if o.outcome.counts_as_fixed
    ])
    _block(lines, "Skipped:", [
        (o.id, _skip_reason(o, _truncated(stop)))
        for o in outcomes if o.outcome in _STILL_OPEN
    ])
    _block(lines, "Declined:", [
        (o.id, o.reason or "adjudicated, not a defect")
        for o in outcomes if o.outcome is FixOutcome.DECLINED
    ])
    if lines and changed and not any(o.outcome.counts_as_fixed for o in outcomes):
        lines.append(_UNCLAIMED_EDITS.format(files="\n".join(
            f"  {path}" for path in sorted(changed))))
    return "\n".join(lines)


def _suite_block(lines: list[str], suite: fix.suite.SuiteResult | None) -> None:
    """Open the summary with what ran against this work, and what it said.

    Every reportable state gets a line, and the lines differ on purpose: a
    repo that declares no command says so, and a run that came back clean
    says that instead. Rendering those two the same is how a red suite once
    shipped under a body reading `4 fixed, 0 skipped`.

    The one silent state is a pass that had no reason to run the checks.
    `fix.suite.detail_lines` decides that, via `SuiteResult.reportable`; this
    forwards the decision rather than making a second one.
    """
    detail = fix.suite.detail_lines(suite) if suite else []
    if detail:
        lines.extend([*detail, ""])


def _unverified_detail(outcome: ItemOutcome) -> str | None:
    """Why the gate could not stand behind this fix, or None when it stood.

    Three states collapse to two answers here. None is a pass that never asked
    the gate, True is one it answered, and both mean the surfaces say nothing:
    only `False` — the gate ran and could not establish the fix works — earns a
    caveat. The empty string is that case with no detail to give, which is still
    a caveat and is why this returns None rather than "" for the quiet one.
    """
    if outcome.verified is not False:
        return None
    return outcome.verify_detail


# What one summary line may run to. `lib/conventions.sh` sets
# COMMIT_BODY_MAX_LEN to 100 and these lines land in a commit body, where
# nothing on this path enforces it — a fix pass is not going to have its own
# commit rejected by a hook it never runs. `_block` wraps to this width.
_SUMMARY_LINE_MAX = 100


def _clip(text: str, limit: int) -> str:
    """`text` no longer than `limit`, ellipsised when it had to give.

    The marker is part of the budget rather than added to it: a clip that
    overran the limit it was called with would defeat the one caller that has
    one.

    A limit of zero or less returns nothing rather than slicing to it. `text[:n]`
    with a non-positive `n` counts from the end, so the clip would hand back
    most of the string — longest output where the budget was tightest, which is
    the opposite of what every caller is asking for.
    """
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    return text[:limit - 1].rstrip() + "\u2026"


def _annotated_static_line(line: str, note: str) -> str:
    """A Static Analysis line with `note` appended, and nothing on it left to misread.

    Every annotation this module writes goes through here, because the hazard
    belongs to the append and not to any one caller. The patterns that read an
    annotation back are anchored to the end of the line but not to its start,
    so they match from wherever a `*(` appears to whatever `)*` comes last. A
    line whose prose merely *quotes* an annotation — the docs and tests of this
    module do, verbatim — is safe until something is appended after it: the
    append supplies the close, and the pattern spans the distance between.

    So the quotation in the line is defused before ours is added, which costs a
    space in someone's prose and keeps the annotation readable. Refusing to
    append instead would be the cheaper answer for the advisory caveat, and the
    wrong one here: a decline or a skip is a verdict the next round reads back,
    and a line that silently did not get one is a finding whose outcome was
    dropped. One rule for both, because two rules is how the second append site
    came to have no rule at all.

    `note` arrives already escaped and is not touched here. It is the one thing
    on the finished line that is *meant* to read as an annotation, so running it
    through the same defusing would break the annotation being written — the
    value interpolated into it is each caller's to escape, and both do.

    Only the `*(` sequence is rewritten, never whitespace. `_escape_annotation`
    collapses runs of it, which is right for a value the agent wrote and wrong
    for a line the reviewer did: `FindingIdentity` hashes the first eighty
    characters of the body, so collapsing a double space there changes the
    stable id and the next round's carry-forward stops recognising the finding.
    It also flattens inline code, table alignment and indentation that are the
    author's, not ours. A line cannot carry a newline in any case — it was split
    out of the document on one.

    A line already ending in our own caveat is returned untouched. Defusing it
    would mangle what a synthesis pass carried forward and leave a second copy
    beside it, which is the outcome this function exists to prevent, arriving
    through the function itself.

    A verdict withheld that way is not the dropped outcome the paragraph above
    refuses. A skip or a decline is withheld only on a line carrying our own
    caveat, and such a line is still unchecked, still undeclined, and so still
    in the next round's work set — the finding is retried rather than lost. The
    case it refuses to overwrite is narrow and the annotation it would have
    written is recoverable; the one it protects is not.
    """
    if UNVERIFIED_TAIL_RE.search(line):
        return line
    return f"{line.rstrip().replace('*(', '* (')} {note}"


def _escape_annotation(detail: str) -> str:
    """`detail` with any annotation it quotes defused.

    `verify_detail` is the gate agent's own prose, and the gate is routinely
    reasoning about this repo — about, on occasion, this very function. A detail
    quoting `*(declined — ...)*` otherwise makes the whole finding parse as
    adjudicated, because `grammar.py`'s decline pattern is unanchored at its
    head and finds the quotation inside the caveat. `grammar.py` documents that
    exact class of failure for the annotation it owns; interpolating agent prose
    unescaped reintroduces it through the back door.

    The opening `*(` is what is broken rather than the closing `)*`: the decline
    pattern spans whatever sits between the two, so a defused close still leaves
    a match once prose supplies its own. Breaking the open leaves no annotation
    for any of the three patterns to find, and costs a space in a line of prose
    nobody parses.

    Newlines go too. A value carrying one splits the finding line in two, and
    the remainder — agent prose, on a line of its own — is parsed as whatever it
    happens to look like: text shaped like a finding declaration becomes one.
    `fix.tracking` collapses whitespace on the engine's path, but an
    `ItemOutcome` built anywhere else does not pass through it.
    """
    return " ".join(detail.replace("*(", "* (").split())


def _fixed_static_line(line: str, outcome: ItemOutcome) -> str:
    """The Static Analysis declaration a landed fix leaves behind: ticked, and hedged if owed.

    The tick and the caveat are one decision rather than two, so they are made
    in one place — a caller that ticked the box and then asked separately
    whether to annotate it is a caller that can do the first and forget the
    second.

    Only a line whose box this call actually ticked may be annotated. A PR-mode
    template asks for a finding with no checkbox at all, so the tick is a no-op
    there and `finding.checked` stays false however many rounds run — the guard
    upstream that makes this idempotent never engages, and the caveat would
    compound once per round on a finding that also never leaves `open_findings`.
    An already-hedged line is left alone for the same reason, which is what a
    synthesis pass carrying the annotation forward needs.
    """
    # The box the declaration carries, not the first `- [ ]` anywhere on the
    # line: a finding quoting the empty box in its own prose — a review of a
    # template does — would otherwise have that quotation ticked instead, which
    # corrupts the prose and annotates a finding that stays open.
    box = STATIC_ID_RE.match(line.strip())
    if not (box and box.group(1) == " "):
        return line
    ticked = line.replace("- [ ]", "- [x]", 1)
    detail = _unverified_detail(outcome)
    if detail is None:
        return ticked
    caveat = f"unverified — {_escape_annotation(detail)}" if detail else "unverified"
    return _annotated_static_line(ticked, f"*({caveat})*")


def _fixed_entry(described: str, outcome: ItemOutcome) -> str:
    """One `Fixed:` entry: what was fixed, and the caveat when one is owed.

    The description is left intact; `_block` wraps it to the commit-body limit.
    `verify_detail` is agent prose with no length contract, so a token longer
    than a continuation's budget is clipped here rather than left to `_block`:
    `textwrap.fill` would still split it across lines, but the clip is what
    keeps one unverifiable token from carrying more of the caveat's budget
    than a continuation line has room for.
    """
    described = described or outcome.file or outcome.id
    detail = _unverified_detail(outcome)
    if detail is None:
        return described
    if detail:
        prefix = len(f"  - [{outcome.id}] ")
        room = max(_SUMMARY_LINE_MAX - prefix, 0)
        longest = max((len(tok) for tok in detail.split()), default=0)
        if longest > room:
            detail = _clip(detail, room)
    caveat = (
        f" ({UNVERIFIED_NOTE_INLINE} — {detail})"
        if detail else f" ({UNVERIFIED_NOTE_INLINE})"
    )
    return described + caveat


def _block(lines: list[str], heading: str, entries: list[tuple[str, str]]) -> None:
    """Append one heading and its entries, or nothing when there are none.

    Each bullet wraps to `_SUMMARY_LINE_MAX` with a hanging indent matching
    the `  - [id] ` prefix, so a long description continues under the text
    rather than being clipped mid-word. Skipped and declined entries share
    this path, so they wrap the same way as a fix.
    """
    if not entries:
        return
    lines.append(heading)
    for item_id, text in entries:
        prefix = f"  - [{item_id}] "
        wrapped = textwrap.fill(
            text,
            width=_SUMMARY_LINE_MAX,
            initial_indent=prefix,
            subsequent_indent=" " * len(prefix),
            break_on_hyphens=False,
        )
        lines.extend(wrapped.splitlines())


def _describe_finding(finding: Finding) -> str:
    """The first body line a fixed finding is reported under.

    Its first body line, and its path when the body is empty. An id no
    description is built for — one the review no longer holds — falls back in
    `_fixed_entry` to the location the tracking file recorded, or to the id.
    Wrapping to the commit-body limit happens in `_block`.
    """
    if finding.body:
        return finding.body.split("\n", 1)[0]
    return finding.path


def _item_label(finding: Finding) -> str:
    section = severity_by_key(finding.severity).section
    return (
        section if finding.origin is not FindingOrigin.CLAIM
        else f"{section} — from a PR claim"
    )


def _annotation(outcome: ItemOutcome) -> str:
    """How the review document spells this outcome, or "" when it spells nothing.

    The tracking file's three boxes and the review's two annotations are the
    same vocabulary written twice. A decline and a `needs a person` both leave
    the finding unchecked and both say why, in the words the review's own
    parsers already read back; a fix is a ticked box and carries no annotation,
    and a deferral is a finding nobody answered, which is the document exactly
    as it stands.
    """
    if outcome.outcome is FixOutcome.DECLINED:
        word = "declined"
    elif outcome.outcome is FixOutcome.NEEDS_HUMAN:
        word = "skipped"
    else:
        return ""
    # `reason` is the gate's own prose by way of `engine`'s verdict detail, so a
    # reason quoting an annotation would otherwise nest one inside this one and
    # hand the inner word to the parsers — a skip written as a decline.
    reason = _escape_annotation(outcome.reason)
    return f"*({word} — {reason})*" if reason else f"*({word})*"


_STICKY = (Disposition.FIXED, Disposition.DECLINED, Disposition.SKIPPED)


def _answered(f: RecordFinding, outcome: ItemOutcome) -> RecordFinding:
    """`f` as this outcome leaves it. Verdicts reached before the pass outrank it.

    A body already ending in an unverified tail is a prior round's hedge still
    sitting in the prose because ingest only lifts that tail off a ticked line.
    A skip or decline leaves the finding unchanged; a fix ticks and keeps the
    carried caveat, so it renders once rather than beside a defused copy.
    """
    if f.disposition in _STICKY:
        return f
    carried = UNVERIFIED_TAIL_RE.search(f.body)
    if carried is not None and outcome.outcome in (
            FixOutcome.DECLINED, FixOutcome.NEEDS_HUMAN):
        return f
    if carried is not None and outcome.outcome.counts_as_fixed:
        if not f.checkbox:
            return f
        return replace(
            f, disposition=Disposition.FIXED, unverified=True,
            reason=(carried.group(1) or "").strip(),
            body=f.body[:carried.start()].rstrip(),
        )
    if outcome.outcome.counts_as_fixed:
        if not f.checkbox:
            # A PR-mode finding has no box; the tick was always a no-op there.
            return f
        detail = _unverified_detail(outcome)
        if detail is None:
            return replace(f, disposition=Disposition.FIXED)
        return replace(f, disposition=Disposition.FIXED, unverified=True,
                       reason=_escape_annotation(detail),
                       body=defuse_first_line(f.body))
    if outcome.outcome in (FixOutcome.DECLINED, FixOutcome.NEEDS_HUMAN):
        disposition = (
            Disposition.DECLINED if outcome.outcome is FixOutcome.DECLINED
            else Disposition.SKIPPED
        )
        return replace(f, disposition=disposition, reason=_escape_annotation(outcome.reason),
                       body=defuse_first_line(f.body))
    if outcome.outcome is FixOutcome.DEFERRED:
        return replace(f, disposition=Disposition.UNREACHED, reason=outcome.reason)
    return f


def apply_outcomes(record: ReviewRecord, outcomes: list[ItemOutcome]) -> ReviewRecord:
    """The record with each finding's disposition set from this pass's outcome.

    A fix sets `Disposition.FIXED`, a decline `DECLINED`, a `needs a person`
    `SKIPPED`, and anything else leaves the finding as it is — which is what
    hands a finding the pass never answered to the next round unchanged.
    Rendering turns those dispositions into the checkbox and annotation; this
    function does not edit the line.

    A fix the gate could not stand behind is still `FIXED`, with `unverified`
    set and the caveat in `reason`. The disposition is honest — an edit was
    made, and the pass committed it — but the document is what a reviewer reads
    and what the next round reconciles against, and a bare fixed finding there
    is the pass vouching for an edit nothing exercised. The caveat is not a
    verdict the next round reads back, so the finding stays fixed to every
    reader that matters and carries the warning for the one who is deciding
    whether to trust it.

    A finding the review had already checked, declined or skipped keeps what it
    has: those verdicts were reached before the agent ran and outrank it.

    The deferred queue is this pass's alone: an earlier pass's `UNREACHED` is
    reset to `OPEN` before the outcomes are applied, as `open_findings` was
    replaced each pass. Matches go through `.visible` / `.finding()` /
    `.with_finding()` so a falsified twin of the same id cannot take the
    outcome.
    """
    by_id = {o.id: o for o in outcomes}
    written: set[str] = set()
    for f in record.visible:
        current = record.finding(f.id)
        if current is None:
            continue
        if current.disposition is Disposition.UNREACHED:
            record = record.with_finding(current.id, disposition=Disposition.OPEN, reason="")
            current = record.finding(current.id)
        outcome = by_id.get(current.id)
        if outcome is None or current.id in written:
            continue
        written.add(current.id)
        answered = _answered(current, outcome)
        record = record.with_finding(
            current.id,
            disposition=answered.disposition, unverified=answered.unverified,
            reason=answered.reason, body=answered.body,
        )
    return record


def apply_static_outcomes(section: str, outcomes: list[ItemOutcome]) -> str:
    """The Static Analysis text with each violation line rewritten to its outcome.

    The same three spellings `apply_outcomes` writes on a finding, for the same
    reason: without this the section still describes the tree the review
    measured, and a reader opening the PR after a fix pass sees a violation
    reported live at a line where it no longer exists.

    Scoped to the section's own field, which is the whole of what makes the
    rewrite safe — the function only ever sees that field, so a declaration of
    the same shape quoted in a finding body cannot match. Unscoped, the first
    match in the document won: the quotation inside a finding's body was ticked
    and the violation it was quoting stayed open, so one pass corrupted a
    finding and reported its own fix as undone.

    A violation past `_MAX_STATIC_ITEMS` has no outcome and is left exactly as
    rendered, which is what the document should say about work nothing answered.

    An already-ticked line is skipped. Nothing re-runs a pass over one review
    file today, but the finding side guards the same case, and the failure if it
    ever happens is a second annotation on a line that already carries one.
    """
    by_id = {o.id: o for o in outcomes}
    written: set[str] = set()
    lines = section.split("\n")
    for n, line in enumerate(lines):
        match = STATIC_ID_RE.match(line.strip())
        if not match or match.group(2) not in by_id or match.group(2) in written:
            continue
        written.add(match.group(2))
        if match.group(1) == "x":
            continue
        outcome = by_id[match.group(2)]
        if outcome.outcome.counts_as_fixed:
            lines[n] = _fixed_static_line(line, outcome)
        elif note := _annotation(outcome):
            lines[n] = _annotated_static_line(line, note)
    return "\n".join(lines)


def _bullet_paths(paths: set[str]) -> str:
    """A prompt-ready list of paths, or `(none)` when the set is empty."""
    if not paths:
        return "(none)"
    return "\n".join(f"- {p}" for p in sorted(paths))


def _keep_anchors(
    keep: set[str], anchors: set[str], wt_path: Path,
) -> set[str]:
    """`keep` without paths that are not a finding anchor or its test."""
    refused = {p for p in keep if not fix.scope.anchor_or_test(p, anchors)}
    if refused:
        core.log.warn(
            f"not committing {len(refused)} file(s) outside finding anchors "
            f"and their tests in {wt_path}: {', '.join(sorted(refused))}. "
            "A PR file that is not an anchor stays in the worktree for the "
            "operator."
        )
    return keep - refused


class ReviewFixAdapter(fix.engine.FixAdapter):
    """The findings pass, in the terms `fix.engine` runs one in.

    The open findings are the work; everything the review already settled — a
    checked box, a decline it reached itself — never reaches the agent and never
    reaches the turn budget those items would have bought.

    `changed` is the engine's snapshot difference, held from `landing` so
    `record` reports on the same set the commit was scoped to rather than
    reading the worktree a third time.
    """

    phase = Phase.FIX
    # The gate that checks the pass's own claims before anything is committed.
    # Declared for the reason the comments adapter declares one: without it the
    # engine falls back to `phase`, and the gate is prompted with
    # `fix-findings.md` — a template telling it to edit source, which the gate's
    # own rules forbid.
    verify_phase = Phase.FIX_VERIFY
    title = "Review Fix Tracking"
    action = "applying review findings"
    item_noun = "finding"
    # A finding's fix changes behaviour, and the test is what holds it.
    requires_tests = True

    def __init__(
        self, job: ReviewJob, findings: list[Finding],
        violations: list[StaticViolation] | None = None,
    ) -> None:
        self.job = job
        self.workdir = Path(job.wt_path)
        self.artifacts = Path(job.artifact_dir)
        self.branch = job.pr.head
        self.repo = job.repo
        self.pr = job.pr_number
        self.config = job.config
        self.effort = job.effort
        self.model = job.model
        self.findings = {f.id: f for f in findings}
        violations = violations or []
        violation_ids = [v.id for v in violations]
        duplicate_ids = {
            vid for vid in violation_ids if violation_ids.count(vid) > 1
        }
        if duplicate_ids:
            # `run_static_analysis` renumbers globally on every call, so this
            # cannot happen through the documented path today. It is here for
            # the hand-built list this constructor does not otherwise refuse:
            # the dict below silently keeps the last of a duplicate id and drops
            # the rest, and a dropped violation is a fix the operator cannot
            # find unless something says so.
            #
            # The empty id counts. Two violations both carrying `""` collapse
            # exactly as two `SA1`s do, and an unaddressable violation is the
            # worse of the two to lose quietly — excluding it would have made
            # the guard silent on the case it is least able to explain.
            core.log.warn(
                f"Duplicate static violation ids {sorted(duplicate_ids)} — "
                "keeping the last of each, dropping the rest"
            )
        self.violations = {v.id: v for v in violations}
        self.changed: set[str] | None = None
        self.summary = ""

    @property
    def session_log(self) -> Path:
        """Where the pass streams its session: the review's own fix log.

        Named from the phase registry rather than by the engine's default,
        because a review directory's sweep finds its leavings by asking the
        registry what each phase writes. A log under any other name survives the
        run that wrote it.
        """
        return Path(phase_log_path(self.job.review_file, self.phase))

    def verify_session_log(self, chunk: int) -> Path:
        """The gate's session log, named by the registry, one file per chunk."""
        return Path(phase_log_path(self.job.review_file, self.verify_phase, chunk))

    def add_dirs(self) -> list[Path]:
        """The worktree, and the review directory the tracking file sits in.

        Both come from the base grant now; this override remains only as the
        place to say that a review's artifacts directory is the review file's
        own, not a scratch dir.
        """
        return super().add_dirs()

    def items(self) -> list[fix.types.FixItem]:
        """The findings and the static violations, as one work set.

        Findings first, because the template tells the agent to work in severity
        order and a violation has no severity to sort into. The two streams keep
        their own id spellings, which is what lets `record` tell them apart
        afterwards without carrying a flag through the engine.
        """
        items = [
            fix.types.FixItem(
                id=f.id, file=f.path, line=f.line or 0,
                label=_item_label(f), body=f.body,
            )
            for f in self.findings.values()
        ]
        items.extend(
            fix.types.FixItem(
                id=v.id, file=v.file, line=v.line,
                label=_STATIC_LABEL, body=_static_body(v),
            )
            for v in self.violations.values()
        )
        return items

    def _branch_files(self) -> set[str]:
        """The files this branch changed against the PR or stack base.

        `job.pr.files` is already that set — collected against `pr.base`, not
        against main — so a stacked branch whose parent is not main still has
        the right list, and this does not shell out again.
        """
        return {f["path"] for f in self.job.pr.files if f.get("path")}

    def _anchor_files(self) -> set[str]:
        """The files the work points at, in scope even off the branch.

        The violations are computed from `job.pr.files`, so their paths are
        already in `_branch_files` and add nothing here in the ordinary case.
        They are included anyway rather than assumed: the assumption is a
        property of a call two modules away, and if it ever stops holding the
        symptom is an agent told its own work set is out of scope.
        """
        paths = {f.path for f in self.findings.values() if f.path}
        return paths | {v.file for v in self.violations.values() if v.file}

    def _allowed_paths(self) -> set[str]:
        return fix.scope.commit_allowed(self._branch_files(), self._anchor_files())

    def template_vars(self) -> dict[str, str]:
        """The branch file set and finding anchors `fix-findings.md` names.

        Without them the agent cannot tell an in-scope path from an
        out-of-scope one, and 'a change to files outside this branch' in the
        template is an instruction it cannot follow. Under Pi the fix agent
        never loads CLAUDE.md, so Scope Discipline has to arrive here.
        """
        return {
            "branch_base": self.job.pr.base or "HEAD",
            "branch_files": _bullet_paths(self._branch_files()),
            "finding_anchors": _bullet_paths(self._anchor_files()),
            "no_test_prefix": fix.tracking.NO_TEST_PREFIX,
        }

    def test_exempt_ids(self) -> frozenset[str]:
        """Static-analysis violations: the checker is their oracle, not a test."""
        return frozenset(self.violations)

    def commit_scope(self, changed: set[str] | None) -> set[str] | None:
        """The files the agent touched that are finding anchors or their tests.

        Paths outside the branch, the finding anchors, and their tests and
        support modules are dropped first — the same warn-and-leave contract as
        `_drop_scratch`, applied after attribution so a file already dirty when
        the pass started is still never credited.

        A second, stricter guard then refuses any remaining path that is not a
        finding anchor or a test named for one. A file on the PR that is not an
        anchor stays in the worktree for the operator; committing it is how a
        verify-agent fixture (or a drive-by edit) reached a branch it was never
        asked about.

        A rename is exempt, because dropping half of one is worse than
        committing the whole: the branch file set is fixed when the PR is
        collected and cannot contain a name the agent invents mid-fix, so the
        destination reads as out of branch while the source's deletion reads
        as in it. Committing only the deletion leaves a tree that does not
        build and content stranded in the worktree. A rename partner is
        readmitted only if its kept counterpart passed the anchor guard.
        """
        if changed is None:
            return None
        anchors = self._anchor_files()
        sources = self._branch_files() | anchors
        keep = fix.scope.drop_outside(
            changed, self._allowed_paths(), self.workdir, sources,
        )
        keep = _keep_anchors(keep, anchors, self.workdir)
        return keep | fix.scope.rename_partners(
            changed - keep, keep, self.workdir,
        )

    def landing(
        self, outcomes: list[ItemOutcome], changed: set[str] | None,
    ) -> fix.engine.LandSpec:
        """Commit what `commit_scope` kept.

        A snapshot that failed arrives as None and lands an empty scope, which
        commits nothing — `record` is what then says where the work was left.
        Paths left out of the scope stay dirty; the engine names them as
        `left_out` so a green suite over them is reported PARTIAL rather than
        vanishing.
        """
        self.changed = changed
        self.summary = _summary(
            outcomes, self._descriptions(), changed,
            stop=self.stop, suite=self.suite,
        )
        fixed = sum(1 for o in outcomes if o.outcome.counts_as_fixed)
        skipped = sum(1 for o in outcomes if o.outcome in _STILL_OPEN)
        message = "fix: self-review findings"
        if fixed:
            untested = sum(
                1 for o in outcomes
                if o.outcome.counts_as_fixed
                and o.verify_detail.startswith(fix.regression.UNTESTED_DETAIL_PREFIX))
            tally = f"{fixed} fixed, {skipped} skipped"
            if untested:
                tally += f" ({untested} without a test)"
            message += "\n\n" + fix.suite.qualify_tally(tally, self.suite)
        if self.summary:
            message += f"\n\n{self.summary}"
        return fix.engine.LandSpec(
            message=message, paths=self.changed if self.changed else set(),
        )

    def record(self, run: fix.engine.FixRun) -> None:
        """Report the pass, and write its answers into the review document.

        A pass whose work could not be attributed re-renders nothing. The
        document still describing every finding as open is what sends the next
        round back over them — which is the right outcome, because the commit
        that would have made them done never happened. The engine has already
        said so on the operator's terminal; what is decided here is only
        whether the deliverable gets rewritten.
        """
        if self.changed is None:
            return
        if self.summary:
            core.log.info("Fix summary:")
            for line in self.summary.splitlines():
                print(f"  {line}", file=sys.stderr)
        outcomes = run.outcomes
        if (run.landed is not None
                and run.landed.status is git.land.CommitStatus.COMMIT_FAILED):
            # The edits never became a commit, so a ticked box would report a
            # fix the tree does not hold. Declined and deferred answers do not
            # claim a SHA and still stand.
            outcomes = [o for o in outcomes if not o.outcome.counts_as_fixed]
        self._persist_static_declines(outcomes)
        self._persist_sticky_skips(outcomes)
        # A stale directory has no review.json, so update_review writes nothing
        # while the commit still landed. Say so — a silent drop of dispositions
        # is how the next round retries work already done.
        stored = update_review(Path(self.job.review_file), lambda record: replace(
            apply_outcomes(record, outcomes),
            static_analysis=apply_static_outcomes(record.static_analysis, outcomes),
        ))
        if stored is None:
            core.log.warn(
                f"{self.job.review_file} has no review.json — "
                "dispositions not recorded"
            )

    def _persist_static_declines(self, outcomes: list[ItemOutcome]) -> None:
        """Keep this pass's static declines where the next round can read them.

        The annotation on the document does not survive: the section is a fresh
        render of a fresh scan every review. So an adjudication that lives only
        there is one the next round cannot see, and the violation goes back to
        the agent — every round, for the life of the branch, because nothing
        about the code changed to stop it being reported.

        Declines only. A skip is work still owed and belongs back in the next
        round's list; a fix removes the violation from the next scan by
        fixing it, so neither needs recording. What has to persist is the one
        verdict that says "this will keep being reported and that is correct".

        Accumulated rather than replaced, so a round that declines nothing does
        not retract what an earlier round decided.
        """
        settled = {
            self.violations[o.id].site: o.reason or "declined by an earlier pass"
            for o in outcomes
            if o.outcome is FixOutcome.DECLINED and o.id in self.violations
        }
        if not settled:
            return
        review_dir = Path(self.job.artifact_dir)
        meta = read_review_meta(review_dir)
        write_review_meta(review_dir, replace(
            meta, static_declined={**meta.static_declined, **settled},
        ))

    def _persist_sticky_skips(self, outcomes: list[ItemOutcome]) -> None:
        """Keep this pass's "needs a person" answers, by anchor, for later rounds.

        Accumulated rather than replaced, as static declines are: a round that
        skips nothing does not retract an earlier round's call. `changed` is
        the commit scope `landing` stored; a skip in a file it holds is left
        unmarked (`mark_skips`). Marks follow `apply_outcomes`: a NEEDS_HUMAN
        that left the finding OPEN is not a skip.
        """
        stored = read_review(Path(self.job.review_file))
        findings = self.findings
        if stored is not None:
            findings = {
                f.id: f.view()
                for f in apply_outcomes(stored.record, outcomes).visible
            }
        marks = mark_skips(findings, outcomes, self.workdir, self.changed or set())
        if not marks:
            return
        review_dir = Path(self.job.artifact_dir)
        meta = read_review_meta(review_dir)
        write_review_meta(review_dir, replace(
            meta, sticky_skips={**meta.sticky_skips, **marks}))

    def _descriptions(self) -> dict[str, str]:
        """The one line each item is reported under, by id.

        Built from both streams here rather than read off either inside
        `_summary`, which would otherwise need to know there are two and which
        id belongs to which.
        """
        described = {
            f.id: _describe_finding(f) for f in self.findings.values()
        }
        described.update(
            (v.id, v.describe()) for v in self.violations.values()
        )
        return described

    def interrupted(self, leftovers: frozenset[str], head_before: str) -> None:
        """Record what this stopped pass left, so the next run can set it aside and resume."""
        review_dir = Path(self.job.artifact_dir)
        stopped = FixInterruption(
            head_before, {p: blob_of(self.workdir, p) for p in sorted(leftovers)})
        write_review_meta(review_dir, replace(read_review_meta(review_dir),
                                              fix_interrupted=stopped))
        core.log.warn(
            f"Fix pass interrupted — {len(leftovers)} edited file(s) left uncommitted. "
            "Re-running the self-review with --fix on this HEAD resumes the pass.")


def run_fix_pass(job: ReviewJob, trail: Trail | None = None) -> int:
    """Apply what an agent can of the findings in `job`'s review, and commit it.

    Returns 1 when landing reports `COMMIT_FAILED`, else 0. Returns 0 without
    running an agent when there is no review to work from or nothing in it
    still open.

    The gate runs on every pass, with no flag to switch it off. A ticked `fixed`
    box is the agent saying it made an edit, and this pass commits on the
    strength of that box alone — two passes shipped a failing suite and an
    untested behaviour change that way, both truthful under the box's own
    contract. A pass cheap enough to be worth skipping the check is a pass whose
    commits nobody should be reading as fixed.
    """
    doc = ReviewDocument.read(job.review_file) if _has_output(job.review_file) else None
    if doc is None:
        core.log.warn("No review file to fix — skipping fix pass")
        return 0

    review_dir = Path(job.artifact_dir)
    gate = fix_gate(read_review_meta(review_dir).rounds)
    if not gate.allowed:
        core.log.warn(gate.reason)
        _report_unpushed(job)
        return 0
    withheld = read_review_meta(review_dir)
    findings = fix_candidates(
        doc.open_findings, withheld.held_nits, withheld.churned, quiet=False,
    )
    violations = _static_items(
        job.static_results, read_review_meta(review_dir).static_declined,
    )
    if not findings and not violations:
        core.log.info("No findings left to fix — skipping fix pass")
        _report_unpushed(job)
        return 0

    review.fix_logs.clear(review_dir)
    adapter = ReviewFixAdapter(job, findings, violations)
    # In a `finally` so an interrupted pass keeps its logs too: they are the
    # record of what it was doing when it stopped.
    try:
        run = fix.engine.run(adapter, trail=trail, verify=fix.verify.run)
    finally:
        try:
            review.fix_logs.keep(review_dir, job.started_at)
        except Exception as exc:  # noqa: BLE001 - keep must not replace the pass
            core.log.warn(f"could not keep the fix-pass logs: {exc}")
    _record_commit(job, run, adapter)
    if (run.landed is not None
            and run.landed.status is git.land.CommitStatus.COMMIT_FAILED):
        return 1
    return 0


def _static_items(
    results: list[CheckerResult], declined: dict[str, str] | None = None,
) -> list[StaticViolation]:
    """The violations this pass will take, capped and in reading order.

    `declined` is what an earlier round adjudicated, by site — those are not
    work. The section is rebuilt from a fresh scan every review, so a decline
    written onto the document is gone by the next run; without reading it back
    from the sidecar, a violation declined against a `ceiling:` comment is
    re-presented to the agent every round for the life of the branch.

    Only from a result scoped to the lines the branch added. An unscoped result
    measured whole files, so its violations include depth the branch inherited
    — reporting that is fair, and handing it to an agent is instructing it to
    flatten code the branch never touched. `fix.scope` cannot refuse those
    edits, because the file they land in *is* a branch file, so the refusal has
    to be here. The section still reports them; nobody is asked to fix them.

    A violation with no id never went through `run_static_analysis` and so is
    not addressable — it renders without a checkbox, and an outcome against it
    would have no line to be written back to.
    """
    unscoped = [r for r in results if r.violations and not r.scoped_to_added]
    if unscoped:
        core.log.warn(
            "Static analysis: "
            f"{', '.join(r.name for r in unscoped)} measured whole files — "
            "reporting those violations but not fixing them, since the branch "
            "did not necessarily add the lines they sit on."
        )
    scoped = [r for r in results if r.scoped_to_added]
    settled = declined or {}
    addressable = _one_per_site(
        v for v in all_violations(scoped) if v.id and v.site not in settled
    )
    taken = addressable[:_MAX_STATIC_ITEMS]
    if len(addressable) > len(taken):
        core.log.info(
            f"Static analysis: taking {len(taken)} of {len(addressable)} "
            f"violations this pass — the rest stay open for the next review."
        )
    return taken


def _one_per_site(violations) -> list[StaticViolation]:
    """The first violation at each `(file, function)`, in reading order.

    A nesting checker reports every line past the limit, so one over-deep
    function arrives as four or five violations that one early return answers.
    Handed over whole they cost four items of a twenty-item cap, four boxes the
    agent must tick for one edit, and — worse — a guaranteed false
    contradiction at the gate: `fix.reconcile` attributes by path, so several
    items anchored in one file make every deferral among them look like a
    deferral with an edit behind it. `fix/reconcile.py` names that as its
    upgrade trigger, for a domain that batches several items in one file. This
    is that domain, so it does not batch them.

    The shallowest line at a site is the one kept, because it is where the
    flattening has to start; the deeper lines below it are the same defect seen
    further in. The rest stay in the section, unticked — honest, since nothing
    answered them individually, and the next review re-measures the file and
    finds them gone if the fix worked.
    """
    seen: set[tuple[str, str]] = set()
    kept: list[StaticViolation] = []
    for violation in violations:
        site = (violation.file, violation.context)
        if site in seen:
            continue
        seen.add(site)
        kept.append(violation)
    return kept


def _report_unpushed(job: ReviewJob) -> None:
    """Say when a pass that published nothing leaves the branch ahead anyway.

    `--post` is a gate on what this pass publishes, and the only thing it ever
    publishes is its own fix commit — which `land` makes and pushes together,
    inside a pass that a review with nothing left to fix returns before
    reaching. So a clean review under `--post` pushes nothing, correctly, and
    says nothing about it either. That silence is the defect: the operator's own
    commits are the usual reason a branch is ahead here, and a run that reports
    success while the remote is behind reads as a branch that shipped.

    Reporting rather than pushing. This pass did not make those commits and does
    not know what they are for — pushing a branch it never touched is a larger
    claim than the flag makes, and a worse failure than the one it would fix.
    Naming the gap costs a line and leaves the decision where it belongs.

    Silent when publishing is off: a held gate is a run that was never going to
    push, so an unpushed branch is the outcome that was asked for.
    """
    if not core.publishing.enabled():
        return
    # No upstream is a branch that has never been pushed, which `commits_ahead`
    # reads as 0 — the same answer as "nothing to say", and the right one here:
    # a branch with no remote is not a branch whose remote is behind.
    ahead = git.client.commits_ahead(cwd=job.wt_path, target_ref="@{u}")
    if ahead:
        core.log.warn(
            f"This pass pushed nothing — it had no fixes to make — but the "
            f"branch is {ahead} commit{'s' if ahead != 1 else ''} ahead of its "
            f"remote. Push them yourself if they are meant to be published."
        )


def _record_commit(
    job: ReviewJob, run: fix.engine.FixRun, adapter: ReviewFixAdapter | None = None,
) -> None:
    """Record the fix pass's commit in the review's sidecar, and say what is owed.

    The push is gated and the commit is not, so the ordinary end of
    `--fix` without `--post` is a commit sitting on the branch that nothing has
    sent. Until this, the only trace was one `resume` line on a terminal the
    operator may already have closed: no status surface knew the commit
    existed, and a review directory that recorded the findings recorded nothing
    about the work done against them.

    Written for every landing, not only a held one. A pushed commit is the fact
    that answers "what did the last fix pass do" on the next run, and a reader
    that only ever saw the held ones could not tell a pass that published from
    one that never ran.

    A pass with no landing — no items, nothing to commit — records nothing and
    leaves any earlier round's record alone, which is the difference between a
    round that had nothing to say and one that retracted what the last said.
    The same holds for a landing that ran but produced no new commit: `land`
    reports that as `NO_CHANGES` or `COMMIT_FAILED`, never as `None`, and both
    carry an empty `sha` — the tell that nothing here should overwrite an
    earlier round's real commit.

    It also records whether the commit counts as reviewed (`covered_sha`), from
    *adapter*'s commit scope and items and the commit's own parent — see
    `review.convergence.fix_coverage`. Without an adapter the scope is unknown,
    so the commit is recorded and never covered.
    """
    if run.landed is None or not run.landed.sha:
        return
    sha, status = run.landed.sha, run.landed.status
    # Both must be the strings the sidecar's schema says they are. Every review
    # lookup on the machine walks these files, so a value that is not
    # serialisable takes the whole sidecar down — the attribution of a review
    # that was written correctly — rather than costing the one field it came in.
    if not isinstance(sha, str) or not isinstance(status, str):
        core.log.warn(f"Fix pass reported an unrecordable commit ({status!r}) — not stamped")
        return
    review_dir = Path(job.artifact_dir)
    # No adapter, no commit scope to judge the commit by: recorded, never covered.
    coverage = (
        fix_coverage(run, adapter.changed, {i.id: i.file for i in adapter.items()},
                     read_review_meta(review_dir).reviewed_through, job.wt_path)
        if adapter is not None else FixCoverage(why="no commit scope was handed to the recorder")
    )
    changes = dict(fix_commit_sha=sha, fix_commit_status=str(status), covered_sha=coverage.sha)
    # Through `update_review` so review.md's header states the coverage too; a
    # stale directory has no record to re-render, and keeps the sidecar line.
    if update_review(Path(job.review_file), **changes) is None:
        write_review_meta(review_dir, replace(read_review_meta(review_dir), **changes))
    if coverage.covered:
        core.log.info(f"Fix commit {git.client.abbrev(sha)} counts as reviewed — "
                      "no re-review is needed for it")
    else:
        core.log.dim(f"Fix commit {git.client.abbrev(sha)} needs a re-review: {coverage.why}")
    if run.landed.resume:
        core.log.info(f"Fix commit held locally — {run.landed.resume}")
