"""AI-backed conflict resolution — prompts, parsing, dispatch.

Builds on the pure analysis in ``conflicts`` to drive agent-based file
resolution during a rebase.  Every function that calls the AI backend
accepts a ``trail`` parameter for audit logging.
"""
# doc-group: platform

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import agent.invoke
import agent.retry
import core.log
import core.syntax
from core.phases import Phase
from core.trail import Trail, billed_to, terr, tfail, tinfo, tspan, twarn
import git.regenerate

from . import conflicts
from . import regen_dispatch
from . import survival
from . import types as rebase_types

ConflictBlock = rebase_types.ConflictBlock
ConflictOrientation = rebase_types.ConflictOrientation
ConflictPlan = rebase_types.ConflictPlan
ConflictStrategy = rebase_types.ConflictStrategy
ParseFailure = rebase_types.ParseFailure
RegenQueue = git.regenerate.RegenQueue
Resolution = rebase_types.Resolution
dispatch_accept_theirs = regen_dispatch.dispatch_accept_theirs
dispatch_regenerate = regen_dispatch.dispatch_regenerate


# ── Prompt construction ──────────────────────────────────────────────────

# Bounds "keep both", which on its own is satisfied by emitting a declaration
# twice: two commits that each add the same field or kwarg at different offsets
# are non-overlapping additions by its letter. One rebase of this repo landed a
# dataclass field declared twice and a repeated keyword argument — a hard
# `SyntaxError` — both from resolutions that followed the instruction exactly.
# Kept beside the sentence it qualifies in both builders, since a model reads
# the caveat with the rule rather than a paragraph away.
_DUPLICATE_CAVEAT = (
    " But an addition is only non-overlapping if the result declares each thing"
    " once: when both sides add the same field, parameter, import, or key at"
    " different offsets, that is one declaration written twice, so keep a"
    " single copy rather than both."
)

# Bounds "keep both" on the deletion side: lines the target dropped relative
# to stage-1 are intentional, not missing content to restore from the replayed
# commit. Both builders carry this next to the additions rule, since a model
# that never sees the merge base will treat a target deletion as a gap.
_DELETION_RULE = (
    " Lines present in the merge base and absent from the target were"
    " deleted on purpose and must not be restored."
)


def _merge_base_section(base: str | None) -> list[str]:
    """The stage-1 block, or nothing when the path was absent at the merge base."""
    if base is None:
        return []
    normalized = base if base.endswith("\n") else base + "\n"
    return [
        "\n--- MERGE BASE (git stage 1) ---\n"
        f"{normalized}"
        "--- END MERGE BASE ---\n"
    ]


def _excerpt_for_block(base_lines: list[str], block: ConflictBlock) -> str:
    needles = [ln for ln in (block.context_before or "").splitlines() if ln.strip()]
    if not needles:
        needles = [
            ln for ln in (block.conflict or "").splitlines()
            if ln.strip() and not ln.startswith(("<<<<<<<", "=======", ">>>>>>>"))
        ]
    stripped = [ln.rstrip("\n") for ln in base_lines]
    idx = -1
    for needle in reversed(needles):
        try:
            idx = stripped.index(needle)
            break
        except ValueError:
            continue
    if idx < 0:
        return ""
    lo = max(0, idx - 30)
    hi = min(len(base_lines), idx + 31)
    return "".join(base_lines[lo:hi])


def _merge_base_excerpts(
    base: str | None, blocks: list[ConflictBlock],
) -> list[str]:
    """Per-conflict stage-1 windows, not the whole blob."""
    if base is None:
        return []
    base_lines = base.splitlines(keepends=True)
    if not base_lines:
        return []
    parts: list[str] = []
    for block in blocks:
        excerpt = _excerpt_for_block(base_lines, block)
        if not excerpt:
            continue
        n = block.index
        if not excerpt.endswith("\n"):
            excerpt += "\n"
        parts.append(
            f"\n--- MERGE BASE EXCERPT FOR CONFLICT {n} ---\n"
            f"{excerpt}"
            f"--- END MERGE BASE EXCERPT {n} ---\n"
        )
    return parts


