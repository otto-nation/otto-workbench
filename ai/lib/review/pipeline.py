"""Pipeline orchestration for review.

Drives the single-agent and multi-phase runs end to end: sequencing the phases
review.steps defines, deciding what a resumed run may skip, consolidating the
session logs, and fetching the PR metadata a run starts from.

The run ends when the review file is written — what happens to the findings
afterwards belongs to review.fix, and removing what the run left behind belongs
to review.gc, which the orchestrator runs once every phase is done.

Two ways every group ends up unreviewed without a single agent running, and
each group carries the reason rather than an absence: ``--no-group`` (or the
effort preset that includes it) and a budget already blown after phase 1. The
merge still runs and reports every group as skipped; the status header says
``partial``. ``--no-synthesis`` is the same claim one phase later: the mechanical
merge is written, synthesis is marked done-and-skipped, and the header must not
read as a clean review of nothing. ``review.outcome`` and ``review.verdict``
word that header; this module is the path that takes it.

A first-round PR that groups into one group runs the single-agent review
instead (`_single_group_prompt`): a lone group has no scan before it and,
when clean, no synthesis or disprove after it, so it would be one pass with none
of the checks the single path always runs. With two or more groups the
whole-PR scan always runs, and a clean group result still reaches synthesis when
that scan reported a concern (`steps.scan_raised_concerns`).

Self-review vs PR mode is decided here too, at ``fetch_metadata`` /
``_with_local_diff``. A self-review reads the worktree: the head SHA and the
changed-file list come from git, never from GitHub. Taking them from the PR
silently drops every unpushed commit — the diff is local but the file list is
not, so the review never opens the files those commits touched. When the branch
already has a PR, its title, body and labels supply context but do not define
the diff; the run logs the local head whenever it differs from the PR's. PR
mode reviews the pushed commits only.
"""

# doc-group: pipeline

from __future__ import annotations

import contextlib
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

import git.client
import core.job_slots
import core.log
import review.behaviours
import review.claims
import review.focus
import review.phase_runs
from agent.diagnosis import Diagnosis, DiagnosisKind
from agent.types import EFFORT_PRESETS
from gh.types import PRContext, PRMetadata
from core.phases import Mode, Phase
from review.paths import phase_log_path, phase_output_path
from gh.pr_data import PRData, fetch_pr_data
from gh.pr_reads import fetch_pr_context, fetch_pr_metadata
from agent.backend import selected_backend
from agent.session import diagnose_missing_output
from review.budget import (
    DERIVED_AREA_RESERVE_BYTES, MIN_DIFF_BYTES, TEMPLATE_OVERHEAD_BYTES,
    chain_ladder_target_bytes, fixed_preflight_bytes, phase_chain_models,
)
from review.collect import diff_section_sizes, fetch_branch_metadata
from review.grouping import (
    GROUP_TIER3, Group, estimate_group_diff_bytes, group_files, merge_smallest_groups,
    unpaired_subjects,
)
from review.overflow import run_with_overflow_recovery
from review.artifacts import MAX_DERIVED_FOCUS, ReviewArtifact, declinable_sids
from review.ingest import ingest_artifact
from review.outcome import _post_process_review, is_complete_review
from review.types import ReviewJob, ReviewType
from review.prompt import PromptTooLarge
from review.prompt_sections import (
    _build_focus_section, _build_issue_section, _build_test_hint_section,
    _is_incremental,
)
from review.registry import build_prompt
from review.phases import PhaseResult, PhaseRunner, _should_disprove
from review.convergence import drop_out_of_delta_nits, prior_ids
from review.steps import (
    _build_group_skips, _carry_forward_prior_findings, _identify_incremental_skips,
    _merge_round, _nothing_new, _phase_disprove, _run_disprove_gate,
    _run_group_phase, _run_holistic_phase, _run_synthesis_or_fallback,
    scan_raised_concerns,
)
from review.retry import GroupFailure, _has_output, _render_reason, _retry_missing_output
from review.state import PIPELINE_SCHEMA_VERSION, PipelineState, _resolve_recovery, _write_pipeline_state

DEFAULT_MAX_COST = 20.0

