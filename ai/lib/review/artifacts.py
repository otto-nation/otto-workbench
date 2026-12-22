"""What a review agent writes: one JSON document per phase, each a frozen dataclass.

Scout, holistic, group, single, synthesis and disprove each write one of the
types here. The field guide and output format are `review.artifact_format`'s.
A test holds each example to the strict reader and to `problems()`.

The types are narrower than the record on purpose. `ReviewRecord` carries what
the harness decides — dispositions, stable IDs, failures, static analysis,
checkboxes — and an agent must not be able to write any of it. The strict
reader rejects an unknown key, so a harness field in an agent's document is a
named error rather than a value silently taken. `to_record` is the one
conversion, and `as_group_artifact` is its inverse for the one prompt that
shows a merged record back to an agent (synthesis).

A finding's severity is its ID's first letter, so the two cannot disagree.
`TriageEntry`, `LedgerLine` and `VerifiedNote` are the record's own types: what an agent
writes there is exactly what the record keeps.
"""

# doc-group: findings

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

import core.log
import review.behaviours
from core.phases import Mode
from core.trail import Trail, twarn
from review.behaviour_types import BehaviourReport
from review.grammar import SEVERITY_KEY, FindingIdentity, strip_line_suffix
from review.budget import DERIVED_AREA_RESERVE_BYTES, MAX_QUESTIONS, MAX_VERIFIED
from review.claim_types import ClaimReport, ClaimSource, ClaimVerdict
from review.ingest import IngestError, IngestErrorKind
from review.reply_threads import ReplyThreads
from review.record import Disposition, LedgerLine, Question, RecordFinding, ReviewRecord, TriageEntry
from review.record import VerifiedNote, numbered_questions
from review.store import StoredReview
from review.types import SEVERITIES, SEVERITY_MUST, SEVERITY_SHOULD, PriorDisposition, ReplyState

# A finding ID: a severity key, then a number from 1. The key class is the one
# every reader of a finding ID uses, built from `SEVERITIES`.
_ID_RE = re.compile(rf"^{SEVERITY_KEY}[1-9]\d*$")
# Disprove challenges must-fix and should-fix findings only.
_CHALLENGED_RE = re.compile(rf"^[{SEVERITY_MUST}{SEVERITY_SHOULD}][1-9]\d*$")
_KEYS = ", ".join(s.key for s in SEVERITIES)

# How many focus areas a phase may derive. Defined here, beside the artifacts
# that carry derived focus, and read by `review.focus` when it adopts them.
MAX_DERIVED_FOCUS = 3


def _error(kind: IngestErrorKind, at: str, detail: str) -> IngestError:
    return IngestError(kind, 0, detail, at=at)


def _empty(at: str, what: str) -> IngestError:
    return _error(IngestErrorKind.EMPTY_FIELD, at, f"{what} is empty")


def _location_problems(
    path: str | None, line: int | None, end_line: int | None, at: str,
) -> list[IngestError]:
    """The first thing wrong with a location, or nothing.

    One problem at most: each check below assumes the ones above it held.
    """
    if path is None and line is None and end_line is None:
        return []
    if path is None:
        return [_error(IngestErrorKind.BAD_LOCATION, f"{at}.line",
                       "a line needs a path; set path, or make line null")]
    if not path.strip():
        return [_error(IngestErrorKind.BAD_LOCATION, f"{at}.path",
                       "path is empty; use null for a finding about the whole PR")]
    if strip_line_suffix(path) != path:
        return [_error(IngestErrorKind.LINE_IN_PATH, f"{at}.path",
                       f"{path!r} carries a line number; put it in line and end_line")]
    if line is not None and line < 1:
        return [_error(IngestErrorKind.BAD_LOCATION, f"{at}.line", "line numbers start at 1")]
    if end_line is not None and (line is None or end_line < line):
        return [_error(IngestErrorKind.BAD_LOCATION, f"{at}.end_line",
                       "end_line needs a line at or before it")]
    return []


