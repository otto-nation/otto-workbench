"""A full review replaces the prior run: it never resumes the state that run left.

`pipeline.json` survives every run, so one at the same HEAD reads as a run to
resume. `--full-review` (and a self-review's `--force`) asks for the opposite:
the prior review is archived as for any fresh run and the old state goes with
it, or the pipeline would skip the groups that state records as done.
"""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from conftest import make_ctx

import review.convergence
import review.run
import review.state
from review.paths import FILENAME_PIPELINE_STATE
from review_entry_support import _stub_pr_flow, reviews_dir  # noqa: F401


def _review_file(tmp_path, *, pipeline_state=True):
    d = tmp_path / "review"
    d.mkdir()
    f = d / "review.md"
    f.write_text("## Must fix\n- **[M1]** boom\n")
    (d / "session.jsonl").write_text('{"type":"result"}\n')
    if pipeline_state:
        (d / FILENAME_PIPELINE_STATE).write_text(json.dumps({"head_sha": "abc1234"}))
    return f


def _flags(**overrides):
    return review.run.ReviewFlags(
        bin_dir=Path("/bin"), generator_version="test 1.0", no_post=True, **overrides)


def _resume_arg(monkeypatch):
    """Record the `resume` argument each flow hands `resolve_prior_review`."""
    seen = []
    monkeypatch.setattr(
        review.run, "resolve_prior_review",
        lambda review_file, session_log, resume: seen.append(resume) or "")
    return seen


def _run_pr(tmp_path, monkeypatch, **flags):
    review_file = _review_file(tmp_path)
    _stub_pr_flow(monkeypatch, tmp_path)
    monkeypatch.setattr(review.preflight, "refuse_unresolvable_base", lambda *a, **kw: None)
    seen = _resume_arg(monkeypatch)
    review.run.run_pr_review(
        make_ctx(target_dir=tmp_path / "t"), _flags(**flags), review_file, trail=MagicMock())
    return seen


def _run_self(tmp_path, monkeypatch, **flags):
    review_file = _review_file(tmp_path)
    _stub_pr_flow(monkeypatch, tmp_path)
    seen = _resume_arg(monkeypatch)
    review.run.run_self_review(
        make_ctx(target_dir=tmp_path / "t", pr_number=None), _flags(**flags),
        review_file.parent, str(tmp_path), recover_head_sha="", trail=MagicMock())
    return seen


def test_a_pr_run_resumes_the_state_a_prior_run_left(tmp_path, monkeypatch):
    assert _run_pr(tmp_path, monkeypatch) == [True]


def test_a_pr_full_review_does_not_resume_the_state_a_prior_run_left(tmp_path, monkeypatch):
    assert _run_pr(tmp_path, monkeypatch, full_review=True) == [False]


def test_a_self_run_resumes_the_state_a_prior_run_left(tmp_path, monkeypatch):
    assert _run_self(tmp_path, monkeypatch) == [True]


@pytest.mark.parametrize("flag", ["full_review", "force"])
def test_a_full_self_review_does_not_resume_the_state_a_prior_run_left(
    tmp_path, monkeypatch, flag,
):
    assert _run_self(tmp_path, monkeypatch, **{flag: True}) == [False]


@pytest.mark.parametrize("flags,resumes", [
    ({"fix": True}, True),
    ({"fix": True, "full_review": True}, False),
])
def test_a_full_review_does_not_resume_an_interrupted_fix_pass(
    tmp_path, monkeypatch, flags, resumes,
):
    stopped = SimpleNamespace(leftovers=False)
    # Stopped on the first look, set aside by the second.
    looks = iter([stopped, None])
    monkeypatch.setattr(review.convergence, "interrupted_fix", lambda *a, **kw: next(looks))
    monkeypatch.setattr(review.convergence, "set_aside_leftovers", lambda *a, **kw: True)
    assert review.run._interrupted_pass(tmp_path, str(tmp_path), _flags(**flags), None) is resumes


def test_a_fresh_resolve_drops_the_state_so_the_pipeline_cannot_resume_it(tmp_path):
    review_file = _review_file(tmp_path)
    job = SimpleNamespace(review_file=str(review_file))
    assert review.state.read_pipeline_state(job) is not None

    review.run.resolve_prior_review(review_file, str(review_file.parent / "session.jsonl"), False)

    assert review.state.read_pipeline_state(job) is None


def test_a_resumed_resolve_keeps_the_state(tmp_path):
    review_file = _review_file(tmp_path)

    review.run.resolve_prior_review(review_file, "", True)

    assert (review_file.parent / FILENAME_PIPELINE_STATE).is_file()
