"""One round of thread triage: ask the model, then refuse what it cannot back.

The pass that decides what each review thread is — a suggestion, a question, an
approval — and, for a suggestion, whether the code already does what it asks.
Two of those verdicts are posted back to the reviewer as a claim about their
code, so this module's second half exists to stop an unsupported one going out:
:func:`downgrade_unsupported_verdicts` demotes any `already_addressed` or
`invalid` whose cited line is not in the tree, because a claim with a link to
nothing is worse than no claim. :func:`downgrade_unpublished_verdicts` demotes
the same two when any path in the worktree is not on the remote, because a
claim the reviewer cannot open is the same failure with a 404 instead of a
missing line.

The prompt is `pr.triage_prompt`; the code and history it reads are
`pr.thread_context`. What is here is the round — invoke, parse, assign ids,
verify, record.
"""

# doc-group: publishing

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path

import agent.invoke
import agent.retry
import core.log
import core.proc
from core.phases import Phase
from core.trail import Trail
import pr.domains
import pr.permalinks
import pr.published_tree
import pr.settlement
import pr.state
import pr.thread_context
import pr.triage_prompt
from pr.comments_state import ThreadState
from pr.fix import decision_stamp
from pr.thread_models import (
    CommentItem, CommentSourceKind, Complexity, Downgrade, PRReport, TriageResult,
    TriageStats, Verification, triage_result_from_dict,
)

_DOWNGRADE_REASON = (
    "downgraded from {verdict}: triage cited no line in this repo to back the claim"
)
UNPUBLISHED_DOWNGRADE_REASON = (
    "read against code that is not on the remote — push first, then re-run"
)


# A model asked for JSON returns it fenced, prefaced, or bare depending on the
# backend and the day. Kept here rather than in `agent` because triage is the
# only caller: a second one is the moment to lift it, not before.
_FENCE_RE = re.compile(r"```(?:json)?\s*\n(.*?)\n```", re.DOTALL)


def extract_json(text: str) -> str:
    """Strip markdown code fences or preamble from AI output before JSON parsing."""
    m = _FENCE_RE.search(text)
    if m:
        return m.group(1).strip()
    stripped = text.strip()
    start = stripped.find("{")
    if start > 0:
        end = stripped.rfind("}")
        if end > start:
            return stripped[start:end + 1]
    return stripped


_MISSING_ITEMS_HINT = (
    "IMPORTANT: A previous attempt returned JSON with no \"comment_items\" "
    "list, but this prompt includes top-level PR comments. Every reply must "
    "carry \"comment_items\" — an empty list when no comment has an "
    "actionable point — beside \"threads\". Emit the JSON object alone.\n\n"
)
_WRONG_SHAPE_HINT = (
    "IMPORTANT: A previous attempt returned JSON without a \"threads\" list. "
    "Every reply must carry \"threads\" — an empty list when no thread has an "
    "actionable point. Emit the JSON object alone.\n\n"
)


@dataclass(frozen=True)
class TriageReplyProblem:
    """Why a triage reply cannot be consumed, and what to tell the retry."""

    kind: str
    log_summary: str
    retry_hint: str


@dataclass(frozen=True)
class _CommentHandle:
    source_id: str
    source_type: str


@dataclass(frozen=True)
class _PromptHandles:
    threads: list
    comments: list[dict]
    thread_by_handle: dict[str, str]
    comment_by_handle: dict[str, _CommentHandle]


