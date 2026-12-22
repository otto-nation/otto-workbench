"""One repair turn: the agent is shown exactly what was rejected, once."""

import json
import sys
from pathlib import Path

import pytest

LIB_DIR = str(Path(__file__).resolve().parent.parent / "ai" / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

from agent.diagnosis import Diagnosis, DiagnosisKind
from review.artifacts import GroupArtifact, ReviewArtifact
from review.focus import coverage_problems
from review.ingest import (
    REPAIR_MAX_TURNS, IngestError, IngestErrorKind, IngestRejected,
    ingest_artifact, load_artifact,
)
from review_focus_support import DERIVED_FOCUS, user_area


class FakeAgent:
    """Rewrites the file to `fixed` when invoked, recording what it was told."""

    def __init__(self, path: Path, fixed: str, rc: int = 0):
        self.path, self.fixed, self.calls, self.rc = path, fixed, [], rc

    def __call__(self, text: str, turns: int) -> int:
        self.calls.append((text, turns))
        self.path.write_text(self.fixed)
        return self.rc


def test_a_group_whose_repair_fails_is_a_group_failure(tmp_path, monkeypatch):
    """Drive `_review_group` the way `review_pipeline_retry_test` stubs invoke."""
    import json

    import review.phases
    from gh.types import PRContext, PRMetadata
    from review.types import Group, ReviewJob

    def fake_invoke(inv, throttle=None):
        Path(inv.output_path).write_text(BAD_JSON)
        Path(inv.session_log).write_text(json.dumps({
            "type": "result", "subtype": "success", "num_turns": 3,
        }) + "\n")
        return 0

    monkeypatch.setattr(review.phases, "run_agent", fake_invoke)
    monkeypatch.setattr(review.phases, "build_prompt", lambda *a, **k: "PROMPT")
    job = ReviewJob(
        repo="org/repo", pr_number="1",
        pr=PRMetadata(
            title="t", body="", head="b", base="main", head_sha="abc",
            additions=1, deletions=1, changed_files=1, files=[],
        ),
        ctx=PRContext(), wt_path=str(tmp_path),
        review_file=str(tmp_path / "review.md"),
        session_log=str(tmp_path / "session.jsonl"),
    )
    _, _, failed = review.phases._review_group(
        1, Group(name="g1", files=["a.py"], lines=10),
        job, 1, "holistic",
    )
    assert failed is not None
    assert failed.diagnosis.kind is DiagnosisKind.MALFORMED_OUTPUT


def test_a_group_whose_repair_succeeds_is_done(tmp_path, monkeypatch):
    """First output is rejected; the repair turn writes valid output."""
    import json

    import review.phases
    from gh.types import PRContext, PRMetadata
    from review.types import Group, ReviewJob

    prompts = []

    def fake_invoke(inv, throttle=None):
        prompts.append(inv.prompt)
        Path(inv.session_log).write_text(json.dumps({
            "type": "result", "subtype": "success", "num_turns": 3,
        }) + "\n")
        Path(inv.output_path).write_text(
            GOOD_JSON if "Your output was rejected" in inv.prompt else BAD_JSON
        )
        return 0

    monkeypatch.setattr(review.phases, "run_agent", fake_invoke)
    monkeypatch.setattr(review.phases, "build_prompt", lambda *a, **k: "PROMPT")
    job = ReviewJob(
        repo="org/repo", pr_number="1",
        pr=PRMetadata(
            title="t", body="", head="b", base="main", head_sha="abc",
            additions=1, deletions=1, changed_files=1, files=[],
        ),
        ctx=PRContext(), wt_path=str(tmp_path),
        review_file=str(tmp_path / "review.md"),
        session_log=str(tmp_path / "session.jsonl"),
    )
    _, group_output, failed = review.phases._review_group(
        1, Group(name="g1", files=["a.py"], lines=10),
        job, 1, "holistic",
    )
    assert failed is None
    assert group_output.endswith("group-1.json")
    assert json.loads(Path(group_output).read_text())["findings"][0]["id"] == "N1"
    assert any(
        p.startswith("PROMPT") and "Your output was rejected" in p for p in prompts
    )


def test_a_group_whose_repair_hits_quota_is_not_malformed(tmp_path, monkeypatch):
    import json

    import review.phases
    from gh.types import PRContext, PRMetadata
    from review.types import Group, ReviewJob

    def fake_invoke(inv, throttle=None):
        if "Your output was rejected" in inv.prompt:
            Path(inv.session_log).write_text(json.dumps({
                "type": "system", "subtype": "api_retry", "error_status": 429,
            }) + "\n")
            Path(inv.output_path).write_text(BAD_JSON)
            return 1
        Path(inv.output_path).write_text(BAD_JSON)
        Path(inv.session_log).write_text(json.dumps({
            "type": "result", "subtype": "success", "num_turns": 3,
        }) + "\n")
        return 0

    monkeypatch.setattr(review.phases, "run_agent", fake_invoke)
    monkeypatch.setattr(review.phases, "build_prompt", lambda *a, **k: "PROMPT")
    job = ReviewJob(
        repo="org/repo", pr_number="1",
        pr=PRMetadata(
            title="t", body="", head="b", base="main", head_sha="abc",
            additions=1, deletions=1, changed_files=1, files=[],
        ),
        ctx=PRContext(), wt_path=str(tmp_path),
        review_file=str(tmp_path / "review.md"),
        session_log=str(tmp_path / "session.jsonl"),
    )
    _, _, failed = review.phases._review_group(
        1, Group(name="g1", files=["a.py"], lines=10),
        job, 1, "holistic",
    )
    assert failed is not None
    assert failed.diagnosis.kind is DiagnosisKind.QUOTA_EXHAUSTED


def test_repair_starts_from_the_overflow_rebuilt_prompt(tmp_path, monkeypatch):
    """F8: the repair turn re-sends the rebuilt prompt, not the original."""
    import agent.retry
    import review.phases
    import review.pipeline
    from agent.diagnosis import Diagnosis, DiagnosisKind

    prompts = []

    def fake_build(*_args, **kwargs):
        if kwargs.get("ladder_bytes") is not None:
            return "SMALL"
        return "BIG-AND-LONGER"

    def fake_invoke(inv, throttle=None):
        prompts.append(inv.prompt)
        Path(inv.session_log).write_text("{}\n")
        if "Your output was rejected" in inv.prompt:
            Path(inv.output_path).write_text(GOOD_REVIEW_JSON)
        elif inv.prompt == "SMALL":
            Path(inv.output_path).write_text(BAD_REVIEW_JSON)
        return 0

    monkeypatch.setattr(review.pipeline, "build_prompt", fake_build)
    monkeypatch.setattr(review.phases, "run_agent", fake_invoke)
    monkeypatch.setattr(review.pipeline, "_post_process_review", lambda *a, **k: None)
    monkeypatch.setattr(review.pipeline, "_should_disprove", lambda *a, **k: False)
    monkeypatch.setattr(
        agent.retry, "diagnose_missing_output",
        lambda *a, **k: Diagnosis(
            DiagnosisKind.AGENT_ERROR,
            detail="prompt is too long: 200 tokens > 100 maximum",
        ),
    )
    job = review.pipeline.ReviewJob(
        repo="org/repo", pr_number="1",
        pr=review.pipeline.PRMetadata(
            title="t", body="", head="b", base="main", head_sha="abc",
            additions=1, deletions=1, changed_files=1, files=[],
        ),
        ctx=review.pipeline.PRContext(), wt_path=str(tmp_path),
        review_file=str(tmp_path / "review.md"),
        session_log=str(tmp_path / "session.jsonl"),
    )
    review.pipeline.run_single_agent(job, disprove=False)
    assert any(
        p.startswith("SMALL") and "Your output was rejected" in p for p in prompts
    )
    assert not any(
        p.startswith("BIG-AND-LONGER") and "Your output was rejected" in p
        for p in prompts
    )


def test_a_rejected_synthesis_that_repairs_publishes_the_agent_record(
    tmp_path, monkeypatch,
):
    """First output is rejected; the repair turn writes a publishable record."""
    import review.outcome
    import review.phases
    import review.steps
    from gh.types import PRContext, PRMetadata
    from review.steps import Merged
    from review.types import ReviewJob
    from review.verdict import FALLBACK_SUMMARY
    from review.verify import PostProcessed
    from review_record_support import finding, record

    prompts = []
    job = ReviewJob(
        repo="org/repo", pr_number="1",
        pr=PRMetadata(
            title="t", body="", head="b", base="main", head_sha="abc",
            additions=1, deletions=1, changed_files=1, files=[],
        ),
        ctx=PRContext(), wt_path=str(tmp_path),
        review_file=str(tmp_path / "review.md"),
        session_log=str(tmp_path / "session.jsonl"),
    )

    def mock_invoke(inv, throttle=None):
        prompts.append(inv.prompt)
        Path(inv.session_log).write_text("")
        Path(inv.output_path).write_text(
            GOOD_REVIEW_JSON if "Your output was rejected" in inv.prompt else BAD_REVIEW_JSON
        )
        return 0

    monkeypatch.setattr(review.phases, "run_agent", mock_invoke)
    monkeypatch.setattr(review.steps, "build_prompt", lambda *a, **k: "PROMPT")
    monkeypatch.setattr(
        review.outcome, "post_process_record",
        lambda record, *a, **k: PostProcessed(record, None),
    )
    merged = Merged(record(
        finding("N1", "x", path="a.py", line=1),
        finding("N2", "y", path="b.py", line=1),
        summary="Looks good.",
    ))
    result = review.steps._phase_synthesis(job, "", 1, merged)
    assert result.diagnosis is None
    written = Path(job.review_file).read_text()
    assert FALLBACK_SUMMARY not in written
    assert "**[N2]**" in written
    assert any(
        p.startswith("PROMPT") and "Your output was rejected" in p for p in prompts
    )


def test_a_rejected_group_file_becomes_a_malformed_gap(tmp_path):
    from review.steps import _phase_merge

    path = tmp_path / "group-1.json"
    path.write_text('{"findings": [{"id": "M1"}]}')
    merged = _phase_merge([str(path)], [], group_names=("g1",), declinable=frozenset())
    assert any(
        "output rejected by ingest" in section.body for section in merged.record.extra
    )


def test_a_rejection_past_the_group_names_falls_back_to_a_numbered_label(tmp_path):
    from review.steps import _phase_merge

    path = tmp_path / "group-1.json"
    path.write_text('{"findings": [{"id": "M1"}]}')
    merged = _phase_merge([str(path)], [], group_names=(), declinable=frozenset())
    assert any("group-1" in section.body for section in merged.record.extra)


def test_an_already_failed_group_is_not_a_second_gap_row(tmp_path):
    from agent.diagnosis import Diagnosis, DiagnosisKind
    from review.retry import GroupFailure
    from review.steps import _phase_merge

    path = tmp_path / "group-1.json"
    path.write_text('{"findings": [{"id": "M1"}]}')
    existing = GroupFailure("g1", Diagnosis(DiagnosisKind.OUTPUT_MISSING))
    merged = _phase_merge([str(path)], [existing], group_names=("g1",), declinable=frozenset())
    gaps = "\n".join(section.body for section in merged.record.extra)
    assert gaps.count("g1:") == 1
    assert "output missing" in gaps
    assert "output rejected by ingest" not in gaps


def test_an_error_names_its_json_path_or_its_line_and_column():
    assert IngestError(IngestErrorKind.SCHEMA_VIOLATION, 0, "is required", at="$.summary").render() == \
        "$.summary: schema_violation — is required"
    assert IngestError(IngestErrorKind.INVALID_JSON, 3, "Expecting ','", column=7).render() == \
        "line 3, column 7: invalid_json — Expecting ','"
    assert IngestError(IngestErrorKind.DUPLICATE_ID, 4, "x").render() == "line 4: duplicate_id — x"


GOOD_JSON = json.dumps({"findings": [{"id": "N1", "path": "a.py", "line": 1, "body": "x"}]})
BAD_JSON = json.dumps({"findings": [{"id": "N1", "path": "a.py:1", "body": "x"}]})


GOOD_REVIEW_JSON = json.dumps({
    "summary": "Looks good.",
    "findings": [
        {"id": "N1", "path": "a.py", "line": 1, "body": "x"},
        {"id": "N2", "path": "b.py", "line": 1, "body": "y"},
    ],
    "focus": DERIVED_FOCUS,
})
BAD_REVIEW_JSON = json.dumps({
    "summary": "Looks good.",
    "findings": [
        {"id": "N1", "path": "a.py", "line": 1, "body": "x"},
        {"id": "N1", "path": "b.py", "line": 1, "body": "y"},
    ],
})


def _rejected(tmp_path, text: str):
    path = tmp_path / "group-1.json"
    path.write_text(text)
    with pytest.raises(IngestRejected) as exc:
        load_artifact(str(path), GroupArtifact)
    return exc.value.errors


def test_text_that_is_not_json_names_the_decoder_s_line_and_column(tmp_path):
    (e,) = _rejected(tmp_path, '{\n  "findings": [\n')
    assert (e.kind, e.line, e.column) == (IngestErrorKind.INVALID_JSON, 3, 1)


def test_a_fenced_document_is_told_to_drop_the_fence(tmp_path):
    (e,) = _rejected(tmp_path, "```json\n{}\n```")
    assert e.kind is IngestErrorKind.INVALID_JSON and "code fence" in e.detail


def test_a_schema_violation_names_its_json_path(tmp_path):
    (e,) = _rejected(tmp_path, json.dumps({"findings": [{"id": "N1", "body": 3}]}))
    assert (e.kind, e.at) == (IngestErrorKind.SCHEMA_VIOLATION, "$.findings[0].body")


def test_a_semantic_problem_is_rejected_after_the_schema_passes(tmp_path):
    (e,) = _rejected(tmp_path, BAD_JSON)
    assert (e.kind, e.at) == (IngestErrorKind.LINE_IN_PATH, "$.findings[0].path")


def test_a_valid_document_loads_as_its_artifact(tmp_path):
    path = tmp_path / "group-1.json"
    path.write_text(GOOD_JSON)
    assert load_artifact(str(path), GroupArtifact).findings[0].path == "a.py"


def test_a_rejected_artifact_gets_one_turn_with_the_errors_quoted(tmp_path):
    path = tmp_path / "group-1.json"
    path.write_text(BAD_JSON)
    agent = FakeAgent(path, GOOD_JSON)
    outcome = ingest_artifact(str(path), "PROMPT", agent, GroupArtifact)
    assert outcome.ok and outcome.repaired
    (text, turns), = agent.calls
    assert "line_in_path" in text and "$.findings[0].path" in text and turns == REPAIR_MAX_TURNS


def test_a_second_artifact_rejection_is_a_failure_not_another_turn(tmp_path):
    path = tmp_path / "group-1.json"
    path.write_text(BAD_JSON)
    agent = FakeAgent(path, BAD_JSON)
    outcome = ingest_artifact(str(path), "PROMPT", agent, GroupArtifact)
    assert not outcome.ok and len(agent.calls) == 1
    assert outcome.errors[0].kind is IngestErrorKind.LINE_IN_PATH


def test_a_repair_that_exits_nonzero_carries_that_failure(tmp_path):
    path = tmp_path / "group-1.json"
    path.write_text(BAD_JSON)
    agent = FakeAgent(path, BAD_JSON, rc=1)
    outcome = ingest_artifact(str(path), "PROMPT", agent, GroupArtifact)
    assert not outcome.ok and outcome.repaired
    assert outcome.errors == ()
    assert outcome.diagnosis.kind is DiagnosisKind.AGENT_ERROR
    assert "1" in outcome.diagnosis.detail


def test_clean_output_spends_no_repair_turn(tmp_path):
    path = tmp_path / "group-1.json"
    path.write_text(GOOD_JSON)
    agent = FakeAgent(path, GOOD_JSON)
    outcome = ingest_artifact(str(path), "PROMPT", agent, GroupArtifact)
    assert outcome.ok and not outcome.repaired and agent.calls == []


_AREA = (user_area("Retry"),)
_UNCOVERED = json.dumps({"summary": "s"})
_COVERED = json.dumps({"summary": "s", "focus": [{"id": "F1", "coverage": "checked"}]})


def _coverage_check(artifact):
    return coverage_problems(artifact, _AREA, derive=False)


def test_a_failed_check_gets_one_repair_turn(tmp_path):
    path = tmp_path / "single.json"
    path.write_text(_UNCOVERED)
    agent = FakeAgent(path, _COVERED)
    outcome = ingest_artifact(
        str(path), "PROMPT", agent, ReviewArtifact, check=_coverage_check,
    )
    assert outcome.ok and outcome.repaired and outcome.errors == ()
    (text, _), = agent.calls
    assert "missing_coverage" in text


@pytest.mark.parametrize("rc", [0, 1])
def test_a_second_failed_check_returns_the_artifact_with_its_errors(tmp_path, rc):
    path = tmp_path / "single.json"
    path.write_text(_UNCOVERED)
    agent = FakeAgent(path, _UNCOVERED, rc=rc)
    outcome = ingest_artifact(
        str(path), "PROMPT", agent, ReviewArtifact, check=_coverage_check,
    )
    assert outcome.ok and outcome.repaired and outcome.artifact is not None
    assert outcome.errors[0].kind is IngestErrorKind.MISSING_COVERAGE


def test_a_second_schema_failure_is_still_a_rejection(tmp_path):
    path = tmp_path / "single.json"
    path.write_text(_UNCOVERED)
    agent = FakeAgent(path, json.dumps({"summary": ""}))
    outcome = ingest_artifact(
        str(path), "PROMPT", agent, ReviewArtifact, check=_coverage_check,
    )
    assert not outcome.ok


def test_a_check_rejection_says_the_file_was_read(tmp_path):
    path = tmp_path / "single.json"
    path.write_text(_UNCOVERED)
    agent = FakeAgent(path, _COVERED)
    ingest_artifact(
        str(path), "PROMPT", agent, ReviewArtifact, check=_coverage_check,
    )
    (text, _), = agent.calls
    assert "was read" in text
    assert "missing_coverage" in text
    assert "cannot be read" not in text


def test_a_schema_rejection_still_says_cannot_be_read(tmp_path):
    path = tmp_path / "group-1.json"
    path.write_text(BAD_JSON)
    agent = FakeAgent(path, GOOD_JSON)
    ingest_artifact(str(path), "PROMPT", agent, GroupArtifact)
    (text, _), = agent.calls
    assert "cannot be read" in text


def test_a_missing_triage_entry_gets_one_repair_turn(tmp_path):
    from gh.types import PRContext, PRMetadata
    from review.claims import writer_check
    from review.types import ReviewJob

    job = ReviewJob(
        repo="org/repo", pr_number="42",
        pr=PRMetadata(
            title="t", body="", head="feat", base="main", head_sha="abc",
            additions=0, deletions=0, changed_files=1,
            files=[{"path": "a.py", "additions": 0, "deletions": 0}],
        ),
        ctx=PRContext(), wt_path=str(tmp_path),
        review_file=str(tmp_path / "review.md"),
        session_log=str(tmp_path / "session.jsonl"),
    )
    job.focus = (user_area("Retry"),)
    covered = {
        "summary": "s",
        "focus": [
            {"id": "F1", "coverage": "checked"},
            {"id": "", "title": "Retry", "rationale": "r",
             "paths": [], "coverage": "checked"},
        ],
    }
    path = tmp_path / "single.json"
    path.write_text(json.dumps(covered))
    agent = FakeAgent(path, json.dumps({
        **covered, "triage": [{"path": "a.py", "note": "read the file"}],
    }))
    outcome = ingest_artifact(
        str(path), "PROMPT", agent, ReviewArtifact, check=writer_check(job),
    )
    assert outcome.ok and outcome.repaired and outcome.errors == ()
    (text, _), = agent.calls
    assert "missing_triage" in text
    assert "a.py" in text


# ── a decline of a finding this run raised ───────────────────────────────────

_OWN_AREA = [{"id": "", "title": "Retry", "rationale": "r", "paths": [], "coverage": "checked"}]
_SELF_DECLINE = {
    "summary": "s", "focus": _OWN_AREA,
    "findings": [{"id": "N1", "path": "a.py", "line": 1, "body": "x",
                  "sid": "3b7e873c", "declined": "checked, fine"}],
}
_DECLINE_REMOVED = {"summary": "s", "focus": _OWN_AREA, "findings": []}


class _Trail:
    def __init__(self):
        self.events = []

    def warn(self, action, detail, **kwargs):
        self.events.append((action, detail, kwargs))

    def span(self, name, **kwargs):
        from contextlib import nullcontext
        return nullcontext()


def _decline_job(tmp_path):
    from gh.types import PRContext, PRMetadata
    from review.types import ReviewJob

    job = ReviewJob(
        repo="org/repo", pr_number="42",
        pr=PRMetadata(
            title="t", body="", head="feat", base="main", head_sha="abc",
            additions=0, deletions=0, changed_files=0, files=[],
        ),
        ctx=PRContext(), wt_path=str(tmp_path),
        review_file=str(tmp_path / "review.md"),
        session_log=str(tmp_path / "session.jsonl"),
    )
    job.trail = _Trail()
    return job


def test_a_synthesis_decline_of_a_finding_this_run_raised_gets_one_repair_turn(tmp_path):
    from review.claims import writer_check

    path = tmp_path / "synthesis.json"
    path.write_text(json.dumps(_SELF_DECLINE))
    agent = FakeAgent(path, json.dumps(_DECLINE_REMOVED))
    outcome = ingest_artifact(
        str(path), "PROMPT", agent, ReviewArtifact,
        check=writer_check(_decline_job(tmp_path)),
    )
    assert outcome.ok and outcome.repaired and outcome.errors == ()
    (text, _), = agent.calls
    assert "bad_carry" in text and "`N1` declines a finding this run raised" in text


def test_a_decline_that_survives_the_repair_stays_open_and_reaches_the_trail(tmp_path):
    from review.artifacts import declinable_sids
    from review.claims import report_check_failure, writer_check
    from review.record import Disposition

    job = _decline_job(tmp_path)
    path = tmp_path / "synthesis.json"
    path.write_text(json.dumps(_SELF_DECLINE))
    agent = FakeAgent(path, json.dumps(_SELF_DECLINE))
    outcome = ingest_artifact(
        str(path), "PROMPT", agent, ReviewArtifact, check=writer_check(job),
    )
    assert len(agent.calls) == 1
    assert outcome.ok and outcome.errors[0].kind is IngestErrorKind.BAD_CARRY
    report_check_failure(outcome.errors, job, stage="synthesis")
    record = outcome.artifact.to_record(
        checkbox=False, declinable=declinable_sids(None), trail=job.trail,
    )
    assert record.findings[0].disposition is Disposition.OPEN
    assert [e[0] for e in job.trail.events] == ["review.check_failed", "review.decline_discarded"]


def test_a_group_decline_of_its_own_finding_gets_one_repair_turn(tmp_path, monkeypatch):
    import review.phases
    from review.types import Group

    bad = json.dumps({"findings": [{
        "id": "N1", "path": "a.py", "line": 1, "body": "x",
        "sid": "3b7e873c", "declined": "fine"}]})
    prompts = []

    def fake_invoke(inv, throttle=None):
        prompts.append(inv.prompt)
        Path(inv.session_log).write_text(json.dumps({
            "type": "result", "subtype": "success", "num_turns": 3}) + "\n")
        Path(inv.output_path).write_text(
            GOOD_JSON if "Your output was rejected" in inv.prompt else bad)
        return 0

    monkeypatch.setattr(review.phases, "run_agent", fake_invoke)
    monkeypatch.setattr(review.phases, "build_prompt", lambda *a, **k: "PROMPT")
    _, group_output, failed = review.phases._review_group(
        1, Group(name="g1", files=["a.py"], lines=10),
        _decline_job(tmp_path), 1, "holistic",
    )
    assert failed is None
    assert sum("Your output was rejected" in p for p in prompts) == 1
    assert "declined" not in Path(group_output).read_text()


def test_a_group_decline_surviving_repair_warns_and_reaches_the_trail(tmp_path, monkeypatch):
    import core.log
    import review.phases
    from review.types import Group

    bad = json.dumps({"findings": [{
        "id": "N1", "path": "a.py", "line": 1, "body": "x",
        "sid": "3b7e873c", "declined": "fine"}]})

    def fake_invoke(inv, throttle=None):
        Path(inv.session_log).write_text(json.dumps({
            "type": "result", "subtype": "success", "num_turns": 3}) + "\n")
        Path(inv.output_path).write_text(bad)
        return 0

    warnings = []
    monkeypatch.setattr(core.log, "warn", warnings.append)
    monkeypatch.setattr(review.phases, "run_agent", fake_invoke)
    monkeypatch.setattr(review.phases, "build_prompt", lambda *a, **k: "PROMPT")
    job = _decline_job(tmp_path)
    grp = Group(name="g1", files=["a.py"], lines=10)
    _, _, failed = review.phases._review_group(1, grp, job, 1, "holistic")
    assert failed is None
    assert warnings
    event, = [e for e in job.trail.events if e[0] == "review.check_failed"]
    assert event[2]["data"]["stage"] == "group:g1"


def test_a_group_decline_discarded_at_merge_reaches_the_trail(tmp_path):
    import review.steps
    from review.record import Disposition

    path = tmp_path / "g1.json"
    path.write_text(json.dumps({"findings": [{
        "id": "N1", "path": "a.py", "line": 1, "body": "x",
        "sid": "3b7e873c", "declined": "fine"}]}))
    job = _decline_job(tmp_path)
    merged = review.steps._merge_round(
        job, [str(path)], [], ("g1",), declinable=frozenset())
    assert merged.record.findings[0].disposition is Disposition.OPEN
    assert [e[0] for e in job.trail.events] == ["review.decline_discarded"]
