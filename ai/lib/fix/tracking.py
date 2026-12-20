"""The tracking file a fix pass hands its agent, rendered and read back.

A fix pass cannot watch an agent work, so it gives it a checklist and reads the
checklist afterwards to find out what happened. That file is the interface
between the two, and this module is both halves of it: :func:`render` writes
one from :class:`~fix.types.FixItem`s, :func:`parse` reads one back as
:class:`~pr.fix.ItemOutcome`s, and the format itself is stated once, here.

Three properties the formats this replaces did not have:

**Every section carries its id**, in an HTML comment the agent has no reason to
touch. A parse therefore returns outcomes keyed by item rather than a count of
ticked boxes, which is what lets a pass say *which* work it did and lets a later
round reconcile against it.

**The vocabulary is** :class:`~pr.fix.FixOutcome`. A single checkbox is a
boolean, and a boolean cannot tell an agent that ran out of turns from one that
read the item and disagreed with it. Three boxes can, and every domain gets the
distinction rather than only the one whose format happened to encode it.

**An untouched item reads as work still owed.** No box checked parses to
`DEFERRED`, matching `ItemOutcome`'s own default and for the same reason: a
tracking file the agent never wrote to is not evidence that anything was fixed.

**A question carries an answer.** An item flagged `FixItem.question` (triage's
`asks_question`) gets an `Answer:` line under the box that fixes it, in the vocabularies whose box
declares `answers` — the single-agent `fixed` box, the escalation's, and the plan
stage's `fix` box, because the planner is the only stage shown the comment. :func:`parse` reads it back onto
`ItemOutcome.answer` and the reply and the summary row publish it, so a reviewer
who asked "which one?" is told which, not only that a commit landed.

The format is deliberately plain markdown. The agent edits it with the same
tool it edits source with, and an operator reading the file afterwards sees
what the agent saw.
"""

# doc-group: pr-state

from __future__ import annotations

import re
import textwrap
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple

import core.log
from fix.types import FixItem
from pr.fix import FixOutcome, ItemOutcome


# The exact prefix a `fixed` box's reason opens with to say no test applies.
# Owned here because three things read it: the template tells the agent to
# write it, `classify_test_evidence` recognises it, and `fix.regression`
# decides from that whether a change with no test in the commit is hedged.
NO_TEST_PREFIX = "No test:"


class RegressionEvidence(StrEnum):
    """What a claimed fix's reason says about the test behind it."""

    NAMED = "named"
    EXEMPT = "exempt"
    MISSING = "missing"
    # Not a pytest test class, whatever the name of the module that uses it.
    __test__ = False


def classify_test_evidence(reason: str) -> RegressionEvidence:
    """EXEMPT for `No test: <why>`, MISSING for an empty reason, else NAMED.

    The prefix is matched case-insensitively and needs text after it: a bare
    `No test:` is the empty `<why>` the template calls not an answer, so it
    reads as NAMED (it names nothing, but it is not an exemption either).
    """
    text = reason.strip()
    if not text:
        return RegressionEvidence.MISSING
    if (text[:len(NO_TEST_PREFIX)].casefold() == NO_TEST_PREFIX.casefold()
            and text[len(NO_TEST_PREFIX):].strip()):
        return RegressionEvidence.EXEMPT
    return RegressionEvidence.NAMED


class _Field(NamedTuple):
    """One labelled line a box carries under it, and what the render leaves there."""

    label: str
    placeholder: str


# The labelled lines a checklist can carry beside its boxes. The format is owned
# here, with the box, so the render, the instructions a prompt shows and the
# parser in `fix.stage_tracking` cannot describe three different files: the plan
# stage once documented `- **Files:**` bullets while its parser read only plain
# `Files:` lines, and every plan came back reading as empty.
FILES = _Field("Files", "<paths>")
CHANGE = _Field("Change", "<what to change>")
TEST = _Field("Test", "<test id — asserts, or No test: why>")
ANALYSIS = _Field(
    "Analysis", "<options, a recommendation, the file:line evidence>",
)
# The reviewer-facing answer to a question, written under the `fixed` box of an
# item whose comment asked one. Not part of any box's `fields` — only an item
# flagged `FixItem.question` carries the line — but a label like the rest, so
# `FIELD_RE` and the placeholder set recognise it wherever the file is read.
ANSWER = _Field(
    "Answer",
    "<one or two sentences: the position you took and why, for the reviewer>",
)
FIELDS = (FILES, CHANGE, TEST, ANALYSIS, ANSWER)

