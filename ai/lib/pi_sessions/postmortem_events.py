"""Harness resolution and JSONL normalization for session postmortems.

``resolve_target`` sniffs a Pi or Claude Code transcript from a path or session
id. ``load_events`` streams the file line-by-line into frozen event dataclasses
with 1-based line numbers. Guard classification uses explicit positive matchers.
"""

# doc-group: platform

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from core.sessions import is_automation_prompt
from core.workbench_paths import state_dir
from pi_sessions.claude import claude_root, find_transcript
from pi_sessions.session_file import find_session, parse_entry, raw_text, read_header, sessions_root

CLAUDE_RECORD_TYPES = frozenset({
    "user", "assistant", "system", "queue-operation", "attachment", "progress",
    "summary", "custom-title", "ai-title", "file-history-snapshot",
    "api-request", "api-request-route",
})

_SKILL_RE = re.compile(r'\A\s*<skill\s+name="([^"]+)"[^>]*>.*?</skill>', re.DOTALL)
_COMMAND_NAME_RE = re.compile(r"<command-name>\s*/?([^<]+)</command-name>", re.DOTALL)
_COMMAND_MSG_RE = re.compile(r"<command-message>\s*([^<]+)</command-message>", re.DOTALL)
_COMMAND_BLOCK_RE = re.compile(
    r"<(command-(?:message|name|args)|local-command-[^\s>]+|system-reminder)\b[^>]*>.*?"
    r"</\1>",
    re.DOTALL,
)
_CORRECTION_START = re.compile(
    r"^\s*(?:no[,.!:\s]|actually\b|wait\b|stop\b|wrong\b|hold on\b|don'?t\b)",
    re.IGNORECASE,
)
_CORRECTION_ANY = re.compile(
    r"\b(?:i meant|i said|that'?s not|why did|not what i|wrong file|wrong branch)\b",
    re.IGNORECASE,
)
_PI_GUARD_RES = (
    re.compile(r"Validation failed for tool"),
    re.compile(r"BLOCKED:"),
    re.compile(r"is a poll\."),
    re.compile(r"Piping .+ into a filter"),
    re.compile(r"Ending a command that runs"),
    re.compile(r"refused at the owner boundary"),
    re.compile(r"workspace-guard"),
    re.compile(r"installed-copy-guard"),
    re.compile(r"installed copy"),
    re.compile(r"resolve-workspace"),
    re.compile(r"tree-lock-guard"),
    re.compile(r"tree lock"),
    re.compile(r"owners-check"),
    re.compile(r"otto-queue"),
    re.compile(r"queue-guard"),
    re.compile(r"sleep-guard"),
    re.compile(r"background-guard"),
    re.compile(r"pr-background-guard"),
    re.compile(r"pr-create-guard"),
    re.compile(r"issue-defer-guard"),
    re.compile(r"oneshot-publish-guard"),
    re.compile(r"upstream-guard"),
    re.compile(r"cross-group"),
    re.compile(r"timeout_minutes"),
    re.compile(r"run_in_background"),
    re.compile(r"\bjob_start\b"),
)
_CLAUDE_GUARD_RES = (
    re.compile(r"PreToolUse:.*hook error"),
    re.compile(r"PostToolUse:.*hook error"),
    re.compile(r"BLOCKED:"),
)


class Harness(str, Enum):
    """Which agent harness wrote the transcript."""

    PI = "pi"
    CLAUDE = "claude"


class LifecycleKind(str, Enum):
    """Named lifecycle events extracted from either harness."""

    COMPACTION = "compaction"
    MODEL_CHANGE = "model_change"
    GUARD_NOTICE = "guard_notice"
    JOB_COMPLETE = "job_complete"
    JOB_DEADLINE_WARNING = "job_deadline_warning"
    API_ERROR = "api_error"


@dataclass(frozen=True)
class ResolvedTarget:
    """A transcript file plus the harness and session id it resolved to."""

    path: Path
    harness: Harness
    session_id: str
    is_subagent: bool = False


