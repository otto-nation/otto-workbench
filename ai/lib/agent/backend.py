"""AI backend abstraction layer.

Dispatches preflight(), prompt(), invoke_agent(), and invoke_fix() to the
correct backend (Claude Code CLI or Pi CLI), selected by the AI_BACKEND env var
or the ``agent.backend`` config key.

There is no default. Both CLIs are installable and either is a plausible choice,
so a machine that has not said which one it runs is unknown rather than assumed
— the same reasoning that leaves ``issues.provider`` unset rather than guessing
Linear. A default here is not a convenience: it silently sends every review, fix
and rebase-resolve to one vendor's CLI, with its flags, its auth and its billing,
and the only symptom is that the other one was never called. Dispatch raises
instead, naming both the env var and the config key. The env var wins where both
are set, so a one-off run can override the machine's standing choice without
editing config.

Every entry point takes a required `cwd`, because a backend CLI inherits the
launching process's working directory unless it is told otherwise. An agent
given write access would then edit whichever worktree the session happened to
start in rather than the one being operated on. `add_dirs` is not a substitute —
it maps to `--add-dir`, which widens the set of directories the agent may touch
and has no way to narrow it. `prompt()` rejects the call at the signature,
`invoke_agent`/`invoke_fix` raise on an empty or non-existent `cwd`, and a test
fails the build on a new call site that omits it.

Every call made through here appends one record to the usage ledger, so what a
run cost is answerable without instrumenting the call site — see `ai_usage`.

**Failover.** A call carrying ``backups`` (`AgentInvocation.backups`, or the
``backups`` of `prompt_result`) is tried on the next model when the one before
it fails with a provider-side error — quota, overload, a 5xx, or a model the
provider does not serve (`agent.failover` owns which failures those are).
`invoke_agent_result`, `invoke_fix_result` and `prompt_result` return a
`FailoverResult` naming the model that served; `invoke_agent`, `invoke_fix` and
`prompt` are the same calls answering only the exit code and text. Each attempt
is its own ledger row, written from that attempt's own log before the logs of
the attempts before it are merged back in front of it.
"""

# doc-group: backend

from __future__ import annotations

import os
import shutil
import types
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import agent.git_guard
import agent.machine_env
import agent.pi_binary
import agent.usage
import core.errors
import core.log
import core.trail
import git.client
import agent.failover
import agent.retry
from agent.failover import FailoverResult, InvocationOutcome, PromptOutcome
from agent.models import ModelTarget, PhaseChains
# Backend is defined in core.phases so the config layer can type agent.backend
# without importing this module, and re-exported here because this is where
# callers have always read it from.
from core.phases import AgentKind, Backend

ENV_AI_BACKEND = "AI_BACKEND"
CONFIG_KEY_BACKEND = "agent.backend"


class BackendNotSelected(core.errors.OperatorError):
    """Raised when nothing says which CLI to run."""


def _configured_backend() -> Backend | None:
    """The backend named by config, or None when the file does not say.

    Read through load_config_or_default: an unreadable config.yml must not turn
    every AI call into a parse error when the env var already answers the
    question.
    """
    from config.workbench_config import load_config_or_default

    return load_config_or_default().agent.backend


def _raw_configured_backend() -> str | None:
    """The unvalidated ``agent.backend`` value from config, or None when
    absent or the config could not be read at all.

    ``_configured_backend()`` goes through ``load_config_or_default()``,
    whose type coercion treats an unrecognised enum value the same as a
    missing key — both come back as the bare-default config, so a typo'd
    ``backend: cluade`` reaches ``_require_backend()`` looking identical to a
    config that never mentioned ``backend``. This reads the merged dict
    directly, before serde's enum coercion has a chance to discard the raw
    string, so the invalid value can be named in the error the same way an
    invalid ``AI_BACKEND`` already is.
    """
    from config.workbench_config import ConfigError, config_scopes, deep_merge, read_yaml

    merged: dict = {}
    try:
        for scope in config_scopes():
            merged = deep_merge(merged, read_yaml(scope.path))
    except ConfigError:
        return None
    agent_name = merged.get("agent")
    return agent_name.get("backend") if isinstance(agent_name, dict) else None