def _parsed_object(text: str) -> dict | None:
    """The reply's JSON object, or None when there is none to read."""
    try:
        parsed = json.loads(extract_json(text))
    except (json.JSONDecodeError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def parses_as_json(text: str, *, require_comment_items: bool = False) -> bool:
    """Whether triage output can be consumed. Drives the retry-once guard.

    Shape, not just syntax. `extract_json` slices from the first brace to the
    last, so any JSON object anywhere in the reply satisfies a bare
    `json.loads` — including one the model emitted for something else
    entirely. An agent that narrated a tool call it wanted to make returned

        {"cmd": "cat -n lib/registries.sh", "description": "..."}

    which parsed, so the retry never fired; `triage_result_from_dict` then read
    a missing `threads` key as the empty list and triage reported nothing to
    do on a PR full of unaddressed feedback. A clean "0 threads" is the worst
    possible failure here, because it is indistinguishable from success.

    Requiring one of the contract's own keys costs nothing on a real reply —
    the schema always carries `threads` — and turns that silent empty result
    back into a retry and then a loud parse failure.

    ``require_comment_items`` is set when the prompt carried top-level
    comments. A reply with `threads` and no `comment_items` list then has not
    decomposed them, and accepting it would record those comments as read with
    nothing taken from them — the same silent loss one key over. An empty list
    is an answer (no actionable point); an absent key is not.
    """
    return validate_triage_reply(
        text, require_comment_items=require_comment_items) is None


def _bad_ids_problem(
    offending: list[str], expected: list[str], omitted: list[str],
    *, what: str,
) -> TriageReplyProblem:
    shown_off = ", ".join(offending) if offending else "(empty or non-object id)"
    shown_exp = ", ".join(expected) if expected else "(none)"
    hint = (
        "IMPORTANT: A previous attempt returned JSON with "
        f"{what} values that were not in the prompt, or duplicated a thread id. "
        f"Offending ids: {shown_off}. "
        f"Use only these {what} values from the input: {shown_exp}."
    )
    if omitted:
        hint += f" Omitted expected ids: {', '.join(omitted)}."
    hint += " Emit the JSON object alone.\n\n"
    return TriageReplyProblem(
        "bad_ids", f"JSON with unknown or duplicate ids ({shown_off})", hint,
    )


def _id_of(entry: object, key: str) -> str | None:
    """The id field as a string, or None when the entry is not an object."""
    if not isinstance(entry, dict):
        return None
    value = entry.get(key)
    if isinstance(value, bool) or value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, int):
        return str(value)
    return ""


def _check_thread_ids(
    parsed: dict, expected: frozenset[str],
) -> TriageReplyProblem | None:
    raw = parsed.get("threads")
    if raw is None:
        entries: list = []
    elif isinstance(raw, list):
        entries = raw
    else:
        return _bad_ids_problem(
            ["threads (not a list)"], sorted(expected), sorted(expected),
            what='thread "id"',
        )
    seen: list[str] = []
    offending: list[str] = []
    for entry in entries:
        tid = _id_of(entry, "id")
        if tid is None:
            offending.append("(non-object)")
            continue
        if not tid:
            offending.append("(empty id)")
            continue
        if (tid in seen or tid not in expected) and tid not in offending:
            offending.append(tid)
        seen.append(tid)
    if not offending:
        return None
    return _bad_ids_problem(
        offending, sorted(expected), sorted(expected - set(seen)),
        what='thread "id"',
    )


def _check_comment_ids(
    parsed: dict, expected: frozenset[str],
) -> TriageReplyProblem | None:
    raw = parsed.get("comment_items")
    if not isinstance(raw, list):
        return None
    offending: list[str] = []
    for entry in raw:
        source_id = _id_of(entry, "source_id")
        if source_id is None:
            offending.append("(non-object)")
            continue
        if not source_id or source_id not in expected:
            offending.append(source_id or "(empty source_id)")
    if not offending:
        return None
    return _bad_ids_problem(
        offending, sorted(expected), [], what='comment_items "source_id"',
    )


def validate_triage_reply(
    text: str,
    *,
    require_comment_items: bool = False,
    expected_thread_ids: frozenset[str] | None = None,
    expected_comment_ids: frozenset[str] | None = None,
) -> TriageReplyProblem | None:
    """Why *text* cannot be consumed as a triage reply, or None if it can.

    Shape first (the same contract as :func:`parses_as_json`), then membership
    of every thread id and comment ``source_id`` against the handles that were
    put in the prompt. An omitted expected id is not a failure; an unknown,
    empty, non-object, or duplicate thread id is.
    """
    parsed = _parsed_object(text)
    if parsed is None:
        return TriageReplyProblem(
            "non_json", "non-JSON output", agent.retry.JSON_RESPONSE_HINT)
    if require_comment_items:
        if not isinstance(parsed.get("comment_items"), list):
            return TriageReplyProblem(
                "missing_comment_items",
                "JSON without comment_items",
                _MISSING_ITEMS_HINT,
            )
    elif not any(isinstance(parsed.get(key), list)
                 for key in ("threads", "comment_items")):
        return TriageReplyProblem(
            "wrong_shape",
            "JSON without threads or comment_items",
            _WRONG_SHAPE_HINT,
        )
    if expected_thread_ids is not None:
        problem = _check_thread_ids(parsed, expected_thread_ids)
        if problem is not None:
            return problem
    if expected_comment_ids is not None:
        problem = _check_comment_ids(parsed, expected_comment_ids)
        if problem is not None:
            return problem
    return None


