"""Checklists the plan, implement and escalate stages answer in.

Reuses :mod:`fix.tracking`'s box type and parser so the three vocabularies
cannot drift from the format the engine already reads. An untouched item still
reads as ``DEFERRED``.
"""

# doc-group: pipeline

from __future__ import annotations

import re
from enum import StrEnum
from pathlib import Path

import fix.tracking
from fix.plan_model import (
    CHANGE_CAP, PLAN_SCHEMA, ItemPlan, PlanMode, PlanVerdict, classify_paths,
    item_digest, unsafe_relpath,
)
from fix.tracking import (
    ANALYSIS, CHANGE, FIELD_PLACEHOLDERS, FIELD_RE, FILES, TEST, _Box,
    _SECTION_RE, _ticked_reasons, box_pattern,
)
from fix.types import FixItem
from pr.fix import Escalation, FixOutcome, Handoff, ItemOutcome

PLAN_BOXES: tuple[_Box, ...] = (
    _Box("fix", FixOutcome.FIXED,
         "you know what to change. Replace the placeholders on the `Files:`, "
         "`Change:` and `Test:` lines under it",
         asks=False, answers=True, fields=(FILES, CHANGE, TEST)),
    _Box("already addressed", FixOutcome.ALREADY_ADDRESSED,
         "the code already does this. Replace `<why>` with file:line"),
    _Box("dismiss", FixOutcome.DISMISSED,
         "the {noun} should not be acted on. Replace `<why>` with why"),
    _Box("needs a person", FixOutcome.NEEDS_HUMAN,
         "the call is not yours. Replace `<why>` with what it turns on"),
)

IMPLEMENT_BOXES: tuple[_Box, ...] = (
    _Box("fixed", FixOutcome.FIXED,
         "you applied the plan. Replace `<why>` with the test that fails "
         "without the change"),
    _Box("plan failed", FixOutcome.NEEDS_HUMAN,
         "the code does not match the plan. Replace `<why>` with what "
         "contradicts it, and revert edits for this item"),
)

ESCALATE_BOXES: tuple[_Box, ...] = (
    _Box("fixed", FixOutcome.FIXED,
         "you fixed it. Replace `<why>` with the test that fails without it",
         answers=True),
    _Box("needs a person", FixOutcome.NEEDS_HUMAN,
         "it still needs the operator. Replace `<why>` with one sentence "
         "the reviewer-facing row prints, and the placeholder on the "
         "`Analysis:` line under it with what the operator needs to decide",
         fields=(ANALYSIS,)),
)

_PLAN_OUTCOME = {
    "fix": PlanVerdict.FIX,
    "already addressed": PlanVerdict.ALREADY_ADDRESSED,
    "dismiss": PlanVerdict.DISMISS,
    "needs a person": PlanVerdict.NEEDS_HUMAN,
}

_BOX_LINE_RE = re.compile(r"^- \[[ xX]\] ")
_FENCE = "```"
_PLAN_BOX_RE = box_pattern(PLAN_BOXES)


def _field_marks(lines: list[str]) -> list[re.Match[str] | None]:
    """The field match for each line, None for any that is not an answer.

    Lines inside a code fence are quoted code, not the agent's words: the item's
    own context sits above the boxes in fences, and an indented `Files: list[str]`
    there must not read as a field now that indentation is accepted. A box line
    ends any fence still open, so a context block left unclosed cannot hide the
    answer below it.
    """
    marks: list[re.Match[str] | None] = []
    fenced = False
    indent = 0
    for line in lines:
        stripped = line.lstrip()
        if _BOX_LINE_RE.match(line):
            fenced = False
        elif not fenced and stripped.startswith(_FENCE):
            fenced = True
            indent = len(line) - len(stripped)
            marks.append(None)
            continue
        elif (fenced and stripped.rstrip() == _FENCE
              and len(line) - len(stripped) <= indent):
            fenced = False
            marks.append(None)
            continue
        marks.append(None if fenced else FIELD_RE.match(line))
    return marks


def _fields(body: str) -> dict[str, str]:
    """Labelled fields in `body`, each running to the next field, box, or end.

    A field still holding the placeholder the render wrote reads as empty, and
    never replaces a value written for the same label elsewhere: an agent that
    fills a line above the box leaves the scaffold's own line below it untouched.
    """
    found: dict[str, str] = {}
    lines = body.splitlines()
    marks = _field_marks(lines)
    i = 0
    while i < len(lines):
        match = marks[i]
        if match is None:
            i += 1
            continue
        end = i + 1
        while (end < len(lines) and marks[end] is None
               and not _BOX_LINE_RE.match(lines[end])):
            end += 1
        first = match.group("value")
        chunks = ([first] if first.strip() else []) + lines[i + 1:end]
        text = "\n".join(chunks).strip()
        label = match.group("label")
        if text in FIELD_PLACEHOLDERS:
            found.setdefault(label, "")
        else:
            found[label] = text
        i = end
    return found


def _file_list(raw: str) -> tuple[str, ...]:
    """Paths in a Files value: comma or line separated, bulleted, backticked."""
    names: list[str] = []
    for line in raw.replace(",", "\n").splitlines():
        name = line.strip()
        for bullet in ("- ", "* "):
            name = name.removeprefix(bullet)
        name = name.strip().strip("`").strip()
        if name:
            names.append(name)
    return tuple(names)


def _plan_verdict(body: str) -> tuple[PlanVerdict, str] | None:
    ticked = _ticked_reasons(body, _PLAN_BOX_RE, fields=True)
    for box in PLAN_BOXES:
        if box.label in ticked:
            return _PLAN_OUTCOME[box.label], ticked[box.label]
    return None


