"""The one owner of an agent invocation: resolve the phase, run it, guard it.

``phases`` says what a phase is named, ``agent.types`` says what a phase's
shape is, ``agent.registry`` says which phases there are, ``agent.phases``
says what one resolves to here, and ``agent.backend`` knows how to talk to a
CLI. This module is what sits between them: given a phase and
a prompt, it builds the invocation from the phase's resolved model, thinking
level and provider, runs it, and hands the result to ``agent.retry``'s guard.

One function per ``PhaseShape``, and a phase reaches exactly the one its spec
names — ``run_prompt`` for a stateless call, ``run_agent`` for a tool-using
agent, ``run_fix`` for one that writes to the branch.

Call sites used to do that assembly themselves, and each one did it slightly
differently — a hardcoded model here, a missing retry ceiling there, a usage
ledger label spelled a third way. Reaching ``ai_backend`` directly is what let
those differ; going through here is what stops them, and
``TestOneOwnerForBackendCalls`` is what keeps it that way.
"""

# doc-group: pipeline

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import agent.phases
import agent.retry
import agent.backend
import core.log
from core.quota_throttle import QUOTA_EXHAUSTED_PHRASE, QuotaThrottle
import agent.session
from agent.diagnosis import Diagnosis, DiagnosisKind
from agent.failover import FailoverResult
from agent.registry import PHASES
from core.phases import Effort, Phase, PhaseShape
from agent.backend import AgentInvocation
from config.workbench_config import WorkbenchConfig, load_config_or_default


def _require_shape(phase: Phase, shape: PhaseShape, runner: str):
    """Reject a phase handed to a runner its spec does not name.

    Returns the spec, since every caller wants it next.
    """
    spec = PHASES[phase]
    if spec.shape is not shape:
        raise ValueError(
            f"{phase} is shaped {spec.shape}, not {shape} — {runner}() is not "
            "the entry point that runs it"
        )
    return spec


def _resolved(
    phase: Phase, config: WorkbenchConfig | None, cwd: str | Path, *,
    effort: Effort | None = None, model: str | None = None,
) -> agent.phases.PhaseSettings:
    """The three settings, with whatever the caller resolved above them.

    ``effort`` and ``model`` are the two layers a phase cannot supply itself:
    the preset a review was launched at and the ``--model`` its operator typed.
    A caller outside a review has neither and passes neither, which is the same
    resolution this made before they existed.

    A caller that hands no ``config`` gets the one the agent's own ``cwd``
    belongs to, so a repo's ``.workbench.yml`` model settings reach a phase the
    way they reach a review. Reading the global file alone would leave
    ``config phases DIR`` reporting values the phase never runs on.
    """
    if config is None:
        config = load_config_or_default(cwd)
    return agent.phases.phase_settings(phase, model, config, effort)


# ── Prompt shape ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PromptResult:
    """What one stateless prompt answered.

    ``usable`` is the caller's own predicate applied to ``text`` — the same one
    the retry used to decide whether to ask again, so a caller reads the verdict
    rather than computing it a second time. It is False whenever the call
    failed: there is no answer to judge. ``model`` is the id that served the last
    attempt — a backup's when the primary failed over — and empty when the
    backend's own default ran.
    """

    text: str
    exit_code: int
    usable: bool
    model: str = ""

    @property
    def ok(self) -> bool:
        """The call succeeded and its answer can be consumed."""
        return self.exit_code == 0 and self.usable