def selected_backend() -> Backend | None:
    """The selected backend, or None when neither layer names a valid one.

    Returns rather than raises so the callers that only *describe* the
    selection — the usage ledger, the PATH probe in ``is_available``, and the
    prompt builder choosing a write recipe — do not acquire a new failure mode.
    Dispatch is where the absence becomes an error.

    Public because that third caller is outside this module: ``agent.templates``
    has to know which CLI's tools an agent will actually have.

    An unrecognised value is None, not a fallback: a typo'd AI_BACKEND is a
    machine that meant something specific and did not get it.
    """
    raw = os.environ.get(ENV_AI_BACKEND)
    if raw:
        try:
            return Backend(raw)
        except ValueError:
            return None
    return _configured_backend()


def selected_backend_or_claude() -> Backend:
    """``selected_backend()``, falling back to Claude when nothing names one.

    For the callers that describe a write mechanism rather than dispatch one —
    ``agent.templates.build_output_block`` and ``agent.retry.no_write_hint`` —
    and so cannot raise on an unselected backend the way dispatch does. Both
    used to inline this fallback and its lazy import; kept here once so the
    two write-recipe callers cannot drift on which backend an unset one means.
    """
    return selected_backend() or Backend.CLAUDE


def _require_backend() -> Backend:
    """The selected backend, or a failure naming both ways to set it.

    An AI_BACKEND set to an unrecognised value is not the same as one left
    unset: the operator did configure something, just not one of the valid
    names, and the raw value is what tells them what to fix. The same holds
    for agent.backend in config.yml, which _configured_backend() cannot
    surface on its own — see _raw_configured_backend().
    """
    selected = selected_backend()
    if selected is None:
        valid = ", ".join(b.value for b in Backend)
        raw = os.environ.get(ENV_AI_BACKEND)
        if raw:
            raise BackendNotSelected(
                f"{ENV_AI_BACKEND}={raw!r} is not a valid backend "
                f"(expected one of {valid})"
            )
        raw_config = _raw_configured_backend()
        if raw_config:
            raise BackendNotSelected(
                f"{CONFIG_KEY_BACKEND}={raw_config!r} is not a valid backend "
                f"(expected one of {valid})"
            )
        raise BackendNotSelected(
            f"no AI backend selected: set {ENV_AI_BACKEND} or {CONFIG_KEY_BACKEND} "
            f"to one of {valid}"
        )
    return selected


def _ledger_fallback(served: str | None, ask: Callable[[types.ModuleType], str | None]) -> str | None:
    """What to record when the log did not name a value: the backend's answer.

    *served* is the log's own reading; *ask* puts the question to the backend
    module. Asked only when needed, so a log that names its value costs no
    lookup. None rather than raising: this feeds telemetry, and a row without
    the value is better than the measured call failing over it.
    """
    if served:
        return None
    try:
        return ask(_get_module())
    except Exception:  # noqa: BLE001 - telemetry must never break the measured call
        return None


def _record(
    *, entry_point: str, usage: agent.usage.SessionUsage | None, exit_code: int,
    model: str | None, task: str | None, repo: str | None, pr: str | None,
    phase: str | None = None, max_turns: int | None = None,
    branch: str | None = None, thinking: str | None = None,
) -> None:
    """Append one ledger record.

    A missing usage source on a call that succeeded records nothing — an
    absent measurement is more honest than a zeroed one. The same on a call
    that failed is recorded as an unmeasured failure: without the row, a
    crash before the first result record would vanish from the ledger and
    `otto-log stats` could not count it.

    The invocation is read here rather than passed: every process a command
    spawns inherits the trail root, so the row names the command without any
    of the dozen call sites having to thread it.
    """
    if usage is None and exit_code == 0:
        return
    measured = usage is not None
    usage = usage or agent.usage.SessionUsage()
    try:
        agent.usage.record(
            script=core.trail.script_name(), entry_point=entry_point,
            # "unknown" rather than a raise: this is inside the swallow-all
            # below, so raising here would drop the ledger row silently instead
            # of failing loudly, which is the opposite of the intent.
            backend=(sel.value if (sel := selected_backend()) else "unknown"),
            model=model, usage=usage, exit_code=exit_code,
            task=task, repo=repo, pr=pr, phase=phase, max_turns=max_turns,
            branch=branch, invocation=core.trail.inherited_root(),
            provider=_ledger_fallback(usage.served_provider, lambda m: m.ledger_provider()),
            thinking=_ledger_fallback(usage.served_thinking, lambda m: m.ledger_thinking(thinking)),
            measured=measured,
        )
    except Exception:  # noqa: BLE001 - telemetry must never break the measured call
        pass


