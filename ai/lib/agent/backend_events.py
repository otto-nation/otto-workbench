"""Normalized event parsing for AI backend JSONL streams.

Provides a common StreamEvent and parsers for both Claude Code's
stream-json format and Pi's --mode json format, so stream_progress()
works identically regardless of backend.
"""

# doc-group: backend

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # Only under the type checker: agent.usage imports nothing from here, but
    # keeping the runtime import inside pi_prompt_result keeps this module free
    # of a module-level dependency the streaming parsers do not need.
    import agent.usage


# The key `ai/pi/extensions-cli/review-guard.ts` sets on a tool call it refused,
# and the heading a clean exit's refusals are filed under in the session log.
GUARD_REFUSAL_KEY = "blocked"
GUARD_REFUSALS_HEADER = "--- guard refusals ---"


def _log_stderr(proc: subprocess.Popen, session_log: str) -> str:
    """Append what a finished agent's stderr says that its session log must keep; return it all.

    The return is the stderr read, "" when none was (no pipe, no log to append
    to, or nothing written): an attempt's error when it exited non-zero with
    no better account.

    On a non-zero exit, all of it, as before. On a clean exit, only the lines a
    guard wrote for a tool call it refused: a gate that exits 0 having been
    refused every test run reports "unavailable", and these lines are the only
    record of why. The rest of a clean exit's stderr is the guard's per-call
    log, which is noise in a session log.

    Only safe once the child has exited — reading a live child's stderr blocks
    until it closes the pipe — which is how both backends call it.
    """
    if proc.stderr is None or not session_log:
        return ""
    stderr_output = proc.stderr.read()
    if not stderr_output:
        return ""
    if proc.returncode != 0:
        _append(session_log, f"\n--- stderr (exit {proc.returncode}) ---\n{stderr_output}\n")
        return stderr_output
    refused = [line for line in stderr_output.splitlines() if _refusal(line)]
    if refused:
        _append(session_log, f"\n{GUARD_REFUSALS_HEADER}\n" + "\n".join(refused) + "\n")
    return stderr_output


def _append(session_log: str, text: str) -> None:
    with open(session_log, "a") as f:
        f.write(text)


def _refusal(line: str) -> str:
    """The reason a guard line gives for refusing a tool call, or "" for any other line."""
    try:
        record = json.loads(line)
    except ValueError:
        return ""
    reason = record.get(GUARD_REFUSAL_KEY) if isinstance(record, dict) else None
    return reason if isinstance(reason, str) else ""


# What pi returns as an untimed error result without running a tool, besides a
# guard's block. Each carries fixed text and none is a refusal: an abort and an
# unknown tool (`pi-agent-core` `agent-loop.js`, `prepareToolCall`), arguments
# failing schema validation (`pi-ai` `utils/validation.js`,
# `Validation failed for tool "<name>":`), and every call in a response cut off
# by the output token limit (`agent-loop.js`, `failToolCallsFromTruncatedMessage`).
_PI_ABORTED = "Operation aborted"
_PI_UNKNOWN_TOOL = re.compile(r"^Tool \S+ not found$")
_PI_INVALID_ARGS = 'Validation failed for tool "'
_PI_MALFORMED_ARGS = 'Invalid arguments for tool "'
_PI_TRUNCATED = re.compile(
    r'^Tool call ".*?" was not executed: the response hit the output token limit')


def _tool_end(line: str) -> dict | None:
    """The pi `tool_execution_end` event *line* holds, or None for any other line."""
    try:
        event = json.loads(line)
    except ValueError:
        return None
    if not isinstance(event, dict) or event.get("type") != "tool_execution_end":
        return None
    return event


def _refused_call(event: dict) -> str:
    """The reason a pi `tool_execution_end` *event* gives for a call that never ran, or "".

    Pi returns a call a `tool_call` handler blocked as an immediate error
    result: `isError` set, the handler's reason as the result text, and no
    `durationMs`, which only an executed call carries. Every guard's refusal
    has this shape, including the global ones that write nothing to stderr.
    Pi's own untimed errors are excluded by their fixed text.
    """
    # ceiling: an exception thrown by a tool's `prepareArguments`, or by a
    # `tool_call` handler itself, comes back the same way with whatever text it
    # threw, so one reads as a refusal here. Upgrade trigger: once pi's event
    # names the blocking extension, or a verdict is seen citing such an
    # exception as a refusal, key on that instead.
    if event.get("isError") is not True or "durationMs" in event:
        return ""
    text = _result_text(event)
    if text == _PI_ABORTED or _PI_UNKNOWN_TOOL.match(text):
        return ""
    if (text.startswith(_PI_INVALID_ARGS) or text.startswith(_PI_MALFORMED_ARGS)
            or _PI_TRUNCATED.match(text)):
        return ""
    return text