def run_prompt(
    phase: Phase,
    prompt: str,
    *,
    cwd: str | Path,
    usable: Callable[[str], bool],
    label: str = "",
    task: str = "",
    repo: str | None = None,
    pr: str | None = None,
    config: WorkbenchConfig | None = None,
    retry_hint: agent.retry.RetryHint = agent.retry.BLANK_RESPONSE_HINT,
) -> PromptResult:
    """Run a stateless phase, retrying once if its answer cannot be parsed.

    ``usable(text)`` says whether the answer can be consumed. These calls write
    no session log, so an unusable answer is the only evidence the agent spent a
    turn without doing the job — the same thrash the review pipeline diagnoses
    from its logs.

    ``retry_hint`` is what that second attempt is told it got wrong. The default
    asks for the markers most callers here wrap their answer in; a caller whose
    contract is a bare JSON object passes its own, because a retry that names
    the wrong format corrects nothing. A caller whose answer can fail in
    several distinct ways passes a callable, which is handed the unusable
    answer and returns the hint that names *that* failure — see
    ``agent_retry.RetryHint``.

    ``task`` is the name this call bills to in the usage ledger, defaulting to
    the phase's own. A phase may span several of them: the ledger separates a
    conflict resolution from a lockfile command, while both are sized and
    modelled as one phase. ``label`` is what a retry warning calls this call,
    defaulting to the phase's label.

    ``cwd`` is required, as it is on the backend: without it the CLI inherits
    whichever worktree the process was launched from.
    """
    spec = _require_shape(phase, PhaseShape.PROMPT, "run_prompt")
    work_dir = str(cwd)
    knobs = _resolved(phase, config, cwd)
    ledger_task = task or str(phase)

    served = knobs.model or ""

    def call(attempt: str) -> tuple[str, int]:
        nonlocal served
        if not knobs.backups:
            # The one-model call, as it has always been made.
            return agent.backend.prompt(
                attempt, cwd=work_dir, model=knobs.model, thinking=knobs.thinking,
                provider=knobs.provider, task=ledger_task, repo=repo, pr=pr,
            )
        result = agent.backend.prompt_result(
            attempt, cwd=work_dir, model=knobs.model, thinking=knobs.thinking,
            provider=knobs.provider, task=ledger_task, repo=repo, pr=pr,
            backups=knobs.backups, phase=str(phase), label=label or spec.label,
        )
        served = result.served_model or ""
        return result.text, result.exit_code

    text, exit_code = agent.retry.retry_blank_response(
        call, prompt, label=label or spec.label, usable=usable, hint=retry_hint,
    )
    return PromptResult(text, exit_code, exit_code == 0 and usable(text), served)


# ── Agent shape ──────────────────────────────────────────────────────────────


def _dispatch_agent(inv: AgentInvocation, throttle: QuotaThrottle | None) -> FailoverResult:
    """One chain of attempts for *inv*, and whether it ended on quota.

    A call with no backups is the single `agent.backend.invoke_agent` it has
    always been, read for quota from its own log (`agent.session.is_quota_error`).
    One with backups goes through `invoke_agent_result`, whose last attempt's own
    classification answers instead: a merged log would replay an earlier
    attempt's 429 against a different failure on the backup.
    """
    if inv.backups:
        return agent.backend.invoke_agent_result(inv, throttle=throttle)
    rc = agent.backend.invoke_agent(inv)
    return FailoverResult(
        rc, served_model=inv.model, served_provider=inv.provider,
        final_is_quota=rc != 0 and agent.session.is_quota_error(inv.session_log))


def _invoke_once(inv: AgentInvocation, throttle: QuotaThrottle | None) -> int:
    prior_log = agent.retry.preserve_log(inv.session_log)
    rc = _dispatch_agent(inv, throttle).exit_code
    agent.retry.restore_preserved(inv.session_log, prior_log)
    return rc


def run_agent(
    inv: AgentInvocation, *, throttle: QuotaThrottle | None = None,
) -> int:
    """Run one tool-using agent, retrying once through a quota backoff.

    Unlike the other two runners this takes an invocation already built rather
    than a phase, because the caller that builds it —
    ``review.phases.PhaseRunner`` — needs values no phase can supply on its own:
    the group index its session log is named for, the artifact directory it may
    read, and a per-attempt turn budget a retry has just raised. Resolving the
    phase is that runner's job; reaching the backend is this one's.

    ``throttle`` is shared across a review's parallel agents, so a 429 on any
    one of them holds the rest back. Without one the retry still happens, after
    a fixed backoff this agent waits out alone. With ``inv.backups`` the chain
    runs first, each candidate paced by its own provider's backoff; the retry
    here is the one more try after the whole chain ended on quota.
    """
    if throttle and not inv.backups:
        throttle.wait_if_needed(inv.provider)

    result = _dispatch_agent(inv, throttle)
    rc = result.exit_code
    if rc != 0 and result.final_is_quota:
        # A phase on the backend's default model has no id to name, and hits
        # quota like any other. The last attempt's, which is the one that failed.
        model = result.served_model or "the provider default"
        provider = result.served_provider
        if throttle:
            wait = throttle.report_exhausted(model, provider)
            time.sleep(wait)
        else:
            where = f" ({provider})" if provider else ""
            core.log.warn(f"{QUOTA_EXHAUSTED_PHRASE} {model}{where} — retrying once after 30s backoff")
            time.sleep(30)
        rc = _invoke_once(inv, throttle)
    return rc


# ── Fix shape ────────────────────────────────────────────────────────────────


