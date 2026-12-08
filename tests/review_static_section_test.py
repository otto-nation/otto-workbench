"""The `## Static Analysis` section as a fix pass leaves it.

Characterization of the whole path from a scan to the section a reader sees:
render the violations, apply a pass's outcomes, read the lines back. Every
assertion is on the rendered line, so the suite holds whichever representation
carries the violations between the two steps — only `answered_section` below
knows how they travel.
"""

import sys
from pathlib import Path

LIB_DIR = str(Path(__file__).resolve().parent.parent / "ai" / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

from pr.fix import FixOutcome, ItemOutcome
from review.fix import apply_static_outcomes
from review.static_analysis import (
    CheckerResult, StaticViolation, format_static_analysis, mark_declined,
)


def _v(vid, file="a.py", line=1, message="depth 5 exceeds limit 4", context="", **kw):
    return StaticViolation(file=file, line=line, message=message, context=context, id=vid, **kw)


def _outcome(vid, outcome, reason="", **kw):
    return ItemOutcome(id=vid, outcome=outcome, reason=reason, **kw)


def answered_section(violations, outcomes, declined=None):
    """The section text after `outcomes` are applied to a scan of `violations`."""
    results = [CheckerResult(
        name="Nesting depth", violations=list(violations),
        files_checked=1, scoped_to_added=True,
    )]
    results = mark_declined(results, declined or {})
    return format_static_analysis(apply_static_outcomes(tuple(results), outcomes))


def _line(text, vid):
    return next(ln for ln in text.split("\n") if f"**[{vid}]**" in ln)


TWO = [_v("SA1", "a.py", 1, context="in one()"), _v("SA2", "b.py", 2, context="in two()")]


def test_a_verified_fix_is_ticked_with_no_annotation():
    out = answered_section(TWO, [_outcome("SA1", FixOutcome.FIXED, verified=True)])
    assert _line(out, "SA1") == "- [x] **[SA1]** **`a.py:1`** — depth 5 exceeds limit 4 (in one())"


def test_an_unverified_fix_with_no_detail_says_only_unverified():
    out = answered_section(TWO, [_outcome("SA1", FixOutcome.FIXED, verified=False)])
    assert _line(out, "SA1").endswith("(in one()) *(unverified)*")
    assert _line(out, "SA1").startswith("- [x] ")


def test_an_unverified_fix_carries_its_detail():
    out = answered_section(TWO, [_outcome(
        "SA1", FixOutcome.FIXED, verified=False, verify_detail="no runnable check",
    )])
    assert _line(out, "SA1").endswith("*(unverified — no runnable check)*")


def test_a_skip_and_a_decline_are_annotated_and_stay_unticked():
    out = answered_section(TWO, [
        _outcome("SA1", FixOutcome.NEEDS_HUMAN, "needs a helper"),
        _outcome("SA2", FixOutcome.DECLINED, "ceiling: documented"),
    ])
    assert _line(out, "SA1") == (
        "- [ ] **[SA1]** **`a.py:1`** — depth 5 exceeds limit 4 (in one()) *(skipped — needs a helper)*"
    )
    assert _line(out, "SA2").endswith("*(declined — ceiling: documented)*")
    assert _line(out, "SA2").startswith("- [ ] ")


def test_a_reason_with_no_text_is_a_bare_annotation():
    out = answered_section(TWO, [_outcome("SA1", FixOutcome.DECLINED)])
    assert _line(out, "SA1").endswith("(in one()) *(declined)*")


def test_a_deferral_and_an_unanswered_violation_render_as_scanned():
    scanned = answered_section(TWO, [])
    out = answered_section(TWO, [_outcome("SA1", FixOutcome.DEFERRED)])
    assert out == scanned


def test_a_reason_quoting_an_annotation_is_defused_and_flattened():
    out = answered_section(TWO, [_outcome(
        "SA1", FixOutcome.DECLINED, "see *(skipped — x)*\nsecond   line",
    )])
    assert _line(out, "SA1").endswith("*(declined — see * (skipped — x)* second line)*")


def test_a_message_quoting_an_annotation_is_defused_once_the_line_is_annotated():
    quoting = _v("SA1", message="the text *(declined — x)* is quoted")
    out = answered_section([quoting], [_outcome("SA1", FixOutcome.NEEDS_HUMAN, "later")])
    assert _line(out, "SA1").endswith(
        "the text * (declined — x)* is quoted *(skipped — later)*",
    )


def test_a_box_quoted_in_the_message_is_not_the_one_ticked():
    quoting = _v("SA1", message="the line `- [ ] fixed` is malformed")
    out = answered_section([quoting], [_outcome("SA1", FixOutcome.FIXED, verified=True)])
    assert _line(out, "SA1").startswith("- [x] **[SA1]**")
    assert "`- [ ] fixed`" in _line(out, "SA1")


def test_an_earlier_decline_renders_its_reason_and_is_not_annotated_again():
    declined = {TWO[0].site: "ceiling: kept"}
    out = answered_section(TWO, [], declined)
    assert _line(out, "SA1").endswith("(in one()) *(declined — ceiling: kept)*")
    assert _line(out, "SA2").endswith("(in two())")


def test_the_rest_of_the_section_is_untouched_by_an_outcome():
    plain = answered_section(TWO, [])
    out = answered_section(TWO, [_outcome("SA1", FixOutcome.FIXED, verified=True)])
    assert [ln for ln in out.split("\n") if "SA1" not in ln] == [
        ln for ln in plain.split("\n") if "SA1" not in ln
    ]
    assert "<summary>Static Analysis (2 violations)</summary>" in out


def test_an_unverified_detail_quoting_an_annotation_is_defused_and_flattened():
    out = answered_section(TWO, [_outcome(
        "SA1", FixOutcome.FIXED, verified=False, verify_detail="saw *(declined — x)*\nfirst   try",
    )])
    assert _line(out, "SA1").endswith("*(unverified — saw * (declined — x)* first try)*")