@dataclass(frozen=True)
class SessionMeta:
    """Identity and bounds of one scanned transcript."""

    id: str
    harness: Harness
    path: str
    cwd: str
    branch: str
    postmortem_path: str
    started_at: str
    ended_at: str
    total_lines: int
    malformed_lines: int
    is_subagent: bool


@dataclass(frozen=True)
class ToolCallRef:
    """One tool invocation captured from an assistant turn."""

    id: str
    name: str
    target: str
    offset: int | None = None
    limit: int | None = None


@dataclass(frozen=True)
class HumanTurn:
    """A real user turn, after automation filtering."""

    line: int
    ts: str
    text: str
    is_correction: bool
    skill_name: str


@dataclass(frozen=True)
class AssistantTurn:
    """An assistant message, including tool calls and stop/error fields."""

    line: int
    ts: str
    model: str
    text: str
    tool_calls: tuple[ToolCallRef, ...]
    stop_reason: str
    error_message: str


@dataclass(frozen=True)
class ToolOutcome:
    """An errored tool result paired with its originating call."""

    line: int
    ts: str
    tool_call_id: str
    tool_name: str
    target: str
    is_error: bool
    is_guard: bool
    text: str


@dataclass(frozen=True)
class LifecycleEvent:
    """A compaction, model change, guard notice, job, or API-error event."""

    line: int
    ts: str
    kind: LifecycleKind
    detail: str
    exit_code: int | None = None
    state: str = ""
    retry_attempt: int | None = None
    max_retries: int | None = None


type Event = HumanTurn | AssistantTurn | ToolOutcome | LifecycleEvent


@dataclass(frozen=True)
class NormalizedSession:
    """One transcript after harness-neutral event extraction."""

    meta: SessionMeta
    events: tuple[Event, ...]


@dataclass
class _StreamAcc:
    """Mutable accumulator used while streaming one JSONL file."""

    events: list[Event] = field(default_factory=list)
    calls: dict[str, ToolCallRef] = field(default_factory=dict)
    cwd: str = ""
    branch: str = ""
    started_at: str = ""
    ended_at: str = ""
    malformed: int = 0
    total: int = 0


def is_correction_text(text: str) -> bool:
    """True when *text* is operator pushback, using word-boundary matchers."""
    return bool(_CORRECTION_START.search(text) or _CORRECTION_ANY.search(text))


def is_guard_error(harness: Harness, tool_name: str, text: str) -> bool:
    """True when *text* is an extension/hook refusal, not a normal tool error."""
    del tool_name
    patterns = _PI_GUARD_RES if harness is Harness.PI else _CLAUDE_GUARD_RES
    return any(pattern.search(text) for pattern in patterns)


def resolve_target(key: str | None, env: Mapping[str, str]) -> ResolvedTarget | None:
    """Resolve *key* (path, id, or ``$PI_SESSION_ID``) to a transcript file."""
    candidate = (key or "").strip()
    if not candidate:
        candidate = str(env.get("PI_SESSION_ID") or os.environ.get("PI_SESSION_ID") or "")
    if not candidate:
        return None
    path = Path(candidate).expanduser()
    if path.is_file():
        return _sniff_path(path)
    found = find_session(sessions_root(env), candidate)
    if found is not None:
        header = read_header(found)
        if header is not None:
            return ResolvedTarget(path=found, harness=Harness.PI, session_id=header.id)
    found = find_transcript(claude_root(env), candidate)
    if found is None:
        return None
    sniffed = _sniff_path(found)
    return sniffed


def load_events(target: ResolvedTarget) -> NormalizedSession:
    """Stream *target* into a ``NormalizedSession`` with 1-based line numbers."""
    acc = _StreamAcc()
    if target.harness is Harness.PI:
        header = read_header(target.path)
        if header is not None:
            acc.cwd = header.cwd
            acc.started_at = header.timestamp
    for raw in _iter_lines(target.path):
        acc.total += 1
        _take_line(acc, target, acc.total, raw)
    sid = target.session_id
    return NormalizedSession(
        meta=SessionMeta(
            id=sid,
            harness=target.harness,
            path=str(target.path),
            cwd=acc.cwd,
            branch=acc.branch,
            postmortem_path=str(state_dir() / "sessions" / sid / "POSTMORTEM.md"),
            started_at=acc.started_at,
            ended_at=acc.ended_at or acc.started_at,
            total_lines=acc.total,
            malformed_lines=acc.malformed,
            is_subagent=target.is_subagent,
        ),
        events=tuple(acc.events),
    )