def _duplicates(ids: list[str], at: str) -> list[IngestError]:
    return [
        _error(IngestErrorKind.DUPLICATE_ID, at, f"{fid} is used {n} times")
        for fid, n in Counter(ids).items() if n > 1
    ]


# ── Findings ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class AgentFinding:
    """One finding as an agent writes it."""

    id: str
    path: str | None = None
    line: int | None = None
    end_line: int | None = None
    body: str = ""
    evidence: str = ""
    sid: str = ""
    declined: str = ""

    @property
    def severity(self) -> str:
        return self.id[:1]

    def problems(self, at: str) -> list[IngestError]:
        out = _location_problems(self.path, self.line, self.end_line, at)
        if not _ID_RE.fullmatch(self.id):
            out.append(_error(IngestErrorKind.UNKNOWN_SEVERITY, f"{at}.id",
                              f"{self.id!r} is not a severity key ({_KEYS}) and a number from 1"))
        if not self.body.strip():
            out.append(_empty(f"{at}.body", "a finding's body"))
        if self.declined.strip() and not self.sid.strip():
            out.append(_error(IngestErrorKind.BAD_CARRY, f"{at}.declined",
                              "only a carried prior finding can be declined; set sid to its "
                              "`<!-- sid: … -->` value, or make declined \"\""))
        return out

    def declines_unbelieved(self, declinable: frozenset[str]) -> bool:
        """Whether a decline is set that `declinable` does not back. The one rule ingest and `to_record` share."""
        sid = self.sid.strip()
        return bool(self.declined.strip()) and (not sid or sid not in declinable)

    def to_record(
        self, *, checkbox: bool, declinable: frozenset[str], trail: Trail | None = None,
    ) -> RecordFinding:
        """This finding as the record keeps it, open unless it carries a decline the harness believes.

        A decline is believed only when `sid` names a finding the prior round
        held (`declinable`, from `declinable_sids`). Any other is kept open, its
        reason dropped, and logged: an agent cannot adjudicate its own finding.
        `trail`, when given, also records the discard.
        """
        path, body, sid = self.path or "", self.body.strip(), self.sid.strip()
        declined = self.declined.strip()
        if self.declines_unbelieved(declinable):
            why = "declined without a sid" if not sid else f"declined, but {sid} names no prior finding"
            core.log.warn(f"{self.id}: {why} — kept open")
            twarn(trail, "review.decline_discarded", f"{self.id}: {why} — kept open",
                  data={"finding": self.id, "sid": sid})
            declined = ""
        return RecordFinding(
            id=self.id, severity=self.severity, path=path, line=self.line,
            end_line=self.end_line, body=body, evidence=self.evidence.strip("\n"),
            stable_id=FindingIdentity.of_fields(path, self.line, body).stable_id,
            sid=sid,
            disposition=Disposition.DECLINED if declined else Disposition.OPEN,
            reason=declined, checkbox=checkbox,
        )


@dataclass(frozen=True)
class AgentQuestion:
    """One question for the author as an agent writes it. The harness numbers it."""

    path: str | None = None
    line: int | None = None
    body: str = ""


def _kept_notes(notes: tuple, at: str) -> tuple:
    kept, dropped = [], []
    for i, n in enumerate(notes):
        why = _location_problems(n.path, n.line, None, f"{at}[{i}]") or (
            [_empty(f"{at}[{i}].body", "a body")] if not n.body.strip() else [])
        (dropped if why else kept).append(why[0] if why else n)
    if dropped:
        core.log.warn("; ".join(f"dropped {e.at}: {e.detail}" for e in dropped))
    return tuple(kept)


def _capped(notes: tuple, cap: int, what: str) -> tuple:
    """The first `cap` of `notes`; the field note states the cap, so more is the agent's overrun."""
    if len(notes) > cap:
        core.log.warn(f"{len(notes)} {what} written; keeping the first {cap}")
    return notes[:cap]


