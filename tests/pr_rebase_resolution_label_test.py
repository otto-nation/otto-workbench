"""Tests for the resolution label (generated vs ai) a --fix rebase reports."""

import sys
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import rebase.conflicts  # noqa: E402
import rebase.lifecycle  # noqa: E402
import rebase.merge  # noqa: E402
import rebase.resolve_ai  # noqa: E402
import rebase.types  # noqa: E402

from pr_rebase_support import _TARGET  # noqa: E402


def test_resolve_file_conflicts_delete_not_labeled_generated():
    plan = mock.Mock(strategy=rebase.types.ConflictStrategy.DELETE)
    with (
        mock.patch.object(rebase.conflicts, "classify_conflict", return_value=plan),
        mock.patch.object(rebase.resolve_ai, "dispatch_conflict", return_value=True),
        mock.patch.object(
            rebase.resolve_ai.regen_dispatch, "run_deferred_regenerations",
            return_value=[],
        ),
    ):
        result = rebase.resolve_ai.resolve_file_conflicts(
            ["gone.go"], "/tmp", "abc", "feat: x", target_ref=_TARGET,
        )
    assert result.files == ["gone.go"]
    assert result.ai_used is False
    assert result.generated_only is False
    tally = rebase.types.ResolutionTally()
    tally.absorb(result)
    assert tally.resolution != "generated"


def _lifecycle_step(resolution):
    tally = rebase.types.ResolutionTally()
    with (
        mock.patch.object(rebase.lifecycle.agent.backend, "is_available", return_value=True),
        mock.patch.object(rebase.lifecycle.agent.backend, "environment_error", return_value=None),
        mock.patch.object(rebase.lifecycle.rebase_inspect, "rebase_head_info", return_value=("abc", "s")),
        mock.patch.object(rebase.lifecycle.rebase_inspect, "remaining_rebase_commits", return_value=0),
        mock.patch.object(rebase.lifecycle.rebase_resolve, "resolve_file_conflicts", return_value=resolution),
        mock.patch.object(rebase.lifecycle.regen_dispatch, "rebuild_stale"),
        mock.patch.object(rebase.lifecycle.git.client, "lines", return_value=[]),
        mock.patch.object(rebase.lifecycle, "_halt_if_discarding", return_value=None),
        mock.patch.object(rebase.lifecycle, "rebase_continue", return_value=mock.Mock(ok=True)),
    ):
        rc = rebase.lifecycle.step_conflicts(
            "/tmp", mock.Mock(), rebase.types.RunMode.FIX, resolution.files, tally,
            target_ref=_TARGET, force=True,
        )
    assert rc is None
    return tally


def test_lifecycle_step_conflicts_fix_preserves_generated_and_ai_resolution():
    gen = rebase.types.Resolution(files=["a.pb.go"], generated_only=True)
    assert _lifecycle_step(gen).resolution == "generated"
    ai = rebase.types.Resolution(files=["a.go"], ai_used=True)
    assert _lifecycle_step(ai).resolution == "ai"


def _merge_fix(resolution):
    tally = rebase.types.ResolutionTally()
    with (
        mock.patch.object(rebase.merge.agent.backend, "is_available", return_value=True),
        mock.patch.object(rebase.merge.agent.backend, "environment_error", return_value=None),
        mock.patch.object(rebase.merge, "_merge_head_info", return_value=("abc", "s")),
        mock.patch.object(rebase.merge.rebase_resolve, "resolve_file_conflicts", return_value=resolution),
        mock.patch.object(rebase.merge, "_audit_one_sided", return_value=True),
        mock.patch.object(rebase.merge, "_complete", return_value=0) as complete,
    ):
        rc = rebase.merge._fix_conflicts(
            "/tmp", mock.Mock(), rebase.types.RunMode.FIX, resolution.files, tally,
            target_ref=_TARGET, lease_expect=None, verify=False, snapshot=None,
            trail=None,
        )
    assert rc == 0
    complete.assert_called_once()
    return tally


def test_merge_fix_conflicts_preserves_generated_and_ai_resolution():
    gen = rebase.types.Resolution(files=["a.pb.go"], generated_only=True)
    assert _merge_fix(gen).resolution == "generated"
    ai = rebase.types.Resolution(files=["a.go"], ai_used=True)
    assert _merge_fix(ai).resolution == "ai"