def _result_text(event: dict) -> str:
    """The concatenated text of a pi tool-result payload, or ""."""
    result = event.get("result")
    content = result.get("content") if isinstance(result, dict) else None
    return " ".join(
        c.get("text", "") for c in content or () if isinstance(c, dict)
    ).strip()


def guard_refusals(session_log: str | Path) -> tuple[str, ...]:
    """Every refusal reason the session log at *session_log* records, in order.

    Pi's `tool_execution_end` events when the log proves this pi times its
    calls — at least one event carries `durationMs` — since only then does a
    missing `durationMs` mean the call never ran. They record every guard's
    block, one per refused call. Any other log (a backend that streams no
    events, or a pi that times nothing) falls back to the blocks `_log_stderr`
    writes, the clean exit's refusal block or a failed exit's whole stderr,
    which carry review-guard's own JSON lines. Never both: review-guard's block
    appears in each, and counting it twice would double the number a verdict
    reports.
    """
    # ceiling: a session whose every tool call was refused has no timed event,
    # so it falls back to stderr and a global guard's refusals there go
    # uncounted. Upgrade trigger: once a gate verdict is seen reading "not
    # verified" with no refusal named after a session that ran no tool, read
    # pi's version from the log instead of inferring it from `durationMs`.
    path = Path(session_log)
    if not path.is_file():
        return ()
    lines = path.read_text(errors="replace").splitlines()
    events = [event for event in map(_tool_end, lines) if event is not None]
    if any("durationMs" in event for event in events):
        return tuple(reason for reason in map(_refused_call, events) if reason)
    return tuple(reason for reason in map(_refusal, lines) if reason)


def failed_calls(session_log: str | Path) -> tuple[str, ...]:
    """Untimed argument-errors in *session_log*: schema validation or malformed JSON.

    These are not guard refusals — pi never ran the tool — so `guard_refusals`
    excludes them. A gate that could not write its checklist still needs to
    see them, because a malformed `edit` of that file is the same failure as a
    guard blocking the write.
    """
    path = Path(session_log)
    if not path.is_file():
        return ()
    found: list[str] = []
    for event in map(_tool_end, path.read_text(errors="replace").splitlines()):
        if event is None or event.get("isError") is not True or "durationMs" in event:
            continue
        text = _result_text(event)
        if text.startswith(_PI_INVALID_ARGS) or text.startswith(_PI_MALFORMED_ARGS):
            found.append(text)
    return tuple(found)


@dataclass
class StreamEvent:
    """A normalized tool-use progress event."""
    tool_label: str


# ── Write-tool recognition ───────────────────────────────────────────────────
#
# Owned here rather than in each backend: an agent that never calls one of
# these produced nothing, and both the Pi steer and the post-hoc diagnosis in
# agent.session need to ask the same question.

WRITE_TOOL_NAMES = frozenset({"edit", "multiedit", "notebookedit", "write"})

# ── Pi RPC event-type recognition ────────────────────────────────────────────
#
# The event types that only Pi's --mode json stream emits, no two of which
# Claude's stream-json format has an equivalent for. agent.session's
# `_is_pi_log` keys on this set to tell a Pi RPC log from a Claude one; keep
# it here rather than re-enumerating it, since a type added to the RPC
# protocol only needs to widen this set once.

PI_RPC_EVENT_TYPES = frozenset({"tool_execution_start", "turn_end", "agent_end"})

# What Pi puts in a message's `stopReason` when the turn did not end on the
# model's own terms. `error` is a failed API call — a transport fault, an auth
# refusal — and `aborted` is a turn cancelled from outside.
#
# Only `error` is read as a failure worth reclassifying: an abort is the
# harness stopping a run it meant to stop, most often the turn cap, which the
# `result` record already reports as `max_turns`.
_PI_ERROR_STOP_REASON = "error"

# What a failed turn reports when Pi recorded no message for it. Still an
# error: an empty string here would read as a run that ended cleanly.
_PI_ERROR_WITHOUT_MESSAGE = "pi reported a provider error with no message"