# A line carrying a field label, in the plain form the render writes and the
# decorated forms an agent reaches for instead: indented, bulleted, bold
# (`**Files:**` and `**Files**:`). The label has to open the line's content, so
# a sentence that merely mentions `Test:` mid-line is not one.
FIELD_RE = re.compile(
    r"^[ \t]*(?:[-*][ \t]+)?(?:\*\*)?(?P<label>%s)(?::\*\*|\*\*:|:)[ \t]*(?P<value>.*)$"
    % "|".join(field.label for field in FIELDS)
)

# What the render leaves in a field nobody filled in. Reads back as no value, for
# the same reason `_WHY` reads as no reason.
FIELD_PLACEHOLDERS = frozenset(field.placeholder for field in FIELDS)


class _Box(NamedTuple):
    """One box, in the label the file writes and the sentence the prompt uses.

    Both halves sit on the same record so a box cannot exist in one and not the
    other: a label with no contract beside it would render an ask no prompt
    explains, and a contract with no label would explain a box nothing writes.
    """

    label: str
    outcome: FixOutcome
    contract: str
    # False for a box whose reason lives in labelled fields instead of after
    # the tick (the plan vocabulary's `fix` box).
    asks: bool = True
    # The labelled lines the render writes under this box, in order.
    fields: tuple[_Field, ...] = ()
    # True for the box whose reason is the answer to a question the comment
    # asks. Declared, not inferred: the verify `verified` box is also FIXED.
    answers: bool = False


# The boxes offered for each item, in the order they are rendered and the order
# a contradiction is resolved in. FIXED leads because it is the only one of the
# three that is a fact about the tree rather than a position about the item: an
# agent that both applied a fix and argued against the item still applied it.
#
# The contract sentences are held here, rather than in the templates, because
# the label each one explains is here: a box renamed and explained in three
# prompt files is three places to remember, which is the drift the shared render
# exists to prevent. `{noun}` is what the calling domain calls one item. The
# examples of what earns each box are the domain's and stay in its own template.
_BOXES: tuple[_Box, ...] = (
    _Box("fixed", FixOutcome.FIXED,
         "you applied the change. Apply it with the Edit tool on the source "
         "file first, then replace `<why>` with the test that now fails "
         "without it — the test's name, or the case you added to an existing "
         "one. If the change needs no test — prose, a comment, a rename with "
         "no behaviour behind it — say that instead, in those words",
         answers=True),
    _Box("declined", FixOutcome.DECLINED,
         "you read the {noun} and it should not be acted on. Replace `<why>` "
         "with the reason, in one sentence — required: a decline with no "
         "reason is handed to a person instead"),
    _Box("needs a person", FixOutcome.NEEDS_HUMAN,
         "the {noun} is real but the call is not yours. Replace `<why>` with "
         "what the decision turns on"),
)

# What the render leaves where the agent writes its reason. Parsed back to an
# empty reason, so a box ticked without the placeholder being replaced does not
# report the placeholder as the agent's words.
_WHY = "<why>"

# Every fix box asks for the agent's words after the tick. FIXED joins the other
# two because "the change speaks for itself" turned out to be the thing that was
# not true: a ticked box means an edit was made, and across five consecutive fix
# passes four of them edited code and shipped no assertion, while the fifth
# added a case for an accented path and left the common one uncovered. Nothing
# in the format could tell that from a fix that was genuinely untestable,
# because the box had nowhere to say which one it was. Now it does, and an
# exemption is a sentence an operator can read and disagree with.
_REASONED = frozenset(
    {FixOutcome.FIXED, FixOutcome.DECLINED, FixOutcome.NEEDS_HUMAN},
)

_SECTION_RE = re.compile(
    r"^## <!-- fix:(?P<id>[^\r\n]+?) -->[ ]*(?P<heading>.*)$", re.MULTILINE,
)


def _validate_item_id(item_id: str) -> None:
    """Refuse ids that cannot round-trip through `_SECTION_RE`."""
    if (not item_id or item_id != item_id.strip()
            or "\n" in item_id or "\r" in item_id or "-->" in item_id):
        raise ValueError(f"invalid FixItem id: {item_id!r}")


