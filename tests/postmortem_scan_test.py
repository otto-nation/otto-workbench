"""pi_sessions.postmortem_scan: friction detectors, timeline spine, and slice reader."""

import json
from pathlib import Path

import pytest

from pi_sessions.postmortem_events import (
    AssistantTurn,
    Harness,
    HumanTurn,
    LifecycleEvent,
    LifecycleKind,
    NormalizedSession,
    ResolvedTarget,
    SessionMeta,
    ToolCallRef,
    ToolOutcome,
)
from pi_sessions.postmortem_scan import (
    CONSECUTIVE_CMD_FAIL_THRESHOLD,
    HUMAN_PREVIEW_CHARS,
    REPEAT_EDIT_THRESHOLD,
    REPEAT_READ_THRESHOLD,
    SLICE_TOOL_OUTPUT_CHARS,
    TOTAL_CMD_FAIL_THRESHOLD,
    normalize_command,
    normalize_path,
    parse_slice_spec,
    read_slice,
    scan_session,
)


def _meta(**overrides):
    base = dict(
        id="s1", harness=Harness.PI, path="/tmp/s1.jsonl", cwd="/w/repo",
        branch="feat", postmortem_path="/state/sessions/s1/POSTMORTEM.md",
        started_at="t0", ended_at="t9", total_lines=20, malformed_lines=0,
        is_subagent=False,
    )
    base.update(overrides)
    return SessionMeta(**base)


def _session(*events, **meta):
    return NormalizedSession(meta=_meta(**meta), events=events)


def _human(line, text="go", *, skill="", correction=False):
    return HumanTurn(line, f"t{line}", text, correction, skill)


def _asst(line, *, calls=(), stop="", error="", model="m"):
    return AssistantTurn(line, f"t{line}", model, "", calls, stop, error)


def _call(cid, name, target, offset=None, limit=None):
    return ToolCallRef(cid, name, target, offset, limit)


def _out(line, cid, name, target, *, guard=False, text="err"):
    return ToolOutcome(line, f"t{line}", cid, name, target, True, guard, text)


def _life(line, kind, *, detail="", exit_code=None, state="", retry=None, max_retries=None):
    return LifecycleEvent(line, f"t{line}", kind, detail, exit_code, state, retry, max_retries)


def test_parse_slice_spec_rejects_invalid_ranges():
    with pytest.raises(ValueError):
        parse_slice_spec("0:5")
    with pytest.raises(ValueError):
        parse_slice_spec("10:5")
    with pytest.raises(ValueError):
        parse_slice_spec("abc")
    assert parse_slice_spec("3:9").start == 3 and parse_slice_spec("3:9").end == 9


def test_normalize_command_strips_cd_redirects_and_truncator_pipes():
    assert normalize_command("cd /x && pytest a.py 2>&1 | tail -5") == "pytest a.py"
    assert normalize_command("  pytest   a.py  ") == "pytest a.py"