def is_write_tool(name: str) -> bool:
    """Whether a tool can put content into a file.

    Compared lowercased — Claude reports `Edit`, Pi reports `edit`.
    """
    return name.lower() in WRITE_TOOL_NAMES


def pi_run_error(records: list[dict]) -> str:
    """The error text Pi recorded against a run's last turn, or "".

    Pi reports a failed API call on the `agent_end` envelope and *not* on the
    `result` record, which keeps saying `subtype=success, is_error=False`. A
    reader that trusts `result` alone therefore sees a clean run wherever the
    transport failed, and the run is reported as an agent that declined to
    write rather than as a network fault — with the retry skipped, because the
    kinds those two map to differ on whether a second attempt is worth making.
    That cost a self-review three runs and about four dollars before anyone
    read the log.

    The last message of the last `agent_end` is the one that ended the run.
    Earlier turns can carry their own recovered errors, and a run that failed
    at turn three and then finished is not a failed run.

    The same question is asked live, not only after the fact: the RPC loop
    asks it of each final `agent_end`, and `pi_prompt_result` of a prompt's
    whole stream, where Pi exits 0 on a provider error it could not retry
    past. A failed turn with no message still answers non-empty, so a caller
    testing the result for truth cannot read it as a clean ending.
    """
    ends = [r for r in records if r.get("type") == "agent_end"]
    if not ends:
        return ""
    messages = ends[-1].get("messages") or []
    if not messages:
        return ""
    last = messages[-1]
    if last.get("stopReason") != _PI_ERROR_STOP_REASON:
        return ""
    return str(last.get("errorMessage") or _PI_ERROR_WITHOUT_MESSAGE)


def claude_run_error(records: Iterable[dict]) -> str:
    """Why a Claude Code run that failed ended, from its stream or envelope, or "".

    The last ``result`` record that says ``is_error`` carries the account: the
    HTTP status in ``api_error_status`` (a model the account cannot reach is
    ``404``, quota is ``429``) and the CLI's text in ``result``. A run that
    recorded no such result falls back to the last ``api_retry`` event, whose
    ``error_status`` is the CLI's own view of what it kept retrying.

    Read from one attempt's records, never a log that merges earlier attempts:
    an earlier attempt's 429 would otherwise explain a later failure.
    """
    records = list(records)
    for record in reversed(records):
        if record.get("type") == "result" and record.get("is_error"):
            status = record.get("api_error_status")
            text = record.get("result")
            return " ".join(str(part) for part in (status, text) if part)
    # A retry followed by a (non-error) result was recovered from: only retries
    # after the last result can explain the run's ending.
    last_result = max((i for i, r in enumerate(records) if r.get("type") == "result"), default=-1)
    retries = [
        r for r in records[last_result + 1:]
        if r.get("type") == "system" and r.get("subtype") == "api_retry"
    ]
    if not retries:
        return ""
    last = retries[-1]
    return f"API error {last.get('error_status')} {last.get('error') or ''}".strip()


def read_claude_records(session_log: str) -> list[dict]:
    """The JSON object each line of *session_log* holds, skipping any line that is not one."""
    records = []
    try:
        lines = Path(session_log).read_text().splitlines()
    except OSError:
        return records
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


# ── Claude Code parser ────────────────────────────────────────────────────────


def _claude_tool_label(block: dict) -> str:
    if block.get("type") != "tool_use":
        return ""
    inp = block.get("input", {})
    name = block.get("name", "")
    if inp.get("description"):
        return inp["description"]
    if name == "Read":
        return "Read " + (inp.get("file_path", "").split("/")[-1] or "")
    if name == "Grep":
        return "Grep " + inp.get("pattern", "")
    if name == "Glob":
        return "Glob " + inp.get("pattern", "")
    if name == "Write":
        return "Write " + (inp.get("file_path", "").split("/")[-1] or "")
    return name


def claude_display_text(raw_line: str) -> str:
    """Render a Claude stream-json line as the text a human should see.

    Assistant prose is returned verbatim, tool use as its progress label. Used by
    invoke_fix, which echoed raw stdout before it asked for structured output.
    """
    try:
        data = json.loads(raw_line)
    except (json.JSONDecodeError, ValueError):
        return ""
    if data.get("type") != "assistant":
        return ""
    parts = []
    for block in data.get("message", {}).get("content", []):
        if block.get("type") == "text" and block.get("text"):
            parts.append(block["text"])
            continue
        label = _claude_tool_label(block)
        if label:
            parts.append(f"▸ {label}")
    return "\n".join(parts)