def box_pattern(boxes: tuple[_Box, ...]) -> re.Pattern[str]:
    """The `- [x] <label>` matcher for one set of boxes.

    Built per set rather than once per module: the verify gate answers in a
    different vocabulary from the fix pass — whether a fix holds up, not whether
    one was applied — and a single pattern covering both would let an agent tick
    the other pass's box and have it read as an answer here.
    """
    return re.compile(
        r"^- \[(?P<mark>[ xX])\] (?P<label>%s)(?P<rest>[^\w\n].*)?$"
        % "|".join(re.escape(box.label) for box in boxes),
        re.MULTILINE,
    )

# Whatever follows the label is `rest`, left for `_reason` to interpret rather
# than pinned to the separator the render happens to write. The one character it
# may not start with is a newline: a bare `- [ ] fixed` would otherwise swallow
# the line below it as its own reason and the box on that line would never be
# seen at all.
_BOX_RE = box_pattern(_BOXES)

# What stands between a ticked box's label and the agent's words after it. The
# render writes an em dash, but the agent is writing prose and reaches for a
# colon or a plain hyphen often enough that matching only the one character
# would read those lines as no box at all — and a tick read as untouched sends a
# later pass back over work already done. Anything after the label is the
# reason; this only says where the reason starts. Brackets are left in place:
# half of a wrapped aside is worse to read than the whole of one.
_REASON_LEAD = re.compile(r"^[\s—–:.,;-]+")

# Where a box's reason stops: the next box, or in a vocabulary that has labelled
# fields the first of those lines. The next section never appears in
# the text this is searched against — both call sites already slice `body`
# down to one section (`text[match.end():end]`, `end` being the next match's
# start) before handing it to `_ticked_reasons` — so matching a section heading
# here would be unreachable.
_REASON_END_RE = re.compile(r"^- \[[ xX]\] ", re.MULTILINE)
_FIELD_LINE_RE = re.compile(FIELD_RE.pattern, re.MULTILINE)

_LOCATION_RE = re.compile(r"^(?P<file>.+):(?P<line>\d+)$")

_HEADING_SEP = " — "


def _suffix(box: _Box, reasoned: frozenset) -> str:
    """What the render leaves after a box's label for the agent to fill in.

    `reasoned` is the vocabulary's own set rather than the fix pass's. Both sets
    currently ask on every box, but they ask for different things — a fix names
    the test that holds the change, a verdict names what was run — and the
    parameter is what lets one change its mind without silently moving the
    other. A single shared set would make that drift invisible.
    """
    if not box.asks:
        return ""
    return f" — {_WHY}" if box.outcome in reasoned else ""


def field_lines(box: _Box) -> list[str]:
    """The placeholder lines the render writes under `box`, one per field."""
    return [f"  {field.label}: {field.placeholder}" for field in box.fields]


# What an item flagged `question` is told. It sits in the section body, above
# the boxes, because the item is the only thing that knows it asked one.
_QUESTION_NOTE = (
    "**This comment asks a question.** Fixing the code does not answer it: the "
    "reviewer will read your answer, not the diff. Under the box that "
    "fixes it, replace the placeholder on the `Answer:` line with one or two "
    "sentences stating the position you took and why, in "
    "the terms the question was asked in. Do not restate the edit."
)


def _carries_answer(box: _Box) -> bool:
    """Whether the `Answer:` line belongs under this box.

    A box declares it with `answers`. In the staged comments path that is the
    plan stage's `fix` box, not the implement stage's: only the planner is shown
    the reviewer's comment, so only it can say what the question was answered
    with. The implementer is deliberately comment-blind.
    """
    return box.answers and box.outcome is FixOutcome.FIXED


def render(
    title: str, items: list[FixItem], boxes: tuple[_Box, ...] = _BOXES,
) -> str:
    """The tracking file for `items`, under `title`, as markdown.

    Rendered rather than accumulated so the file is a function of the work: a
    pass that rebuilds it per batch, or rebuilds it for a retry over what is
    left, gets a file describing exactly the items in hand and nothing else.

    `boxes` is the vocabulary the answering agent writes in. It is a parameter
    rather than the module constant because the verify gate asks a different
    question of the same items — see `VERIFY_BOXES`.
    """
    return "\n".join([f"# {title}\n", *(_section(item, boxes) for item in items)])


