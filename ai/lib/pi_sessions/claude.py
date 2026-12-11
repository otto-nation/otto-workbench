"""Claude Code sessions, read into the same rows as pi's: transcripts, titles and live processes.

A transcript is ``<root>/projects/<cwd-slug>/<session-id>.jsonl`` (``claude_root(env)``
is ``$CLAUDE_CONFIG_DIR`` when set and non-empty, else ``~/.claude``). It carries no
brief: the id is the file name, and ``read_head(path)`` returns a ``Head`` — the cwd
and start from the first entry that names a cwd, ``first_prompt`` from the first real
user message, and ``interactive`` when ``entrypoint`` is ``cli`` or omitted (``sdk-cli``
is a headless / cron run). A person-chosen ``custom-title`` still wins as the name
(``read_titles``); Claude no longer writes ``ai-title`` on current transcripts.
``transcripts(root)`` lists them sorted; ``find_transcript(root, key)`` takes an
absolute path or a session id.

A running Claude Code records itself in ``<root>/sessions/<pid>.json`` (pid, session
id, cwd). ``running(root, now)`` reads those back into ``Live`` facts keyed by
transcript, the way ``pi_sessions.live.running`` does for pi — RSS from ``ps`` for a
pid whose command is ``claude``, idle as *now* minus the transcript's mtime — with no
herdr terminal, since Claude records none. ``close(root, session_id)`` sends SIGTERM
to that process; the transcript stays.
"""

# ceiling: custom-title is found only within the last TITLE_LIMIT bytes of a
# transcript; upgrade to a head-and-tail read if a long session loses its name there.

# doc-group: platform

from __future__ import annotations

import json
import os
import signal
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from pi_sessions.live import Live, rss_kb_if_command
from pi_sessions.session_file import Header, LINE_LIMIT, lines_from_end, parse_entry, prompt_text

COMMAND = "claude"
HEADER_LINES = 64
TITLE_LIMIT = 1024 * 1024
OLD_TITLE_LIMIT = 64 * 1024
_COMMAND_PREFIXES = ("<command-message>", "<command-name>", "<command-args>",
                     "<local-command-", "<system-reminder")


@dataclass(frozen=True)
class Titles:
    """The names a transcript carries: one a person chose, and the one Claude derived."""

    custom: str | None
    ai: str | None


@dataclass(frozen=True)
class Head:
    """The header line's identity, the first real user prompt, and whether this is interactive."""

    header: Header
    first_prompt: str
    interactive: bool


def claude_root(env: Mapping[str, str]) -> Path:
    override = env.get("CLAUDE_CONFIG_DIR", "")
    return Path(override) if override else Path.home() / ".claude"


def transcripts(root: Path) -> list[Path]:
    return sorted((root / "projects").glob("*/*.jsonl"))


def find_transcript(root: Path, key: str) -> Path | None:
    candidate = Path(key)
    if candidate.is_absolute() and candidate.is_file():
        return candidate
    if not key or "/" in key:
        return None
    found = sorted((root / "projects").glob(f"*/{key}.jsonl"))
    return found[0] if found else None


@dataclass
class _HeadAcc:
    header: Header | None = None
    entrypoint: str | None = None
    first_prompt: str = ""


def _cwd_header(path: Path, entry: dict) -> Header | None:
    cwd = entry.get("cwd")
    if isinstance(cwd, str) and cwd:
        return Header(id=path.stem, cwd=cwd, timestamp=str(entry.get("timestamp") or ""))
    return None


def _entrypoint_of(entry: dict) -> str | None:
    value = entry.get("entrypoint")
    return value if isinstance(value, str) and value else None


def _is_command_noise(raw: str) -> bool:
    stripped = raw.lstrip()
    return any(stripped.startswith(prefix) for prefix in _COMMAND_PREFIXES)


def _strip_pasted(raw: str) -> str:
    text = raw.lstrip()
    if not text.startswith("<pasted_content"):
        return text
    gt = text.find(">")
    if gt < 0:
        return text
    rest = text[gt + 1:]
    end = rest.find("</pasted_content>")
    return (rest[:end] if end >= 0 else rest).strip()