def _record_questions(questions: tuple[AgentQuestion, ...]) -> tuple[Question, ...]:
    asked = _capped(_kept_notes(questions, "$.questions"), MAX_QUESTIONS, "questions")
    return numbered_questions(Question("", q.path, q.line, q.body.strip()) for q in asked)


def _record_verified(verified: tuple[VerifiedNote, ...]) -> tuple[VerifiedNote, ...]:
    kept = _capped(_kept_notes(verified, "$.verified"), MAX_VERIFIED, "verified notes")
    return tuple(replace(v, body=v.body.strip()) for v in kept)


def _findings_problems(findings: tuple[AgentFinding, ...], at: str) -> list[IngestError]:
    out: list[IngestError] = []
    for i, f in enumerate(findings):
        out += f.problems(f"{at}[{i}]")
    return out + _duplicates([f.id for f in findings], at)


def _triage_problems(triage: tuple[TriageEntry, ...], at: str) -> list[IngestError]:
    return [_empty(f"{at}[{i}].path", "a triage entry's path")
            for i, e in enumerate(triage) if not e.path.strip()]


def _ledger_problems(lines: tuple[LedgerLine, ...], at: str) -> list[IngestError]:
    out: list[IngestError] = []
    for i, entry in enumerate(lines):
        if not _ID_RE.fullmatch(entry.id):
            out.append(_error(IngestErrorKind.UNKNOWN_SEVERITY, f"{at}[{i}].id",
                              f"{entry.id!r} is not a prior finding's ID"))
        if entry.path is not None and not entry.path.strip():
            out.append(_error(IngestErrorKind.BAD_LOCATION, f"{at}[{i}].path",
                              "path is empty; use null when the prior finding named none"))
    return out


@dataclass(frozen=True)
class GroupArtifact:
    """What one group agent writes (`group-N.json`)."""

    triage: tuple[TriageEntry, ...] = ()
    findings: tuple[AgentFinding, ...] = ()
    prior_findings: tuple[LedgerLine, ...] = ()
    behaviours: tuple[BehaviourReport, ...] | None = None
    questions: tuple[AgentQuestion, ...] = ()
    verified: tuple[VerifiedNote, ...] = ()

    def problems(self) -> tuple[IngestError, ...]:
        return tuple(
            _triage_problems(self.triage, "$.triage")
            + _findings_problems(self.findings, "$.findings")
            + _ledger_problems(self.prior_findings, "$.prior_findings"))

    def to_record(self, *, declinable: frozenset[str], trail: Trail | None = None) -> ReviewRecord:
        """The group's record. A group writes no checkboxes; the review's are synthesis's."""
        return ReviewRecord(
            triage=self.triage or None,
            findings=tuple(f.to_record(checkbox=False, declinable=declinable, trail=trail) for f in self.findings),
            ledger=self.prior_findings,
            behaviours=review.behaviours.from_group(
                self.behaviours,
                files=[
                    {"path": f.path, "additions": 1}
                    for f in self.findings if f.path
                ],
            ), questions=_record_questions(self.questions),
            verified=_record_verified(self.verified))

    @classmethod
    def example(cls, mode: Mode) -> GroupArtifact:
        return cls(triage=_EXAMPLE_TRIAGE, findings=_EXAMPLE_FINDINGS,
                   prior_findings=_EXAMPLE_LEDGER, behaviours=_EXAMPLE_BEHAVIOURS,
                   questions=_EXAMPLE_QUESTIONS, verified=_EXAMPLE_VERIFIED)