def _conflict_legend(
    filepath: str, sha: str, subject: str, target_ref: str,
    orientation: ConflictOrientation, *, plural: bool = False,
) -> list[str]:
    what = "merge conflicts" if plural else "a merge conflict"
    if orientation is ConflictOrientation.MERGE:
        return [
            f"You are resolving {what} during a git merge of {target_ref}.\n",
            f"\nFile: {filepath}\n",
            "\nIn a merge, conflict markers mean:\n",
            "- <<<<<<< HEAD = the feature branch's changes\n",
            "- ======= separates the two sides\n",
            f"- >>>>>>> {target_ref} = the base side ({target_ref})\n",
        ]
    return [
        f"You are resolving {what} during a git rebase onto {target_ref}.\n",
        f"\nFile: {filepath}\n",
        f"Commit being applied: {sha} — {subject}\n",
        "\nIn a rebase, conflict markers mean:\n",
        f"- <<<<<<< HEAD = the base side ({target_ref} or previously rebased commits)\n",
        "- ======= separates the two sides\n",
        f"- >>>>>>> {sha} = the branch's changes being replayed\n",
    ]


def build_resolve_prompt(
    filepath: str, content: str, sha: str, subject: str,
    *, target_ref: str,
    ours_content: str | None = None, base: str | None = None,
    commit_diff: str | None = None,
    orientation: ConflictOrientation = ConflictOrientation.REBASE,
) -> str:
    """Build a prompt to resolve a merge conflict."""
    parts = _conflict_legend(filepath, sha, subject, target_ref, orientation)
    parts.extend(_merge_base_section(base))

    if ours_content is not None:
        normalized = ours_content if ours_content.endswith("\n") else ours_content + "\n"
        parts.append(
            "\n--- BASE VERSION (target side before this commit) ---\n"
            f"{normalized}"
            "--- END BASE VERSION ---\n"
        )

    if commit_diff is not None:
        parts.append(
            "\n--- COMMIT DIFF (what this commit intended to change) ---\n"
            f"{commit_diff}\n"
            "--- END COMMIT DIFF ---\n"
        )

    if orientation is ConflictOrientation.MERGE:
        merge_instructions = (
            "\nMerge both sides, preserving the intent of the feature branch "
            "onto the incoming base-side structure."
        )
    else:
        merge_instructions = (
            "\nMerge both sides, preserving the intent of the commit being applied "
            "onto the current base-side structure."
        )
    if ours_content is not None:
        merge_instructions += (
            " The base version above shows the current state of identifiers, "
            "types, and structure — if anything was renamed or restructured on "
            "the base side, use the base-side names."
        )
    merge_instructions += (
        f" If both sides add non-overlapping content, keep both.{_DUPLICATE_CAVEAT}"
        " If they modify the same lines, combine them sensibly."
        f"{_DELETION_RULE}\n"
    )
    parts.append(merge_instructions)

    parts.append(
        f"\nOutput the resolved file between {conflicts.RESOLVE_BEGIN} and "
        f"{conflicts.RESOLVE_END} markers.\n"
        "No explanation, no markdown fencing, no commentary outside the markers.\n"
        f"\n{conflicts.RESOLVE_BEGIN}\n"
        "(your resolved content here)\n"
        f"{conflicts.RESOLVE_END}\n"
        "\n--- FILE CONTENT WITH CONFLICT MARKERS ---\n"
        f"{content}"
    )

    return "".join(parts)


def build_chunked_prompt(
    filepath: str,
    blocks: list[ConflictBlock],
    sha: str,
    subject: str,
    commit_diff: str | None = None,
    *,
    target_ref: str,
    orientation: ConflictOrientation = ConflictOrientation.REBASE,
    base: str | None = None,
) -> str:
    """Build a prompt containing only conflict blocks with context."""
    parts = _conflict_legend(
        filepath, sha, subject, target_ref, orientation, plural=True,
    )
    parts.extend(_merge_base_excerpts(base, blocks))

    if commit_diff is not None:
        parts.append(
            "\n--- COMMIT DIFF (what this commit intended to change) ---\n"
            f"{commit_diff}\n"
            "--- END COMMIT DIFF ---\n"
        )

    if orientation is ConflictOrientation.MERGE:
        intent = (
            "preserving the intent of the feature branch "
            "onto the incoming base-side structure. "
            f"The {target_ref} side of each conflict shows the current state of "
            "identifiers, types, and structure — if anything was renamed or "
            "restructured on the base side, use the base-side names. "
        )
    else:
        intent = (
            "preserving the intent of the commit being applied "
            "onto the current base-side structure. "
            "The HEAD side of each conflict shows the current state of identifiers, "
            "types, and structure — if anything was renamed or restructured on the "
            "base side, use the base-side names. "
        )
    parts.append(
        f"\nMerge both sides, {intent}"
        f"If both sides add non-overlapping content, keep both.{_DUPLICATE_CAVEAT}"
        " If they modify the same lines, combine them sensibly."
        f"{_DELETION_RULE}\n"
    )

    for block in blocks:
        n = block.index
        parts.append(f"\n--- CONFLICT {n} ---\n")
        if block.context_before:
            parts.append(block.context_before)
        parts.append(block.conflict)
        if block.context_after:
            parts.append(block.context_after)
        parts.append(f"--- END CONFLICT {n} ---\n")

    parts.append(
        "\nFor each conflict, output ONLY the resolved replacement for the "
        "conflict markers (everything from <<<<<<< through >>>>>>>). "
        "Do NOT include the surrounding context lines.\n"
        "No explanation, no markdown fencing, no commentary outside the markers.\n\n"
    )
    for block in blocks:
        n = block.index
        parts.append(
            f"{conflicts.RESOLVE_BEGIN}_{n}\n"
            f"(resolved content for conflict {n})\n"
            f"{conflicts.RESOLVE_END}_{n}\n"
        )

    return "".join(parts)