def parse_claude_event(raw_line: str) -> StreamEvent | None:
    """Parse a Claude stream-json line into a StreamEvent, or None."""
    try:
        data = json.loads(raw_line)
    except (json.JSONDecodeError, ValueError):
        return None
    if data.get("type") != "assistant":
        return None
    for block in data.get("message", {}).get("content", []):
        label = _claude_tool_label(block)
        if label:
            return StreamEvent(tool_label=label)
    return None


# ── Pi parser ─────────────────────────────────────────────────────────────────


def _pi_tool_label(data: dict) -> str:
    """Extract a tool label from a Pi tool_execution_start event.

    The argument bag is ``args`` and a path in it is ``path`` — Pi's own shape,
    per `tool_execution_start` in its docs/json.md and the capture in
    tests/fixtures/pi_prompt_session.jsonl. ``arguments``/``input`` and
    ``file_path`` are Claude's spelling; reading those against a real Pi event
    finds nothing and every label degrades to the bare tool name. Both spellings
    are accepted so a fixture written either way still labels.
    """
    tool_name = data.get("toolName", "") or data.get("name", "")
    args = next(
        (bag for key in ("args", "arguments", "input")
         if isinstance(bag := data.get(key), dict)),
        {},
    )
    if not tool_name:
        return ""
    if args.get("description"):
        return args["description"]
    path = args.get("path") or args.get("file_path", "")
    name_lower = tool_name.lower()
    if name_lower == "read":
        return "Read " + (path.split("/")[-1] or "")
    if name_lower == "grep":
        return "Grep " + args.get("pattern", "")
    if name_lower in ("find", "glob", "ls"):
        return tool_name.capitalize() + " " + args.get("pattern", path)
    if name_lower in ("write", "edit"):
        return tool_name.capitalize() + " " + (path.split("/")[-1] or "")
    if name_lower == "bash":
        cmd = args.get("command", "")
        return "Bash " + (cmd[:40] + "..." if len(cmd) > 40 else cmd) if cmd else "Bash"
    return tool_name


def _parse_message_update_tool(data: dict) -> StreamEvent | None:
    """Extract a tool event from a Pi message_update with toolCall blocks."""
    content = data.get("content", [])
    if not isinstance(content, list):
        return None
    for block in content:
        if block.get("type") != "toolCall":
            continue
        name = block.get("name", "")
        if not name:
            continue
        label = _pi_tool_label({"toolName": name, "arguments": block.get("arguments", {})})
        if label:
            return StreamEvent(tool_label=label)
    return None


def parse_pi_event(data: dict) -> StreamEvent | None:
    """Extract a StreamEvent from a parsed Pi event, or None.

    The Pi consumers all take an already-parsed event: the stream loop parses
    each line once and hands the same dict to every one of them.
    """
    event_type = data.get("type", "")
    if event_type == "tool_execution_start":
        label = _pi_tool_label(data)
        return StreamEvent(tool_label=label) if label else None
    if event_type == "message_update":
        return _parse_message_update_tool(data)
    return None


def _write_paths(data: dict) -> list[str] | None:
    """The paths a write event targets, or None when it is not a write.

    An empty list is a write whose path the event did not carry, which is still
    a write — the caller decides what an unknown target means.
    """
    event_type = data.get("type", "")
    if event_type == "tool_execution_start":
        if not is_write_tool(data.get("toolName", "") or data.get("name", "")):
            return None
        # `args` only, unlike `pi_tool_signature`/`_pi_tool_label`: a real
        # `tool_execution_start` from Pi never spells it `input`/`arguments`,
        # those fallbacks exist there purely so a fixture written either way
        # still labels.
        path = (data.get("args") or {}).get("path")
        return [path] if isinstance(path, str) and path else []
    if event_type != "message_update":
        return None
    content = data.get("content", [])
    if not isinstance(content, list):
        return None
    paths: list[str] = []
    found = False
    for block in content:
        if block.get("type") != "toolCall" or not is_write_tool(block.get("name", "")):
            continue
        found = True
        path = (block.get("input") or block.get("args") or {}).get("path")
        if isinstance(path, str) and path:
            paths.append(path)
    return paths if found else None


def pi_write_tool_used(data: dict) -> bool:
    """Whether a parsed Pi event shows a file-writing tool being invoked."""
    return _write_paths(data) is not None


