"""Task-agnostic evaluation plumbing.

An eval case is a corpus directory with a manifest. The manifest's `task` field
picks how the case is run and scored; everything here is what is common to all
tasks — the fixture repo, the run options, the artifacts a run leaves behind.

The field is optional and defaults to `review`, so a manifest written before
tasks existed keeps working.

| Task | What the case holds | How it is scored |
|---|---|---|
| `review` | Source with planted defects, plus the findings expected of a reviewer | Recall, precision, and severity accuracy against those expectations |
| `ci-fix` | A repo whose check fails, plus a `verify` command | Binary — the check passes after the fix agent runs, or it does not |
| `skill` | A scenario, the `SKILL.md` to drive it with, and stubbed CLIs | The command trace — required calls in order, forbidden calls absent |
| `disprove` | A repo and planted findings, each marked real or false | Share of false findings falsified, and share of real findings kept |
| `synthesis` | A repo and the findings its groups wrote, each marked keep or drop | Share of drop findings removed, and share of keep findings carried |
| `verify` | A repo, a fix pass's uncommitted edits to it, and claimed fixes each marked holds or broken | Share of broken fixes not called verified, and share of good fixes called verified |
| `plan-review` | A repo, a `plan.md` with planted defects (or none), and the defects' kinds and anchors | Share of planted defects named, and share of reports that name one |

Every case needs a `src/` directory: it is copied into the throwaway git repo
that becomes the run's `cwd`, and a case without one is skipped. That repo is
built at run time, so its commit shas are not knowable when a case is authored;
a case that needs to cite the commit it is standing on reads it back with
`fixture_head_sha` rather than spelling a literal that no commit will have.

`EVAL_CASE_BUDGET` bounds a single case's run. It is a deadline on work that
could reasonably keep going rather than a bound on a subprocess that should
already have answered, which is why it sits outside the `timeouts` table.

A run reports a `RunOutcome`, and only `MEASURED` is a number. An invocation
that died before the agent did any work produces empty artifacts, which score as
recall 0 and are indistinguishable in the results from a genuine miss — one bad
backend window then replaces a good baseline with zeros. `outcome_for` names that
case from the usage: nothing billed, regardless of exit code. A non-zero exit
with no spend is a dead backend; an exit 0 with no spend is the CLI refusing to
start.

Task implementations live in `eval_scoring_<task>.py` and are resolved lazily so
that adding a task does not make every other task's dependencies load.

Each task names the production `Phase` it measures (review: `single`, ci-fix:
`ci_fix`, skill: `comments_fix`, disprove: `disprove`, verify: `fix_verify`, synthesis: `synthesis`, plan-review: `disprove`, borrowed until a plan-review phase exists). With `--models` omitted,
`resolved_model` picks that phase's model through `agent.phases.phase_model`
before the run, so results are labelled with the id that served them rather
than `(default)`, and the eval measures what production runs instead of the backend's interactive
default. `--models` still wins when given.
"""

# doc-group: eval

from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Protocol

import agent.phases
import core.proc
import core.timeouts
from agent.usage import SessionUsage
from core.phases import Phase
from eval.scoring import RunOutcome, ScoringResult

DEFAULT_TASK = "review"

# The two branches every fixture repo is built from. Named rather than spelled
# at each step because `create_temp_repo` has to state the trunk twice — once to
# create it, once to pin `origin/HEAD` back to it — and the whole bug this pair
# prevents is those two answers disagreeing about which branch is trunk.
TRUNK_BRANCH = "main"
CASE_BRANCH = "eval"

# Inherited git env vars point at the *calling* repo. A fixture repo built with
# them set silently becomes a worktree of this checkout.
_GIT_ENV_SANITIZE = [
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
    "GIT_CEILING_DIRECTORIES", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
]


# Seconds one eval case gets before it is scored as a failure. Not a tier from
# `timeouts`: those bound a subprocess that should have answered by now, while
# this is a budget for an agent that could reasonably keep working — the number
# says how long a case is worth, and `--timeout` exists so a slow model can be
# given more. The eval job's own `timeout-minutes` is the real backstop.
EVAL_CASE_BUDGET = 300


@dataclass(frozen=True)
class RunOptions:
    """Everything a task needs from the command line, model included."""
    model: str = ""
    effort: str = "low"
    timeout: int = EVAL_CASE_BUDGET
    verbose: bool = False
    # Which rule prefix this run is served. Inert for review and skill tasks:
    # only ci-fix invokes a fix agent, so only ci-fix reads it.
    condition: str = "full"
    # Where this run's operator rule prefix is served from, empty to inherit
    # the operator's own. Backend-neutral: the agent layer maps it.
    rules_home: str = ""