# Concurrent group agents used to hit 429 rate limits, so the default became
# one. Concurrency does not multiply spend: every group in a phase launches
# before the next gate regardless, so raising it only changes when the money
# is spent, not how much. The count is now taken from the machine's slot pool
# unless --max-parallel pins it, so a second pipeline sees the first one's
# held slots rather than a load average that has not caught up with them.
DEFAULT_MAX_PARALLEL = None

# ceiling: cap of 4 group agents. Upgrade trigger: once the trail shows quota
# diagnoses staying rare at 4 on a busy machine, raise the cap toward the
# core count.
MAX_PARALLEL_CAP = 4
MAX_PARALLEL_FLOOR = 1


@contextlib.contextmanager
def hold_group_workers(
    group_count: int, requested: int | None = None, *, cores: int | None = None,
):
    """Hold the machine slots this group phase runs on, yielding the count.

    A context manager rather than a function returning a number, because the
    slots are *held* for the body: ``job_slots.claim`` releases its flocks in a
    ``finally``, so computing a count and leaving the ``with`` would free the
    capacity before a single agent launched. That is the whole difference from
    the load average this replaces — a reading cannot lag when there is no
    reading, but only while the claim is open.

    Wrapped once around the entire fan-out, never per worker. ``claim`` mutates
    ``os.environ`` and is not thread-safe, so two workers claiming would race
    the marker, and the first to finish would drop flocks its siblings were
    still running on.

    ``want`` stays at the cap rather than the group count or the pool size: an
    idle 18-core machine would otherwise grant 17, and the ``ceiling:`` on
    ``MAX_PARALLEL_CAP`` would be a lie. An explicit ``--max-parallel`` skips
    the pool entirely, the way ``TEST_JOBS`` does on the test runner.

    Prints the choice because an invisible wait is indistinguishable from a
    slow model, and a run sized down by another process looks exactly like a
    slow one unless something says so.
    """
    if requested is not None:
        workers = min(requested, group_count)
        core.log.info(f"Group parallelism: {workers} worker(s) — set by --max-parallel")
        yield workers
        return

    if cores is None:
        cores = os.cpu_count() or 1
    want = min(group_count, MAX_PARALLEL_CAP)
    with core.job_slots.claim(
        want, MAX_PARALLEL_FLOOR, cores, command="pr review (group phase)",
    ) as granted:
        workers = min(granted, want)
        core.log.info(
            f"Group parallelism: {workers} worker(s) "
            f"(pool granted {granted} of {want}, capped at {MAX_PARALLEL_CAP})"
        )
        yield workers


# ── Review pipelines ──────────────────────────────────────────────────────────