@dataclass(frozen=True)
class ReviewArtifact:
    """What the single agent and synthesis write (`single.json`, `synthesis.json`)."""

    summary: str
    findings: tuple[AgentFinding, ...] = ()
    triage: tuple[TriageEntry, ...] = ()
    prior_findings: tuple[LedgerLine, ...] = ()
    focus: tuple[FocusReport, ...] = ()
    claims: tuple[ClaimReport, ...] | None = None
    behaviours: tuple[BehaviourReport, ...] | None = None
    questions: tuple[AgentQuestion, ...] = ()
    verified: tuple[VerifiedNote, ...] = ()

    def problems(self) -> tuple[IngestError, ...]:
        summary = [] if self.summary.strip() else [_empty("$.summary", "the summary")]
        return tuple(
            summary
            + _triage_problems(self.triage, "$.triage")
            + _findings_problems(self.findings, "$.findings")
            + _ledger_problems(self.prior_findings, "$.prior_findings")
            + _focus_report_problems(self.focus, "$.focus"))

    def to_record(
        self, *, checkbox: bool, declinable: frozenset[str], trail: Trail | None = None,
    ) -> ReviewRecord:
        """The review's record. `checkbox` is the mode's: a self-review is a checklist."""
        return ReviewRecord(
            summary=self.summary.strip(),
            findings=tuple(f.to_record(checkbox=checkbox, declinable=declinable, trail=trail) for f in self.findings),
            triage=self.triage or None,
            ledger=self.prior_findings,
            questions=_record_questions(self.questions),
            verified=_record_verified(self.verified))

    @classmethod
    def example(cls, mode: Mode) -> ReviewArtifact:
        full = cls(
            summary=_EXAMPLE_SUMMARY, findings=_EXAMPLE_FINDINGS, triage=_EXAMPLE_TRIAGE,
            prior_findings=_EXAMPLE_LEDGER,
            focus=_EXAMPLE_FOCUS_REPORT, claims=_EXAMPLE_CLAIMS,
            behaviours=_EXAMPLE_BEHAVIOURS, questions=_EXAMPLE_QUESTIONS,
            verified=_EXAMPLE_VERIFIED)
        return full if mode is Mode.PR else replace(full, triage=())


def _agent_finding(f: RecordFinding) -> AgentFinding:
    declined = f.disposition is Disposition.DECLINED
    return AgentFinding(
        id=f.id, path=f.path or None, line=f.line, end_line=f.end_line,
        body=f.body, evidence=f.evidence, sid=f.sid or f.stable_id,
        declined=(f.reason or "declined") if declined else "",
    )


def as_group_artifact(record: ReviewRecord) -> GroupArtifact:
    """`record`'s visible findings, triage, ledger, questions and verified notes as a group writes.

    What synthesis is shown of the merged groups, so it copies JSON forward
    rather than translating markdown. Each finding carries a `sid` — the one it
    arrived with, else its own stable ID — so a carried finding stays
    recognisable however synthesis rewords it. Triage lines that name no single
    file are left out; they are not entries an agent could write.
    """
    return GroupArtifact(
        triage=tuple(e for e in record.triage or () if e.path),
        findings=tuple(_agent_finding(f) for f in record.visible),
        prior_findings=record.ledger,
        behaviours=None if record.behaviours is None else tuple(
            BehaviourReport(b.text, b.test_cited, b.paths) for b in record.behaviours),
        questions=tuple(AgentQuestion(q.path, q.line, q.body) for q in record.questions),
        verified=record.verified)


def decline_problems(
    findings: Sequence[AgentFinding], declinable: frozenset[str],
) -> tuple[IngestError, ...]:
    """One BAD_CARRY error per finding whose decline the harness would not believe.

    A decline stands only when `sid` is in `declinable` (see `declinable_sids`);
    `AgentFinding.to_record` applies the same rule to what ingest could not
    get repaired, so the predicate is written once.
    """
    return tuple(
        _error(
            IngestErrorKind.BAD_CARRY, f"$.findings[{i}].declined",
            f"`{f.id}` declines a finding this run raised. Only a finding carried from the "
            "prior review or an open PR thread can be declined. If you checked it and it is "
            f"not a defect, delete it from `findings`, record the check in `verified`, and "
            f"remove `{f.id}` from summary, triage and focus; otherwise set `declined` to \"\".",
        )
        for i, f in enumerate(findings)
        if f.declines_unbelieved(declinable)
    )


