"""pi_sessions.postmortem_events: harness resolution and JSONL event normalization."""

import json

from pi_sessions.postmortem_events import (
    AssistantTurn,
    Harness,
    HumanTurn,
    LifecycleEvent,
    LifecycleKind,
    ToolCallRef,
    ToolOutcome,
    is_correction_text,
    is_guard_error,
    load_events,
    resolve_target,
)


def _write_jsonl(path, lines):
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = [item if isinstance(item, str) else json.dumps(item) for item in lines]
    path.write_text("\n".join(rendered) + "\n")
    return path


def _pi_header(sid="pi-1", cwd="/w/repo", ts="2026-12-11T10:00:00.000Z"):
    return {"type": "session", "version": 3, "id": sid, "timestamp": ts, "cwd": cwd}


def test_resolve_target_sniffs_pi_claude_subagent_and_rejects_junk(tmp_path):
    pi_file = _write_jsonl(tmp_path / "any_pi.jsonl", [_pi_header("pi-direct")])
    cl_file = _write_jsonl(
        tmp_path / "any_claude.jsonl",
        [{"type": "user", "sessionId": "cl-direct", "cwd": "/w/c", "timestamp": "2026-12-11T10:00:00Z"}],
    )
    cl_stem_file = _write_jsonl(
        tmp_path / "fallback-stem.jsonl",
        [{"type": "user", "cwd": "/w/c", "timestamp": "2026-12-11T10:00:00Z"}],
    )
    cl_subagent = _write_jsonl(
        tmp_path / "agent-a123.jsonl",
        [{
            "type": "user",
            "sessionId": "parent-session",
            "isSidechain": True,
            "agentId": "a123",
            "cwd": "/w/c",
            "timestamp": "2026-12-11T10:00:00Z",
        }],
    )
    junk = _write_jsonl(tmp_path / "not_a_transcript.json", ['{"hello": "world"}'])
    plain = tmp_path / "notes.txt"
    plain.write_text("just plain text\n")

    pi_res = resolve_target(str(pi_file), {})
    assert pi_res is not None
    assert (pi_res.harness, pi_res.session_id, pi_res.path, pi_res.is_subagent) == (
        Harness.PI, "pi-direct", pi_file, False
    )

    cl_res = resolve_target(str(cl_file), {})
    assert cl_res is not None
    assert (cl_res.harness, cl_res.session_id, cl_res.path, cl_res.is_subagent) == (
        Harness.CLAUDE, "cl-direct", cl_file, False
    )

    stem_res = resolve_target(str(cl_stem_file), {})
    assert stem_res is not None
    assert (stem_res.harness, stem_res.session_id) == (Harness.CLAUDE, "fallback-stem")

    sub_res = resolve_target(str(cl_subagent), {})
    assert sub_res is not None
    assert (sub_res.harness, sub_res.session_id, sub_res.is_subagent) == (
        Harness.CLAUDE, "agent-a123", True
    )

    assert resolve_target(str(junk), {}) is None
    assert resolve_target(str(plain), {}) is None


def test_resolve_target_searches_pi_then_claude_by_id_and_uses_env_default(tmp_path):
    pi_root = tmp_path / "pi_sessions"
    cl_root = tmp_path / "claude"
    pi_path = _write_jsonl(pi_root / "--w-a--" / "2026-12-11T10-00-00Z_s-pi.jsonl", [_pi_header("s-pi")])
    cl_path = _write_jsonl(
        cl_root / "projects" / "-w-b" / "s-cl.jsonl",
        [{"type": "user", "sessionId": "s-cl", "cwd": "/w/b", "timestamp": "2026-12-11T10:00:00Z"}],
    )
    env = {
        "PI_CODING_AGENT_SESSION_DIR": str(pi_root),
        "CLAUDE_CONFIG_DIR": str(cl_root),
        "PI_SESSION_ID": "s-pi",
    }

    by_default = resolve_target(None, env)
    assert by_default is not None
    assert (by_default.harness, by_default.session_id, by_default.path) == (Harness.PI, "s-pi", pi_path)

    by_claude = resolve_target("s-cl", env)
    assert by_claude is not None
    assert (by_claude.harness, by_claude.session_id, by_claude.path) == (Harness.CLAUDE, "s-cl", cl_path)

    assert resolve_target("missing-id", env) is None
    assert resolve_target(None, {"PI_CODING_AGENT_SESSION_DIR": str(pi_root), "CLAUDE_CONFIG_DIR": str(cl_root)}) is None