def test_normalize_path_strips_at_expands_tilde_and_joins_cwd(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    assert normalize_path("@src/a.py", "/w/repo") == "/w/repo/src/a.py"
    assert normalize_path("~/file.py", "/w/repo") == str(tmp_path / "file.py")
    assert normalize_path("/abs/a.py", "/w/repo") == "/abs/a.py"


def test_scan_session_groups_pi_api_errors_and_claude_retry_bursts():
    result = scan_session(_session(
        _asst(2, stop="error", error="provider 500", model="grok"),
        _asst(3, stop="aborted", error="Operation aborted", model="grok"),
        _asst(4, stop="length", error="", model="grok"),
        _life(5, LifecycleKind.API_ERROR, detail="429", retry=1, max_retries=5),
        _life(6, LifecycleKind.API_ERROR, detail="429", retry=2, max_retries=5),
        _asst(7, error="API Error: Request rejected (429)", model="<synthetic>"),
    ))
    kinds = [item.kind for item in result.api_errors]
    assert "api_error" in kinds
    assert "aborted" in kinds
    assert "length_limit" in kinds
    bursts = [item for item in result.api_errors if item.count >= 2]
    assert bursts and bursts[0].start_line == 5 and bursts[0].end_line == 6


def test_scan_session_groups_consecutive_tool_errors_and_separates_guards():
    result = scan_session(_session(
        _asst(2, calls=(_call("a", "bash", "pytest a.py"), _call("b", "bash", "pytest | tail"))),
        _out(3, "a", "bash", "pytest a.py", text="FAILED"),
        _out(4, "a", "bash", "pytest a.py", text="FAILED"),
        _out(5, "b", "bash", "pytest | tail", guard=True, text="Piping pytest into a filter"),
        _life(6, LifecycleKind.GUARD_NOTICE, detail="git timeout=15 git status"),
    ))
    assert len(result.tool_errors) == 1
    group = result.tool_errors[0]
    assert (group.count, group.start_line, group.end_line, group.tool_name) == (2, 3, 4, "bash")
    assert len(result.guard_events) == 2
    assert {g.line for g in result.guard_events} == {5, 6}


def test_scan_session_job_failures_include_killed_and_deadline_not_zero_exits():
    result = scan_session(_session(
        _life(2, LifecycleKind.JOB_COMPLETE, detail="ok", exit_code=0, state="exited"),
        _life(3, LifecycleKind.JOB_COMPLETE, detail="validate", exit_code=1, state="exited"),
        _life(4, LifecycleKind.JOB_COMPLETE, detail="stuck", exit_code=None, state="killed"),
        _life(5, LifecycleKind.JOB_DEADLINE_WARNING, detail="slow"),
    ))
    kinds = [(j.line, j.kind, j.state, j.exit_code) for j in result.job_failures]
    assert kinds == [
        (3, "job_complete", "exited", 1),
        (4, "job_complete", "killed", None),
        (5, "job_deadline_warning", "", None),
    ]


def test_scan_session_edit_churn_counts_normalized_paths_and_mismatches():
    calls = []
    events = [_human(1)]
    for i, path in enumerate(["@src/a.py", "src/a.py", "/w/repo/src/a.py"], start=2):
        cid = f"e{i}"
        events.append(_asst(i, calls=(_call(cid, "edit", path),)))
        events.append(_out(i + 10, cid, "edit", path, text="Could not find edits[0]"))
        calls.append(path)
    result = scan_session(_session(*events, cwd="/w/repo"))
    assert REPEAT_EDIT_THRESHOLD == 3
    assert len(result.churn.repeated_edits) == 1
    item = result.churn.repeated_edits[0]
    assert item.count >= 3
    assert item.path.endswith("src/a.py")
    assert item.mismatch_errors == 3


def test_scan_session_read_churn_ignores_nonoverlapping_pagination():
    events = [_human(1)]
    windows = [(1, 100), (101, 100), (201, 100)]
    for i, (offset, limit) in enumerate(windows, start=2):
        events.append(_asst(i, calls=(_call(f"r{i}", "read", "big.py", offset, limit),)))
    paged = scan_session(_session(*events, cwd="/w/repo"))
    assert paged.churn.repeated_reads == ()

    overlap = [_human(1)]
    for i in range(2, 2 + REPEAT_READ_THRESHOLD):
        overlap.append(_asst(i, calls=(_call(f"r{i}", "read", "big.py", 1, 50),)))
    overlap.append(_life(20, LifecycleKind.COMPACTION))
    overlap.append(_asst(21, calls=(_call("r9", "read", "big.py", 1, 50),)))
    flagged = scan_session(_session(*overlap, cwd="/w/repo"))
    assert len(flagged.churn.repeated_reads) == 1
    assert flagged.churn.repeated_reads[0].crossed_compaction is True


def test_scan_session_command_loops_use_normalized_command_and_job_start():
    events = [
        _human(1),
        _asst(2, calls=(_call("a", "bash", "cd /x && pytest a.py 2>&1 | tail -5"),)),
        _out(3, "a", "bash", "cd /x && pytest a.py 2>&1 | tail -5", text="FAILED"),
        _asst(4, calls=(_call("b", "bash", "pytest a.py"),)),
        _out(5, "b", "bash", "pytest a.py", text="FAILED"),
        _asst(6, calls=(_call("c", "job_start", "pytest a.py"),)),
        _out(7, "c", "job_start", "pytest a.py", text="FAILED"),
    ]
    result = scan_session(_session(*events))
    assert CONSECUTIVE_CMD_FAIL_THRESHOLD == 2
    assert TOTAL_CMD_FAIL_THRESHOLD == 3
    assert len(result.churn.command_loops) == 1
    loop = result.churn.command_loops[0]
    assert loop.command == "pytest a.py"
    assert loop.total_failures == 3
    assert loop.max_consecutive >= 2


def test_scan_session_rabbit_hole_requires_eight_tools_and_two_errors():
    calls = tuple(_call(f"c{i}", "read", f"f{i}.py") for i in range(8))
    deep = _session(
        _human(1),
        _asst(2, calls=calls),
        _out(3, "c0", "read", "f0.py"),
        _out(4, "c1", "read", "f1.py"),
        _human(20, "done"),
    )
    result = scan_session(deep)
    assert len(result.churn.rabbit_holes) == 1
    hole = result.churn.rabbit_holes[0]
    assert hole.tool_calls >= 8 and hole.error_count >= 2

    shallow = _session(
        _human(1),
        _asst(2, calls=calls[:3]),
        _out(3, "c0", "read", "f0.py"),
        _human(4, "done"),
    )
    assert scan_session(shallow).churn.rabbit_holes == ()


def test_scan_session_human_turns_cap_preview_and_keep_tags():
    long = "x" * (HUMAN_PREVIEW_CHARS + 40)
    result = scan_session(_session(
        _human(2, long, skill="debugger", correction=True),
        _human(3, "short"),
    ))
    first, second = result.human_turns
    assert first.truncated is True
    assert len(first.preview) == HUMAN_PREVIEW_CHARS
    assert first.is_correction is True and first.skill_name == "debugger"
    assert second.truncated is False and second.preview == "short"


def test_scan_session_timeline_alternates_humans_and_beats():
    result = scan_session(_session(
        _human(1, "start"),
        _asst(2, calls=(_call("a", "bash", "pytest"),)),
        _out(3, "a", "bash", "pytest"),
        _life(4, LifecycleKind.COMPACTION),
        _life(5, LifecycleKind.MODEL_CHANGE, detail="xai/grok"),
        _human(6, "next"),
    ))
    kinds = [b.kind for b in result.timeline]
    assert kinds[0] == "human"
    assert "beat" in kinds
    beats = [b for b in result.timeline if b.kind == "beat"]
    assert beats and beats[0].has_error is True
    assert "L3" in beats[0].summary or "3" in beats[0].summary


def test_scan_session_since_line_keeps_full_churn_totals():
    events = [_human(1, "start")]
    for i in range(2, 6):
        events.append(_asst(i, calls=(_call(f"e{i}", "edit", "a.py"),)))
    events.append(_out(10, "e2", "edit", "a.py", text="FAILED"))
    events.append(_human(11, "later"))
    full = scan_session(_session(*events, cwd="/w/repo"))
    windowed = scan_session(_session(*events, cwd="/w/repo"), since_line=10)
    assert windowed.since_line == 10
    assert windowed.churn.repeated_edits == full.churn.repeated_edits
    assert all(item.end_line >= 10 for item in windowed.tool_errors)
    assert all(turn.line >= 10 for turn in windowed.human_turns)
    assert all(beat.start_line >= 10 for beat in windowed.timeline)


def test_read_slice_strips_base64_and_caps_tool_output(tmp_path):
    header = {"type": "session", "version": 3, "id": "s1", "timestamp": "t", "cwd": "/w"}
    blob = "a" * (SLICE_TOOL_OUTPUT_CHARS + 50)
    lines = [
        header,
        {"type": "message", "timestamp": "t", "message": {"role": "user", "content": "hello"}},
        {
            "type": "message",
            "timestamp": "t",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "see image"},
                    {"type": "toolCall", "id": "t1", "name": "bash", "arguments": {"command": "cat pic"}},
                ],
            },
        },
        {
            "type": "message",
            "timestamp": "t",
            "message": {
                "role": "toolResult",
                "toolCallId": "t1",
                "toolName": "bash",
                "isError": False,
                "content": [{"type": "text", "text": f"data:image/png;base64,{blob}"}],
            },
        },
    ]
    path = tmp_path / "s.jsonl"
    path.write_text("".join(__import__("json").dumps(item) + "\n" for item in lines))
    target = ResolvedTarget(path=path, harness=Harness.PI, session_id="s1")
    sliced = read_slice(target, 2, 4)
    assert sliced.start_line == 2 and sliced.end_line == 4
    joined = "\n".join(entry.text for entry in sliced.entries)
    assert "[base64 omitted]" in joined
    assert blob not in joined