def _prompt_handles(
    non_resolved: list, unseen_comments: list[dict],
) -> _PromptHandles:
    """Short T1/C1 aliases for the prompt, mapped back after parse."""
    thread_by_handle: dict[str, str] = {}
    handled_threads = []
    for index, thread in enumerate(non_resolved, 1):
        handle = f"T{index}"
        thread_by_handle[handle] = thread.id
        handled_threads.append(replace(thread, id=handle))
    comment_by_handle: dict[str, _CommentHandle] = {}
    handled_comments = []
    for index, comment in enumerate(unseen_comments, 1):
        handle = f"C{index}"
        comment_by_handle[handle] = _CommentHandle(
            str(comment["id"]), str(comment["source_type"]),
        )
        handled_comments.append({**comment, "id": handle})
    return _PromptHandles(
        handled_threads, handled_comments, thread_by_handle, comment_by_handle,
    )


def _apply_handles(triage_result: TriageResult, handles: _PromptHandles) -> None:
    """Replace prompt handles with the real GitHub ids they stand for."""
    kept_threads = []
    for entry in triage_result.threads:
        if not entry.id:
            continue
        entry.id = handles.thread_by_handle[entry.id]
        kept_threads.append(entry)
    triage_result.threads[:] = kept_threads
    kept_items = []
    for item in triage_result.comment_items:
        if not item.source_id:
            continue
        source = handles.comment_by_handle[item.source_id]
        item.source_id = source.source_id
        item.source_type = CommentSourceKind(source.source_type)
        kept_items.append(item)
    triage_result.comment_items[:] = kept_items


def collect_unseen_comments(report: PRReport) -> list[dict]:
    """Collect unseen issue and review body comments for triage decomposition."""
    unseen = []
    for c in report.issue_comments:
        if not c.get("seen"):
            unseen.append({
                "id": c["id"],
                "source_type": CommentSourceKind.ISSUE_COMMENT.value,
                "user": c.get("user", ""),
                "body": c.get("body", ""),
            })
    for c in report.review_body_comments:
        if not c.get("seen"):
            unseen.append({
                "id": c["id"],
                "source_type": CommentSourceKind.REVIEW_BODY.value,
                "user": c.get("user", ""),
                "body": c.get("body", ""),
            })
    return unseen


def assign_item_ids(comment_items: list[CommentItem]) -> None:
    """Assign synthetic IDs to decomposed comment items in place.

    The prefix comes off the kind itself, so the id this writes is one
    `permalinks.comment_item_source` can read back. The two-armed ternary this
    replaced called everything that was not an issue comment a review body,
    which gave an entry with a drifted `source_type` an `rb-` id and a
    permalink pointing at a review that does not exist.

    An item whose kind is UNSET gets a bare `-{source_id}-{index}`, which
    parses back to no source and so renders without a permalink. That is the
    honest outcome: nothing here knows which comment it came from.
    """
    for item in comment_items:
        item.id = f"{item.source_type.id_prefix}-{item.source_id}-{item.index}"


def downgrade_unsupported_verdicts(
    entries: list[CommentItem], repo_dir: Path, trail: Trail | None = None,
) -> int:
    """Demote verdicts that cannot cite code to needs_discussion. Returns count.

    `already_addressed` and `invalid` are posted back to the reviewer as claims
    about their code, so each one has to point at a line.  A verdict whose cited
    location does not exist in the tree is no better than one with no location:
    the reader gets a link to nothing.  Rather than post an unsupported claim,
    hand the thread to the author.
    """
    downgraded = 0
    for entry in entries:
        if not entry.verification.needs_evidence:
            continue
        if pr.permalinks.evidence_is_real(repo_dir, entry):
            continue
        reason = _DOWNGRADE_REASON.format(verdict=entry.verification)
        if trail:
            trail.info("triage_downgrade", reason, data={"thread": entry.id})
        core.log.warn(f"{entry.id}: {reason} — routing to needs_discussion")
        entry.verification = Verification.NEEDS_DISCUSSION
        entry.complexity = Complexity.UNSET
        entry.evidence_file = ""
        entry.evidence_line = 0
        entry.reasoning = f"{entry.reasoning} ({reason})".strip()
        entry.downgrade = Downgrade.UNSUPPORTED
        downgraded += 1
    return downgraded