def _evidence(verdict: PlanVerdict, reason: str) -> tuple[str, int]:
    """`file:line` an ALREADY_ADDRESSED reason opens with, else empty."""
    if verdict is not PlanVerdict.ALREADY_ADDRESSED or ":" not in reason:
        return "", 0
    loc = reason.partition(" — ")[0].strip()
    file, _, line_s = loc.rpartition(":")
    if not file or not line_s.isdigit():
        return "", 0
    return file, int(line_s)


def parse_plan(
    path: Path,
    items: list[FixItem],
    *,
    mode: PlanMode = PlanMode.ACT,
    head_sha: str = "",
    model: str = "",
    pr_files: frozenset[str] | None = None,
) -> dict[str, ItemPlan]:
    """Plans keyed by item id. Unticked sections are absent."""
    if not path.exists():
        return {}
    by_id = {item.id: item for item in items}
    text = path.read_text()
    matches = list(_SECTION_RE.finditer(text))
    plans: dict[str, ItemPlan] = {}
    for n, match in enumerate(matches):
        end = matches[n + 1].start() if n + 1 < len(matches) else len(text)
        item_id = match.group("id")
        body = text[match.end():end]
        picked = _plan_verdict(body)
        if picked is None:
            continue
        verdict, reason = picked
        fields = _fields(body)
        files = _file_list(fields.get("Files", ""))
        change = fields.get("Change", "")[:CHANGE_CAP]
        test = fields.get("Test", "")
        evidence_file, evidence_line = _evidence(verdict, reason)
        _rejected, outside = classify_paths(files, pr_files)
        source = by_id.get(item_id)
        plans[item_id] = ItemPlan(
            schema=PLAN_SCHEMA,
            item_id=item_id,
            verdict=verdict,
            mode=mode,
            reason=reason,
            files=files,
            change=change,
            test=test,
            answer=fields.get("Answer", ""),
            evidence_file=evidence_file,
            evidence_line=evidence_line,
            outside_pr=outside,
            item_digest=item_digest(source) if source else "",
            head_sha=head_sha,
            model=model,
        )
    return plans


def parse_implement(path: Path) -> list[ItemOutcome]:
    """Implement ticks: `plan failed` is NEEDS_HUMAN with PLAN_FAILED."""
    outcomes = fix.tracking.parse(path, IMPLEMENT_BOXES)
    for outcome in outcomes:
        if outcome.outcome is FixOutcome.NEEDS_HUMAN:
            outcome.handoff = Handoff.PLAN_FAILED
    return outcomes


def parse_escalate(path: Path) -> list[ItemOutcome]:
    """Escalate ticks plus the Analysis field as `escalation_note`."""
    if not path.exists():
        return []
    outcomes = fix.tracking.parse(path, ESCALATE_BOXES)
    text = path.read_text()
    matches = list(_SECTION_RE.finditer(text))
    notes: dict[str, str] = {}
    for n, match in enumerate(matches):
        end = matches[n + 1].start() if n + 1 < len(matches) else len(text)
        notes[match.group("id")] = _fields(text[match.end():end]).get("Analysis", "")
    for outcome in outcomes:
        outcome.escalation_note = notes.get(outcome.id, "")
        if outcome.outcome is FixOutcome.FIXED:
            outcome.escalation = Escalation.RESOLVED
        elif outcome.outcome is FixOutcome.NEEDS_HUMAN:
            outcome.escalation = Escalation.CONFIRMED
        else:
            outcome.escalation = Escalation.UNANSWERED
    return outcomes


def render_plan_body(plan: ItemPlan) -> str:
    """What the implementer is shown for one item — the plan, nothing else.

    A `fix` plan has no reason of its own: its words are the fields below, and a
    `Reason:` line would be an empty one.
    """
    files = ", ".join(plan.files)
    reason = f"Reason: {plan.reason}\n" if plan.reason else ""
    return (
        f"Verdict: {plan.verdict.value}\n"
        f"{reason}"
        f"Files: {files}\n"
        f"Change: {plan.change}\n"
        f"Test: {plan.test}\n"
    )


def plan_is_usable(plan: ItemPlan) -> bool:
    """A plan the implementer may be handed: valid, and no unsafe path."""
    if not plan.valid:
        return False
    return not any(unsafe_relpath(path) for path in plan.files)


class PlanProblem(StrEnum):
    """Why an item has no usable plan. Persisted in trail events; do not rename."""

    UNTICKED = "unticked"
    NO_FILES = "no_files"
    NO_CHANGE = "no_change"
    NO_REASON = "no_reason"
    UNSAFE_PATH = "unsafe_path"
    INVALID = "invalid"


def plan_problems(plan: ItemPlan | None) -> list[PlanProblem]:
    """What stops `plan` being handed to the implementer; empty when it may be.

    None is an item whose section the agent never ticked. A plan that is
    unusable for a reason none of the specific ones names is INVALID, so the
    answer is never empty for a plan `plan_is_usable` refuses.
    """
    if plan is None:
        return [PlanProblem.UNTICKED]
    problems: list[PlanProblem] = []
    if plan.verdict is PlanVerdict.FIX:
        if not plan.files:
            problems.append(PlanProblem.NO_FILES)
        if not plan.change.strip():
            problems.append(PlanProblem.NO_CHANGE)
    elif not plan.reason.strip():
        problems.append(PlanProblem.NO_REASON)
    if any(unsafe_relpath(path) for path in plan.files):
        problems.append(PlanProblem.UNSAFE_PATH)
    if not problems and not plan_is_usable(plan):
        problems.append(PlanProblem.INVALID)
    return problems
