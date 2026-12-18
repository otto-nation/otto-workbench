"""A finding's cited lines follow its evidence: a range that misses the quote moves onto it."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

from review.evidence_lines import corrected_range
from review.verify import post_process_record

from review_record_support import finding, record

SOURCE = "\n".join([
    "package x",
    "",
    "func a() {",
    "\tone()",
    "}",
    "",
    "func b() {",
    "\t// emits the event",
    "\tif n > 0 {",
    "\t\temit()",
    "\t}",
    "}",
    "",
])


def _located(tmp_path, **kw):
    (tmp_path / "x.go").write_text(SOURCE)
    rec = record(finding("S1", "body", path="x.go", **kw))
    done = post_process_record(rec, str(tmp_path), ("x.go",))
    return done.record.visible[0], done.verification


class TestCorrectedRange:
    def test_range_containing_the_evidence_is_kept(self):
        assert corrected_range(8, 12, [(9, 10)]) is None

    def test_no_span_leaves_the_citation_alone(self):
        assert corrected_range(1, 2, []) is None

    def test_range_missing_the_evidence_moves_to_it(self):
        assert corrected_range(1, 3, [(9, 10)]) == (9, 10)

    def test_a_repeated_quote_resolves_to_the_nearest_occurrence(self):
        assert corrected_range(40, None, [(9, 9), (38, 38)]) == (38, None)


class TestRelocationThroughPostProcess:
    def test_a_range_ending_before_the_evidence_moves_onto_it(self, tmp_path):
        f, verification = _located(
            tmp_path, line=1, end_line=5, evidence="if n > 0 {\n\temit()")
        assert (f.line, f.end_line) == (9, 10)
        assert verification["details"][0]["relocated_to"] == [9, 10]

    def test_a_range_containing_the_evidence_is_untouched(self, tmp_path):
        f, verification = _located(
            tmp_path, line=7, end_line=12, evidence="emit()")
        assert (f.line, f.end_line) == (7, 12)
        assert "relocated_to" not in verification["details"][0]

    def test_a_finding_with_no_line_stays_unlocated(self, tmp_path):
        f, _ = _located(tmp_path, line=None, evidence="emit()")
        assert f.line is None

    def test_a_comment_in_the_quote_does_not_stop_the_match(self, tmp_path):
        f, _ = _located(
            tmp_path, line=1, evidence="// note\nif n > 0 {\n\temit()")
        assert f.line == 9