# ── Retry hints ──────────────────────────────────────────────────────────

# Which correction each parse failure earns. Keyed on the failure's own enum
# value, which the parsers put at the front of every reason string, so a new
# failure mode that is not listed falls through to the generic wording rather
# than silently inheriting another failure's correction.
_HINT_FOR_FAILURE = {
    ParseFailure.WHOLLY_ECHOED: agent.retry.ECHOED_CONTEXT_HINT,
    ParseFailure.SURVIVING_CONFLICT_MARKER: agent.retry.SURVIVING_MARKER_HINT,
    ParseFailure.DOES_NOT_PARSE: agent.retry.DOES_NOT_PARSE_HINT,
}


_NO_PARSER_MESSAGE = "(the parser gave no message)"


def hint_for_reason(reason: str) -> str:
    """The retry correction that names *reason*, or the generic marker wording.

    A reason is the failure's enum value with the block index and the offending
    text appended, so the match is on the prefix — anchored at the start and at
    a separator, not a bare substring, since ``echoed_context`` and
    ``wholly_echoed_context`` would otherwise match each other.
    """
    head, sep, rest = reason.partition(":")
    head = head.split("_in_block_", 1)[0]
    failure = next(
        (f for f in _HINT_FOR_FAILURE
         if head == f.value or head.startswith(f"{f.value}_")),
        None,
    )
    if failure is None:
        return agent.retry.BLANK_RESPONSE_HINT
    hint = _HINT_FOR_FAILURE[failure]
    # A parse failure carries the checker's message after the separator, and
    # the retry is only useful if the model is told what the checker said.
    # A checker that failed with no message still leaves the hint's last line
    # open ("The parser said:"), so say that it said nothing.
    if failure is ParseFailure.DOES_NOT_PARSE and sep:
        return f"{hint}{rest or _NO_PARSER_MESSAGE}\n"
    return hint


# ── Survival of the clean changes ────────────────────────────────────────

@dataclass(frozen=True)
class AnswerVerdict:
    """What one whole-file answer amounts to: its content, or why there is none."""
    # The resolved file, or None when the answer does not parse.
    resolved: str | None
    # The parser's failure reason; empty when the answer parsed.
    reason: str
    # Changes git had merged cleanly that the answer discards. Empty for an
    # answer that does not parse: that is the parser's failure to report, and
    # its own hint is the better correction.
    losses: tuple[survival.Loss, ...]

    @property
    def usable(self) -> bool:
        return self.resolved is not None and not self.losses


def _sides_parse(filepath: str, sides: Callable[[], conflicts.StageTexts]) -> bool:
    """Whether every conflict side that exists parses on its own."""
    stages = sides()
    present = [t for t in (stages.target, stages.replayed) if t is not None]
    return all(core.syntax.check(filepath, t).ok for t in present)