def test_render_markdown_has_required_headings_and_window_note():
    from pi_sessions.postmortem_render import render_json, render_markdown

    result = scan_session(_session(
        _human(1, "start"),
        _asst(2, stop="error", error="boom"),
        _life(3, LifecycleKind.GUARD_NOTICE, detail="timeout"),
        _human(4, "next"),
    ), since_line=2)
    text = render_markdown(result)
    for heading in (
        "# Postmortem scan — s1",
        "## Hard Errors & Aborts",
        "## Guard & Harness Friction",
        "## Churn",
        "## Human Turns",
        "## Timeline Spine",
        "Postmortem:",
        "Window:",
    ):
        assert heading in text
    payload = json.loads(render_json(result))
    assert payload["schema"] == 1
    assert payload["truncated"] is False
    assert payload["since_line"] == 2


def test_render_markdown_truncates_and_names_slice_commands():
    from pi_sessions.postmortem_render import render_json, render_markdown

    events = [_human(1, "start")]
    for i in range(2, 40):
        events.append(_asst(i, stop="error", error="x" * 400))
        events.append(_human(i + 40, f"turn {i}"))
    result = scan_session(_session(*events, total_lines=80))
    text = render_markdown(result, max_chars=2500)
    assert "## Truncation Notice" in text
    assert "postmortem-scan s1 --slice" in text
    payload = json.loads(render_json(result, max_chars=800))
    assert payload["truncated"] is True