def _section(item: FixItem, boxes: tuple[_Box, ...]) -> str:
    """One item's section: heading, body, then a box per outcome on offer.

    A question gets its note and an `Answer:` line only when some box in this
    vocabulary can carry one — the plan stage's cannot, so a flagged item is
    rendered there exactly as an unflagged one is.
    """
    _validate_item_id(item.id)
    heading = f"## <!-- fix:{item.id} --> {item.location()}"
    if item.label:
        heading += f"{_HEADING_SEP}{item.label}"
    body = item.body.strip()
    asks_answer = item.question and any(_carries_answer(b) for b in boxes)
    if asks_answer:
        body += ("\n\n" if body else "") + _QUESTION_NOTE
    section = heading + "\n\n" + (f"{body}\n\n" if body else "")
    for box in boxes:
        section += f"- [ ] {box.label}{_suffix(box, _reasoned_for(boxes))}\n"
        section += "".join(f"{line}\n" for line in field_lines(box))
        if asks_answer and _carries_answer(box):
            section += f"  {ANSWER.label}: {ANSWER.placeholder}\n"
    return section


def verify_instructions(noun: str) -> str:
    """How to answer the verify file, in the words `parse_verdicts` reads back."""
    boxes = "\n".join(
        f"- `- [x] {box.label} — <why>` — {box.contract.format(noun=noun)}"
        for box in VERIFY_BOXES
    )
    return textwrap.dedent("""\
        Every {noun} above carries three boxes. Answer each one by ticking
        exactly one of them with the Edit tool, in the tracking file, replacing
        `<why>` with your evidence:

        {boxes}

        Leave all three unticked only for a {noun} you never got to. That reads
        as unverified — the same as ticking `not verified`, but without telling
        anyone why — so prefer the box and the reason.""").format(
        noun=noun, boxes=boxes)


def parse_verdicts(path: Path) -> dict[str, tuple[bool | None, str]]:
    """The gate's verdict per item id: (ok, detail).

    `ok` is True for verified, False for broken, None for not verified. An id
    with nothing ticked is absent from the result rather than present as None —
    the caller distinguishes "the gate said it could not tell" from "the gate
    never answered", and only the first carries a reason worth printing.
    """
    if not path.exists():
        return {}
    text = path.read_text()
    verdicts: dict[str, tuple[bool | None, str]] = {}
    matches = list(_SECTION_RE.finditer(text))
    for n, match in enumerate(matches):
        end = matches[n + 1].start() if n + 1 < len(matches) else len(text)
        verdict = _section_verdict(text[match.end():end])
        if verdict is not None:
            verdicts[match.group("id")] = verdict
    return verdicts


def _section_verdict(body: str) -> tuple[bool | None, str] | None:
    """One section's verdict, or None when nothing was ticked.

    Ticking more than one resolves by `VERIFY_BOXES` order, the same way
    `_record_verdict` resolves the fix boxes: an agent that reorders the list
    cannot change what its answer means.
    """
    ticked = _ticked_reasons(body, _VERIFY_BOX_RE)
    for box in VERIFY_BOXES:
        if box.label in ticked:
            return _VERDICT_OK[box.label], ticked[box.label]
    return None


# Which box means what, as the three-valued answer `Verdict.ok` carries.
_VERDICT_OK: dict[str, bool | None] = {
    "verified": True, "not verified": None, "broken": False,
}


_NUMBER_WORDS = {2: "two", 3: "three", 4: "four"}


def _field_guide(boxes: tuple[_Box, ...], reasoned: frozenset) -> str:
    """The lines under a box that carries fields, as the agent will find them.

    Built from `field_lines`, the same text the render writes, so the guide is
    the file's own layout and not a description of it.
    """
    guides = []
    for box in boxes:
        if not box.fields:
            continue
        shown = "\n".join([f"- [x] {box.label}{_suffix(box, reasoned)}", *field_lines(box)])
        lines = textwrap.indent(shown, "    ")
        guides.append(
            f"Under `{box.label}` the file carries these lines. Replace each "
            "placeholder in place and keep every label as written — plain "
            "text at the start of the line, no bullet, no bold. A value may "
            f"run onto the lines below it:\n\n{lines}"
        )
    return "\n\n".join(guides)