def run_single_agent(
    job: ReviewJob, disprove: bool | None = None, *, prompt: str | None = None,
):
    runner = PhaseRunner(job, Phase.SINGLE)
    max_turns = runner.max_turns
    # Both this path and `_single_group_prompt` compute
    # `PhaseRunner(job, Phase.SINGLE).max_turns` the same way, because the
    # prompt embeds the turn count.
    if prompt is None:
        try:
            prompt = build_prompt(Phase.SINGLE, job, max_turns=max_turns)
        except PromptTooLarge as exc:
            # The single-agent run is the whole review — there is no second phase
            # to fall back on and nothing written yet to salvage, so this exits
            # rather than degrading. A PR this size wants the multi-phase path,
            # which splits it into groups small enough to prompt.
            core.log.error(f"Review cannot be prompted: {exc}")
            core.log.dim(
                "Re-run at an effort level that reviews this PR in groups.")
            sys.exit(1)
    label = f"branch {job.pr.head}" if job.mode == Mode.SELF else f"PR #{job.pr_number} ({job.pr.title})"
    core.log.info(f"Running review agent on {label}...")
    core.log.blank()
    output = phase_output_path(job.review_file, Phase.SINGLE)
    # Emptied, not just created: a resumed run's earlier attempt must not read
    # as this agent having written.
    Path(output).write_text("")

    # `rc` tracks the latest attempt so the failure message below reports the
    # retry's exit code, not the first attempt's. `sent` is the prompt the last
    # invocation actually ran — an overflow rebuild replaces it, and repair
    # must quote that text rather than the original.
    rc = 0
    sent = prompt

    def invoke(text: str, turns: int) -> int:
        nonlocal rc, sent
        sent = text
        rc = runner.invoke(text, turns)
        return rc

    diagnosis = run_with_overflow_recovery(
        prompt,
        invoke=lambda text: invoke(text, max_turns),
        after=lambda text: _retry_missing_output(
            invoke, text, job.session_log, output,
            label="Review agent", max_turns=max_turns,
        ),
        has_output=lambda: _has_output(output),
        rebuild=lambda ladder: build_prompt(
            Phase.SINGLE, job, max_turns=max_turns, ladder_bytes=ladder,
        ),
    ).diagnosis

    if not _has_output(output):
        detail = f"exited with code {rc}" if rc != 0 else "completed"
        core.log.error(
            f"review agent {detail} and produced no review file "
            f"({_render_reason(diagnosis)})"
        )
        core.log.dim(f"Session log: {job.session_log}")
        sys.exit(1)

    outcome = ingest_artifact(
        output, sent, invoke, ReviewArtifact,
        diagnose=lambda: diagnose_missing_output(job.session_log, output),
        check=review.claims.writer_check(job),
    )
    if not outcome.ok:
        if outcome.diagnosis is not None:
            core.log.error(
                f"review agent repair failed: {outcome.diagnosis.message}"
            )
        else:
            listed = "; ".join(e.render() for e in outcome.errors)
            core.log.error(f"review agent output rejected: {listed}")
        core.log.dim(f"Session log: {job.session_log}")
        sys.exit(1)
    if outcome.errors:
        review.claims.report_check_failure(outcome.errors, job, stage="single")
    review.phase_runs.record(job, Phase.SINGLE, ran=True)
    # A carried decline is believed only for a finding the prior round held (D19).
    record = outcome.artifact.to_record(
        checkbox=job.mode is Mode.SELF, declinable=declinable_sids(job.prior, job.reply_threads),
        trail=job.trail,
    )
    record = replace(
        record,
        focus=review.focus.covered(
            job.focus, outcome.artifact.focus, [f["path"] for f in job.pr.files]),
        claims=review.claims.claims_of(job, outcome),
        behaviours=review.behaviours.behaviours_of(job, outcome),
    )
    if _is_incremental(job):
        record = drop_out_of_delta_nits(record, job.preflight.delta_files, prior_ids(job)).record
    # Runs after the out-of-delta nit drop and before disprove; order matters (see review.claims docstring).
    record = review.claims.settle(job, record)
    if _should_disprove(job, disprove):
        run = _phase_disprove(job, record)
        record = run.record
        if run.result.log:
            _write_session_log(job, [job.session_log, run.result.log])
    else:
        review.phase_runs.record(job, Phase.DISPROVE, ran=False, reason="gate off")
    _post_process_review(job, record)


def _group_log_paths(job: ReviewJob, group_count: int) -> list[str]:
    return [
        phase_log_path(job.review_file, Phase.GROUP, i)
        for i in range(1, group_count + 1)
    ]


def _read_existing_logs(log_paths: list[str]) -> str:
    parts = []
    for log_path in log_paths:
        p = Path(log_path)
        if p.exists():
            parts.append(p.read_text())
    return "".join(parts)


def _consolidate_logs(
    job: ReviewJob,
    holistic_log: str, group_count: int, synthesis_log: str,
    disprove_log: str = "",
):
    group_logs = _group_log_paths(job, group_count)
    all_logs = group_logs[:]
    if holistic_log:
        all_logs.insert(0, holistic_log)
    if synthesis_log:
        all_logs.append(synthesis_log)
    if disprove_log:
        all_logs.append(disprove_log)
    _write_session_log(job, all_logs)


def _write_session_log(job: ReviewJob, log_paths: list[str]) -> None:
    try:
        Path(job.session_log).write_text(_read_existing_logs(log_paths))
    except OSError:
        pass


