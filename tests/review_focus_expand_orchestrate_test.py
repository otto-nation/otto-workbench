"""`--expand-focus` on review and inside `run_orchestrate`."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

LIB_DIR = str(Path(__file__).resolve().parent.parent / "ai" / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import agent.backend
import cli.review_entry
import review.focus_expand
from agent.models import ModelRef
from core.phases import Phase
from review_orchestrate_support import ORCHESTRATE_REVIEW, orchestrate_args, run_orchestrated


def _capture_focus(ro, review_file):
    seen = {}

    def pipeline(job, **_kwargs):
        seen["focus"] = job.focus
        Path(job.review_file).write_text(ORCHESTRATE_REVIEW)
        Path(job.session_log).write_text("{}\n")

    return seen, pipeline


def test_expand_focus_without_focus_is_refused_before_a_worktree(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(
        cli.review_entry.review.run, "run_self_review",
        lambda *a, **k: pytest.fail("self-review ran without focus text"),
    )
    rc = cli.review_entry.main(["--expand-focus", "--self"])
    assert rc == 1
    assert "--expand-focus requires --focus or --focus-file" in capsys.readouterr().err


def test_run_orchestrate_expands_focus_before_collection(ro, monkeypatch, tmp_path):
    seen = {}

    def expand(texts, ctx, **kwargs):
        seen["texts"] = texts
        seen["title"] = ctx.title
        seen["files"] = ctx.files
        seen["cwd"] = kwargs["cwd"]
        seen["repo"] = kwargs["repo"]
        seen["pr"] = kwargs["pr"]
        seen["trail"] = kwargs["trail"]
        return ("Auth races\nCheck both stores.",)

    monkeypatch.setattr(review.focus_expand, "expand_focus_texts", expand)
    focus, pipeline = _capture_focus(ro, None)
    run_orchestrated(
        ro, monkeypatch, tmp_path, pipeline=pipeline,
        focus=["auth races"], expand_focus=True,
    )
    assert seen["texts"] == ("auth races",)
    assert seen["title"] == "t"
    assert seen["files"] == ("a.py",)
    assert seen["cwd"] == str(tmp_path)
    assert seen["repo"] == "org/repo"
    assert seen["pr"] == "1"
    assert seen["trail"] is not None
    assert [a.title for a in focus["focus"]] == ["Auth races"]
    assert focus["focus"][0].rationale == "Check both stores."


def test_run_orchestrate_skips_expansion_when_the_flag_is_off(ro, monkeypatch, tmp_path):
    monkeypatch.setattr(
        review.focus_expand, "expand_focus_texts",
        lambda *a, **k: pytest.fail("expanded without --expand-focus"),
    )
    focus, pipeline = _capture_focus(ro, None)
    run_orchestrated(
        ro, monkeypatch, tmp_path, pipeline=pipeline, focus=["auth races"],
    )
    assert [a.title for a in focus["focus"]] == ["auth races"]


def test_run_orchestrate_fails_closed_on_expand_error(ro, monkeypatch, tmp_path, capsys):
    artifact = tmp_path / "focus_expand.log"
    monkeypatch.setattr(
        review.focus_expand, "expand_focus_texts",
        lambda *a, **k: (_ for _ in ()).throw(
            review.focus_expand.FocusExpandError("nope", artifact=artifact),
        ),
    )
    monkeypatch.setattr(
        ro, "collect_preflight_data",
        lambda *a, **k: pytest.fail("collected after a focus expansion failure"),
    )
    review_dir = tmp_path / "review-dir"
    review_dir.mkdir()
    args = orchestrate_args(
        ro, review_dir / "review.md", tmp_path,
        focus=["auth races"], expand_focus=True,
    )
    monkeypatch.setattr(agent.backend, "preflight", lambda *a, **k: True)
    monkeypatch.setattr(
        ro, "fetch_metadata",
        lambda *a, **k: ro.RunContext(
            ro.PRMetadata(
                title="t", body="", head="feat", base="main", head_sha="abc123",
                additions=1, deletions=0, changed_files=1,
                files=[{"path": "a.py", "additions": 1, "deletions": 0}],
            ),
            ro.PRContext(),
            None,
        ),
    )
    assert ro.run_orchestrate(
        MagicMock(), args, "org/repo", str(review_dir / "session.jsonl"),
    ) == 1
    non_blank = [line.strip() for line in capsys.readouterr().err.splitlines() if line.strip()]
    assert any(str(artifact) in line for line in non_blank[:-1])
    assert non_blank[-1].endswith("nope")
    assert "focus expansion failed:" not in non_blank[-1]


def test_expand_focus_preflight_includes_the_focus_model(ro, monkeypatch):
    seen = {}

    def refuse(models, trail, cwd):
        seen["models"] = models
        return False

    monkeypatch.setattr(ro, "_log_ai_backend", lambda trail: None)
    monkeypatch.setattr(ro.agent.backend, "preflight", refuse)
    monkeypatch.setattr(
        ro, "fetch_metadata",
        lambda *a, **k: pytest.fail("metadata was collected after a refusal"),
    )
    monkeypatch.setenv("WORKBENCH_AI_FOCUS_MODEL", "xai/grok-4.6")
    args = SimpleNamespace(
        model="", repo_dir="/the/worktree", expand_focus=True, focus=["auth"],
    )
    assert ro.run_orchestrate(MagicMock(), args, "o/r", "log") == 1
    phases = [p for refs in seen["models"].values() for p in refs]
    assert Phase.FOCUS in phases
    assert ModelRef("grok-4.6", "xai") in seen["models"]


def test_same_head_resume_reuses_focus_without_reexpanding(ro, monkeypatch, tmp_path):
    from review.record import FocusSource
    from review.state import PipelineState
    from review_focus_support import area

    monkeypatch.setattr(
        review.focus_expand, "expand_focus_texts",
        lambda *a, **k: pytest.fail("re-expanded on same-HEAD resume"),
    )
    held = area("F1", "Auth races", "Check both stores.", source=FocusSource.USER)
    monkeypatch.setattr(
        "review.state.read_pipeline_state",
        lambda job: PipelineState(head_sha="abc123", focus=[held]),
    )
    focus, pipeline = _capture_focus(ro, None)
    run_orchestrated(
        ro, monkeypatch, tmp_path, pipeline=pipeline,
        focus=["auth races"], expand_focus=True,
    )
    assert [a.title for a in focus["focus"]] == ["Auth races"]
    assert focus["focus"][0].rationale == "Check both stores."