def _usage_from_log(session_log: str) -> agent.usage.SessionUsage | None:
    """Read usage from a session log, or None when the log carries no result record.

    A log that exists but reports nothing — the agent died before its result record,
    or the backend does not emit one — is unmeasured, not free. Returning zeros here
    would put a $0.00 row in the ledger and understate what the pipeline costs.
    """
    if not session_log or not Path(session_log).is_file():
        return None
    usage = agent.usage.parse_session_log(session_log)
    return usage if usage != agent.usage.SessionUsage() else None


def _get_module() -> types.ModuleType:
    if _require_backend() is Backend.PI:
        import agent.backend_pi
        return agent.backend_pi
    import agent.backend_claude
    return agent.backend_claude


def preflight(chains: PhaseChains, trail, cwd: str) -> bool:
    """Verify the backend can serve each phase's chain of models before any run.

    ``chains`` maps each phase to its ordered chain, primary first; a chain
    with no backups is just its one model. A phase passes when at least one
    member is servable: a primary that fails with a backup behind it warns, and
    only a phase whose every member fails aborts. ``cwd`` is the worktree whose
    tools the run would use, for a backend that has to ask them what they
    serve. Returns False to abort — backends fail open when they cannot tell.

    ``trail`` is a real ``core.trail.Trail``, not a stand-in that records
    decisions: the backends also write ``trail.info`` (Claude and Vertex) and
    ``trail.warn`` (a Pi check that fails open). A command running this outside
    a full run starts one with ``Trail.start(..., record=False)``.
    """
    chains = {phase: [replace(ref, level=None) for ref in chain] for phase, chain in chains.items()}
    models: dict = {}
    for phase, chain in chains.items():
        for ref in chain:
            models.setdefault(ref, []).append(phase)
    failures = _get_module().unservable(models, trail, cwd)
    return agent.failover.settle_preflight(chains, failures, trail, abort_preflight)


def abort_preflight(trail, reason: str) -> None:
    """Log and record one model-preflight failure, so every backend words it alike."""
    core.log.error(f"Cannot start the run: {reason}")
    trail.decision("model_preflight", "aborting run", reason=reason)


def _require_cwd(cwd: str, entry_point: str) -> None:
    """Reject a call that would let the backend CLI pick its own directory.

    Every AI subprocess inherits the interpreter's working directory unless it is
    told otherwise, and this repo is a bare repo with ~23 sibling worktrees — the
    inherited directory is reliably another live branch with uncommitted work that
    the agent can write to. `add_dirs` is not a substitute: it widens the allowed
    set and has no way to narrow it.
    """
    if not cwd:
        raise ValueError(f"agent.backend.{entry_point}() requires a non-empty cwd")
    if not Path(cwd).is_dir():
        raise ValueError(
            f"agent.backend.{entry_point}() cwd is not a directory: {cwd}"
        )


def served_provider() -> str | None:
    """The one provider the selected backend serves, or None when it serves any.

    Only the Claude CLI is pointed at a single provider by its environment; Pi
    takes ``--provider`` per call. A backup naming another provider cannot run
    on it (`agent.failover.servable`), which the run and the review budget both
    ask.
    """
    if _require_backend() is not Backend.CLAUDE:
        return None
    import agent.backend_claude
    return agent.backend_claude.ledger_provider()


def _only_provider(backups: tuple[ModelTarget, ...]) -> str | None:
    """`served_provider`, asked only for a chain that has backups to filter."""
    return served_provider() if backups else None


def _as_prompt_outcome(result) -> PromptOutcome:
    """A backend's reply as a `PromptOutcome`.

    A backend that has not adopted the outcome type still answers with the
    ``(text, code, usage)`` triple, or the older pair; both degrade to
    unmeasured rather than crashing dispatch.
    """
    if isinstance(result, PromptOutcome):
        return result
    if len(result) == 3:
        return PromptOutcome(*result)
    return PromptOutcome(result[0], result[1])