def outcome_for(usage: SessionUsage) -> RunOutcome:
    """Classify a completed invocation from what it spent.

    Work is usage. An agent that ran, worked, and gave up still spent tokens
    or money, and that is a real result even when it exits non-zero. Zero
    usage is an invocation that never did any work: a dead backend, or the
    CLI refusing to start, printing a notice, billing nothing and exiting 0.
    Averaging that in as a zero score is how a fake-green arm poisons a
    baseline. Exit code is not consulted: a zero-token exit-0 run is NOT_RUN.
    """
    if usage.cost > 0 or usage.total_tokens > 0:
        return RunOutcome.MEASURED
    return RunOutcome.NOT_RUN


@dataclass
class RunArtifacts:
    """What one run left behind, for the scorer and for cleanup."""
    exit_code: int = 0
    usage: SessionUsage = field(default_factory=SessionUsage)
    temp_dirs: list[str] = field(default_factory=list)
    # Task-specific outputs: findings for review, command results for ci-fix.
    data: dict = field(default_factory=dict)
    # Defaults to MEASURED so a task that never classifies keeps today's
    # behaviour rather than silently reporting every run as unmeasured.
    outcome: RunOutcome = RunOutcome.MEASURED

    @property
    def measured(self) -> bool:
        return self.outcome is RunOutcome.MEASURED


class EvalTask(Protocol):
    name: str
    # The production Phase this task measures. Omitted `--models` resolves
    # through `agent.phases.phase_model` for this phase so the eval pins the
    # same model production uses, rather than Pi's interactive defaultModel.
    phase: Phase

    def run(self, case_dir: Path, opts: RunOptions) -> RunArtifacts:
        ...

    def score(self, artifacts: RunArtifacts, manifest: dict) -> ScoringResult:
        ...


def clean_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in _GIT_ENV_SANITIZE:
        env.pop(key, None)
    return env


def _copy_into(src_dir: Path, dest_dir: Path) -> None:
    for item in src_dir.iterdir():
        dest = dest_dir / item.name
        if item.is_dir():
            shutil.copytree(item, dest)
        else:
            shutil.copy2(item, dest)


def _git_step(git: list[str], step: list[str], env: dict[str, str]) -> None:
    """Run one step of the fixture build, raising with git's own account of a failure.

    `UNBOUNDED` rather than a tier: `init`, `commit` and `fetch` run whatever
    hooks the machine's git config installs, and they operate on a copy as large
    as the case. A bound here would turn a big case, or a thorough hook, into a
    fixture that cannot be built.

    When git gave no account — a loaded machine kills these steps outright, and
    a killed process writes nothing — `proc.failure_message` names the signal
    instead, so a fixture that could not be built is not read as a repo git
    objected to.

    `proc.run` rather than `git.client`: the client has no `env` parameter, and
    the whole point here is running with the inherited `GIT_DIR` and friends
    stripped. It also derives its bound from the subcommand, which would put
    `init` and `remote add` on `LOCAL`.
    """
    r = core.proc.run(git + step, env=env, timeout=core.timeouts.UNBOUNDED)
    if not r.ok:
        raise RuntimeError(core.proc.failure_message(f"git {' '.join(step)} failed", r))


def create_temp_repo(src_dir: str, prefix: str = "eval-") -> str:
    """Copy a case's sources into a throwaway git repo with an `eval` branch.

    The repo is its own `origin`, and the fetch that wires that up runs while
    `eval` is checked out — so git creates `origin/HEAD` pointing at
    `origin/eval`. Every consumer resolves trunk from that symref first, which
    made the review pipeline diff `origin/eval..HEAD`, find nothing, and write a
    review saying the branch had no changes. The case then scored recall 0 on a
    run that exited cleanly and spent full price, so it read as a model that
    found nothing rather than a fixture that showed it nothing.

    `set-head` pins the symref to the branch this function actually forked from.
    """
    tmpdir = tempfile.mkdtemp(prefix=prefix)
    env = clean_env()
    git = [
        "git", "-C", tmpdir,
        "-c", "user.email=eval@eval.local",
        "-c", "user.name=eval",
    ]
    steps = [
        ["init", "-b", TRUNK_BRANCH],
        ["commit", "--allow-empty", "-m", "initial"],
        ["checkout", "-b", CASE_BRANCH],
    ]
    for step in steps:
        _git_step(git, step, env)

    _copy_into(Path(src_dir), Path(tmpdir))

    for step in (["add", "-A"], ["commit", "-m", "add buggy code"],
                 ["remote", "add", "origin", tmpdir], ["fetch", "origin"],
                 ["remote", "set-head", "origin", TRUNK_BRANCH]):
        _git_step(git, step, env)

    return tmpdir