def _sniff_path(path: Path) -> ResolvedTarget | None:
    header = read_header(path)
    if header is not None:
        return ResolvedTarget(path=path, harness=Harness.PI, session_id=header.id)
    return _sniff_claude(path)


def _sniff_claude(path: Path) -> ResolvedTarget | None:
    entry = _first_claude_entry(path)
    if entry is None:
        return None
    is_subagent = entry.get("isSidechain") is True and bool(entry.get("agentId"))
    sid = entry.get("sessionId")
    session_id = sid if isinstance(sid, str) and sid else path.stem
    if is_subagent:
        return ResolvedTarget(path=path, harness=Harness.CLAUDE, session_id=path.stem, is_subagent=True)
    return ResolvedTarget(path=path, harness=Harness.CLAUDE, session_id=session_id)


def _first_claude_entry(path: Path) -> dict | None:
    for raw in _iter_lines(path):
        entry = _parsed_claude(raw)
        if entry is not None:
            return entry
    return None


def _parsed_claude(raw: bytes) -> dict | None:
    entry = parse_entry(raw)
    if entry is None or not _is_claude_record(entry):
        return None
    return entry


def _iter_lines(path: Path) -> list[bytes]:
    try:
        return path.read_bytes().splitlines(True)
    except OSError:
        return []


def _is_claude_record(entry: dict) -> bool:
    if isinstance(entry.get("sessionId"), str) and entry["sessionId"]:
        return True
    return entry.get("type") in CLAUDE_RECORD_TYPES


def _take_line(acc: _StreamAcc, target: ResolvedTarget, line: int, raw: bytes) -> None:
    entry = parse_entry(raw)
    if entry is None:
        if raw.strip():
            acc.malformed += 1
        return
    ts = _timestamp_of(entry)
    if ts:
        if not acc.started_at:
            acc.started_at = ts
        acc.ended_at = ts
    cwd = entry.get("cwd")
    if isinstance(cwd, str) and cwd and not acc.cwd:
        acc.cwd = cwd
    branch = entry.get("gitBranch")
    if isinstance(branch, str) and branch and not acc.branch:
        acc.branch = branch
    if target.harness is Harness.PI:
        _take_pi(acc, line, ts, entry)
        return
    if not target.is_subagent and entry.get("isSidechain") is True:
        return
    _take_claude(acc, line, ts, entry)


def _take_pi(acc: _StreamAcc, line: int, ts: str, entry: dict) -> None:
    kind = entry.get("type")
    custom = entry.get("customType")
    if kind == "compaction":
        acc.events.append(LifecycleEvent(line, ts, LifecycleKind.COMPACTION, _detail(entry)))
        return
    if kind == "model_change":
        model = f"{entry.get('provider') or ''}/{entry.get('modelId') or ''}".strip("/")
        acc.events.append(LifecycleEvent(line, ts, LifecycleKind.MODEL_CHANGE, model))
        return
    if kind in ("custom", "custom_message") and custom == "bash-timeout-drop":
        data = entry.get("data") if isinstance(entry.get("data"), dict) else {}
        acc.events.append(LifecycleEvent(line, ts, LifecycleKind.GUARD_NOTICE, _timeout_detail(data)))
        return
    if kind == "custom_message" and custom == "job-complete":
        acc.events.append(_job_complete(line, ts, entry))
        return
    if kind == "custom_message" and custom == "job-deadline-warning":
        acc.events.append(LifecycleEvent(line, ts, LifecycleKind.JOB_DEADLINE_WARNING, _content_str(entry)))
        return
    if kind != "message":
        return
    msg = entry.get("message")
    if not isinstance(msg, dict):
        return
    role = msg.get("role")
    if role == "user":
        _take_pi_user(acc, line, ts, msg)
        return
    if role == "assistant":
        _take_pi_assistant(acc, line, ts, msg)
        return
    if role == "toolResult":
        _take_pi_result(acc, line, ts, msg)