def pi_wrote_output(data: dict, output_path: str) -> bool:
    """Whether `data` is a write to `output_path` specifically.

    Separate from `pi_write_tool_used` rather than a second parameter on it:
    that one answers "did a write happen", which `session.py` asks of a whole
    log, and the single-parameter shape is the contract every stream consumer
    shares so one `json.loads` feeds them all.

    An agent that probes by writing a scratch script under /tmp has not
    produced its deliverable, and treating that as progress switched off both
    the repeat-call steer and the urgent half of the budget warning for the
    rest of the run.

    An empty `output_path` is a caller with no single deliverable, where any
    write counts. A write whose event carried no path also counts: the
    alternative is ignoring a real write because the backend spelled the
    event differently.
    """
    paths = _write_paths(data)
    if paths is None:
        return False
    if not output_path or not paths:
        return True
    target = Path(output_path).resolve()
    return any(Path(p).resolve() == target for p in paths)


def pi_tool_signature(data: dict) -> str | None:
    """A stable "which call was this" key for a parsed Pi tool event.

    The tool name and its primary argument, so repeating the *same* read is
    distinguishable from reading the next file. Returns None for an event that
    is not a tool invocation, and for one carrying no argument to key on — a
    signature of the bare tool name would read every `ls` as a repeat.

    Only `tool_execution_start` is read, not the `message_update` blocks
    `pi_write_tool_used` also accepts: one execution is one event here, where
    the streaming updates repeat the same call many times over and would count
    a single read as a loop.
    """
    if data.get("type") != "tool_execution_start":
        return None
    name = data.get("toolName", "") or data.get("name", "")
    if not name:
        return None
    args = data.get("args") or data.get("input") or {}
    if not isinstance(args, dict):
        return None
    for key in ("path", "command", "pattern", "symbol", "url"):
        value = args.get(key)
        if isinstance(value, str) and value:
            return f"{name}:{key}={value}"
    return None


def parse_pi_cost(data: dict) -> float | None:
    """Extract per-message cost from a parsed Pi message_end event.

    Returns the message's total cost in USD, or None if not a message_end.
    """
    if data.get("type") != "message_end":
        return None
    cost_obj = data.get("message", {}).get("usage", {}).get("cost", {})
    total = cost_obj.get("total")
    if isinstance(total, (int, float)):
        return float(total)
    return None


def _pi_assistant_text(message: dict) -> str:
    """The text blocks of one assistant message, joined."""
    if message.get("role") != "assistant":
        return ""
    blocks = message.get("content", [])
    if not isinstance(blocks, list):
        return ""
    return "".join(
        b.get("text", "") for b in blocks
        if isinstance(b, dict) and b.get("type") == "text"
    )


def _pi_final_assistant_text(events: list[dict]) -> str:
    """The last assistant reply in a Pi event stream.

    Read from `agent_end.messages`, which is the finished transcript. A
    tool-using prompt has several assistant turns and only the last is the
    answer; accumulating `text_delta` would collect the intermediate ones too.
    """
    replies = [
        _pi_assistant_text(message)
        for event in events if event.get("type") == "agent_end"
        for message in event.get("messages", [])
    ]
    return next((reply for reply in reversed(replies) if reply), "")


@dataclass(frozen=True)
class PiPromptResult:
    """What one `pi -p --mode json` run answered.

    ``error`` is the provider error the run ended on, None when it ended with a
    reply. ``text`` is the reply, empty on an error; ``usage`` is measured
    either way, because a failed call still belongs in the ledger beside its
    non-zero exit.
    """

    text: str
    usage: agent.usage.SessionUsage | None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


def _fold_pi_tokens(usage: dict, totals: dict[str, int]) -> None:
    """Add one message's token counts into `totals`, in place.

    Pi spells them camelCase — input/output/cacheRead/cacheWrite — against
    Claude's snake_case, which is why the ledger's own folder cannot be reused.
    """
    for key in totals:
        value = usage.get(key)
        if isinstance(value, (int, float)):
            totals[key] += int(value)


