"""Deterministic friction detectors, timeline spine, and JSONL slice reader."""

# doc-group: platform

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from pi_sessions.postmortem_events import (
    AssistantTurn,
    Event,
    HumanTurn,
    LifecycleEvent,
    LifecycleKind,
    NormalizedSession,
    ResolvedTarget,
    SessionMeta,
    ToolCallRef,
    ToolOutcome,
    load_events,
)
from pi_sessions.session_file import parse_entry, raw_text

REPEAT_EDIT_THRESHOLD = 3
REPEAT_READ_THRESHOLD = 3
CONSECUTIVE_CMD_FAIL_THRESHOLD = 2
TOTAL_CMD_FAIL_THRESHOLD = 3
RABBIT_HOLE_MIN_TOOLS = 8
RABBIT_HOLE_MIN_ERRORS = 2
HUMAN_PREVIEW_CHARS = 400
SLICE_TOOL_OUTPUT_CHARS = 2000

EDIT_TOOLS = frozenset({"edit", "write", "Edit", "Write", "NotebookEdit"})
READ_TOOLS = frozenset({"read", "Read"})
CMD_TOOLS = frozenset({"bash", "Bash", "job_start"})
_CD_PREFIX = re.compile(r"^cd\s+\S+\s+&&\s+")
_REDIRECT = re.compile(r"\s+2>&1\b")
_TAIL_PIPE = re.compile(r"\s*\|\s*(?:head|tail)\b.*$")
_BASE64 = re.compile(r"data:[^;]+;base64,[A-Za-z0-9+/=\s]{40,}")
_MISMATCH = re.compile(
    r"Could not find edits\[|Found .+ occurrences|old_string.*not found|found multiple times",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SliceRange:
    """Inclusive 1-based line window."""

    start: int
    end: int


@dataclass(frozen=True)
class ApiErrorItem:
    """One API/provider error or grouped retry burst."""

    start_line: int
    end_line: int
    count: int
    kind: str
    model: str
    detail: str


@dataclass(frozen=True)
class ErrorGroup:
    """Consecutive identical tool errors."""

    start_line: int
    end_line: int
    count: int
    tool_name: str
    target: str
    excerpt: str


@dataclass(frozen=True)
class JobFailureItem:
    """A failed or killed background job, or a deadline warning."""

    line: int
    kind: str
    state: str
    exit_code: int | None
    detail: str


@dataclass(frozen=True)
class GuardEventItem:
    """One guard/hook refusal or bash-timeout-drop."""

    line: int
    tool_name: str
    target: str
    detail: str


@dataclass(frozen=True)
class FileChurnItem:
    """Repeated edits or reads of one normalized path."""

    path: str
    count: int
    lines: tuple[int, ...]
    mismatch_errors: int = 0
    crossed_compaction: bool = False


@dataclass(frozen=True)
class CommandLoopItem:
    """The same normalized command failing repeatedly."""

    command: str
    total_failures: int
    max_consecutive: int
    lines: tuple[int, ...]


@dataclass(frozen=True)
class RabbitHoleItem:
    """A tool-only stretch between human turns with many calls and errors."""

    start_line: int
    end_line: int
    tool_calls: int
    error_count: int
    key_targets: tuple[str, ...]


@dataclass(frozen=True)
class ChurnReport:
    """Full-session churn totals."""

    repeated_edits: tuple[FileChurnItem, ...]
    repeated_reads: tuple[FileChurnItem, ...]
    command_loops: tuple[CommandLoopItem, ...]
    rabbit_holes: tuple[RabbitHoleItem, ...]


@dataclass(frozen=True)
class HumanTurnSummary:
    """One human turn as listed in the dossier."""

    line: int
    ts: str
    preview: str
    truncated: bool
    is_correction: bool
    skill_name: str


@dataclass(frozen=True)
class TimelineBeat:
    """A human turn or a condensed inter-turn beat."""

    kind: str
    start_line: int
    end_line: int
    summary: str
    has_error: bool


@dataclass(frozen=True)
class ScanResult:
    """Friction, churn, human turns, and timeline for one session."""

    meta: SessionMeta
    since_line: int | None
    compaction_count: int
    human_turn_count: int
    api_errors: tuple[ApiErrorItem, ...]
    tool_errors: tuple[ErrorGroup, ...]
    job_failures: tuple[JobFailureItem, ...]
    guard_events: tuple[GuardEventItem, ...]
    churn: ChurnReport
    human_turns: tuple[HumanTurnSummary, ...]
    timeline: tuple[TimelineBeat, ...]


@dataclass(frozen=True)
class SliceEntry:
    """One rendered JSONL line inside a slice window."""

    line: int
    role: str
    text: str


@dataclass(frozen=True)
class SliceResult:
    """Readable rendering of JSONL lines START..END."""

    meta: SessionMeta
    start_line: int
    end_line: int
    entries: tuple[SliceEntry, ...]


@dataclass
class _ReadWindow:
    """One read of a file, used to distinguish pagination from re-reads."""

    line: int
    start: int
    end: int | None


def parse_slice_spec(spec: str) -> SliceRange:
    """Parse ``START:END`` into a 1-based inclusive range."""
    parts = spec.split(":")
    if len(parts) != 2:
        raise ValueError(f"invalid slice spec: {spec!r}")
    try:
        start, end = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError(f"invalid slice spec: {spec!r}") from exc
    if start < 1 or end < start:
        raise ValueError(f"invalid slice spec: {spec!r}")
    return SliceRange(start=start, end=end)


def normalize_path(raw: str, cwd: str) -> str:
    """Strip ``@``, expand ``~``, and join relative paths against *cwd*."""
    text = raw[1:] if raw.startswith("@") else raw
    text = os.path.expanduser(text)
    if os.path.isabs(text) or not cwd:
        return os.path.normpath(text)
    return os.path.normpath(os.path.join(cwd, text))


def normalize_command(cmd: str) -> str:
    """Collapse whitespace and strip ``cd``, ``2>&1``, and truncator pipes."""
    text = " ".join(cmd.split())
    text = _CD_PREFIX.sub("", text)
    text = _TAIL_PIPE.sub("", text)
    return _REDIRECT.sub("", text).strip()


def scan_session(session: NormalizedSession, *, since_line: int | None = None) -> ScanResult:
    """Detect friction, churn, and a timeline spine on *session*."""
    events = session.events
    cwd = session.meta.cwd
    api_errors = _api_errors(events)
    tool_errors = _tool_error_groups(events)
    job_failures = _job_failures(events)
    guard_events = _guard_events(events)
    humans = tuple(_summarize_human(event) for event in events if isinstance(event, HumanTurn))
    timeline = _timeline(events)
    churn = _churn(events, cwd)
    floor = since_line or 0
    return ScanResult(
        meta=session.meta,
        since_line=since_line,
        compaction_count=sum(1 for event in events if _is_kind(event, LifecycleKind.COMPACTION)),
        human_turn_count=len(humans),
        api_errors=_filter_api(api_errors, floor),
        tool_errors=tuple(item for item in tool_errors if item.end_line >= floor),
        job_failures=tuple(item for item in job_failures if item.line >= floor),
        guard_events=tuple(item for item in guard_events if item.line >= floor),
        churn=churn,
        human_turns=tuple(item for item in humans if item.line >= floor),
        timeline=tuple(item for item in timeline if item.start_line >= floor),
    )


def read_slice(target: ResolvedTarget, start_line: int, end_line: int) -> SliceResult:
    """Render JSONL lines *start_line*..*end_line* (inclusive, 1-based)."""
    session = load_events(target)
    entries = [_slice_entry(index, raw) for index, raw in _window_lines(target.path, start_line, end_line)]
    return SliceResult(meta=session.meta, start_line=start_line, end_line=end_line, entries=tuple(entries))


def _window_lines(path: Path, start_line: int, end_line: int) -> list[tuple[int, bytes]]:
    try:
        rows = path.read_bytes().splitlines(True)
    except OSError:
        return []
    return [(index, raw) for index, raw in enumerate(rows, start=1) if start_line <= index <= end_line]


def _is_kind(event: Event, kind: LifecycleKind) -> bool:
    return isinstance(event, LifecycleEvent) and event.kind is kind


def _filter_api(items: tuple[ApiErrorItem, ...], floor: int) -> tuple[ApiErrorItem, ...]:
    return tuple(item for item in items if item.end_line >= floor)


def _api_kind(event: AssistantTurn) -> str:
    if event.stop_reason == "aborted":
        return "aborted"
    if event.stop_reason == "length":
        return "length_limit"
    return "api_error"


def _api_errors(events: tuple[Event, ...]) -> tuple[ApiErrorItem, ...]:
    items: list[ApiErrorItem] = []
    pending: ApiErrorItem | None = None
    pending_life = False
    for event in events:
        pending, pending_life = _fold_api(items, pending, pending_life, event)
    _flush(items, pending)
    return tuple(items)


def _fold_api(
    items: list[ApiErrorItem], pending: ApiErrorItem | None, pending_life: bool, event: Event,
) -> tuple[ApiErrorItem | None, bool]:
    current = _api_item(event)
    is_life = _is_kind(event, LifecycleKind.API_ERROR)
    if current is None:
        _flush(items, pending)
        return None, False
    if _can_merge_api(pending, current, pending_life, is_life):
        assert pending is not None
        merged = ApiErrorItem(
            start_line=pending.start_line, end_line=current.end_line,
            count=pending.count + 1, kind=pending.kind, model=pending.model,
            detail=pending.detail,
        )
        return merged, pending_life
    _flush(items, pending)
    return current, is_life


def _can_merge_api(
    pending: ApiErrorItem | None, current: ApiErrorItem, pending_life: bool, is_life: bool,
) -> bool:
    return (
        pending is not None and pending.kind == current.kind
        and pending.end_line + 1 == current.start_line
        and pending_life and is_life
    )


def _flush(items: list, pending: object | None) -> None:
    if pending is not None:
        items.append(pending)


def _api_item(event: Event) -> ApiErrorItem | None:
    if isinstance(event, AssistantTurn) and (event.stop_reason in {"error", "aborted", "length"} or event.error_message):
        return ApiErrorItem(event.line, event.line, 1, _api_kind(event), event.model, event.error_message)
    if _is_kind(event, LifecycleKind.API_ERROR):
        assert isinstance(event, LifecycleEvent)
        return ApiErrorItem(event.line, event.line, 1, "api_error", "", event.detail)
    return None


def _tool_error_groups(events: tuple[Event, ...]) -> tuple[ErrorGroup, ...]:
    groups: list[ErrorGroup] = []
    pending: ErrorGroup | None = None
    for event in events:
        pending = _fold_tool_error(groups, pending, event)
    _flush(groups, pending)
    return tuple(groups)


def _fold_tool_error(groups: list[ErrorGroup], pending: ErrorGroup | None, event: Event) -> ErrorGroup | None:
    if not isinstance(event, ToolOutcome) or event.is_guard:
        _flush(groups, pending)
        return None
    key = (event.tool_name, event.target, event.text)
    if pending is not None and (pending.tool_name, pending.target, pending.excerpt) == key:
        return ErrorGroup(pending.start_line, event.line, pending.count + 1,
                          pending.tool_name, pending.target, pending.excerpt)
    _flush(groups, pending)
    return ErrorGroup(event.line, event.line, 1, event.tool_name, event.target, event.text)


def _job_failures(events: tuple[Event, ...]) -> tuple[JobFailureItem, ...]:
    items: list[JobFailureItem] = []
    for event in events:
        if not isinstance(event, LifecycleEvent):
            continue
        if event.kind is LifecycleKind.JOB_DEADLINE_WARNING:
            items.append(JobFailureItem(event.line, "job_deadline_warning", event.state, event.exit_code, event.detail))
            continue
        if event.kind is not LifecycleKind.JOB_COMPLETE:
            continue
        failed = event.state != "exited" or event.exit_code not in (0, None)
        if failed:
            items.append(JobFailureItem(event.line, "job_complete", event.state, event.exit_code, event.detail))
    return tuple(items)


def _guard_events(events: tuple[Event, ...]) -> tuple[GuardEventItem, ...]:
    items: list[GuardEventItem] = []
    for event in events:
        if isinstance(event, ToolOutcome) and event.is_guard:
            items.append(GuardEventItem(event.line, event.tool_name, event.target, event.text))
        elif _is_kind(event, LifecycleKind.GUARD_NOTICE):
            assert isinstance(event, LifecycleEvent)
            items.append(GuardEventItem(event.line, "bash-timeout-drop", "", event.detail))
    return tuple(items)


def _summarize_human(event: HumanTurn) -> HumanTurnSummary:
    truncated = len(event.text) > HUMAN_PREVIEW_CHARS
    preview = event.text[:HUMAN_PREVIEW_CHARS] if truncated else event.text
    return HumanTurnSummary(event.line, event.ts, preview, truncated, event.is_correction, event.skill_name)


def _churn(events: tuple[Event, ...], cwd: str) -> ChurnReport:
    return ChurnReport(
        repeated_edits=_edit_churn(events, cwd),
        repeated_reads=_read_churn(events, cwd),
        command_loops=_command_loops(events),
        rabbit_holes=_rabbit_holes(events),
    )


def _take_edit(
    event: Event, cwd: str, lines_by_path: dict[str, list[int]], mismatches: dict[str, int],
) -> None:
    if isinstance(event, AssistantTurn):
        _take_edit_calls(event, cwd, lines_by_path)
        return
    if isinstance(event, ToolOutcome) and event.tool_name in EDIT_TOOLS and _MISMATCH.search(event.text):
        path = normalize_path(event.target, cwd)
        mismatches[path] = mismatches.get(path, 0) + 1


def _take_edit_calls(event: AssistantTurn, cwd: str, lines_by_path: dict[str, list[int]]) -> None:
    for call in event.tool_calls:
        if call.name not in EDIT_TOOLS:
            continue
        path = normalize_path(call.target, cwd)
        lines_by_path.setdefault(path, []).append(event.line)


def _take_reads(event: Event, cwd: str, windows: dict[str, list[_ReadWindow]]) -> None:
    if not isinstance(event, AssistantTurn):
        return
    for call in event.tool_calls:
        _record_read(event.line, call, cwd, windows)


def _record_read(line: int, call: ToolCallRef, cwd: str, windows: dict[str, list[_ReadWindow]]) -> None:
    if call.name not in READ_TOOLS:
        return
    path = normalize_path(call.target, cwd)
    start = 0 if call.offset is None else call.offset
    end = None if call.limit is None else start + call.limit - 1
    windows.setdefault(path, []).append(_ReadWindow(line, start, end))


def _edit_churn(events: tuple[Event, ...], cwd: str) -> tuple[FileChurnItem, ...]:
    lines_by_path: dict[str, list[int]] = {}
    mismatches: dict[str, int] = {}
    for event in events:
        _take_edit(event, cwd, lines_by_path, mismatches)
    items = [
        FileChurnItem(path, len(lines), tuple(lines), mismatches.get(path, 0))
        for path, lines in sorted(lines_by_path.items())
        if len(lines) >= REPEAT_EDIT_THRESHOLD
    ]
    return tuple(items)


def _read_churn(events: tuple[Event, ...], cwd: str) -> tuple[FileChurnItem, ...]:
    windows: dict[str, list[_ReadWindow]] = {}
    compaction_lines = [e.line for e in events if _is_kind(e, LifecycleKind.COMPACTION)]
    for event in events:
        _take_reads(event, cwd, windows)
    items: list[FileChurnItem] = []
    for path, reads in sorted(windows.items()):
        counted = _overlapping_reads(reads)
        if len(counted) < REPEAT_READ_THRESHOLD:
            continue
        first, last = counted[0].line, counted[-1].line
        crossed = any(first < line < last for line in compaction_lines)
        items.append(FileChurnItem(path, len(counted), tuple(r.line for r in counted), 0, crossed))
    return tuple(items)


def _overlapping_reads(reads: list[_ReadWindow]) -> list[_ReadWindow]:
    counted: list[_ReadWindow] = []
    for current in reads:
        if not counted or current.end is None or counted[0].end is None:
            counted.append(current)
            continue
        if any(_windows_overlap(current, prior) for prior in counted):
            counted.append(current)
    return counted


def _windows_overlap(left: _ReadWindow, right: _ReadWindow) -> bool:
    if left.end is None or right.end is None:
        return True
    return left.start <= right.end and right.start <= left.end


def _command_loops(events: tuple[Event, ...]) -> tuple[CommandLoopItem, ...]:
    failures: dict[str, list[int]] = {}
    consecutive: dict[str, int] = {}
    streak: dict[str, int] = {}
    last_cmd = ""
    for event in events:
        if not isinstance(event, ToolOutcome) or event.is_guard or event.tool_name not in CMD_TOOLS:
            continue
        command = normalize_command(event.target)
        failures.setdefault(command, []).append(event.line)
        if command == last_cmd:
            streak[command] = streak.get(command, 1) + 1
        else:
            streak[command] = 1
        consecutive[command] = max(consecutive.get(command, 0), streak[command])
        last_cmd = command
    items = [
        CommandLoopItem(command, len(lines), consecutive.get(command, 1), tuple(lines))
        for command, lines in sorted(failures.items())
        if len(lines) >= TOTAL_CMD_FAIL_THRESHOLD or consecutive.get(command, 0) >= CONSECUTIVE_CMD_FAIL_THRESHOLD
    ]
    return tuple(items)


def _rabbit_holes(events: tuple[Event, ...]) -> tuple[RabbitHoleItem, ...]:
    items: list[RabbitHoleItem] = []
    acc = _HoleAcc()
    for event in events:
        _take_hole(items, acc, event)
    acc.flush(items)
    return tuple(items)


@dataclass
class _HoleAcc:
    start: int = 0
    tools: int = 0
    errors: int = 0
    targets: list[str] = field(default_factory=list)
    begin: int = 0

    def reset(self) -> None:
        self.start = self.tools = self.errors = self.begin = 0
        self.targets = []

    def flush(self, items: list[RabbitHoleItem]) -> None:
        if self.tools < RABBIT_HOLE_MIN_TOOLS or self.errors < RABBIT_HOLE_MIN_ERRORS:
            return
        items.append(RabbitHoleItem(self.begin, self.start, self.tools, self.errors, tuple(self.targets[:5])))

    def add_tools(self, event: AssistantTurn) -> None:
        self.tools += len(event.tool_calls)
        self.targets.extend(call.target for call in event.tool_calls if call.target)
        if not self.begin:
            self.begin = event.line
        self.start = event.line

    def add_error(self, event: ToolOutcome) -> None:
        self.errors += 1
        self.start = event.line
        if not self.begin:
            self.begin = event.line


def _take_hole(items: list[RabbitHoleItem], acc: _HoleAcc, event: Event) -> None:
    if isinstance(event, HumanTurn):
        acc.flush(items)
        acc.reset()
        return
    if isinstance(event, AssistantTurn):
        acc.add_tools(event)
        return
    if isinstance(event, ToolOutcome):
        acc.add_error(event)


def _timeline(events: tuple[Event, ...]) -> tuple[TimelineBeat, ...]:
    beats: list[TimelineBeat] = []
    bucket: list[Event] = []
    for event in events:
        _take_timeline(beats, bucket, event)
    if bucket:
        beats.append(_beat_from(bucket))
    return tuple(beats)


def _take_timeline(beats: list[TimelineBeat], bucket: list[Event], event: Event) -> None:
    if not isinstance(event, HumanTurn):
        bucket.append(event)
        return
    if bucket:
        beats.append(_beat_from(list(bucket)))
        bucket.clear()
    beats.append(TimelineBeat("human", event.line, event.line, event.text[:80], False))


@dataclass
class _BeatAcc:
    tools: int = 0
    errors: list[int] = field(default_factory=list)
    guards: int = 0
    comps: int = 0
    models: list[str] = field(default_factory=list)
    targets: list[str] = field(default_factory=list)


def _beat_from(events: list[Event]) -> TimelineBeat:
    acc = _BeatAcc()
    for event in events:
        _take_beat(acc, event)
    parts = [f"{acc.tools} tools"]
    if acc.errors:
        parts.append("errors " + ", ".join(f"L{n}" for n in acc.errors[:6]))
    if acc.guards:
        parts.append(f"{acc.guards} guards")
    if acc.comps:
        parts.append(f"{acc.comps} compactions")
    if acc.models:
        parts.append("models " + ", ".join(acc.models[:3]))
    if acc.targets:
        parts.append("targets " + ", ".join(acc.targets[:3]))
    return TimelineBeat("beat", events[0].line, events[-1].line, "; ".join(parts), bool(acc.errors))


def _take_beat(acc: _BeatAcc, event: Event) -> None:
    if isinstance(event, AssistantTurn):
        _take_beat_asst(acc, event)
        return
    if isinstance(event, ToolOutcome):
        _take_beat_out(acc, event)
        return
    if _is_kind(event, LifecycleKind.COMPACTION):
        acc.comps += 1
        return
    if _is_kind(event, LifecycleKind.MODEL_CHANGE):
        assert isinstance(event, LifecycleEvent)
        acc.models.append(event.detail)


def _take_beat_asst(acc: _BeatAcc, event: AssistantTurn) -> None:
    acc.tools += len(event.tool_calls)
    acc.targets.extend(call.target for call in event.tool_calls if call.target)
    if event.stop_reason in {"error", "aborted", "length"} or event.error_message:
        acc.errors.append(event.line)


def _take_beat_out(acc: _BeatAcc, event: ToolOutcome) -> None:
    if event.is_guard:
        acc.guards += 1
        return
    acc.errors.append(event.line)


def _slice_entry(line: int, raw: bytes) -> SliceEntry:
    entry = parse_entry(raw)
    if entry is None:
        return SliceEntry(line, "malformed", raw[:120].decode("utf-8", "replace"))
    role, text = _slice_text(entry)
    text = _BASE64.sub("[base64 omitted]", text)
    if len(text) > SLICE_TOOL_OUTPUT_CHARS:
        extra = len(text) - SLICE_TOOL_OUTPUT_CHARS
        text = text[:SLICE_TOOL_OUTPUT_CHARS] + f" [truncated {extra} chars]"
    return SliceEntry(line, role, text)


def _slice_text(entry: dict) -> tuple[str, str]:
    kind = str(entry.get("type") or "")
    if kind == "message":
        msg = entry.get("message") if isinstance(entry.get("message"), dict) else {}
        role = str(msg.get("role") or kind)
        if role == "toolResult":
            return role, raw_text(msg.get("content"))
        return role, raw_text(msg.get("content")) if not _assistant_slice(msg) else _assistant_slice(msg)
    if kind in {"user", "assistant"}:
        msg = entry.get("message") if isinstance(entry.get("message"), dict) else {}
        return kind, raw_text(msg.get("content"))
    return kind, str(entry.get("customType") or entry.get("subtype") or kind)


def _assistant_slice(msg: dict) -> str:
    content = msg.get("content")
    if not isinstance(content, list):
        return raw_text(content)
    parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            parts.append(str(block.get("text") or ""))
        elif block.get("type") in {"toolCall", "tool_use"}:
            name = block.get("name") or ""
            args = block.get("arguments") or block.get("input") or {}
            target = args.get("command") or args.get("path") or args.get("file_path") or ""
            parts.append(f"{name} {target}".strip())
    return "\n".join(p for p in parts if p)