def _group_merge_cap(job: ReviewJob) -> int:
    """The most diff a merged group may carry and still fit its prompt.

    The group prompt's ladder target, less what a group prompt spends before
    its diff: the template and the project context no lever can cut. File
    contents and the delta are levers the ladder pulls first, so they are not
    reserved here. Every profile is charged although a group renders only the
    ones matching its files, which errs toward stopping a merge early. The
    focus section, the issue section, the test hint, and the reserved room for
    areas phase 1 has not yet derived are fixed overhead per group prompt.

    Never below `MIN_DIFF_BYTES`: a repo whose fixed context alone fills the
    target still gets groups the ladder can floor, rather than no merges at
    all.
    """
    models = phase_chain_models(Phase.GROUP, job.model or None, job.config)
    pf = job.preflight
    fixed = TEMPLATE_OVERHEAD_BYTES
    if pf is not None:
        fixed += fixed_preflight_bytes(
            pf.instructions_md, pf.architecture_md, pf.review_checklists,
            pf.review_profiles,
        )
    fixed += len(_build_focus_section(job.focus).encode())
    fixed += len(_build_issue_section(job.issue_link, job.issue_context).encode())
    fixed += len(_build_test_hint_section(unpaired_subjects(job.pr.files)).encode())
    if review.focus.needs_derived(job.focus):
        # ceiling: a flat reserve for areas phase 1 has not derived yet, because
        # this cap is computed before that phase runs. Upgrade trigger: once the
        # merge runs after phase 1, measure the adopted areas instead.
        fixed += MAX_DERIVED_FOCUS * DERIVED_AREA_RESERVE_BYTES
    return max(MIN_DIFF_BYTES, chain_ladder_target_bytes(models, selected_backend(), cwd=job.wt_path) - fixed)


def _single_group_prompt(
    job: ReviewJob, group_count: int, incremental: bool,
) -> str | None:
    """The run's one SINGLE prompt, or None when this run does not qualify.

    A lone group has no scan before it and, when clean, no synthesis or disprove
    after it: one agent's pass would be the whole review with none of the checks
    `run_single_agent` always runs. Only a first-round review qualifies, since an
    incremental round carries prior findings the multi-phase state tracks, and
    only when the single prompt fits — `run_single_agent` exits on an over-budget
    prompt, where the group path would have degraded instead. `--no-group` keeps
    the multi path, which is what reports the skipped phase.

    This is the run's one SINGLE build; `run_single_agent` sends it as is.
    """
    if group_count != 1 or incremental or Phase.GROUP in job.skipped:
        return None
    try:
        return build_prompt(
            Phase.SINGLE, job, max_turns=PhaseRunner(job, Phase.SINGLE).max_turns)
    except PromptTooLarge:
        return None