def _truncation(session_log: str) -> Diagnosis | None:
    """MAX_TURNS from the last attempt, or None for any other ending."""
    diagnosis = agent.session.diagnose_missing_output(session_log)
    if diagnosis.kind is DiagnosisKind.MAX_TURNS:
        return diagnosis
    return None


@dataclass(frozen=True)
class FixResult:
    """What one guarded fix pass left behind.

    ``exit_code`` is the backend's, from whichever attempt ran last.
    ``unproductive`` is the guard's diagnosis when even the retry produced
    nothing, and ``None`` once the pass did work — a pass can exit non-zero
    having still checked items off, and a caller usually cares about both.
    ``stop`` is why the last attempt ended when that ending is truncation:
    MAX_TURNS even if boxes were ticked. It is not the retry decision.
    ``model`` is the id the pass ran on — the backup's when the primary failed
    over, else as the phase resolved it — and empty when the backend's own
    default ran, which names no id.
    """

    exit_code: int
    unproductive: Diagnosis | None
    stop: Diagnosis | None = None
    model: str = ""

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


def run_fix(
    phase: Phase,
    prompt: str,
    *,
    cwd: str | Path,
    session_log: str,
    produced: Callable[[], bool] | None,
    add_dirs: Sequence[str | Path] | None = None,
    max_turns: int | None = None,
    max_budget: float | None = None,
    label: str = "",
    task: str = "",
    hint_select: Callable[[Diagnosis], str] = agent.retry.hint_for,
    repo: str | None = None,
    pr: str | None = None,
    branch: str | None = None,
    config: WorkbenchConfig | None = None,
    effort: Effort | None = None,
    model: str | None = None,
) -> FixResult:
    """Run a phase that edits the workspace, retrying once if it produced nothing.

    ``produced()`` reports whether the pass left anything behind — a checked box
    on a tracking file, for every caller so far — and ``None`` means the caller
    has no such signal, which runs the pass once with no guard. ``max_turns``
    and ``max_budget`` override what the phase resolves to, which is how a
    caller that sized the pass against its own checklist keeps the number it
    already put in the prompt. ``add_dirs`` defaults to ``cwd`` alone; ``label``
    and ``task`` to the phase's own. ``effort`` and ``model`` are the review
    layers above the phase's own resolution — a fix pass running inside a review
    passes what the review was launched with, and one running outside passes
    neither.

    Only phases shaped ``FIX`` may come through here: the retry hints and the
    ``produced()`` contract are both about work landing in the worktree, and a
    read-only review phase belongs to ``review.phases.PhaseRunner``.
    """
    spec = _require_shape(phase, PhaseShape.FIX, "run_fix")

    work_dir = str(cwd)
    turns = agent.phases.phase_turns(phase) if max_turns is None else max_turns
    budget = agent.phases.phase_budget(phase) if max_budget is None else max_budget
    dirs = [str(d) for d in add_dirs] if add_dirs else [work_dir]
    name = label or spec.label
    knobs = _resolved(phase, config, cwd, effort=effort, model=model)

    exit_code = 0
    served = knobs.model or ""

    def invoke(text: str, attempt_turns: int) -> int:
        nonlocal exit_code, served
        inv = agent.backend.AgentInvocation(
            prompt=text,
            cwd=work_dir,
            session_log=session_log,
            add_dirs=dirs,
            max_turns=attempt_turns,
            max_budget=budget,
            model=knobs.model,
            thinking=knobs.thinking,
            provider=knobs.provider,
            compact_at=knobs.compact_at,
            label=name,
            task=task or str(phase),
            repo=repo,
            pr=pr,
            branch=branch,
            phase=str(phase),
            backups=knobs.backups,
        )
        if knobs.backups:
            result = agent.backend.invoke_fix_result(inv)
            exit_code, served = result.exit_code, result.served_model or ""
        else:
            exit_code = agent.backend.invoke_fix(inv)
        return exit_code

    if produced is None:
        invoke(prompt, turns)
        return FixResult(
            exit_code, None, stop=_truncation(session_log), model=served,
        )

    def retry_turns(diagnosis: Diagnosis, original: int) -> int:
        if diagnosis.kind is not DiagnosisKind.MAX_TURNS:
            return original
        return agent.phases.phase_retry_turns(phase, original)

    unproductive = agent.retry.run_guarded(
        invoke, prompt, session_log,
        label=name, max_turns=turns,
        produced=produced, hint_select=hint_select,
        ceiling=spec.retry.ceiling,
        turns_fn=retry_turns,
    )
    return FixResult(
        exit_code, unproductive, stop=_truncation(session_log), model=served,
    )