def prompt_result(
    text: str, *, cwd: str, model: str | None = None,
    thinking: str | None = None, provider: str | None = None,
    task: str | None = None, repo: str | None = None, pr: str | None = None,
    backups: tuple[ModelTarget, ...] = (), phase: str | None = None, label: str = "",
) -> FailoverResult:
    """`prompt`, failing over to *backups* in order on a provider-side error.

    Each attempt is recorded as its own usage-ledger row against the model it
    ran, so a failed primary is a visible failure rather than cost folded into
    the backup's. The result names the model whose attempt it is.
    """
    _require_cwd(cwd, "prompt")

    def attempt(target: ModelTarget) -> PromptOutcome:
        outcome = _as_prompt_outcome(_get_module().prompt(
            text, cwd=cwd, model=target.model or None, thinking=target.thinking,
            provider=target.provider,
        ))
        _record(
            entry_point="prompt", usage=outcome.usage, exit_code=outcome.exit_code,
            model=target.model or None, task=task, repo=repo, pr=pr, thinking=target.thinking,
        )
        return outcome

    primary = ModelTarget(model or "", provider, thinking)
    try:
        run = agent.failover.run_chain(
            primary, backups, attempt, label=label or phase or "prompt", phase=phase,
            only_provider=_only_provider(backups),
        )
    except agent.machine_env.MachineEnvUnavailable as err:
        # Not a provider failure: no model would run in an environment that
        # cannot be built, so the chain ends here with nothing recorded.
        core.log.error(f"prompt: {err}")
        return FailoverResult(1)
    return run.result(run.outcome.text)


def prompt(
    text: str, *, cwd: str, model: str | None = None,
    thinking: str | None = None, provider: str | None = None,
    task: str | None = None, repo: str | None = None, pr: str | None = None,
) -> tuple[str, int]:
    """Stateless text-in/text-out. Returns (response_text, exit_code).

    `cwd` is required — see _require_cwd for why it has no safe default.

    `thinking` and `provider` follow the same rule as on `AgentInvocation`.

    The CLI runs under the machine's environment, as an agent does (see
    `agent.machine_env`); when that cannot be built the call returns exit 1
    with an empty reply. A call with no backups to fail over to; see
    `prompt_result` for one with.
    """
    result = prompt_result(
        text, cwd=cwd, model=model, thinking=thinking, provider=provider,
        task=task, repo=repo, pr=pr,
    )
    return result.text, result.exit_code


@dataclass(frozen=True)
class AgentInvocation:
    """Everything a backend needs to run one agent.

    ``provider`` is honoured by the Pi backend and ignored by Claude Code,
    which has no --provider flag. ``thinking`` reaches both: Pi as
    ``--thinking``, Claude Code as ``--effort`` (``agent.backend_claude.effort``).
    ``rules_home`` is the inverse: Claude Code maps it to
    ``CLAUDE_CONFIG_DIR`` and Pi injects it with ``--append-system-prompt``,
    keeping ``--no-context-files``. All three stay on the object so callers
    do not branch on the backend.

    ``compact_at`` is the context ceiling (``context.compact_at``) the caller
    resolved with the model. Claude Code takes it as ``--autocompact``, since
    ``--bare`` reads no user settings; Pi reads its per-model reserves from the
    settings file sync wrote, which is the machine-wide ceiling.

    ``backups`` are the models `invoke_agent_result` and `invoke_fix_result` try,
    in order, after this model fails with a provider-side error; each carries the
    provider and thinking level it runs at. Empty runs the one model.

    ``task``, ``repo``, ``pr`` and ``branch`` are not passed to the backend at all: they
    only label the usage ledger record for this call.

    ``cwd`` is the directory the backend CLI runs in. It carries a default only
    so the ~37 tests that exercise the command builders — where it has no effect
    — need not supply one; ``invoke_agent`` and ``invoke_fix`` reject an empty
    value, and TestAgentCallSitesPassCwd rejects a call site that omits it.
    ``env`` replaces the backend subprocess's environment when set; the eval
    fixture harness uses it to put recording shims ahead of the real CLIs.
    """

    prompt: str
    cwd: str = ""
    # A complete environment for the backend subprocess, or None to inherit the
    # parent's. Not a delta: callers that need one variable changed build the
    # whole mapping, because a partial env silently strips PATH and HOME.
    #
    # Not the last word either: `agent_env` pins the editor variables over
    # whatever this holds, because an agent that can be handed an editor can
    # block forever on one. Nothing else is imposed.
    env: dict[str, str] | None = None
    session_log: str = ""
    # The file the agent's deliverable goes in, when the caller has one. The Pi
    # backend steers on whether *this* path was written rather than on whether
    # any write happened, because a scratch probe under /tmp is not progress
    # toward the output and used to read as if it were. Empty means the caller
    # has no single output file, and any write counts — the prior behaviour.
    output_path: str = ""
    add_dirs: list[str] = field(default_factory=list)
    agent: AgentKind | None = None
    max_turns: int | None = None
    max_budget: float | None = None
    # None or empty: no --model, so the backend's own default serves the call.
    model: str | None = None
    # A plain string rather than `Thinking`: env layers pass operator input
    # through as written (agent.phases.resolve_thinking), and the backend, not
    # this record, decides what a level it does not know means.
    thinking: str | None = None
    provider: str | None = None
    backups: tuple[ModelTarget, ...] = ()
    compact_at: int | None = None
    label: str = ""
    task: str | None = None
    repo: str | None = None
    pr: str | None = None
    branch: str | None = None
    # The phase that sized this call, for the usage ledger. Separate from
    # `task`, which a caller may override to bill a sub-step (lockfile regen)
    # without losing which phase ran.
    phase: str | None = None
    # Where this run's operator rule prefix comes from. Empty inherits
    # whatever the operator already has. Not an env var and not a delta —
    # each backend maps it to its own mechanism. Claude Code sets
    # CLAUDE_CONFIG_DIR to this path at spawn. Pi leaves that unset, keeps
    # --no-context-files, and injects the concatenated Pi-reachable rules as
    # --append-system-prompt of a temp file that still exists when the child
    # starts.
    rules_home: str = ""