def _take_claude(acc: _StreamAcc, line: int, ts: str, entry: dict) -> None:
    kind = entry.get("type")
    if kind == "system" and entry.get("subtype") == "compact_boundary":
        acc.events.append(LifecycleEvent(line, ts, LifecycleKind.COMPACTION, _content_str(entry)))
        return
    if kind == "system" and entry.get("subtype") == "api_error":
        acc.events.append(_claude_api_error(line, ts, entry))
        return
    if kind == "assistant":
        _take_claude_assistant(acc, line, ts, entry)
        return
    if kind == "user":
        _take_claude_user(acc, line, ts, entry)


def _take_pi_user(acc: _StreamAcc, line: int, ts: str, msg: dict) -> None:
    text = raw_text(msg.get("content"))
    skill, rest = _extract_skill(text)
    if not skill and is_automation_prompt(rest or text):
        return
    if not skill and not rest:
        return
    acc.events.append(HumanTurn(line, ts, rest, is_correction_text(rest), skill))


def _take_pi_assistant(acc: _StreamAcc, line: int, ts: str, msg: dict) -> None:
    calls = _tool_calls_of(msg.get("content"), "toolCall", "arguments")
    for call in calls:
        acc.calls[call.id] = call
    acc.events.append(AssistantTurn(
        line=line,
        ts=ts,
        model=str(msg.get("model") or ""),
        text=_text_of(msg.get("content")),
        tool_calls=calls,
        stop_reason=str(msg.get("stopReason") or ""),
        error_message=str(msg.get("errorMessage") or ""),
    ))


def _take_pi_result(acc: _StreamAcc, line: int, ts: str, msg: dict) -> None:
    if not msg.get("isError"):
        return
    call_id = str(msg.get("toolCallId") or "")
    origin = acc.calls.get(call_id)
    text = raw_text(msg.get("content"))
    name = str(msg.get("toolName") or (origin.name if origin else ""))
    target = origin.target if origin else ""
    acc.events.append(ToolOutcome(
        line=line, ts=ts, tool_call_id=call_id, tool_name=name, target=target,
        is_error=True, is_guard=is_guard_error(Harness.PI, name, text), text=text,
    ))


def _take_claude_user(acc: _StreamAcc, line: int, ts: str, entry: dict) -> None:
    if entry.get("isMeta") is True or entry.get("isCompactSummary") is True:
        return
    msg = entry.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    _take_claude_results(acc, line, ts, content)
    text = _claude_user_text(content)
    if text.lstrip().startswith("<task-notification"):
        return
    if not text:
        return
    skill, rest = _extract_claude_command(text)
    if not skill:
        skill, rest = _extract_skill(text)
    if not skill and is_automation_prompt(rest or text):
        return
    if not skill and not rest:
        return
    acc.events.append(HumanTurn(line, ts, rest, is_correction_text(rest), skill))


def _take_claude_results(acc: _StreamAcc, line: int, ts: str, content: object) -> None:
    if not isinstance(content, list):
        return
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_result":
            continue
        if not block.get("is_error"):
            continue
        call_id = str(block.get("tool_use_id") or "")
        origin = acc.calls.get(call_id)
        text = raw_text(block.get("content")) if not isinstance(block.get("content"), str) else str(block.get("content") or "")
        if isinstance(block.get("content"), str):
            text = block["content"]
        name = origin.name if origin else ""
        target = origin.target if origin else ""
        acc.events.append(ToolOutcome(
            line=line, ts=ts, tool_call_id=call_id, tool_name=name, target=target,
            is_error=True, is_guard=is_guard_error(Harness.CLAUDE, name, text), text=text,
        ))


def _take_claude_assistant(acc: _StreamAcc, line: int, ts: str, entry: dict) -> None:
    msg = entry.get("message") if isinstance(entry.get("message"), dict) else {}
    calls = _tool_calls_of(msg.get("content"), "tool_use", "input")
    for call in calls:
        acc.calls[call.id] = call
    text = _text_of(msg.get("content"))
    error = ""
    if entry.get("isApiErrorMessage") is True or entry.get("error"):
        error = text or str(entry.get("error") or "")
    elif isinstance(msg.get("error"), str) and msg["error"]:
        error = msg["error"]
    acc.events.append(AssistantTurn(
        line=line,
        ts=ts,
        model=str(msg.get("model") or ""),
        text=text,
        tool_calls=calls,
        stop_reason=str(msg.get("stop_reason") or ""),
        error_message=error,
    ))