def instructions(noun: str, boxes: tuple[_Box, ...] = _BOXES) -> str:
    """How to answer the file, in the words `parse` reads back.

    Every domain's prompt asks for the same boxes, so the ask is rendered
    from `_BOXES` rather than restated once per template. `noun` is what the
    domain calls one item — "finding", "thread", "failure" — and what belongs
    in each box is the domain's own to say, in its own template. The count in
    the sentence is `len(boxes)`: a vocabulary with two boxes or four is not
    told it has three.

    The alternative is the format written down four times: here, and in each
    prompt that describes it. Three fix passes drifted apart doing exactly that
    with their pipelines, and a prompt that asks for a box `parse` no longer
    looks for fails silently — every item comes back reading as work still owed.
    """
    reasoned = _reasoned_for(boxes)
    listed = "\n".join(
        f"- `- [x] {box.label}{_suffix(box, reasoned)}` — "
        f"{box.contract.format(noun=noun)}"
        for box in boxes
    )
    guide = _field_guide(boxes, reasoned)
    count = _NUMBER_WORDS.get(len(boxes), str(len(boxes)))
    text = textwrap.dedent("""\
        Every {noun} above carries {count} boxes. Answer each one by ticking exactly
        one of them with the Edit tool, in the tracking file, having read the file
        it points at first. Each box asks for your words after it — replace
        `<why>` with them:

        {boxes}
        {guide}
        A behaviour change ticked `fixed` is expected to carry a test that fails
        without it. Write a regression test as part of the fix and name it in the
        box. Where one genuinely does not apply, say so in the box and say why —
        that is an answer, and an empty `<why>` is not.

        Leave every box unticked only for a {noun} you never got to. That
        reads as work still owed and the {noun} is handed to another pass, so use
        it for what you ran out of turns for — never as a way to pass over a
        {noun} you read and had an answer for.""").format(
        noun=noun, count=count, boxes=listed,
        guide=f"\n{guide}\n" if guide else "",
    )
    return text


def write(
    path: Path, title: str, items: list[FixItem],
    boxes: tuple[_Box, ...] = _BOXES,
) -> None:
    """Render `items` to `path`, creating the directory that holds it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(title, items, boxes))


# ── the verify gate's vocabulary ────────────────────────────────────────────
#
# The gate answers a different question from the pass it checks: not "did you
# apply a change" but "does the change hold up when run". Three answers, and the
# middle one is load-bearing — a gate with only pass and fail would have to call
# a fix it could not exercise one or the other, and both are lies. Most projects
# have paths nothing runnable covers.
#
# `broken` is deliberately the narrow one: it means something was run and it
# failed, and it is the only verdict that costs the operator a fix. The prompt
# in verify-fixes.md says to default to `not verified` when uncertain.
# The gate answers for three kinds of claim — a fix that was applied, a
# decline that rejected the {noun} instead, and a triage verdict that the code
# already does what was asked — so each contract has to read correctly for all
# of them. "the claim" covers them where "the fix" would leave an agent checking
# a decline or an already-addressed verdict with no box that describes what it
# found.
VERIFY_BOXES: tuple[_Box, ...] = (
    _Box("verified", FixOutcome.FIXED,
         "the claim holds. For a fix, you ran something against the changed "
         "path and it did what the reviewer asked; for a decline, you checked "
         "the reason against the tree and it is true; for an already-addressed "
         "verdict, the code at the cited line does what the reviewer asked. "
         "Replace `<why>` with what you ran or read"),
    _Box("not verified", FixOutcome.DEFERRED,
         "you could not establish it either way — nothing runnable covers this "
         "path, or the only test that does is vacuous. Replace `<why>` with "
         "what stopped you"),
    _Box("broken", FixOutcome.NEEDS_HUMAN,
         "the claim does not hold. For a fix, you ran something and it did not "
         "work; for a decline, the reason is false against the tree — it "
         "describes the pass's own uncommitted edits, or cites a commit that "
         "does not contain what it claims; for an already-addressed verdict, "
         "the behaviour the reviewer asked for is absent or wrong at the cited "
         "line. Replace `<why>` with what you found"),
)

_VERIFY_BOX_RE = box_pattern(VERIFY_BOXES)

# Every verify box asks for a reason, including the passing one: "what did you
# run" is the whole evidentiary value of a verdict that says a fix works.
_VERIFY_REASONED = frozenset(box.outcome for box in VERIFY_BOXES)


def _reasoned_for(boxes: tuple[_Box, ...]) -> frozenset:
    """Which of `boxes` owe the agent's words after the tick."""
    if boxes is VERIFY_BOXES:
        return _VERIFY_REASONED
    if boxes is _BOXES:
        return _REASONED
    return frozenset(box.outcome for box in boxes if box.asks)