def fixture_head_sha(repo_dir: str) -> str:
    """The sha of the commit `create_temp_repo` left at the case branch's tip.

    A fixture repo is built at run time, so a case author cannot know the sha of
    the commit their scenario is standing on — which is how three `pr-comments`
    fixtures came to cite a placeholder `a1b2c3d` that no commit has. This is
    the value a case cites instead, resolved once the repo exists.

    `clean_env` is load-bearing rather than tidiness: `GIT_DIR` takes precedence
    over `-C` discovery, so an inherited one makes this read the *calling*
    checkout's HEAD. That sha resolves, so nothing downstream can tell it is the
    wrong repo's — a quieter failure than the placeholder it replaces.

    `proc.run` rather than `git.client`, for the reason `_git_step` gives: the
    client has no `env` parameter. `LOCAL` rather than `UNBOUNDED` because this
    reads a ref instead of running the hooks a build step runs.

    Raises rather than returning "" on failure. An empty sha substituted into a
    stub rule's `match` produces a rule that can never fire — the failure
    `check_group` exists to prevent — and into stub text it produces a fixture
    citing nothing at all.

    ceiling: the commit this names is titled "add buggy code", which is not what
    a case whose stubs describe a *fix* commit would have called it, so a session
    reading the subject rather than resolving the sha still sees a mismatch. The
    subject is hard-coded and shared by all three tasks. Upgrade trigger: if a
    graded run declines to act citing the commit's message or contents rather
    than its existence, give `create_temp_repo` a case-supplied subject.
    """
    r = core.proc.run(
        ["git", "-C", repo_dir, "rev-parse", "HEAD"],
        env=clean_env(), timeout=core.timeouts.LOCAL,
    )
    if not r.ok:
        raise RuntimeError(core.proc.failure_message("git rev-parse HEAD failed", r))
    sha = r.stdout.strip()
    if not sha:
        raise RuntimeError(f"git rev-parse HEAD printed no sha in {repo_dir}")
    return sha


def task_name(manifest: dict) -> str:
    """The task a manifest declares. Absent means review — the field is additive."""
    return manifest.get("task") or DEFAULT_TASK


def _review_task() -> EvalTask:
    from eval.scoring_review import ReviewTask
    return ReviewTask()


def _cifix_task() -> EvalTask:
    from eval.scoring_cifix import CiFixTask
    return CiFixTask()


def _skill_task() -> EvalTask:
    from eval.scoring_skill import SkillTask
    return SkillTask()


def _disprove_task() -> EvalTask:
    from eval.scoring_disprove import DisproveTask
    return DisproveTask()


def _synthesis_task() -> EvalTask:
    from eval.scoring_synthesis import SynthesisTask
    return SynthesisTask()


def _verify_task() -> EvalTask:
    from eval.scoring_verify import VerifyTask
    return VerifyTask()


def _plan_review_task() -> EvalTask:
    from eval.scoring_plan_review import PlanReviewTask
    return PlanReviewTask()


_TASK_FACTORIES = {
    DEFAULT_TASK: _review_task,
    "ci-fix": _cifix_task,
    "skill": _skill_task,
    "disprove": _disprove_task,
    "verify": _verify_task,
    "synthesis": _synthesis_task,
    "plan-review": _plan_review_task,
}


def get_task(name: str) -> EvalTask:
    if name not in _TASK_FACTORIES:
        known = ", ".join(sorted(_TASK_FACTORIES))
        raise KeyError(f"unknown eval task {name!r} — known tasks: {known}")
    return _TASK_FACTORIES[name]()


class EvalModelUnset(ValueError):
    """No `--models` and no configured model for the task's phase."""


def _unset(task: EvalTask) -> EvalModelUnset:
    return EvalModelUnset(
        f"no model for the {task.phase} phase: pass --models, or set the "
        "phase's models.<tier> or WORKBENCH_AI_MODEL so the results can be "
        "labelled with the model that served them"
    )


def resolved_model(task: EvalTask, explicit: str) -> str:
    """The model *task* runs, as the label its results are filed under.

    *explicit* when given, else its production phase's. The one rule for an
    omitted `--models`, read both where the run labels its results and, through
    `resolved_settings`, where the task invokes the agent, so the label and the
    model that served it cannot disagree. Resolving through `agent.phases`
    pins what production uses rather than falling through to the backend's
    interactive default — and when production configures nothing, there is no
    model to label the results with, so this raises `EvalModelUnset`.

    The label is the id, with the level when the reference writes one: one
    model at two levels is two results. The provider is left out, so a model
    the tiers now name with its provider still files under the baseline its
    bare id was recorded as.
    """
    resolved = agent.phases.resolve_phase_model(task.phase, explicit or None, allow_light=True)
    if resolved is None:
        raise _unset(task)
    ref = resolved.ref
    return f"{ref.id}:{ref.level}" if ref.level else ref.id


def resolved_settings(task: EvalTask, explicit: str) -> agent.phases.PhaseSettings:
    """Model, provider and thinking level for invoking *task* (see `resolved_model`)."""
    settings = agent.phases.phase_settings(task.phase, explicit or None, allow_light=True)
    if settings.model is None:
        raise _unset(task)
    # A benchmark of model A must not record model B's score under A, so an eval
    # run never fails over, whatever the tier lists.
    return replace(settings, backups=())