def agent_env(inv: AgentInvocation) -> dict[str, str]:
    """The environment an agent subprocess runs under: ``inv.env``, editors pinned.

    An agent holds a shell, so it reaches git with argv this process never
    chose — `-c core.editor=true` protects the git calls the rebase driver
    makes and none of the ones an agent makes for itself. A `git commit`,
    `git rebase --edit-todo` or `git tag -a` from inside a tool call opens the
    operator's editor on a pipe with no terminal and blocks there, and the
    backends run unbounded, so nothing ends it. Pinning the variables is the
    only lever that reaches a command this process does not write.

    Applied to both backends and to every entry point, because which agent
    happens to shell out to git is not a property either backend can know.
    ``None`` still means inherit, as the field documents — the parent's
    environment with the pins over it, not a scrub. That inheritance is a
    snapshot of ``os.environ`` taken when this function runs, not the
    exec-time environment ``Popen(env=None)`` would use; both backends call
    this immediately before ``Popen``, so the two are indistinguishable in
    practice.

    What is inherited is the *machine's* environment, not the repo's: a mise
    config the launching shell or a ``python3`` shim applied is undone, and an
    untrusted one at the agent's ``cwd`` is ignored — see `agent.machine_env`.
    A caller-supplied ``inv.env`` is taken as given; it is already the whole
    environment that caller chose. Raises `MachineEnvUnavailable` rather than
    spawning an agent with the repo's credentials.
    """
    base = agent.machine_env.base_env(inv.cwd) if inv.env is None else inv.env
    return git.client.unattended_env(base)


def _record_invocation(inv: AgentInvocation, *, entry_point: str, exit_code: int) -> None:
    _record(
        entry_point=entry_point, usage=_usage_from_log(inv.session_log),
        exit_code=exit_code, model=inv.model or None,
        task=inv.task, repo=inv.repo, pr=inv.pr,
        phase=inv.phase,
        max_turns=inv.max_turns,
        branch=inv.branch,
        thinking=inv.thinking,
    )


def _run_attempts(
    inv: AgentInvocation, entry_point: str, call: Callable[[AgentInvocation], InvocationOutcome],
    *, throttle=None,
) -> FailoverResult:
    """Run *inv* against its model and then each backup while the failure is the provider's.

    Each attempt is recorded in the usage ledger from *its own* log, before the
    attempts before it are merged back in: `usage_from_records` sums every
    ``result`` record it reads, so a log carrying two attempts would be charged
    to whichever model's row read it. Once the chain ends, the earlier
    attempts' logs are restored in front of the last, so the log a caller
    diagnoses still shows what each attempt did.
    """
    carried: list[str] = []
    started: list[ModelTarget] = []

    def attempt(target: ModelTarget) -> InvocationOutcome:
        attempt_inv = replace(
            inv, model=target.model or None, provider=target.provider, thinking=target.thinking,
            backups=(),
        )
        # The log is read only when a later attempt is about to overwrite it,
        # so a chain that ends on its first attempt never reads it.
        if started:
            carried.append(agent.retry.preserve_log(inv.session_log))
        started.append(target)
        outcome = _as_invocation_outcome(call(attempt_inv))
        _record_invocation(attempt_inv, entry_point=entry_point, exit_code=outcome.exit_code)
        return outcome

    primary = ModelTarget(inv.model or "", inv.provider, inv.thinking)
    try:
        run = agent.failover.run_chain(
            primary, inv.backups, attempt, label=inv.label or inv.phase or entry_point,
            phase=inv.phase, throttle=throttle, only_provider=_only_provider(inv.backups),
        )
    except agent.machine_env.MachineEnvUnavailable as err:
        # Not a provider failure: no model would run in an environment that
        # cannot be built, so the chain ends here with nothing recorded.
        core.log.error(f"{_ENTRY_POINT_NAMES[entry_point]}: {err}")
        return FailoverResult(1)
    if carried and inv.session_log:
        agent.retry.restore_preserved(inv.session_log, "".join(carried))
    return run.result()


