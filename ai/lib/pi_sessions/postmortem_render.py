"""Bounded markdown dossier and JSON serializer for postmortem-scan."""

# doc-group: platform

from __future__ import annotations

import json

from pi_sessions.postmortem_scan import HumanTurnSummary, ScanResult, SliceResult

DEFAULT_MAX_CHARS = 32000
JSON_SCHEMA = 1


def render_markdown(result: ScanResult, *, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """Render *result* as the default markdown dossier, truncated if needed."""
    body = _dossier(result, excerpts=None, drop_beats=0)
    if len(body) <= max_chars:
        return body
    trimmed = _dossier(result, excerpts=160, drop_beats=0)
    if len(trimmed) <= max_chars:
        return trimmed + _notice(result, "error excerpts")
    beats = [b for b in result.timeline if b.kind == "beat" and not b.has_error]
    for drop in range(1, len(beats) + 1):
        candidate = _dossier(result, excerpts=160, drop_beats=drop)
        if len(candidate) <= max_chars:
            return candidate + _notice(result, "older non-error timeline beats")
    return _dossier(result, excerpts=80, drop_beats=len(beats)) + _notice(result, "timeline beats")


def render_json(result: ScanResult, *, max_chars: int | None = None) -> str:
    """Serialize *result* as a versioned JSON envelope."""
    payload = {
        "schema": JSON_SCHEMA,
        "meta": _meta_dict(result),
        "since_line": result.since_line,
        "truncated": False,
        "omitted_ranges": [],
        "api_errors": [item.__dict__ for item in result.api_errors],
        "tool_errors": [item.__dict__ for item in result.tool_errors],
        "job_failures": [item.__dict__ for item in result.job_failures],
        "guard_events": [item.__dict__ for item in result.guard_events],
        "churn": {
            "repeated_edits": [item.__dict__ for item in result.churn.repeated_edits],
            "repeated_reads": [item.__dict__ for item in result.churn.repeated_reads],
            "command_loops": [item.__dict__ for item in result.churn.command_loops],
            "rabbit_holes": [item.__dict__ for item in result.churn.rabbit_holes],
        },
        "human_turns": [item.__dict__ for item in result.human_turns],
        "timeline": [item.__dict__ for item in result.timeline],
    }
    text = json.dumps(payload, indent=2)
    if max_chars is not None and len(text) > max_chars:
        payload["truncated"] = True
        payload["timeline"] = []
        payload["omitted_ranges"] = [{"start": 1, "end": result.meta.total_lines}]
        text = json.dumps(payload, indent=2)
    return text


def render_slice_markdown(sliced: SliceResult, *, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """Render a slice window as readable markdown."""
    lines = [f"# Slice {sliced.start_line}:{sliced.end_line} — {sliced.meta.id}"]
    for entry in sliced.entries:
        lines.append(f"L{entry.line} [{entry.role}] {entry.text}")
    text = "\n".join(lines)
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 20] + "\n[truncated]"


def render_slice_json(sliced: SliceResult, *, max_chars: int | None = None) -> str:
    """Serialize a slice window as a versioned JSON envelope."""
    payload = {
        "schema": JSON_SCHEMA,
        "meta": {
            "id": sliced.meta.id,
            "harness": sliced.meta.harness.value,
            "path": sliced.meta.path,
        },
        "start_line": sliced.start_line,
        "end_line": sliced.end_line,
        "truncated": False,
        "entries": [entry.__dict__ for entry in sliced.entries],
    }
    text = json.dumps(payload, indent=2)
    if max_chars is not None and len(text) > max_chars:
        payload["truncated"] = True
        payload["entries"] = payload["entries"][:5]
        text = json.dumps(payload, indent=2)
    return text


def _meta_dict(result: ScanResult) -> dict:
    meta = result.meta
    return {
        "id": meta.id,
        "harness": meta.harness.value,
        "path": meta.path,
        "cwd": meta.cwd,
        "branch": meta.branch,
        "postmortem_path": meta.postmortem_path,
        "total_lines": meta.total_lines,
        "malformed_lines": meta.malformed_lines,
        "compaction_count": result.compaction_count,
        "human_turn_count": result.human_turn_count,
    }


def _dossier(result: ScanResult, excerpts: int | None, drop_beats: int) -> str:
    meta = result.meta
    lines = [
        f"# Postmortem scan — {meta.id}",
        f"Harness: {meta.harness.value}",
        f"Transcript: `{meta.path}`",
        f"Worktree: `{meta.cwd}`",
        f"Branch: {meta.branch or 'unknown'}",
        f"Postmortem: `{meta.postmortem_path}`",
        f"Lines: {meta.total_lines}",
    ]
    if result.since_line:
        lines.append(f"Window: line >={result.since_line}")
    lines.append(f"Compactions: {result.compaction_count}")
    lines.append(f"Human turns: {result.human_turn_count}")
    if meta.malformed_lines:
        lines.append(f"Malformed lines: {meta.malformed_lines}")
    lines.extend(["", "## Hard Errors & Aborts"])
    lines.extend(_hard_errors(result, excerpts))
    lines.extend(["", "## Guard & Harness Friction"])
    if result.guard_events:
        lines.extend(f"- L{g.line} {g.tool_name} `{g.target}`: {_clip(g.detail, excerpts)}" for g in result.guard_events)
    else:
        lines.append("- none")
    lines.extend(["", "## Churn"])
    lines.extend(_churn_lines(result))
    lines.extend(["", "## Human Turns"])
    lines.extend(_human_lines(result, meta.id))
    lines.extend(["", "## Timeline Spine"])
    lines.extend(_timeline_lines(result, drop_beats))
    return "\n".join(lines) + "\n"


def _human_lines(result: ScanResult, session_id: str) -> list[str]:
    if not result.human_turns:
        return ["- none"]
    return [_format_human(turn, session_id) for turn in result.human_turns]


def _format_human(turn: HumanTurnSummary, session_id: str) -> str:
    tags = []
    if turn.skill_name:
        tags.append(f"[skill: {turn.skill_name}]")
    if turn.is_correction:
        tags.append("[CORRECTION]")
    hint = f" (`postmortem-scan {session_id} --slice {turn.line}:{turn.line}`)" if turn.truncated else ""
    return f"- L{turn.line} {' '.join(tags)} {turn.preview}{hint}".rstrip()


def _hard_errors(result: ScanResult, excerpts: int | None) -> list[str]:
    rows: list[str] = []
    for item in result.api_errors:
        rows.append(f"- L{item.start_line}-{item.end_line} [{item.kind} x{item.count}] {item.model}: {_clip(item.detail, excerpts)}")
    for item in result.tool_errors:
        rows.append(f"- L{item.start_line}-{item.end_line} {item.tool_name} `{item.target}` x{item.count}: {_clip(item.excerpt, excerpts)}")
    for item in result.job_failures:
        rows.append(f"- L{item.line} {item.kind} {item.state} exit={item.exit_code}: {item.detail}")
    return rows or ["- none"]


def _churn_lines(result: ScanResult) -> list[str]:
    rows: list[str] = []
    for item in result.churn.repeated_edits:
        rows.append(f"- edits `{item.path}` x{item.count} mismatch={item.mismatch_errors}")
    for item in result.churn.repeated_reads:
        flag = " (crossed compaction)" if item.crossed_compaction else ""
        rows.append(f"- reads `{item.path}` x{item.count}{flag}")
    for item in result.churn.command_loops:
        rows.append(f"- command `{item.command}` failures={item.total_failures} consecutive={item.max_consecutive}")
    for item in result.churn.rabbit_holes:
        rows.append(f"- rabbit-hole L{item.start_line}-{item.end_line} tools={item.tool_calls} errors={item.error_count}")
    return rows or ["- none"]


def _timeline_lines(result: ScanResult, drop_beats: int) -> list[str]:
    quiet = [b for b in result.timeline if b.kind == "beat" and not b.has_error]
    dropped = set(id(b) for b in quiet[:drop_beats])
    rows = []
    for beat in result.timeline:
        if id(beat) in dropped:
            continue
        rows.append(f"- L{beat.start_line}-{beat.end_line} [{beat.kind}] {beat.summary}")
    return rows or ["- none"]


def _clip(text: str, excerpts: int | None) -> str:
    if excerpts is None or len(text) <= excerpts:
        return text
    return text[:excerpts] + "…"


def _notice(result: ScanResult, what: str) -> str:
    sid = result.meta.id
    end = result.meta.total_lines
    return (
        f"\n## Truncation Notice\n"
        f"Omitted {what}. Re-read with `postmortem-scan {sid} --slice 1:{end}`.\n"
    )