def _syntax_failure(
    filepath: str, resolved: str, sides_parse: Callable[[], bool],
) -> str:
    """Empty unless the merge broke parsing, else a DOES_NOT_PARSE reason naming why.

    *sides_parse* says whether the conflict's stages each parse, and is only
    called when *resolved* fails to parse. The failure counts only when every
    side that exists still parses on its own. A file that never parsed as its
    suffix claims (a Helm template under `templates/*.yaml`, JSON with
    comments) fails the checker on every resolution, and refusing it would stop
    each rebase that touches it over a property the merge did not change.
    """
    result = core.syntax.check(filepath, resolved)
    if result.ok:
        return ""
    if not sides_parse():
        return ""
    return f"{ParseFailure.DOES_NOT_PARSE}:{result.detail}"


def _audit_resolved(
    filepath: str, stages: conflicts.StageTexts, resolved: str, *,
    reason: str = "",
) -> AnswerVerdict:
    """Syntax-check and survival-audit already-parsed resolved text."""
    syntax_reason = _syntax_failure(
        filepath, resolved, lambda: _sides_parse(filepath, lambda: stages),
    )
    if syntax_reason:
        return AnswerVerdict(None, syntax_reason, ())
    losses = survival.audit(
        filepath, base=stages.base, target=stages.target,
        replayed=stages.replayed, resolved=resolved,
    ).blocking
    return AnswerVerdict(resolved, reason, losses)


def judge_answer(filepath: str, stages: conflicts.StageTexts, text: str) -> AnswerVerdict:
    """Parse a whole-file answer and audit it against the conflict's three stages."""
    resolved, reason = conflicts.parse_resolved_content(text)
    if resolved is None:
        return AnswerVerdict(None, reason, ())
    return _audit_resolved(filepath, stages, resolved, reason=reason)


def dropped_change_hint(losses: tuple[survival.Loss, ...]) -> str:
    """The retry correction naming each change the previous answer threw away."""
    return agent.retry.DROPPED_CHANGE_HINT + "".join(
        f"- {loss.describe()}\n" for loss in losses
    ) + "\n"


def _chunked_answer_verdict(
    filepath: str, stages: conflicts.StageTexts, content: str,
    blocks: list[ConflictBlock], text: str,
) -> AnswerVerdict:
    """Parse a chunked answer, splice it, and audit the spliced file."""
    parsed = conflicts.parse_chunked_resolutions(text, blocks)
    if not parsed.ok:
        return AnswerVerdict(None, parsed.reason, ())
    spliced = conflicts.splice_resolutions(content, blocks, parsed.resolutions)
    return _audit_resolved(filepath, stages, spliced)


# ── Resolution paths ─────────────────────────────────────────────────────

def resolve_full_file(
    filepath: str, full_path: Path, content: str,
    sha: str, subject: str, cwd: str, *, target_ref: str,
    trail: Trail | None = None,
    orientation: ConflictOrientation = ConflictOrientation.REBASE,
) -> str | None:
    """Resolve via full-file prompt (heavily conflicted files, or chunked fallback).

    The whole-file answer is the one shape that can silently drop a change git
    had already merged: the model rewrites every line, and copying one side's
    file through parses perfectly. So an answer is usable only once it parses
    *and* keeps every clean change — the same judgement the commit hook makes,
    applied before the file is written rather than after it is staged. The
    chunked path runs the same audit on the spliced file: a conflict block can
    still restore a target deletion or drop a target change git had placed in
    the markers.
    """
    stages = conflicts.stage_texts(filepath, cwd, orientation=orientation)

    # One answer is judged by `usable`, by `retry_hint`, and once more after
    # the prompt returns; `survival.audit` is diff-based, so each distinct
    # answer is judged once and the verdict shared.
    verdicts: dict[str, AnswerVerdict] = {}

    def judge(text: str) -> AnswerVerdict:
        if text not in verdicts:
            verdicts[text] = judge_answer(filepath, stages, text)
        return verdicts[text]

    def retry_hint(text: str) -> str:
        verdict = judge(text)
        if verdict.losses:
            return dropped_change_hint(verdict.losses)
        return hint_for_reason(verdict.reason)

    ours_content = stages.target
    commit_diff = conflicts.get_commit_diff(
        filepath, cwd, orientation=orientation,
    )
    prompt = build_resolve_prompt(
        filepath, content, sha, subject, target_ref=target_ref,
        ours_content=ours_content, base=stages.base, commit_diff=commit_diff,
        orientation=orientation,
    )
    answer = agent.invoke.run_prompt(
        Phase.REBASE, prompt, cwd=cwd,
        label=f"conflict resolution for {filepath}",
        usable=lambda text: judge(text).usable, task="conflict-resolve",
        # The retry is told what this answer got wrong rather than the generic
        # marker wording: a resolution that copied the conflict markers through
        # needs to be told to merge them, not to emit markers it already did,
        # and one that dropped a merged change needs to be told which.
        retry_hint=retry_hint,
        **billed_to(trail),
    )
    if answer.exit_code != 0:
        terr(trail, "resolve_conflicts", f"AI prompt failed for {filepath}",
              data={"filepath": filepath, "exit_code": answer.exit_code})
        core.log.error(f"ai prompt failed for {filepath} (exit {answer.exit_code})")
        return None

    stdout = answer.text
    verdict = judge(stdout)
    resolved_content, failure_reason, losses = verdict.resolved, verdict.reason, verdict.losses
    if resolved_content is None:
        tfail(
            trail, "resolve_conflicts",
            f"failed to parse resolution for {filepath}",
            output=stdout,
            data={"filepath": filepath, "reason": failure_reason},
        )
        core.log.error(f"Failed to parse resolution for {filepath} ({failure_reason})")
        return None

    if losses:
        tfail(
            trail, "resolve_conflicts",
            f"resolution for {filepath} discards merged changes",
            output=stdout,
            data={"filepath": filepath,
                  "losses": [loss.describe() for loss in losses]},
        )
        core.log.error(f"Resolution for {filepath} throws away {len(losses)} change(s) "
                       "git had merged cleanly — not writing it")
        return None

    full_path.write_text(resolved_content)
    if not conflicts.git_add(filepath, cwd):
        return None
    core.log.ok(f"Resolved: {filepath}")
    return filepath