def downgrade_unpublished_verdicts(
    entries: list[CommentItem],
    tree: pr.published_tree.PublishedTree,
    trail: Trail | None = None,
) -> int:
    """Demote claims read against unpublished code to needs_discussion.

    Strict: any unpublished path, or a remote that could not be asked, demotes
    every `already_addressed` and `invalid` on *entries*. Those verdicts are
    posted as facts about the reviewer's code; a fact formed against a dirty
    tree, an untracked file, or an unpushed commit is one they cannot open.
    Fixable verdicts stay so the author can still act. Persisted as
    `needs_discussion` so `--finish` cannot republish, and so a re-triage
    after push sees the thread again.
    """
    if not tree.unpublished:
        return 0
    downgraded = 0
    for entry in entries:
        if not entry.verification.needs_evidence:
            continue
        reason = UNPUBLISHED_DOWNGRADE_REASON
        if trail:
            trail.info("triage_downgrade_unpublished", reason,
                       data={"thread": entry.id})
        core.log.warn(f"{entry.id}: {reason} — routing to needs_discussion")
        entry.verification = Verification.NEEDS_DISCUSSION
        entry.complexity = Complexity.UNSET
        entry.reasoning = f"{entry.reasoning} ({reason})".strip()
        entry.downgrade = Downgrade.UNPUBLISHED
        downgraded += 1
    return downgraded


def recorded_settlements(report: PRReport, ctx_args: dict) -> set[str]:
    """The threads on *report* that the saved fix record already settles.

    GitHub cannot say this on its own. A settlement stays local until
    `--finish` publishes its reply — `--settle` posts nothing, and a held fix
    round posts nothing either — so the thread reads as unanswered right up to
    the closeout. `pr.settlement.settled_ids` is the rule; this hands it the
    record and each thread's conversation. No target directory means no saved
    record, and nothing settled.
    """
    target_dir = ctx_args.get("target_dir")
    state = pr.state.load_state(target_dir) if target_dir else None
    if state is None:
        return set()
    return pr.settlement.settled_ids(
        state.fix.fix, {t.id: t.comments for t in report.threads}, report.my_login,
    )