def declinable_sids(
    prior: StoredReview | None, reply_threads: ReplyThreads | None = None,
) -> frozenset[str]:
    """The sids a carried decline may name: every identity the round was shown to carry.

    A finding's stable ID is the sid the prior section shows it with (or the
    sid it was itself carried under). The PR's open review threads show the
    agent the same markers, so an open thread's stable ID is as carryable as one in
    the local record (a resolved thread is dropped from the prompt, so it is not): the record can be missing the finding while the thread
    is still open on GitHub (a prior run that did not finish), and a decline of
    a finding the agent was shown is then discarded. With neither, there is
    nothing to carry, so nothing can be declined.
    """
    sids: set[str] = set()
    if prior is not None:
        sids.update(s for f in prior.record.findings for s in (f.stable_id, f.sid) if s)
    if reply_threads is not None:
        sids.update(
            t["stable_id"] for t in reply_threads.threads
            if t.get("stable_id") and t.get("state") != ReplyState.RESOLVED)
    return frozenset(sids)


# ── Phase 1: scout and holistic ─────────────────────────────────────────────


class SeverityHint(StrEnum):
    """How serious a scout thinks a lead is. Values are `SeverityConfig.label`s."""

    MUST_FIX = "must-fix"
    SHOULD_FIX = "should-fix"
    NIT = "nit"


@dataclass(frozen=True)
class Lead:
    path: str
    line: int | None = None
    end_line: int | None = None
    concern: str = ""
    severity_hint: SeverityHint = SeverityHint.SHOULD_FIX
    why: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "severity_hint", SeverityHint(self.severity_hint))


@dataclass(frozen=True)
class QuietFile:
    path: str
    reason: str = ""


@dataclass(frozen=True)
class FocusReport:
    id: str
    coverage: str
    title: str = ""
    rationale: str = ""
    paths: tuple[str, ...] = ()


_FOCUS_ID_RE = re.compile(r"^F[1-9]\d*$")


def _focus_report_problems(items: tuple[FocusReport, ...], at: str) -> list[IngestError]:
    out: list[IngestError] = []
    ids: list[str] = []
    derived = 0
    for i, item in enumerate(items):
        loc = f"{at}[{i}]"
        if not item.coverage.strip():
            out.append(_empty(f"{loc}.coverage", "a focus entry's coverage"))
        if item.id == "":
            derived += 1
            out += _focus_item_problems(
                AgentFocus(item.title, item.rationale, item.paths), loc)
            continue
        if _FOCUS_ID_RE.fullmatch(item.id):
            ids.append(item.id)
        else:
            out.append(_error(IngestErrorKind.UNKNOWN_FOCUS, f"{loc}.id",
                              f"{item.id!r} is not a focus id (F1…) or \"\""))
        out += [e for j, p in enumerate(item.paths)
                for e in _focus_path_problems(p, f"{loc}.paths[{j}]")]
    if derived > MAX_DERIVED_FOCUS:
        out.append(_error(IngestErrorKind.FOCUS_COUNT, at,
                          f"{derived} derived areas; at most {MAX_DERIVED_FOCUS}"))
    return out + _duplicates(ids, at)


@dataclass(frozen=True)
class AgentFocus:
    """One derived focus area as a scan writes it."""

    title: str
    rationale: str = ""
    paths: tuple[str, ...] = ()


def _focus_path_problems(path: str, at: str) -> list[IngestError]:
    if not path.strip():
        return [_error(
            IngestErrorKind.BAD_LOCATION, at,
            "path is empty; use [] when the area spans the PR",
        )]
    if strip_line_suffix(path) != path:
        return [_error(
            IngestErrorKind.LINE_IN_PATH, at,
            f"{path!r} carries a line number; drop the :N suffix",
        )]
    return []


def _focus_line_bytes(item: AgentFocus) -> int:
    return len((item.title + item.rationale + "".join(item.paths)).encode())