def resolve_chunked(
    filepath: str, full_path: Path, content: str,
    blocks: list[ConflictBlock], sha: str, subject: str, cwd: str,
    *, target_ref: str,
    trail: Trail | None = None,
    orientation: ConflictOrientation = ConflictOrientation.REBASE,
) -> str | None:
    """Resolve via chunked prompt (conflict blocks that are not most of the file).

    Writes nothing until every block has parsed, which is what lets
    ``resolve_single_file`` fall back to the whole-file prompt on a None:
    the file on disk is exactly as this found it.
    """
    commit_diff = conflicts.get_commit_diff(
        filepath, cwd, orientation=orientation,
    )
    stages = conflicts.stage_texts(
        filepath, cwd, orientation=orientation,
    )
    prompt = build_chunked_prompt(
        filepath, blocks, sha, subject, commit_diff, target_ref=target_ref,
        orientation=orientation, base=stages.base,
    )
    tinfo(trail, "chunked_resolve", f"using chunked resolution for {filepath}",
           data={"blocks": len(blocks), "total_lines": content.count("\n") + 1})

    # One answer is judged by `usable`, by `retry_hint`, and once more after
    # the prompt returns; `survival.audit` is diff-based, so each distinct
    # spliced file is judged once and the verdict shared.
    verdicts: dict[str, AnswerVerdict] = {}

    def judge(text: str) -> AnswerVerdict:
        if text not in verdicts:
            verdicts[text] = _chunked_answer_verdict(
                filepath, stages, content, blocks, text,
            )
        return verdicts[text]

    def retry_hint(text: str) -> str:
        verdict = judge(text)
        if verdict.losses:
            return dropped_change_hint(verdict.losses)
        return hint_for_reason(verdict.reason)

    answer = agent.invoke.run_prompt(
        Phase.REBASE, prompt, cwd=cwd,
        label=f"chunked resolution for {filepath}",
        usable=lambda s: judge(s).usable,
        task="conflict-resolve-chunked",
        # The parser's own failure reason picks the correction. Discarding it
        # and taking the default is what sent a lecture about emitting markers
        # to an answer whose markers were perfect and whose mistake was
        # repeating the context back. A spliced file that does not parse is
        # the same contract: the retry is told the checker's message. A splice
        # that dropped a merged change is told which.
        retry_hint=retry_hint,
        **billed_to(trail),
    )
    if answer.exit_code != 0:
        terr(trail, "resolve_conflicts", f"AI prompt failed for {filepath}",
              data={"filepath": filepath, "exit_code": answer.exit_code})
        core.log.error(f"ai prompt failed for {filepath} (exit {answer.exit_code})")
        return None

    parsed = conflicts.parse_chunked_resolutions(answer.text, blocks)
    if not parsed.ok:
        tfail(
            trail, "resolve_conflicts",
            f"failed to parse chunked resolution for {filepath}",
            output=answer.text,
            data={"filepath": filepath, "reason": parsed.reason},
        )
        core.log.error(f"Failed to parse chunked resolution for {filepath} ({parsed.reason})")
        return None

    if parsed.repaired:
        # Recorded rather than passed over in silence: the trim is exact, but
        # it is still this process editing the model's answer, and a run whose
        # resolutions were mostly repaired is a prompt that needs looking at.
        tinfo(
            trail, "chunked_resolve",
            f"trimmed echoed context from {parsed.repaired} of "
            f"{len(blocks)} block(s) in {filepath}",
            data={"filepath": filepath, "repaired": parsed.repaired,
                  "blocks": len(blocks)},
        )
        core.log.dim(f"Trimmed echoed context from {parsed.repaired} block(s) "
                f"in {filepath}")

    verdict = judge(answer.text)
    if verdict.resolved is None:
        tfail(
            trail, "resolve_conflicts",
            f"failed to parse resolution for {filepath}",
            output=answer.text,
            data={"filepath": filepath, "reason": verdict.reason},
        )
        core.log.error(
            f"Failed to parse resolution for {filepath} ({verdict.reason})"
        )
        return None
    if verdict.losses:
        tfail(
            trail, "resolve_conflicts",
            f"resolution for {filepath} discards merged changes",
            output=answer.text,
            data={"filepath": filepath,
                  "losses": [loss.describe() for loss in verdict.losses]},
        )
        core.log.error(f"Resolution for {filepath} throws away {len(verdict.losses)} change(s) "
                       "git had merged cleanly — not writing it")
        return None
    full_path.write_text(verdict.resolved)
    if not conflicts.git_add(filepath, cwd):
        return None
    core.log.ok(f"Resolved: {filepath} ({len(blocks)} conflict(s), chunked)")
    return filepath


