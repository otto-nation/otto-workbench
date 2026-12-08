"""review.md rendered from the record: parity with today's documents, and the
deviations the plan accepts (D1–D10), each pinned."""

import json
import re
import sys
from pathlib import Path

import pytest

LIB_DIR = str(Path(__file__).resolve().parent.parent / "ai" / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

from review.record import (
    Disposition, LedgerLine, ProseSection, Question, RecordFinding, ReviewRecord,
    SeveritySection, TriageEntry, VerifiedNote, load_record,
)
from review.document import MetaKey
from review.render import (
    BANNER, claim_line, evidence_block, finding_line, focus_line, ledger_line,
    render_body, render_review, triage_line,
)
from core.phases import Mode
from pr.domains import ReviewStatus
from review.types import CoverageGap, PhaseRun, PriorDisposition, ReviewMeta

from review.claim_types import ClaimVerdict
from review_behaviours_support import behaviour
from review_claims_support import claim
from review_focus_support import area, user_area
from review_record_support import (
    canonical, expected_text, fixture_meta, fixture_record, finding, record,
)

PARITY_CASES = [
    "synthesis_pr", "self_incremental_fixed", "mechanical_fallback", "clean",
    "unchanged", "evidence_dropped", "fix_annotated", "rebuild",
]


@pytest.mark.parametrize("case", PARITY_CASES)
def test_the_fixture_record_renders_its_expected_document(case):
    rendered = render_review(fixture_record(case), fixture_meta(case))
    assert canonical(rendered) == canonical(expected_text(case))


@pytest.mark.parametrize("case", PARITY_CASES)
def test_the_banner_is_the_only_line_rendering_adds(case):
    source = expected_text(case)
    rendered = render_review(fixture_record(case), fixture_meta(case))
    base = "\n".join(ln for ln in source.splitlines() if ln.strip() != BANNER)
    # A bold code span is the same text either side: a static violation renders
    # its location bold, and a finding's older fixtures do not.
    unbold = lambda text: re.sub(r"\*\*(`[^`\n]+`)\*\*", r"\1", text)
    x1 = unbold(base)
    shown = unbold(rendered)
    added = set(shown.splitlines()) - set(x1.splitlines())
    assert added - {""} == {BANNER}
    lost = set(x1.splitlines()) - set(shown.splitlines())
    assert lost - {""} == set()


def test_prompt_text_omits_the_banner():
    rendered = render_review(
        record(summary="x"), ReviewMeta(repo="a/b", pr_number=1),
        banner=False,
    )
    assert BANNER not in rendered


def test_the_models_line_follows_the_banner():
    meta = ReviewMeta(repo="a/b", pr_number=1, models="single m (low)")
    rendered = render_review(record(summary="x"), meta)
    assert f"{BANNER}\n\nModels: single m (low)\n\n## Summary" in rendered


def test_prompt_text_omits_the_models_line():
    meta = ReviewMeta(repo="a/b", pr_number=1, models="single m (low)")
    assert "Models:" not in render_review(record(summary="x"), meta, banner=False)


_HANDOFF_REASON = "one group covers the PR"
_HANDOFF_PHASES = (
    PhaseRun("scout", False, _HANDOFF_REASON),
    PhaseRun("holistic", False, _HANDOFF_REASON),
    PhaseRun("group", False, _HANDOFF_REASON),
    PhaseRun("synthesis", False, _HANDOFF_REASON),
    PhaseRun("single", True),
    PhaseRun("disprove", False, "no must-fix or should-fix finding"),
)
_HANDOFF_PHASES_LINE = (
    "Phases: single agent (one group covers the PR) · "
    "scan, groups, synthesis not run · "
    "disprove not run (no must-fix or should-fix finding)"
)


def test_the_phases_line_follows_the_models_line():
    meta = ReviewMeta(
        repo="a/b", pr_number=1, models="single m (low)", phases=_HANDOFF_PHASES,
    )
    rendered = render_review(record(summary="x"), meta)
    assert f"{BANNER}\n\nModels: single m (low)\n\n{_HANDOFF_PHASES_LINE}\n\n## Summary" in rendered


def test_prompt_text_omits_the_phases_line():
    meta = ReviewMeta(
        repo="a/b", pr_number=1, models="single m (low)", phases=_HANDOFF_PHASES,
    )
    assert "Phases:" not in render_review(record(summary="x"), meta, banner=False)


def test_empty_phases_renders_no_phases_line():
    meta = ReviewMeta(repo="a/b", pr_number=1, models="single m (low)")
    rendered = render_review(record(summary="x"), meta)
    assert "Phases:" not in rendered
    assert f"{BANNER}\n\nModels: single m (low)\n\n## Summary" in rendered


def test_the_verdict_line_closes_the_summary():
    rec = record(
        finding("S1", "x"), summary="Adds svc-lending.",
    )
    text = render_review(
        rec, ReviewMeta(mode=Mode.PR, status=ReviewStatus.COMPLETED, repo="a/b", pr_number=1),
    )
    summary = text.split("## Summary", 1)[1].split("## ", 1)[0]
    assert summary.strip().endswith("**Verdict: Needs discussion.** 1 should-fix open.")
    assert "## Verdict" not in text


def test_incomplete_coverage_withholds_approve_in_the_verdict_line():
    rec = record(summary="Adds docs.")
    text = render_review(
        rec,
        ReviewMeta(
            mode=Mode.PR, status=ReviewStatus.COMPLETED, repo="a/b", pr_number=1,
            coverage_gaps=(
                CoverageGap(kind="untriaged", subject="ui-console/CLAUDE.md"),
            ),
        ),
    )
    summary = text.split("## Summary", 1)[1].split("## ", 1)[0]
    assert "Approve withheld — incomplete coverage: no triage entry for" in summary
    assert "(ui-console/CLAUDE.md)" in summary
    assert "Verdict: Approve" not in text


def test_prompt_text_states_no_verdict():
    rec = record(finding("M1", "x"), summary="s")
    meta = ReviewMeta(mode=Mode.PR, repo="a/b", pr_number=1)
    assert "Verdict" not in render_review(rec, meta, banner=False)
    assert "Verdict" not in render_body(rec)


def test_a_model_id_with_a_newline_renders_as_one_line():
    meta = ReviewMeta(repo="a/b", pr_number=1, models="single m\nnightly")
    rendered = render_review(record(summary="x"), meta)
    assert "Models: single m nightly" in rendered
    assert "Models: single m\n" not in rendered


def test_the_header_is_meta_json_s():
    """D6: a key an agent typed into its header is not on the rendered page."""
    meta = ReviewMeta(repo="a/b", pr_number=1, head_sha="abc")
    rendered = render_review(record(summary="x"), meta)
    header = rendered.split("## ", 1)[0]
    assert "<!-- head_sha: abc -->" in header
    keys = re.findall(r"<!-- (\w+):", header)
    assert "weird" not in keys
    assert set(keys) <= {k.value for k in MetaKey}


def test_a_falsified_finding_is_not_rendered():
    rec = ReviewRecord(findings=(
        RecordFinding(id="S1", severity="S", path="a.py", line=1, body="kept"),
        RecordFinding(id="S2", severity="S", path="b.py", line=1, body="gone",
                      disposition=Disposition.FALSIFIED),
    ))
    assert "gone" not in render_body(rec) and "kept" in render_body(rec)


def test_a_head_annotation_renders_at_the_tail():
    """D3."""
    rec = record(finding(
        "N1", "text", checkbox=True, disposition=Disposition.DECLINED, reason="no",
    ))
    assert finding_line(rec.findings[0]) == (
        "- [ ] **[N1]** `a.py:1` — text *(declined — no)*"
    )


def test_an_unknown_section_renders_before_the_tail():
    """D4."""
    body = render_body(record(
        summary="s", extra=(ProseSection("Review gaps", "g"),),
    ))
    assert "## Verdict" not in body
    assert body.index("## Summary") < body.index("## Review gaps")


def test_stray_severity_text_renders_above_the_findings():
    """D5."""
    body = render_body(record(
        finding("N1", "x"),
        severity_sections=(SeveritySection(
            "N", "- ~~**[S2]**~~ gone\n\n### Carried forward: g",
        ),),
    ))
    assert body.index("### Carried forward: g") < body.index("**[N1]**")
    assert body.index("- ~~**[S2]**~~ gone") < body.index("**[N1]**")


def test_annotation_spelling_is_canonical():
    """D7."""
    (f,) = record(finding(
        "N1", "x", checkbox=True, disposition=Disposition.DECLINED, reason="no",
    )).findings
    assert finding_line(f).endswith("*(declined — no)*")


def test_blockquotes_outside_findings_are_kept():
    """D8."""
    assert "  > quoted" in render_body(record(summary="Intro\n  > quoted"))


def test_sid_markers_render_only_when_asked():
    (f,) = record(finding("N1", "x", sid="ab12cd34")).findings
    assert finding_line(f) == "- **[N1]** `a.py:1` — x"
    assert finding_line(f, sids=True) == "- **[N1]** <!-- sid:ab12cd34 --> `a.py:1` — x"


def test_evidence_is_never_on_the_page():
    """D9 — and the prompt view keeps it."""
    rec = record(finding("S1", "Loop.", path="a.py", line=2, evidence="call()"))
    assert "call()" not in render_review(rec, ReviewMeta(repo="a/b", pr_number=1))
    assert "  > call()" in render_body(rec, evidence=True)


def test_a_finding_renders_under_the_section_its_id_names():
    """D10."""
    body = render_body(record(
        finding("S1", "x", checkbox=True),
        finding("N1", "y", path="b.py", line=2, checkbox=True),
    ))
    assert "## Should fix" in body
    assert "**[S1]**" in body.split("## Should fix", 1)[1].split("## ", 1)[0]
    assert "**[N1]**" in body.split("## Nit", 1)[1].split("## ", 1)[0]
    assert body.index("## Should fix") < body.index("## Nit")


def test_omitted_sections_are_left_out():
    rec = fixture_record("synthesis_pr")
    body = render_body(rec, omit=frozenset({"File Triage"}))
    assert "## File Triage" not in body and "## Summary" in body


def test_a_location_renders_from_the_fields():
    """X1: the location is the record's, in one canonical spelling."""
    ranged = RecordFinding(id="M1", severity="M", path="a.py", line=3, end_line=5, body="x")
    bare = RecordFinding(id="N1", severity="N", body="PR title says docs-only")
    assert finding_line(ranged) == "- **[M1]** `a.py:3-5` — x"
    assert finding_line(bare) == "- **[N1]** PR title says docs-only"
    assert triage_line(TriageEntry("a.py", "**Tier 2**")) == "- `a.py` — **Tier 2**"
    assert triage_line(TriageEntry("", "`a.py`, `b.py` — **Tier 1**")) == "- `a.py`, `b.py` — **Tier 1**"


def test_evidence_renders_as_a_quoted_fence_only_when_asked():
    f = RecordFinding(id="M1", severity="M", path="a.py", line=1, body="x", evidence="a = 1\nb = 2")
    assert finding_line(f) == "- **[M1]** `a.py:1` — x"
    assert finding_line(f, evidence=True).split("\n")[1:] == [
        "  > ```", "  > a = 1", "  > b = 2", "  > ```",
    ]
    assert evidence_block("a") == "  > ```\n  > a\n  > ```"


def test_a_multi_file_location_renders_its_first_file(tmp_path):
    """X1: a schema-1 finding naming two files kept the first as `path`; the rest lived in `lead`."""
    (tmp_path / "review.json").write_text(json.dumps({"schema_version": 1, "findings": [
        {"id": "M1", "severity": "M", "path": "a.py", "lead": "`a.py`, `b.py` — ", "body": "x"},
    ]}))
    (f,) = load_record(tmp_path).findings
    assert finding_line(f) == "- **[M1]** `a.py` — x"


def test_a_ledger_line_renders_id_path_disposition_and_note():
    assert ledger_line(LedgerLine("M1", PriorDisposition.FIXED, "a.py", "moved")) == \
        "- **[M1]** `a.py` — Fixed — moved"
    assert ledger_line(LedgerLine("S2", PriorDisposition.DECLINED)) == "- **[S2]** — Declined"


def test_focus_renders_after_the_summary_requested_first():
    body = render_body(record(
        finding("M1", "bug"),
        summary="looked at locking",
        focus=(
            user_area("Locking"),
            area(id="F2", title="Retries", coverage="checked backoff"),
        ),
    ))
    assert body.index("## Summary") < body.index("## Focus")
    assert body.index("## Focus") < body.index("## Must fix")
    focus = body.split("## Focus", 1)[1].split("## ", 1)[0]
    lines = [ln for ln in focus.splitlines() if ln.startswith("- **[")]
    assert "Locking" in lines[0] and "*(requested)*" in lines[0]
    assert "Retries" in lines[1] and "*(requested)*" not in lines[1]


def test_an_unassessed_area_says_so():
    body = render_body(record(summary="s", focus=(area(title="Locks"),)))
    assert "*Not assessed this round.*" in body


def test_a_focus_line_indents_its_rationale_and_paths():
    line = focus_line(area(
        id="F2", title="Retries", rationale="why\nand more",
        paths=("a", "b"), coverage="checked",
    ))
    assert line == (
        "- **[F2] Retries** — checked\n"
        "  why\n"
        "  and more\n"
        "  Paths: `a`, `b`"
    )


def test_multiline_focus_coverage_stays_one_list_item():
    line = focus_line(area(
        title="Locks",
        coverage="Checked the retry.\n\nM1 is the one that drops it.",
        rationale="Two callers.\n\nBoth changed.",
    ))
    lines = line.split("\n")
    assert all(ln == "" or ln.startswith("  ") for ln in lines[1:])
    assert all(not ln.endswith(" ") for ln in lines)
    assert any(ln.startswith("  ") and "M1 is the one" in ln for ln in lines)


def test_no_focus_renders_no_section():
    assert "## Focus" not in render_body(record(summary="s"))


def test_claims_render_after_focus():
    body = render_body(record(
        finding("M1", "x"),
        summary="s",
        focus=(area(),),
        claims=(
            claim(),
            claim(id="C2", verdict=ClaimVerdict.UNSUPPORTED, path="", snippet=""),
        ),
    ))
    assert body.index("## Focus") < body.index("## Claims") < body.index("## Must fix")
    claims = body.split("## Claims", 1)[1].split("## ", 1)[0]
    lines = [ln for ln in claims.splitlines() if ln.startswith("- **[")]
    assert lines[0].startswith("- **[C1] supported**")
    assert lines[1].startswith("- **[C2] unsupported**")
    assert "Code: `a.py`" in claims
    assert "delay *= 2" not in body


def test_unassessed_claims_say_so():
    body = render_body(record(summary="s", claims=None))
    assert "## Claims" in body
    assert "*Not assessed this round.*" in body.split("## Claims", 1)[1]


def test_assessed_empty_claims_render_nothing():
    assert "## Claims" not in render_body(record(summary="s", claims=()))


def test_a_claim_line_names_its_finding():
    assert "Finding: **[M1]**" in claim_line(claim(finding="M1"))


def test_a_claim_with_no_path_has_no_code_line():
    assert "Code:" not in claim_line(claim(path=""))


def test_test_evidence_renders_after_claims():
    body = render_body(record(
        finding("M1", "x"),
        summary="s",
        claims=(claim(),),
        behaviours=(
            behaviour(),
            behaviour(id="B2", test_cited=""),
        ),
    ))
    assert body.index("## Claims") < body.index("## Test evidence") < body.index("## Must fix")
    section = body.split("## Test evidence", 1)[1].split("## ", 1)[0]
    assert "test cited:" in section
    assert "no test found" in section
    assert "tested" not in body


def test_unassessed_behaviours_say_so():
    body = render_body(record(summary="s", behaviours=None))
    assert "## Test evidence" in body
    assert "*Not assessed this round.*" in body.split("## Test evidence", 1)[1]


def test_assessed_empty_behaviours_render_nothing():
    assert "## Test evidence" not in render_body(record(summary="s", behaviours=()))


def test_questions_render_after_focus_and_verified_after_the_findings():
    body = render_body(record(
        finding("M1", "bug"),
        summary="s",
        focus=(user_area("locks"),),
        questions=(
            Question("Q1", "a.py", 3, "Why 3?"),
            Question("Q2", None, None, "Is the flag permanent?"),
        ),
        verified=(VerifiedNote("a.py", 9, "Closes the file."),),
    ))
    assert (
        body.index("## Focus")
        < body.index("## Questions")
        < body.index("## Must fix")
        < body.index("## Verified, no issue")
    )
    assert "- **[Q1]** `a.py:3` — Why 3?" in body
    assert "- **[Q2]** Is the flag permanent?" in body
    assert "- `a.py:9` — Closes the file." in body


def test_no_questions_or_verified_render_no_section():
    body = render_body(record(summary="s"))
    assert "## Questions" not in body
    assert "## Verified, no issue" not in body