def _focus_item_problems(item: AgentFocus, at: str) -> list[IngestError]:
    out: list[IngestError] = []
    if not item.title.strip():
        out.append(_empty(f"{at}.title", "a focus area's title"))
    for j, path in enumerate(item.paths):
        out += _focus_path_problems(path, f"{at}.paths[{j}]")
    size = _focus_line_bytes(item)
    if size > DERIVED_AREA_RESERVE_BYTES:
        out.append(_error(
            IngestErrorKind.FOCUS_SIZE, at,
            f"{size} bytes; a derived area is capped at {DERIVED_AREA_RESERVE_BYTES}",
        ))
    return out


def _agent_focus_problems(
    items: tuple[AgentFocus, ...], at: str, *, lo: int = 1, hi: int = MAX_DERIVED_FOCUS,
) -> list[IngestError]:
    out: list[IngestError] = []
    if not lo <= len(items) <= hi:
        out.append(_error(
            IngestErrorKind.FOCUS_COUNT, at,
            f"{len(items)} focus areas; need {lo}–{hi}",
        ))
    for i, item in enumerate(items):
        out += _focus_item_problems(item, f"{at}[{i}]")
    return out


@dataclass(frozen=True)
class ScoutArtifact:
    """What the scout writes (`scout.json`)."""

    leads: tuple[Lead, ...] = ()
    no_scrutiny: tuple[QuietFile, ...] = ()
    direction_concern: str = ""
    focus: tuple[AgentFocus, ...] = ()

    def problems(self) -> tuple[IngestError, ...]:
        out: list[IngestError] = []
        for i, lead in enumerate(self.leads):
            out += _location_problems(lead.path, lead.line, lead.end_line, f"$.leads[{i}]")
            if not lead.concern.strip():
                out.append(_empty(f"$.leads[{i}].concern", "a lead's concern"))
        out += [_empty(f"$.no_scrutiny[{i}].reason", "a no-scrutiny reason")
                for i, q in enumerate(self.no_scrutiny) if not q.reason.strip()]
        out += _agent_focus_problems(self.focus, "$.focus")
        return tuple(out)

    @classmethod
    def example(cls, mode: Mode) -> ScoutArtifact:
        return cls(
            leads=(
                Lead("pkg/handler.go", 42, None, "Error return value ignored after db.Query",
                     SeverityHint.MUST_FIX, "No error check between the query and the use of its rows."),
                Lead("pkg/kinds.go", 118, 125, "Enum case added but the sibling switch is not updated",
                     SeverityHint.SHOULD_FIX, "The new FooType is handled here but not in bar_handler.go."),
            ),
            no_scrutiny=(QuietFile("pkg/api.pb.go", "generated code, no custom logic"),),
            focus=_EXAMPLE_FOCUS,
        )


@dataclass(frozen=True)
class HolisticArtifact:
    """What the holistic scan writes (`holistic.json`)."""

    assessment: str
    flags: tuple[str, ...] = ()
    cross_module: tuple[str, ...] = ()
    direction_concern: str = ""
    focus: tuple[AgentFocus, ...] = ()

    def problems(self) -> tuple[IngestError, ...]:
        out: list[IngestError] = []
        if not self.assessment.strip():
            out.append(_empty("$.assessment", "the assessment"))
        out += _agent_focus_problems(self.focus, "$.focus")
        return tuple(out)

    @classmethod
    def example(cls, mode: Mode) -> HolisticArtifact:
        return cls(
            assessment="Does what the description claims: retry handling moves into one helper. "
                       "The scope is focused.",
            flags=("`retry.go` changes the backoff — check every caller that assumed a fixed delay",),
            cross_module=("`client` and `worker` now disagree on the timeout's unit",),
            focus=_EXAMPLE_FOCUS,
        )


# ── Disprove ────────────────────────────────────────────────────────────────


class DisproveOutcome(StrEnum):
    SURVIVES = "survives"
    FALSIFIED = "falsified"


@dataclass(frozen=True)
class DisproveVerdict:
    id: str
    outcome: DisproveOutcome
    reason: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "outcome", DisproveOutcome(self.outcome))