def run_triage(report: PRReport, repo_dir: Path, ctx_args: dict,
               trail: Trail | None = None) -> tuple[TriageResult | None, int]:
    """Classify non-resolved threads and decompose top-level comments via AI.

    A thread the saved fix record settles is left out — see
    `recorded_settlements` — and named in `TriageResult.settled` so the round
    counts it as accounted for. One the reviewer has spoken on since its
    settlement is triaged like any other.

    Returns (triage_result, exit_code). Caller handles stdout output.
    """
    # Before the model is asked: every verdict is decided against the
    # conversation as fetched, so a reply arriving mid-triage is after it.
    read_at = decision_stamp()
    settled = recorded_settlements(report, ctx_args)
    open_threads = [
        t for t in report.threads
        if t.state not in (ThreadState.RESOLVED, ThreadState.ADDRESSED)
    ]
    non_resolved = [t for t in open_threads if t.id not in settled]
    skipped = sorted(t.id for t in open_threads if t.id in settled)
    if skipped:
        core.log.info(f"Skipping {len(skipped)} thread(s) already settled in the fix record")
        if trail:
            trail.decision(
                "triage_skip_settled",
                f"left {len(skipped)} settled thread(s) out of triage",
                reason="a recorded settlement nobody has replied to since needs no new verdict",
                data={"threads": skipped},
            )
    unseen_comments = collect_unseen_comments(report)

    if not non_resolved and not unseen_comments:
        return TriageResult(settled=skipped), 0

    handles = _prompt_handles(non_resolved, unseen_comments)
    expected_threads = frozenset(handles.thread_by_handle)
    expected_comments = frozenset(handles.comment_by_handle)
    needs_items = bool(unseen_comments)

    def reply_problem(text: str) -> TriageReplyProblem | None:
        return validate_triage_reply(
            text,
            require_comment_items=needs_items,
            expected_thread_ids=expected_threads,
            expected_comment_ids=expected_comments,
        )

    code_context = pr.thread_context.gather_code_context(non_resolved, repo_dir)
    prompt = pr.triage_prompt.build_triage_prompt(
        handles.threads, code_context,
        unseen_comments=handles.comments or None,
        commit_log=pr.thread_context.branch_commit_log(repo_dir),
    )

    pr_number = ctx_args.get("pr_number")
    answer = agent.invoke.run_prompt(
        Phase.COMMENTS_TRIAGE, prompt,
        cwd=repo_dir, task="comment-triage",
        usable=lambda text: reply_problem(text) is None,
        repo=ctx_args.get("repo"), pr=str(pr_number) if pr_number else None,
        # This prompt asks for a bare JSON object, so the default retry hint —
        # which asks for markers — would name a format it never mentioned.
        retry_hint=lambda text: (
            reply_problem(text) or TriageReplyProblem(
                "non_json", "non-JSON output", agent.retry.JSON_RESPONSE_HINT,
            )
        ).retry_hint,
    )
    if answer.exit_code != 0:
        # On a failed call the backend's reply is its reason — a provider error,
        # an unserved model — and the trail is where it has to survive.
        reason = (answer.text or "")[:core.proc.DETAIL_LIMIT]
        if trail:
            trail.error("triage", "AI prompt failed",
                        data={"exit_code": answer.exit_code, "error": reason})
        core.log.error(f"ai prompt failed: {reason}" if reason else "ai prompt failed")
        return None, 1

    # Gated on the same predicate the retry used, not on whether the text
    # parses: any JSON object anywhere in a reply parses, and a reply of the
    # wrong shape read as a triage reports nothing to do on a PR full of
    # feedback — and marks its comments read.
    stdout = answer.text
    problem = reply_problem(stdout or "")
    if not answer.usable or problem is not None:
        # Defense-in-depth: usable already ran this predicate. Checking again
        # after parse so a caller that bypasses usable cannot persist a phantom
        # id.
        preview = (stdout or "")[:core.proc.DETAIL_LIMIT]
        what = problem.log_summary if problem is not None else "unusable output"
        if trail:
            trail.failure("triage", f"AI returned {what}", output=stdout or "")
        core.log.error(f"ai returned {what} ({len(stdout or '')} chars): {preview}")
        return None, 1
    raw = json.loads(extract_json(stdout))

    triage_result = triage_result_from_dict(raw)
    _apply_handles(triage_result, handles)
    triage_result.settled = skipped
    assign_item_ids(triage_result.comment_items)
    for entry in (*triage_result.threads, *triage_result.comment_items):
        entry.decided_at = read_at

    downgrade_unsupported_verdicts(triage_result.threads, repo_dir, trail)
    downgrade_unsupported_verdicts(triage_result.comment_items, repo_dir, trail)
    published = pr.published_tree.of(repo_dir)
    downgrade_unpublished_verdicts(triage_result.threads, published, trail)
    downgrade_unpublished_verdicts(triage_result.comment_items, published, trail)
    # Counted here, after the last reclassification, so the tally describes the
    # verdicts actually shipped beside it rather than the ones the model first
    # proposed.
    triage_result.stats = TriageStats.counted(
        triage_result.threads, triage_result.comment_items,
    )

    # Update triage state
    try:
        stats = triage_result.stats
        st = pr.state.load_or_init(**ctx_args)
        pr.state.apply(st, pr.domains.TriageSummary(
            total=stats.total,
            actionable=stats.actionable,
            valid=stats.valid,
            questions=stats.questions,
            comment_items_total=stats.comment_items_total,
            comment_items_actionable=stats.comment_items_actionable,
            updated_at=pr.state.now_iso(),
        ))
        pr.state.save_state(ctx_args["target_dir"], st)
    except Exception as exc:
        if trail:
            trail.error("triage", f"state update failed: {exc}")
        core.log.error(f"triage state update failed: {exc}")

    return triage_result, 0