def _tool_calls_of(content: object, block_type: str, args_key: str) -> tuple[ToolCallRef, ...]:
    if not isinstance(content, list):
        return ()
    calls: list[ToolCallRef] = []
    for block in content:
        if not isinstance(block, dict) or block.get("type") != block_type:
            continue
        args = block.get(args_key)
        target, offset, limit = _tool_target(args if isinstance(args, dict) else {})
        calls.append(ToolCallRef(
            id=str(block.get("id") or ""),
            name=str(block.get("name") or ""),
            target=target,
            offset=offset,
            limit=limit,
        ))
    return tuple(calls)


def _tool_target(args: dict) -> tuple[str, int | None, int | None]:
    target = ""
    for key in ("command", "path", "file_path", "filePath"):
        value = args.get(key)
        if isinstance(value, str) and value:
            target = value
            break
    offset = args.get("offset")
    limit = args.get("limit")
    return (
        target,
        offset if isinstance(offset, int) else None,
        limit if isinstance(limit, int) else None,
    )


def _extract_skill(text: str) -> tuple[str, str]:
    match = _SKILL_RE.match(text)
    if match is None:
        return "", text
    return match.group(1), text[match.end():].lstrip()


def _extract_claude_command(text: str) -> tuple[str, str]:
    name_match = _COMMAND_NAME_RE.search(text)
    msg_match = _COMMAND_MSG_RE.search(text)
    if name_match is None and msg_match is None:
        return "", text
    name = (name_match.group(1) if name_match else msg_match.group(1)).strip().lstrip("/")
    rest = _COMMAND_BLOCK_RE.sub("", text).strip()
    return name, rest


def _claude_user_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [raw_text(block) if isinstance(block, dict) and block.get("type") != "tool_result" else ""
                 for block in content]
        extra = [block for block in content if isinstance(block, str)]
        return " ".join(p for p in [*parts, *extra] if p).strip()
    return ""


def _text_of(content: object) -> str:
    return raw_text(content)


def _timestamp_of(entry: dict) -> str:
    stamp = entry.get("timestamp")
    if isinstance(stamp, str) and stamp:
        return stamp
    msg = entry.get("message")
    if isinstance(msg, dict):
        nested = msg.get("timestamp")
        if isinstance(nested, str) and nested:
            return nested
    return ""


def _content_str(entry: dict) -> str:
    value = entry.get("content")
    return value if isinstance(value, str) else json.dumps(entry.get("error") or entry.get("data") or "")


def _timeout_detail(data: dict) -> str:
    writer = data.get("writer") or ""
    timeout = data.get("timeout")
    command = data.get("command") or ""
    return f"{writer} timeout={timeout} {command}".strip()


def _job_complete(line: int, ts: str, entry: dict) -> LifecycleEvent:
    details = entry.get("details") if isinstance(entry.get("details"), dict) else {}
    state = str(details.get("state") or "")
    raw_code = details.get("exitCode")
    code = raw_code if isinstance(raw_code, int) else None
    label = str(details.get("label") or details.get("command") or _content_str(entry))
    return LifecycleEvent(line, ts, LifecycleKind.JOB_COMPLETE, label, exit_code=code, state=state)


def _claude_api_error(line: int, ts: str, entry: dict) -> LifecycleEvent:
    attempt = entry.get("retryAttempt")
    maximum = entry.get("maxRetries")
    return LifecycleEvent(
        line, ts, LifecycleKind.API_ERROR, _content_str(entry),
        retry_attempt=attempt if isinstance(attempt, int) else None,
        max_retries=maximum if isinstance(maximum, int) else None,
    )


def _detail(entry: dict) -> str:
    tokens = entry.get("tokensBefore")
    return f"tokensBefore={tokens}" if tokens is not None else ""