def resolve_single_file(
    filepath: str, full_path: Path, sha: str, subject: str, cwd: str,
    *, target_ref: str,
    trail: Trail | None = None,
    orientation: ConflictOrientation = ConflictOrientation.REBASE,
) -> str | None:
    """Resolve a single conflicted text file via AI. Returns filepath or None."""
    try:
        content = full_path.read_text()
    except OSError as e:
        core.log.error(f"Cannot read {filepath}: {e}")
        return None

    blocks = conflicts.extract_conflict_blocks(content)
    if blocks and conflicts.should_chunk(content, blocks):
        resolved = resolve_chunked(
            filepath, full_path, content, blocks, sha, subject, cwd,
            target_ref=target_ref, trail=trail, orientation=orientation,
        )
        if resolved is not None:
            return resolved
        # The chunked path writes nothing until it has parsed every block, so
        # a failure leaves the file exactly as it was and the whole-file prompt
        # is a live second option rather than a repeat. It is also the stronger
        # one: the failures that get here are about the chunked format itself —
        # a block's markers missing, or context echoed around the answer — and
        # neither exists in a prompt that asks for the file entire.
        tinfo(
            trail, "chunked_resolve",
            f"falling back to whole-file resolution for {filepath}",
            data={"filepath": filepath, "blocks": len(blocks)},
        )
        core.log.warn(f"Chunked resolution failed for {filepath} — "
                 "retrying as a whole file.")
    return resolve_full_file(
        filepath, full_path, content, sha, subject, cwd,
        target_ref=target_ref, trail=trail, orientation=orientation,
    )


# ── Dispatch ─────────────────────────────────────────────────────────────

def dispatch_conflict(
    filepath: str, full_path: Path, cwd: str,
    plan: ConflictPlan, sha: str, subject: str, queue: RegenQueue,
    *, target_ref: str,
    trail: Trail | None = None,
    orientation: ConflictOrientation = ConflictOrientation.REBASE,
) -> bool:
    """Dispatch a single conflict by strategy. Returns False on fatal failure."""
    if plan.strategy is ConflictStrategy.REGENERATE:
        return dispatch_regenerate(
            filepath, full_path, cwd, plan.regenerator, queue, trail=trail,
            orientation=orientation,
        )
    if plan.strategy is ConflictStrategy.ACCEPT_THEIRS:
        return dispatch_accept_theirs(
            filepath, full_path, cwd, plan.signal, queue, trail=trail,
            orientation=orientation,
        )
    if plan.strategy is ConflictStrategy.DELETE:
        return conflicts.resolve_delete_conflict(
            filepath, sha, cwd, plan.delete_side, orientation=orientation,
            trail=trail,
        )
    if plan.strategy is ConflictStrategy.BINARY_ERROR:
        terr(trail, "resolve_conflicts", f"binary file: {filepath}",
              data={"filepath": filepath})
        core.log.error(f"Cannot resolve binary file: {filepath}")
        return False
    if plan.strategy is not ConflictStrategy.AI_MERGE:
        raise ValueError(f"unhandled conflict strategy: {plan.strategy}")
    resolved = resolve_single_file(
        filepath, full_path, sha, subject, cwd,
        target_ref=target_ref, trail=trail, orientation=orientation,
    )
    if resolved is None:
        return False
    tinfo(trail, "resolve_conflict", f"resolved {filepath}",
           data={"commit": sha, "method": "ai"})
    return True