def run_multi_phase(
    job: ReviewJob, max_parallel: int | None = DEFAULT_MAX_PARALLEL,
    max_cost: float = DEFAULT_MAX_COST,
    max_groups: int | None = None,
    disprove: bool | None = None,
):
    groups = group_files(job.pr)
    effective_max_groups = max_groups or EFFORT_PRESETS[job.effort].max_groups
    group_cap = _group_merge_cap(job)
    collected_diff = job.preflight.diff if job.preflight else ""

    # Scanned once: the merge loop asks for every candidate pair each round.
    section_sizes = diff_section_sizes(collected_diff) if collected_diff else None

    def _group_diff_bytes(group: Group) -> int:
        if section_sizes is not None:
            return sum(section_sizes.get(f, 0) for f in group.files)
        return estimate_group_diff_bytes(group)

    groups = merge_smallest_groups(
        groups, effective_max_groups,
        max_diff_bytes=group_cap, group_diff_bytes=_group_diff_bytes,
    )

    if not job.include_generated:
        before = len(groups)
        groups = [g for g in groups if g.name != GROUP_TIER3]
        if len(groups) < before:
            core.log.info("Skipping tier3-generated group (use --generated to include)")

    group_count = len(groups)

    incremental = _is_incremental(job)

    core.log.info(f"Large PR ({job.pr.total_lines} lines, {job.pr.changed_files} files) — {group_count} file groups")

    incremental_skips: set[int] = set()
    carried = None

    if incremental:
        incremental_skips = _identify_incremental_skips(
            groups, job.preflight.delta_files,
        )
        if incremental_skips:
            affected = group_count - len(incremental_skips)
            core.log.info(
                f"Incremental: {affected}/{group_count} groups affected, "
                f"{len(incremental_skips)} unchanged (findings carried forward)"
            )
            carried = _carry_forward_prior_findings(
                job.prior, groups, incremental_skips,
            )

    recovery = _resolve_recovery(job, groups)
    if recovery.already_complete:
        core.log.info("Review already complete — use --force to re-run from scratch")
        return

    # A prior multi-phase attempt (recovery.state) finishes as the multi-phase
    # run it was; only a fresh run is redirected.
    prompt = (
        _single_group_prompt(job, group_count, incremental)
        if recovery.state is None else None
    )
    if prompt is not None:
        core.log.info(
            "One group covers the whole PR — running the single-agent review "
            "(claims check and disprove) instead of a lone group pass")
        review.phase_runs.handed_to_single(job)
        run_single_agent(job, disprove=disprove, prompt=prompt)
        return

    cost_so_far = recovery.cost_so_far
    skip_groups = recovery.skip_groups
    state = recovery.state

    if state is None:
        state = PipelineState(
            head_sha=job.pr.head_sha,
            group_names=[g.name for g in groups],
            review_type=ReviewType.of(incremental),
            prior_sha=job.preflight.prior_head_sha if incremental else "",
            skipped_groups=sorted(incremental_skips),
            schema_version=PIPELINE_SCHEMA_VERSION,
            focus=list(review.focus.user_areas(job.focus)),
        )
        _write_pipeline_state(job, state)

    group_skips = _build_group_skips(incremental_skips, skip_groups)

    # ── Phase 1: Scout/Holistic ─────────────────────────────────────────────
    holistic = _run_holistic_phase(job, group_count, state, incremental)
    cost_so_far += holistic.cost
    if holistic.artifact is not None:
        job.focus = review.focus.adopt(
            job.focus, holistic.artifact.focus,
            [f["path"] for f in job.pr.files],
        )

    # ── Phase 2: Groups ───────────────────────────────────────────────────────
    # Two ways every group ends up unreviewed without a single agent running,
    # and each group carries the reason rather than an absence: the merge and
    # the failures table both report what happened, and "no output" from a
    # deliberate skip reads the same as one from a crash.
    unrun: Diagnosis | None = None
    if Phase.GROUP in job.skipped:
        core.log.warn("Group phase skipped (--no-group) — the review will be partial")
        unrun = Diagnosis(DiagnosisKind.SKIPPED, detail="--no-group")
    elif cost_so_far > max_cost:
        core.log.warn(f"Budget exceeded after holistic phase (${cost_so_far:.2f}/${max_cost:.2f}) — skipping groups")
        unrun = Diagnosis(DiagnosisKind.BUDGET_EXCEEDED)

    if unrun:
        group_outputs: list[str] = []
        failed_groups: list[GroupFailure] = [
            GroupFailure(g.name, unrun) for g in groups
        ]
    else:
        # The claim spans the whole phase, retries included: _run_group_phase
        # re-runs failed groups after its pool exits, and those agents are the
        # same load as the first attempt.
        with hold_group_workers(group_count, max_parallel) as workers:
            group_phase = _run_group_phase(
                job, groups, group_count, holistic.content, workers,
                group_skips, state,
            )
            group_outputs, failed_groups = group_phase.outputs, group_phase.failures
            cost_so_far += group_phase.cost

    review.phase_runs.record_group_phase(
        job, unrun=unrun, group_skips=group_skips)

    # ── Phase 3: Merge ───────────────────────────────────────────────────────
    merged = _merge_round(job, group_outputs[:], failed_groups,
                          tuple(g.name for g in groups),
                          declinable=declinable_sids(job.prior, job.reply_threads))

    if carried:
        merged = merged.carry(carried.record)

    # Decided once, for the two phases that would otherwise re-read the round:
    # synthesis has nothing to add, and the gate nothing new to challenge.
    settled = _nothing_new(job, merged, failed_groups)

    # ── Phase 4: Synthesis ───────────────────────────────────────────────────
    n_skipped = len(incremental_skips)
    if recovery.resume_at_gate and is_complete_review(job.review_file):
        # The prior run synthesised cleanly and only the gate is outstanding, so
        # the review on disk is the one this run would write again. Re-checking
        # the file keeps the plan honest about a review deleted between runs.
        core.log.info("Synthesis — the prior run's review stands, resuming at the gate")
        review.phase_runs.record(
            job, Phase.SYNTHESIS, ran=True, reason="resumed from prior attempt")
        synthesis = PhaseResult()
    else:
        synthesis = _run_synthesis_or_fallback(
            job, state, holistic.content, group_count,
            merged, failed_groups, n_skipped, cost_so_far, max_cost,
            settled=settled, scan_flagged=scan_raised_concerns(holistic.artifact),
        )
    cost_so_far += synthesis.cost

    # ── Phase 4.5: Disprove-it gate ─────────────────────────────────────────
    disprove_result = _run_disprove_gate(
        job, state, disprove, cost_so_far, max_cost, settled=settled)

    # ── Consolidate logs ─────────────────────────────────────────────────────
    # Removing what this run leaves behind is the orchestrator's, not the
    # pipeline's: phases run after this function returns. See
    # `review.gc.cleaned_on_success`.
    _consolidate_logs(
        job, holistic.log, group_count, synthesis.log,
        disprove_log=disprove_result.log,
    )


