"""Tests for rebase.types — enums, dataclasses, and report payloads."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import rebase.types


class TestConflictOrientation:
    def test_values(self):
        assert rebase.types.ConflictOrientation.REBASE == "rebase"
        assert rebase.types.ConflictOrientation.MERGE == "merge"


class TestRebaseOutcomeStrategy:
    def test_defaults_to_rebase(self):
        outcome = rebase.types.RebaseOutcome(target_base="origin/main")
        assert outcome.strategy == "rebase"

    def test_emitted_includes_strategy(self):
        assert "strategy" in rebase.types.RebaseOutcome.EMITTED


class TestRunMode:
    """RunMode properties resolve correctly."""

    def test_fix_resolves_conflicts(self):
        assert rebase.types.RunMode.FIX.resolves_conflicts is True

    def test_fix_reaches_remote(self):
        assert rebase.types.RunMode.FIX.reaches_remote is True

    def test_fix_only_resolves_conflicts(self):
        assert rebase.types.RunMode.FIX_ONLY.resolves_conflicts is True

    def test_fix_only_does_not_reach_remote(self):
        assert rebase.types.RunMode.FIX_ONLY.reaches_remote is False

    def test_push_does_not_resolve_conflicts(self):
        assert rebase.types.RunMode.PUSH.resolves_conflicts is False

    def test_push_reaches_remote(self):
        assert rebase.types.RunMode.PUSH.reaches_remote is True

    def test_rebase_only_does_not_resolve_conflicts(self):
        assert rebase.types.RunMode.REBASE_ONLY.resolves_conflicts is False

    def test_rebase_only_does_not_reach_remote(self):
        assert rebase.types.RunMode.REBASE_ONLY.reaches_remote is False


class TestResolutionTally:
    """ResolutionTally.absorb accumulates files."""

    def test_absorb(self):
        tally = rebase.types.ResolutionTally()
        tally.absorb(rebase.types.Resolution(files=["a.py"], stale=["b.py"]))
        tally.absorb(rebase.types.Resolution(files=["c.py"]))
        assert tally.files == ["a.py", "c.py"]
        assert tally.stale == ["b.py"]

    def test_labels_a_generated_only_run_generated_and_ai_is_sticky(self):
        tally = rebase.types.ResolutionTally()
        tally.absorb(rebase.types.Resolution(files=["a.pb.go"], generated_only=True))
        assert tally.resolution == "generated"
        tally.absorb(rebase.types.Resolution(files=["b.go"], ai_used=True))
        assert tally.resolution == "ai"
        tally.absorb(rebase.types.Resolution(files=["c.pb.go"], generated_only=True))
        assert tally.resolution == "ai"

    def test_absorb_empty_and_failed_resolutions_stay_none(self):
        tally = rebase.types.ResolutionTally()
        tally.absorb(rebase.types.Resolution())
        tally.absorb(rebase.types.Resolution(failed=["image.png"]))
        assert tally.resolution == "none"


class TestRefDivergence:
    """RefDivergence properties read correctly."""

    def test_diverged(self):
        div = rebase.types.RefDivergence(ahead=1, behind=2, comparable=True)
        assert div.diverged is True

    def test_not_diverged_when_only_ahead(self):
        div = rebase.types.RefDivergence(ahead=3, behind=0, comparable=True)
        assert div.diverged is False

    def test_not_diverged_when_only_behind(self):
        div = rebase.types.RefDivergence(ahead=0, behind=5, comparable=True)
        assert div.diverged is False

    def test_local_only_work(self):
        div = rebase.types.RefDivergence(ahead=1, behind=0, comparable=True)
        assert div.local_only_work is True

    def test_not_comparable(self):
        div = rebase.types.RefDivergence(ahead=1, behind=1, comparable=False)
        assert div.diverged is False
        assert div.local_only_work is False

    def test_neither_ahead_nor_behind(self):
        div = rebase.types.RefDivergence(ahead=0, behind=0, comparable=True)
        assert div.diverged is False
        assert div.local_only_work is False


class TestConflictBlock:
    """ConflictBlock.line_count is computed."""

    def test_line_count(self):
        block = rebase.types.ConflictBlock(
            index=0, start=10, end=20, conflict="...", context_before="", context_after="",
        )
        assert block.line_count == 11

    def test_line_count_single_line(self):
        block = rebase.types.ConflictBlock(
            index=0, start=10, end=10, conflict="...", context_before="", context_after="",
        )
        assert block.line_count == 1