def resolve_file_conflicts(
    conflicts_list: list[str], cwd: str, sha: str, subject: str,
    *, target_ref: str, trail: Trail | None = None,
    orientation: ConflictOrientation = ConflictOrientation.REBASE,
) -> Resolution:
    """Resolve conflicted files via classify → dispatch → deferred regen.

    Every file in the step is attempted, and one that cannot be resolved is
    named in ``Resolution.failed`` rather than ending the step. This used to
    return None at the first failure, which the caller turned into
    ``git rebase --abort`` — so one unparseable answer for one file destroyed
    every resolution the run had already made and every commit it had already
    replayed. Nine files and a completed commit went that way in a single run.

    Carrying on is not a lower standard; it is the same standard applied per
    file. The files that resolve are staged, the ones that do not are reported,
    and the caller stops the rebase *in place* so a human or a later
    ``pr update --fix`` picks up from there with the finished work intact.
    """
    resolved = []
    unresolved = []
    queue = RegenQueue()
    ai_used = False
    generated_class = (ConflictStrategy.ACCEPT_THEIRS, ConflictStrategy.REGENERATE)
    all_generated = True

    for filepath in conflicts_list:
        full_path = Path(cwd) / filepath
        # One timed pair of events per conflicted file, whatever strategy
        # resolves it. The gap between them is the only thing that answers
        # "is this progressing or wedged" while a run is still going, which
        # is what the skill's trail section tells an operator to read.
        with tspan(trail, f"resolve_file:{filepath}"):
            plan = conflicts.classify_conflict(
                filepath, full_path, cwd, orientation=orientation,
            )
            ok = dispatch_conflict(
                filepath, full_path, cwd, plan, sha, subject, queue,
                target_ref=target_ref, trail=trail, orientation=orientation,
            )
        ai_used = ai_used or plan.strategy == ConflictStrategy.AI_MERGE
        if ok:
            all_generated = all_generated and plan.strategy in generated_class
        (resolved if ok else unresolved).append(filepath)

    queued = [filepath for job in queue for filepath in job.files]
    if unresolved:
        # Generators import hand-written code. Running them while another file
        # still holds conflict markers crashes the rebuild (SyntaxError) and
        # logs a regeneration failure that hides the unresolved file. The
        # queued paths stay staged from the incoming side and in files_stale;
        # a later resume rebuilds them once no unmerged hand-written file
        # remains — see regen_dispatch.rebuild_stale.
        if queued:
            msg = (
                f"not regenerated: {', '.join(queued)}"
                " — other conflicts are unresolved; will rebuild on resume"
            )
            # Warn, not error: the files are also in Resolution.stale, and the
            # unresolved file is the failure. Distinct from ``regenerate`` so
            # an otto-log query for regenerate errors still means a failed
            # rebuild, not a deferral.
            twarn(trail, "regenerate_deferred", msg, data={"files": queued})
            core.log.warn(msg)
        return Resolution(
            files=resolved, stale=queue.unrebuildable + queued, failed=unresolved,
            ai_used=ai_used, generated_only=bool(resolved) and all_generated,
        )

    failed = regen_dispatch.run_deferred_regenerations(queue, cwd, trail=trail)

    if failed:
        terr(trail, "regenerate", "regeneration failed", data={"files": failed})
        core.log.warn(f"Regeneration failed for: {', '.join(failed)} — lockfiles may be stale")

    return Resolution(
        files=resolved, stale=queue.unrebuildable + failed, failed=unresolved,
        ai_used=ai_used, generated_only=bool(resolved) and all_generated,
    )