def _with_local_diff(pr: PRMetadata, local: PRMetadata) -> PRMetadata:
    """PR narrative over the worktree's own diff surface.

    Self-review reads files out of the worktree, so the SHA and changed-file
    list have to come from git. Taking them from GitHub silently drops every
    unpushed commit: the diff is local but the file list is not, so the review
    never opens the files those commits touched.
    """
    if pr.head_sha != local.head_sha:
        core.log.info(
            f"Reviewing local HEAD {git.client.abbrev(local.head_sha)} "
            f"(PR head is {git.client.abbrev(pr.head_sha)})"
        )
    return replace(
        pr,
        head=local.head,
        head_sha=local.head_sha,
        additions=local.additions,
        deletions=local.deletions,
        changed_files=local.changed_files,
        files=local.files,
    )


@dataclass(frozen=True)
class RunContext:
    """What a review run starts from: the PR, its narrative, and its raw data.

    `data` is None for a self-review, which has no PR behind it to fetch.
    """

    pr: PRMetadata
    context: PRContext
    data: "PRData | None"


def fetch_metadata(
    repo: str, pr_number: str, mode: Mode, wt_path: str, pin_sha: str = "",
    base: str = "",
) -> RunContext:
    """Everything a review run needs to know about what it is reviewing.

    `mode` decides where that comes from: a self-review of an unopened branch
    reads the work tree at `wt_path` alone, and every other case reads the PR
    `repo`/`pr_number` names, pinned to `pin_sha` when one is given.

    `base` is the branch to measure against, already resolved by the caller
    through `pr.context.base_branch`, and it wins over the `baseRefName` read
    here. Normally the two agree: the ladder's second rung *is* GitHub's base,
    read by whichever call resolved the context. Where they differ, the
    caller's is the one the supersession gate already measured against, and a
    run whose gate and diff disagree about the base is worse than either answer
    on its own — it refuses over commits it then declines to review.

    Empty means the caller resolved nothing, and each path falls back to what
    it did before there was a ladder to consult.
    """
    if mode == Mode.SELF and not pr_number:
        core.log.info("Gathering branch metadata...")
        return RunContext(fetch_branch_metadata(wt_path, base or None), PRContext(), None)
    core.log.info("Fetching PR data...")
    if mode == Mode.SELF:
        # Sequential: the local read needs the PR's base branch to pick its range.
        pr = fetch_pr_metadata(repo, pr_number)
        pr = replace(pr, base=base) if base else pr
        return RunContext(
            _with_local_diff(pr, fetch_branch_metadata(wt_path, pr.base)), PRContext(), None,
        )
    with ThreadPoolExecutor(max_workers=2) as pool:
        pr_future = pool.submit(fetch_pr_metadata, repo, pr_number, pin_sha, wt_path)
        pd_future = pool.submit(fetch_pr_data, repo, pr_number)
        pr_data = pd_future.result()
        ctx = fetch_pr_context(repo, pr_number, pr_data)
        pr = pr_future.result()
        return RunContext(replace(pr, base=base) if base else pr, ctx, pr_data)