def test_load_events_normalizes_pi_transcript_with_exact_lines_and_lifecycle(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    entries = [
        _pi_header("pi-full", cwd="/w/repo", ts="2026-12-11T10:00:00Z"),
        {"type": "model_change", "timestamp": "2026-12-11T10:00:01Z", "provider": "xai", "modelId": "grok-4.6"},
        "NOT VALID JSON {{{",
        {
            "type": "message",
            "timestamp": "2026-12-11T10:00:02Z",
            "message": {
                "role": "user",
                "content": '<skill name="debugger" location="/x"># Debug</skill>\n\nfix the crash',
            },
        },
        {
            "type": "message",
            "timestamp": "2026-12-11T10:00:03Z",
            "message": {"role": "user", "content": "Job finished: build exited 0"},
        },
        {
            "type": "message",
            "timestamp": "2026-12-11T10:00:04Z",
            "message": {
                "role": "assistant",
                "provider": "xai",
                "model": "grok-4.6",
                "stopReason": "toolUse",
                "content": [
                    {"type": "text", "text": "Running tests."},
                    {"type": "toolCall", "id": "tc-1", "name": "bash", "arguments": {"command": "pytest | tail -5"}},
                    {"type": "toolCall", "id": "tc-2", "name": "bash", "arguments": {"command": "pytest tests/a.py"}},
                    {"type": "toolCall", "id": "tc-3", "name": "read", "arguments": {"path": "a.py", "offset": 10, "limit": 50}},
                ],
            },
        },
        {
            "type": "message",
            "timestamp": "2026-12-11T10:00:05Z",
            "message": {
                "role": "toolResult",
                "toolCallId": "tc-1",
                "toolName": "bash",
                "isError": True,
                "content": [{"type": "text", "text": "Piping `pytest` into a filter reports the filter's exit status"}],
            },
        },
        {
            "type": "message",
            "timestamp": "2026-12-11T10:00:06Z",
            "message": {
                "role": "toolResult",
                "toolCallId": "tc-2",
                "toolName": "bash",
                "isError": True,
                "content": [{"type": "text", "text": "Command timed out after 600 seconds"}],
            },
        },
        {
            "type": "custom",
            "customType": "bash-timeout-drop",
            "timestamp": "2026-12-11T10:00:07Z",
            "data": {"writer": "git", "timeout": 15, "command": "git status"},
        },
        {
            "type": "custom_message",
            "customType": "job-complete",
            "timestamp": "2026-12-11T10:00:08Z",
            "content": 'Background job "validate" failed with exit code 1 after 10s.',
            "details": {"id": "job-1", "label": "validate", "command": "bin/local/validate-all", "state": "exited", "exitCode": 1},
        },
        {
            "type": "custom_message",
            "customType": "job-complete",
            "timestamp": "2026-12-11T10:00:08Z",
            "content": 'Background job "stuck" killed.',
            "details": {"id": "job-2", "label": "stuck", "command": "pytest", "state": "killed"},
        },
        {
            "type": "custom_message",
            "customType": "job-deadline-warning",
            "timestamp": "2026-12-11T10:00:08Z",
            "content": 'Background job "slow" nearing deadline',
            "details": {"id": "job-3", "label": "slow"},
        },
        {"type": "compaction", "timestamp": "2026-12-11T10:00:09Z", "tokensBefore": 200000},
        {
            "type": "message",
            "timestamp": "2026-12-11T10:00:10Z",
            "message": {"role": "user", "content": "No, actually check tests/b.py instead"},
        },
        {
            "type": "message",
            "timestamp": "2026-12-11T10:00:11Z",
            "message": {
                "role": "assistant",
                "provider": "google-vertex",
                "model": "gemini-4-neon",
                "stopReason": "aborted",
                "errorMessage": "Operation aborted",
                "content": [],
            },
        },
    ]
    path = _write_jsonl(tmp_path / "pi.jsonl", entries)
    target = resolve_target(str(path), {})
    assert target is not None
    session = load_events(target)

    assert session.meta.id == "pi-full"
    assert session.meta.harness == Harness.PI
    assert session.meta.cwd == "/w/repo"
    assert session.meta.postmortem_path == str(tmp_path / "state" / "sessions" / "pi-full" / "POSTMORTEM.md")
    assert session.meta.total_lines == 15
    assert session.meta.malformed_lines == 1
    assert session.meta.started_at == "2026-12-11T10:00:00Z"
    assert session.meta.ended_at == "2026-12-11T10:00:11Z"

    humans = [e for e in session.events if isinstance(e, HumanTurn)]
    assert [(h.line, h.skill_name, h.text, h.is_correction) for h in humans] == [
        (4, "debugger", "fix the crash", False),
        (14, "", "No, actually check tests/b.py instead", True),
    ]

    outcomes = [e for e in session.events if isinstance(e, ToolOutcome)]
    assert [(o.line, o.tool_name, o.target, o.is_error, o.is_guard) for o in outcomes] == [
        (7, "bash", "pytest | tail -5", True, True),
        (8, "bash", "pytest tests/a.py", True, False),
    ]

    lifecycles = [e for e in session.events if isinstance(e, LifecycleEvent)]
    assert [(lc.line, lc.kind, lc.state, lc.exit_code) for lc in lifecycles] == [
        (2, LifecycleKind.MODEL_CHANGE, "", None),
        (9, LifecycleKind.GUARD_NOTICE, "", None),
        (10, LifecycleKind.JOB_COMPLETE, "exited", 1),
        (11, LifecycleKind.JOB_COMPLETE, "killed", None),
        (12, LifecycleKind.JOB_DEADLINE_WARNING, "", None),
        (13, LifecycleKind.COMPACTION, "", None),
    ]

    assts = [e for e in session.events if isinstance(e, AssistantTurn)]
    assert assts[0].tool_calls == (
        ToolCallRef(id="tc-1", name="bash", target="pytest | tail -5"),
        ToolCallRef(id="tc-2", name="bash", target="pytest tests/a.py"),
        ToolCallRef(id="tc-3", name="read", target="a.py", offset=10, limit=50),
    )
    assert (assts[1].line, assts[1].stop_reason, assts[1].error_message) == (15, "aborted", "Operation aborted")


def test_load_events_keeps_bare_pi_skill_invocation_visible(tmp_path):
    entries = [
        _pi_header("pi-skill"),
        {
            "type": "message",
            "timestamp": "2026-12-11T10:00:01Z",
            "message": {"role": "user", "content": '<skill name="standup" location="/x"># Standup</skill>'},
        },
    ]
    path = _write_jsonl(tmp_path / "skill.jsonl", entries)
    session = load_events(resolve_target(str(path), {}))
    humans = [e for e in session.events if isinstance(e, HumanTurn)]
    assert [(h.line, h.skill_name, h.text) for h in humans] == [(2, "standup", "")]


def test_load_events_normalizes_claude_transcript_filters_noise_and_sidechains(tmp_path):
    filler = [{"type": "progress", "sessionId": "cl-1"} for _ in range(70)]
    entries = [
        *filler,
        {
            "type": "user",
            "sessionId": "cl-1",
            "cwd": "/w/cl",
            "gitBranch": "isaac/feat/x",
            "timestamp": "2026-12-11T11:00:00Z",
            "isMeta": True,
            "message": {"role": "user", "content": "Injected skill body"},
        },
        {
            "type": "user",
            "sessionId": "cl-1",
            "isCompactSummary": True,
            "timestamp": "2026-12-11T11:00:01Z",
            "message": {"role": "user", "content": "This session is being continued from a previous conversation"},
        },
        {
            "type": "user",
            "sessionId": "cl-1",
            "timestamp": "2026-12-11T11:00:02Z",
            "message": {"role": "user", "content": "<task-notification>\n<task-id>t1</task-id>\n</task-notification>"},
        },
        {
            "type": "user",
            "sessionId": "cl-1",
            "timestamp": "2026-12-11T11:00:03Z",
            "message": {
                "role": "user",
                "content": "<command-message>wiki-capture</command-message>\n<command-name>/wiki-capture</command-name>",
            },
        },
        {
            "type": "user",
            "sessionId": "cl-1",
            "isSidechain": True,
            "timestamp": "2026-12-11T11:00:04Z",
            "message": {"role": "user", "content": "Sidechain prompt must be skipped"},
        },
        {
            "type": "user",
            "sessionId": "cl-1",
            "timestamp": "2026-12-11T11:00:05Z",
            "message": {"role": "user", "content": "Run the tests"},
        },
        {
            "type": "assistant",
            "sessionId": "cl-1",
            "timestamp": "2026-12-11T11:00:06Z",
            "message": {
                "role": "assistant",
                "model": "claude-sonnet-5-5",
                "stop_reason": "tool_use",
                "content": [
                    {"type": "tool_use", "id": "tu-1", "name": "Bash", "input": {"command": "cd /tmp && ls"}},
                    {"type": "tool_use", "id": "tu-2", "name": "Read", "input": {"file_path": "/w/cl/missing.py", "offset": 1, "limit": 50}},
                ],
            },
        },
        {
            "type": "user",
            "sessionId": "cl-1",
            "timestamp": "2026-12-11T11:00:07Z",
            "message": {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "tu-1",
                        "is_error": True,
                        "content": "PreToolUse:Bash hook error: BLOCKED: Compound cd commands",
                    },
                    {
                        "type": "tool_result",
                        "tool_use_id": "tu-2",
                        "is_error": True,
                        "content": [{"type": "text", "text": "File does not exist."}],
                    },
                ],
            },
        },
        {
            "type": "system",
            "subtype": "api_error",
            "level": "error",
            "sessionId": "cl-1",
            "timestamp": "2026-12-11T11:00:08Z",
            "error": {"status": 429, "message": "Quota exceeded"},
            "retryAttempt": 1,
            "maxRetries": 5,
        },
        {
            "type": "system",
            "subtype": "compact_boundary",
            "sessionId": "cl-1",
            "timestamp": "2026-12-11T11:00:09Z",
            "content": "Conversation compacted",
        },
        {
            "type": "assistant",
            "sessionId": "cl-1",
            "timestamp": "2026-12-11T11:00:10Z",
            "isApiErrorMessage": True,
            "error": "rate_limit",
            "message": {
                "role": "assistant",
                "model": "<synthetic>",
                "stop_reason": "stop_sequence",
                "content": [{"type": "text", "text": "API Error: Request rejected (429)"}],
            },
        },
    ]
    path = _write_jsonl(tmp_path / "cl.jsonl", entries)
    target = resolve_target(str(path), {})
    assert target is not None
    session = load_events(target)

    assert (session.meta.id, session.meta.harness, session.meta.cwd, session.meta.branch) == (
        "cl-1", Harness.CLAUDE, "/w/cl", "isaac/feat/x"
    )
    humans = [e for e in session.events if isinstance(e, HumanTurn)]
    assert [(h.line, h.skill_name, h.text) for h in humans] == [
        (74, "wiki-capture", ""),
        (76, "", "Run the tests"),
    ]

    outcomes = [e for e in session.events if isinstance(e, ToolOutcome)]
    assert [(o.line, o.tool_name, o.target, o.is_guard, o.text) for o in outcomes] == [
        (78, "Bash", "cd /tmp && ls", True, "PreToolUse:Bash hook error: BLOCKED: Compound cd commands"),
        (78, "Read", "/w/cl/missing.py", False, "File does not exist."),
    ]

    lifecycles = [e for e in session.events if isinstance(e, LifecycleEvent)]
    assert [(lc.line, lc.kind, lc.retry_attempt, lc.max_retries) for lc in lifecycles] == [
        (79, LifecycleKind.API_ERROR, 1, 5),
        (80, LifecycleKind.COMPACTION, None, None),
    ]

    assts = [e for e in session.events if isinstance(e, AssistantTurn)]
    assert assts[0].tool_calls[1] == ToolCallRef(id="tu-2", name="Read", target="/w/cl/missing.py", offset=1, limit=50)
    assert assts[1].error_message.startswith("API Error: Request rejected (429)")