def _kept_text(chunk: object) -> str:
    if isinstance(chunk, str):
        text = chunk
    elif isinstance(chunk, dict) and chunk.get("type") == "text":
        value = chunk.get("text")
        text = value if isinstance(value, str) else ""
    else:
        return ""
    if not text or _is_command_noise(text):
        return ""
    return _strip_pasted(text)


def _claude_user_prompt(entry: dict) -> str:
    if entry.get("type") != "user" or entry.get("isMeta") is True:
        return ""
    msg = entry.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    chunks = content if isinstance(content, list) else [content]
    kept = [text for chunk in chunks if (text := _kept_text(chunk))]
    return prompt_text(" ".join(kept)) if kept else ""


def _take_head(path: Path, acc: _HeadAcc, entry: dict | None) -> None:
    if entry is None:
        return
    if acc.header is None:
        acc.header = _cwd_header(path, entry)
    if acc.entrypoint is None:
        acc.entrypoint = _entrypoint_of(entry)
    if not acc.first_prompt:
        acc.first_prompt = _claude_user_prompt(entry)


def _head_done(acc: _HeadAcc) -> bool:
    return acc.header is not None and acc.entrypoint is not None and bool(acc.first_prompt)


def _step_head(path: Path, acc: _HeadAcc, line: bytes) -> bool:
    if not line:
        return False
    _take_head(path, acc, parse_entry(line))
    return not _head_done(acc)


def _fill_head(fh, path: Path) -> _HeadAcc:
    acc = _HeadAcc()
    remaining = HEADER_LINES
    while remaining and _step_head(path, acc, fh.readline(LINE_LIMIT)):
        remaining -= 1
    return acc


def _scan_head(path: Path) -> Head | None:
    with path.open("rb") as fh:
        acc = _fill_head(fh, path)
    if acc.header is None:
        return None
    return Head(header=acc.header, first_prompt=acc.first_prompt, interactive=acc.entrypoint != "sdk-cli")


def read_head(path: Path) -> Head | None:
    """The cwd, first real user prompt, and whether the transcript is interactive."""
    try:
        return _scan_head(path)
    except OSError:
        return None


def read_header(path: Path) -> Header | None:
    """The id from the file name; the cwd and start from the first entry that names a cwd."""
    head = read_head(path)
    return head.header if head else None


def _title(entry: dict, key: str) -> str | None:
    value = entry.get(key)
    return value if isinstance(value, str) and value else None


def _scan_titles(path: Path, limit: int) -> Titles:
    custom: str | None = None
    ai: str | None = None
    for line in lines_from_end(path, limit):
        entry = parse_entry(line)
        kind = entry.get("type") if entry else None
        if kind == "custom-title" and custom is None:
            custom = _title(entry, "customTitle")
        elif kind == "ai-title" and ai is None:
            ai = _title(entry, "aiTitle")
        if custom is not None and ai is not None:
            break
    return Titles(custom=custom, ai=ai)


def read_titles(path: Path, *, limit: int = TITLE_LIMIT) -> Titles:
    """The latest custom and AI titles within the last *limit* bytes of *path*."""
    try:
        return _scan_titles(path, limit)
    except OSError:
        return Titles(custom=None, ai=None)


def _record(path: Path) -> tuple[int, str] | None:
    try:
        data = json.loads(path.read_text())
        return int(data["pid"]), str(data["sessionId"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _records(root: Path) -> list[tuple[int, str]]:
    found = [_record(p) for p in sorted((root / "sessions").glob("*.json"))]
    return [r for r in found if r is not None]


def running(root: Path, now: float, *, run: Callable = subprocess.run) -> dict[str, Live]:
    """Every live Claude Code here that has a transcript, keyed by transcript file."""
    out: dict[str, Live] = {}
    for pid, session_id in _records(root):
        path = find_transcript(root, session_id)
        kb = rss_kb_if_command(pid, COMMAND, run)
        if path is None or kb is None:
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        out[str(path)] = Live(pid=pid, rss_mb=kb // 1024, idle_s=max(0, int(now - mtime)), terminal="")
    return out


def close(root: Path, session_id: str, *, run: Callable = subprocess.run, kill: Callable | None = None) -> bool:
    for pid, sid in _records(root):
        if sid != session_id or rss_kb_if_command(pid, COMMAND, run) is None:
            continue
        try:
            (kill or os.kill)(pid, signal.SIGTERM)
        except OSError:
            return False
        return True
    return False