def test_cli_version_and_flag_errors(tmp_path, monkeypatch, capsys):
    import json as json_mod
    import subprocess
    import sys

    from cli.postmortem_scan import main

    monkeypatch.delenv("PI_SESSION_ID", raising=False)
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))

    assert main(["--version"]) == 0
    assert "postmortem-scan" in capsys.readouterr().out
    assert main(["--slice", "0:3"]) == 2
    assert main(["--slice", "2:4", "--since-line", "1"]) == 2
    assert main(["--since-line", "0"]) == 2
    assert main(["--max-chars", "0"]) == 2
    assert main([]) == 1

    header = {"type": "session", "version": 3, "id": "cli1", "timestamp": "t", "cwd": "/w"}
    path = tmp_path / "cli.jsonl"
    path.write_text(json_mod.dumps(header) + "\n" + json_mod.dumps({
        "type": "message", "timestamp": "t",
        "message": {"role": "user", "content": "hello"},
    }) + "\n")
    assert main([str(path)]) == 0
    out = capsys.readouterr().out
    assert "# Postmortem scan — cli1" in out
    assert main([str(path), "--json"]) == 0
    payload = json_mod.loads(capsys.readouterr().out)
    assert payload["schema"] == 1
    junk = tmp_path / "notes.txt"
    junk.write_text("nope\n")
    assert main([str(junk)]) == 1

    shim = Path(__file__).resolve().parents[1] / "ai" / "bin" / "postmortem-scan"
    proc = subprocess.run([sys.executable, str(shim), "--version"], capture_output=True, text=True)
    assert proc.returncode == 0
    assert "postmortem-scan" in proc.stdout