def test_load_events_scans_dedicated_claude_subagent_file(tmp_path):
    entries = [
        {
            "type": "user",
            "sessionId": "parent-id",
            "isSidechain": True,
            "agentId": "sub42",
            "cwd": "/w/sub",
            "timestamp": "2026-12-11T12:00:00Z",
            "message": {"role": "user", "content": "Inspect the failure"},
        },
    ]
    path = _write_jsonl(tmp_path / "agent-sub42.jsonl", entries)
    target = resolve_target(str(path), {})
    assert target is not None
    session = load_events(target)
    assert (session.meta.id, session.meta.is_subagent) == ("agent-sub42", True)
    humans = [e for e in session.events if isinstance(e, HumanTurn)]
    assert len(humans) == 1 and humans[0].text == "Inspect the failure"


def test_is_guard_error_positive_matchers_exclude_normal_errors():
    assert is_guard_error(Harness.PI, "bash", "Piping `pytest` into a filter reports the filter's exit status") is True
    assert is_guard_error(Harness.PI, "job_output", "Reading output again is a poll. A background job messages you") is True
    assert is_guard_error(Harness.PI, "gh_pr_post_comment", "This GitHub write is refused at the owner boundary") is True
    assert is_guard_error(Harness.PI, "write", "Validation failed for tool \"write\": missing content") is True
    assert is_guard_error(Harness.PI, "bash", "Command aborted") is False
    assert is_guard_error(Harness.PI, "bash", "Command timed out after 600 seconds") is False
    assert is_guard_error(Harness.PI, "edit", "Could not find edits[0] in file") is False
    assert is_guard_error(Harness.PI, "read", "ENOENT: no such file or directory") is False
    assert is_guard_error(Harness.PI, "write", 'Tool call "write" was not executed: the response hit the output token limit') is False
    assert is_guard_error(Harness.CLAUDE, "Bash", "PreToolUse:Bash hook error: BLOCKED: sleep") is True
    assert is_guard_error(Harness.CLAUDE, "Read", "File does not exist.") is False


def test_is_correction_text_uses_word_boundaries():
    assert is_correction_text("No, that is the wrong file") is True
    assert is_correction_text("Actually use the other branch") is True
    assert is_correction_text("Why did you edit settings.json?") is True
    assert is_correction_text("Wait — I meant the parser module") is True
    assert is_correction_text("Please await the callback before returning") is False
    assert is_correction_text("The service stopped cleanly") is False
    assert is_correction_text("Let me know when it passes") is False