@dataclass(frozen=True)
class DisproveArtifact:
    """What the disprove gate writes (`disprove.json`)."""

    verdicts: tuple[DisproveVerdict, ...] = ()

    def problems(self) -> tuple[IngestError, ...]:
        out: list[IngestError] = []
        for i, v in enumerate(self.verdicts):
            if not _CHALLENGED_RE.fullmatch(v.id):
                out.append(_error(IngestErrorKind.UNKNOWN_SEVERITY, f"$.verdicts[{i}].id",
                                  f"{v.id!r} is not a must-fix or should-fix finding ID"))
            if not v.reason.strip():
                out.append(_empty(f"$.verdicts[{i}].reason", "a verdict's reason"))
        return tuple(out + _duplicates([v.id for v in self.verdicts], "$.verdicts"))

    @classmethod
    def example(cls, mode: Mode) -> DisproveArtifact:
        return cls(verdicts=(
            DisproveVerdict("M1", DisproveOutcome.SURVIVES,
                            "nothing upstream checks the error; handler.go:47 ranges over rows directly"),
            DisproveVerdict("S2", DisproveOutcome.FALSIFIED,
                            "the nil check exists in the caller at handler.go:31"),
        ))


# ── Examples ────────────────────────────────────────────────────────────────

_EXAMPLE_FINDINGS = (
    AgentFinding(
        id="M1", path="pkg/handler.go", line=42, end_line=44,
        body="`db.Query`'s error is dropped, so a failed query reads as an empty result.\n"
             "Return the error before ranging over `rows`.",
        evidence="rows, _ := db.Query(query)\nfor rows.Next() {",
    ),
    AgentFinding(
        id="S1", path="pkg/retry.go", line=18,
        body="The retry budget is fixed at three attempts.",
        evidence="for attempt := 0; attempt < 3; attempt++ {",
        sid="3f9a2c1d", declined="the bound is a documented `ceiling:` tradeoff",
    ),
    AgentFinding(id="N1", body="The PR title says docs-only, but the change edits code."),
)
_EXAMPLE_TRIAGE = (TriageEntry("pkg/handler.go", "**Tier 2** (application logic) — M1"),)
_EXAMPLE_LEDGER = (
    LedgerLine("M2", PriorDisposition.FIXED, "pkg/old.go", "the guard now runs before the call"),
)
_EXAMPLE_SUMMARY = (
    "Sound overall: one helper replaces three copies of the retry loop, so every caller now backs off the same way. The top risk is M1: a failed query reads as an empty result on the hot path. S1's fixed retry budget is a documented tradeoff and stays declined."
)
_EXAMPLE_FOCUS = (
    AgentFocus("Retry handling", "Backoff changed", ("pkg/retry.go",)),
    AgentFocus("Caller contracts", "Every caller assumed a fixed delay", ("pkg/handler.go",)),
)
_EXAMPLE_FOCUS_REPORT = (
    FocusReport("F1", "Checked every caller of `retry()`; M1 is the one that drops the error."),
    FocusReport("", "Traced both timeouts; they now agree.", title="Timeout units",
                rationale="`client` and `worker` changed together.", paths=("pkg/client.go",)),
)
_EXAMPLE_CLAIMS = (
    ClaimReport(
        ClaimSource.DESCRIPTION,
        "Failed fetches are retried with backoff.",
        ClaimVerdict.SUPPORTED,
        "`fetch` doubles the delay on each retry.",
        path="pkg/client.go", snippet="delay *= 2",
    ),
)
_EXAMPLE_BEHAVIOURS = (BehaviourReport(
    "Failed fetches back off exponentially.",
    test_cited="pkg/client_test.go::TestFetchBackoff", paths=("pkg/client.go",),
),)
_EXAMPLE_QUESTIONS = (AgentQuestion(
    "pkg/client.go", 12,
    "Is the retry helper meant for the batch jobs too, or only request handlers?"),)
_EXAMPLE_VERIFIED = (VerifiedNote(
    "pkg/client.go", 30,
    "`fetch` closes the response body on every retry path, the last failure included."),)