def pi_prompt_result(stdout: str) -> PiPromptResult:
    """The reply text, the usage and any provider error from one `pi -p --mode json` run.

    Print mode without `--mode json` emits the assistant's prose and nothing
    else, so a prompt call measured that way reaches the ledger as no row at
    all — not a zero row, no row. The JSON stream carries the same prose plus
    the usage, which is why the prompt command asks for it.

    **Text comes from `agent_end`, not from the deltas.** Its `messages` array
    is the finished transcript, so the last assistant message is the reply;
    accumulating `text_delta` would also collect the intermediate turns a
    tool-using prompt produces, and `message_update` carries a *cumulative*
    usage snapshot that double-counts if summed.

    **Cost is the sum of every `message_end`, not the last one.** One prompt
    that calls a tool has two assistant messages with two separate costs —
    tests/fixtures/pi_prompt_session.jsonl is exactly that shape, so a
    last-one-wins reading loses a turn's spend.

    **A provider error is an error, not an empty reply.** The run's ending is
    the last `agent_end` — see `pi_run_error` — and when it ended on an error
    the result carries that error's text.

    Stdout that is not the JSON stream comes back as its own text with no
    usage: a Pi output-format change should cost the measurement, not the call.
    This mirrors the Claude backend's raw-stdout fallback.
    """
    import agent.usage

    events = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue

    if not events:
        return PiPromptResult(stdout, None)

    text = _pi_final_assistant_text(events)
    error = pi_run_error(events) or None

    totals = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}
    cost = 0.0
    cost_by_model: dict[str, float] = {}
    measured = False
    for event in events:
        message_cost = parse_pi_cost(event)
        if message_cost is None:
            continue
        measured = True
        cost += message_cost
        message = event.get("message", {})
        _fold_pi_tokens(message.get("usage", {}), totals)
        model = message.get("model")
        if model:
            cost_by_model[model] = cost_by_model.get(model, 0.0) + message_cost

    if not measured:
        # Parseable JSON that carries no message_end is a stream shape this does
        # not understand. Report the text and no usage rather than a zero row,
        # which would read as a call that genuinely cost nothing.
        return PiPromptResult(text or ("" if error else stdout), None, error)

    usage = agent.usage.SessionUsage(
        cost=cost,
        input_tokens=totals["input"],
        output_tokens=totals["output"],
        cache_read_tokens=totals["cacheRead"],
        cache_write_tokens=totals["cacheWrite"],
        cost_by_model=cost_by_model,
    )
    return PiPromptResult("" if error else text, usage, error)


# ── Result record generation ─────────────────────────────────────────────────


def _write_result_record(
    session_log: str,
    stop_reason: str,
    turn_count: int,
    cost: float,
    duration_ms: int,
    stats: dict,
    model: str | None = None,
    *,
    error: str | None = None,
):
    """Write a Claude-compatible result record to the session log.

    Maps Pi's get_session_stats fields to Claude's result record format
    so _parse_session_cost() and parse_session_usage() work without changes.

    ``stats`` is the ``data`` of a get_session_stats response, which is what
    _get_stats_after_agent_end returns — not the response envelope.

    ``error`` is what ended the run — an RPC refusal or a provider error —
    and is what makes the record an error record:
    `agent.session._diagnose_result_type` reads ``is_error`` first and the text
    second, so without both an auth failure reads as a clean run that happened
    to write nothing.
    """
    tokens = stats.get("tokens", {})
    total_cost = stats.get("cost", cost)

    record = {
        "type": "result",
        "subtype": "success" if stop_reason == "completed" else stop_reason,
        # Derived from the error text rather than from stop_reason: max_turns
        # and max_budget are classified from the subtype and must keep a false
        # flag, or every turn-exhausted run reads as a crash.
        "is_error": error is not None,
        "total_cost_usd": total_cost,
        "num_turns": turn_count,
        "duration_ms": duration_ms,
        "usage": {
            "input_tokens": tokens.get("input", 0),
            "output_tokens": tokens.get("output", 0),
            "cache_read_input_tokens": tokens.get("cacheRead", 0),
            "cache_creation_input_tokens": tokens.get("cacheWrite", 0),
        },
    }

    # Claude's result record carries per-model costs and the ledger reads them
    # into cost_by_model; without this every Pi row is blank under
    # `otto-log stats --by model`. Pi reports one model per session here, so the
    # whole cost belongs to it.
    if model:
        record["modelUsage"] = {
            model: {
                "costUSD": total_cost,
                "inputTokens": tokens.get("input", 0),
                "outputTokens": tokens.get("output", 0),
                "cacheReadInputTokens": tokens.get("cacheRead", 0),
                "cacheCreationInputTokens": tokens.get("cacheWrite", 0),
            }
        }
    if error is not None:
        record["error"] = error
    with open(session_log, "a") as f:
        f.write(json.dumps(record) + "\n")