def parse(path: Path, boxes: tuple[_Box, ...] = _BOXES) -> list[ItemOutcome]:
    """What the agent recorded, one outcome per section, in file order.

    A file that does not exist is a pass that never got as far as writing one,
    which is no outcomes rather than an error — the caller knows which items it
    handed over and reads their absence as work still owed.

    Everything the outcome carries comes from the file itself, including `file`
    and `line`, which are read back out of the section heading. That is what
    makes this a round trip rather than a half one: the caller does not have to
    hold the items it rendered in order to interpret the answer.
    """
    if not path.exists():
        return []
    text = path.read_text()
    outcomes: list[ItemOutcome] = []
    matches = list(_SECTION_RE.finditer(text))
    for n, match in enumerate(matches):
        end = matches[n + 1].start() if n + 1 < len(matches) else len(text)
        outcomes.append(_section_outcome(
            match, text[match.end():end], boxes,
        ))
    return outcomes


def checked(path: Path, boxes: tuple[_Box, ...] = _BOXES) -> int:
    """How many boxes the agent ticked, across every section.

    The guard that decides whether a pass produced anything asks this, so it
    counts boxes rather than items: an agent that ticked one box out of thirty
    was working, and only an agent that ticked none was thrashing.
    """
    if not path.exists():
        return 0
    pattern = _BOX_RE if boxes is _BOXES else box_pattern(boxes)
    return sum(
        1 for box in pattern.finditer(path.read_text())
        if box.group("mark") in "xX"
    )


def _section_outcome(
    match: re.Match, body: str, boxes: tuple[_Box, ...] = _BOXES,
) -> ItemOutcome:
    """One section's outcome — its heading gives the anchor, its boxes the verdict."""
    outcome = _anchor(match.group("heading"))
    outcome.id = match.group("id")
    _record_verdict(outcome, body, boxes)
    return outcome


def _anchor(heading: str) -> ItemOutcome:
    """An outcome carrying the file and line a section heading points at.

    The heading is `<location> — <label>` and the label is free text, so the
    split takes the first separator only. A location that is not `path:line` —
    a whole file, or the em dash that stands in for no path at all — anchors to
    the path it does have and a zero line.
    """
    location = heading.split(_HEADING_SEP, 1)[0].strip()
    if location in ("", "—"):
        return ItemOutcome()
    anchored = _LOCATION_RE.match(location)
    if not anchored:
        return ItemOutcome(file=location)
    return ItemOutcome(file=anchored.group("file"), line=int(anchored.group("line")))


def _record_verdict(
    into: ItemOutcome, body: str, boxes: tuple[_Box, ...] = _BOXES,
) -> None:
    """Set the outcome and reason a section's boxes record.

    Ticking nothing leaves `ItemOutcome`'s own `DEFERRED` default standing.
    Ticking more than one resolves by `_BOXES` order rather than by position in
    the file, so an agent that reorders the list cannot change what its answer
    means.

    Every box in `_BOXES` asks for a reason, so this always keeps one — `_BOXES`
    and `_REASONED` name the same three outcomes. A FIXED entry's reason is its
    test evidence, and it is kept for the same purpose the other two are kept
    for: an operator reading what the pass claimed, and deciding whether to
    believe it.

    A FIXED box ticked with no reason — the agent left `<why>` standing — is
    read as FIXED regardless: the ask is a prompt contract, not a parse-time
    gate (see `test_a_fix_ticked_without_evidence_still_reads_as_fixed`). The
    warning here is for the operator watching the run; the durable record is
    `fix.batches.record_unevidenced`, which emits one trail event per pass so
    the claim is still answerable once the terminal has scrolled away.
    """
    pattern = _BOX_RE if boxes is _BOXES else box_pattern(boxes)
    ticked = _ticked_reasons(
        body, pattern, fields=any(box.fields for box in boxes),
    )
    for box in boxes:
        if box.label not in ticked:
            continue
        into.outcome = box.outcome
        into.reason = ticked[box.label]
        if box.outcome is FixOutcome.FIXED:
            into.answer = _answer(body, pattern, box.label)
        if box.asks and box.outcome is FixOutcome.FIXED and not into.reason:
            core.log.warn(f"{into.id}: ticked fixed with no test evidence")
        return