# What a refusal names the call, as `invoke_agent` and `invoke_fix` always have.
_ENTRY_POINT_NAMES = {"agent": "invoke_agent", "fix": "invoke_fix"}


def _as_invocation_outcome(result) -> InvocationOutcome:
    """A backend's answer as an `InvocationOutcome`; a bare exit code is one with no error."""
    return result if isinstance(result, InvocationOutcome) else InvocationOutcome(result)


def invoke_agent_result(inv: AgentInvocation, *, throttle=None) -> FailoverResult:
    """`invoke_agent`, failing over to ``inv.backups`` in order on a provider-side error.

    *throttle* is the review's shared `QuotaThrottle`: each candidate waits out
    its own provider's backoff, and a quota failure is reported against it.
    """
    _require_cwd(inv.cwd, "invoke_agent")

    return _run_attempts(inv, "agent", _get_module().invoke_agent, throttle=throttle)


def invoke_agent(inv: AgentInvocation) -> int:
    """Full agent with tool use and JSONL streaming. Returns exit code."""
    return invoke_agent_result(inv).exit_code


def invoke_fix_result(inv: AgentInvocation) -> FailoverResult:
    """`invoke_fix`, failing over to ``inv.backups`` in order on a provider-side error."""
    _require_cwd(inv.cwd, "invoke_fix")

    def call(attempt_inv: AgentInvocation) -> InvocationOutcome:
        base = agent.machine_env.base_env(inv.cwd) if inv.env is None else inv.env
        with agent.git_guard.guarded(base, inv.cwd) as env:
            return _as_invocation_outcome(_get_module().invoke_fix(replace(attempt_inv, env=env)))

    return _run_attempts(inv, "fix", call)


def invoke_fix(inv: AgentInvocation) -> int:
    """Agent with workspace write access, raw output echoed. Returns exit code.

    Every FIX-shaped invocation, verify gates included, runs with a ``git``
    shim first on ``PATH`` (``agent.git_guard``) that refuses mutating
    subcommands in the fix worktree. A caller-supplied ``inv.env`` is still
    the whole environment that caller chose, then guarded: only ``agent_env``
    reads the field, so editor pinning stays as documented there.
    """
    return invoke_fix_result(inv).exit_code


def is_available() -> bool:
    """Check if the selected backend's binary is installed.

    False when nothing selects a backend, rather than raising: the rebase paths
    call this to decide whether to offer AI conflict resolution at all, and they
    already handle "no backend" by carrying on without it. An unselected backend
    is unavailable in exactly the sense they are asking about.

    Pi is asked of `agent.pi_binary`, not PATH: the managed install it prefers
    need not be on PATH at all, which is the ordinary state of a background job.
    """
    selected = selected_backend()
    if selected is Backend.PI:
        return agent.pi_binary.any_installed()
    return selected is not None and shutil.which(selected) is not None


def environment_error(cwd: str) -> str | None:
    """Why the selected backend cannot run in *cwd*, or None when it can.

    Pi resolution consults mise in *cwd*; an untrusted config there is a
    machine problem, not a missing binary. Callers that already checked
    ``is_available`` still need this before they spawn. A missing or
    non-directory *cwd* is not probed: unit tests pass a fake path and the
    binary check already answered. A broken ``agent.pi_extensions`` config is
    reported here too, so a rebase fails before its first conflicted file.
    """
    if not cwd or not Path(cwd).is_dir():
        return None
    if selected_backend() is not Backend.PI:
        return None
    try:
        agent.pi_binary.resolve(cwd=cwd)
        agent.pi_binary.provider_extension_args(cwd)
    except agent.pi_binary.PiUnresolvable as err:
        return str(err)
    return None