# The `Answer:` line as the render writes it, and as an agent reaches for it
# (bulleted, bold). Searched only below the first box: the section above the
# boxes is the item's own context, which can quote a reviewer's `Answer:`.
_ANSWER_LINE_RE = re.compile(
    r"^[ \t]*(?:[-*][ \t]+)?(?:\*\*)?%s(?::\*\*|\*\*:|:)[ \t]*(?P<value>.*)$"
    % re.escape(ANSWER.label),
    re.MULTILINE,
)


def _answer(body: str, pattern: re.Pattern[str], label: str) -> str:
    """The text on the section's `Answer:` line, as one line, or "" when none.

    Runs to the next box or labelled line, the way a wrapped reason does, and
    the placeholder the render leaves reads as no answer for the same reason
    `_WHY` reads as no reason.
    """
    box = next(
        (m for m in pattern.finditer(body)
         if m.group("label") == label and m.group("mark") in "xX"),
        None,
    )
    scaffold = ""
    if box:
        scaffold = body[box.end():]
        following_box = _REASON_END_RE.search(scaffold)
        if following_box:
            scaffold = scaffold[:following_box.start()]
    found = _ANSWER_LINE_RE.search(scaffold)
    if not found:
        return ""
    tail = scaffold[found.end():]
    stop = _REASON_END_RE.search(tail)
    following = _FIELD_LINE_RE.search(tail[:stop.start() if stop else len(tail)])
    end = following.start() if following else (stop.start() if stop else len(tail))
    text = " ".join(f"{found.group('value')} {tail[:end]}".split())
    return "" if text == ANSWER.placeholder else text


def _ticked_reasons(
    body: str, pattern: re.Pattern[str], *, fields: bool = False,
) -> dict[str, str]:
    """Every ticked box in `body`, as label to the whole reason written for it.

    The box pattern is line-anchored, so `rest` is only the reason's first line.
    An agent writing prose wraps it — the editor it uses wraps it for free — and
    reading `rest` alone truncated the reason at the wrap, mid-sentence. What
    was lost was the specific half: a decline's first line says the premise does
    not hold and the second names the commit that settles it, so the operator
    was shown the claim with its evidence cut off and no sign anything was
    missing. The continuation is taken up to the next box or section instead.

    `fields` is for a vocabulary whose boxes carry labelled lines (`Files:`,
    `Analysis:`): those lines are the answer's other half and not part of the
    reason, so it stops at the first of them. Left off for the others, where a
    wrapped reason that happens to open a line with `Test:` is still the reason.
    """
    reasons: dict[str, str] = {}
    for box in pattern.finditer(body):
        if box.group("mark") not in "xX":
            continue
        tail = body[box.end():]
        stop = _REASON_END_RE.search(tail)
        end = stop.start() if stop else len(tail)
        field = _FIELD_LINE_RE.search(tail[:end]) if fields else None
        if field:
            end = field.start()
        # The answer is its own value, not the tail of the reason above it.
        answer = _ANSWER_LINE_RE.search(tail[:end])
        if answer:
            end = answer.start()
        rest = (box.group("rest") or "") + tail[:end]
        reasons[box.group("label")] = _reason(rest)
    return reasons


def _reason(rest: str | None) -> str:
    """The agent's words after a ticked box's label, without the separator.

    The placeholder the render leaves behind reads as no reason: a box ticked
    without it being replaced said nothing, and reporting `<why>` back to a
    reviewer as the agent's reasoning is worse than reporting none.

    Continuation lines arrive with their indentation and their newlines, and go
    out as one line: the reason is rendered into a review document and a commit
    message, both of which are read as prose rather than as the tracking file's
    layout.
    """
    text = _REASON_LEAD.sub("", (rest or "").strip()).strip()
    text = " ".join(text.split())
    return "" if text == _WHY else text
