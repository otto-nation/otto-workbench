"""Coverage misses a PR review records at publish, judged later by the verdict.

`required_triage` is the changed-file set a PR review must account for:
delta paths on an incremental run, otherwise every PR file, minus generated
(tier 3) paths. `triage_problems` is the writer's ingest check against that
set (including omitted files). `coverage_gaps` is the one owner of that
comparison against the record's File Triage and requested focus. `_publish`
calls it once and stores the result on `ReviewMeta.coverage_gaps`;
`write_unchanged_review` passes the prior sidecar's gaps through rather than
recomputing, because it carries the prior findings unchanged.

# ceiling: `--repair` keeps the stored coverage_gaps rather than recomputing.
# Upgrade trigger: if `--repair` starts rebuilding triage independently of the group files.
"""

# doc-group: pipeline

from __future__ import annotations

from collections.abc import Sequence

from core.phases import Mode
from review.artifacts import ReviewArtifact
from review.focus import with_run_focus
from review.grouping import classify_tier
from review.ingest import IngestError, IngestErrorKind
from review.prompt_sections import _is_incremental
from review.record import FocusSource, ReviewRecord
from review.types import CoverageGap, CoverageGapKind, ReviewJob



def _norm_path(path: str) -> str:
    """`path` with a leading `./` and surrounding backticks stripped."""
    text = path.strip().strip("`").strip()
    if text.startswith("./"):
        text = text[2:]
    return text


def required_triage(job: ReviewJob) -> tuple[str, ...]:
    """Sorted paths a PR review must have a File Triage entry for.

    Self-reviews return nothing: their contract is `triage: []`, not a
    per-file account. Generated files are never required.
    """
    if job.mode is Mode.SELF:
        return ()
    if _is_incremental(job):
        paths = job.preflight.delta_files
    else:
        paths = [f["path"] for f in job.pr.files]
    required: set[str] = set()
    for path in paths:
        normalised = _norm_path(path)
        if normalised and classify_tier(normalised) != 3:
            required.add(normalised)
    return tuple(sorted(required))


def missing_triage(required: Sequence[str], entries) -> list[str]:
    """Required paths with no triage entry, compared on normalised paths."""
    triaged = {_norm_path(entry.path) for entry in entries}
    return [path for path in required if _norm_path(path) not in triaged]


def triage_problems(
    artifact: ReviewArtifact, required: Sequence[str],
) -> tuple[IngestError, ...]:
    """One error naming every required path with no File Triage entry.

    `required` is `required_triage(job)` — including omitted files. Empty
    `required` (self-review) is a complete triage. Extra entries are not
    errors.
    """
    missing = missing_triage(required, artifact.triage or ())
    if not missing:
        return ()
    return (IngestError(
        IngestErrorKind.MISSING_TRIAGE, 0,
        f"no triage entry for {', '.join(missing)}", at="$.triage",
    ),)


def coverage_gaps(job: ReviewJob, record: ReviewRecord) -> tuple[CoverageGap, ...]:
    """Untriaged required files and requested focus areas with empty coverage.

    Returns nothing for self-reviews. Derived areas do not gate. Called after
    `with_run_focus` so a record that carried no focus still sees this run's
    requested areas.
    """
    if job.mode is Mode.SELF:
        return ()
    gaps: list[CoverageGap] = [
        CoverageGap(kind=CoverageGapKind.UNTRIAGED, subject=path)
        for path in missing_triage(required_triage(job), record.triage or ())
    ]
    for area in record.focus:
        if area.source is not FocusSource.USER or area.coverage:
            continue
        subject = f"{area.id} ({area.title})" if area.title else area.id
        gaps.append(CoverageGap(kind=CoverageGapKind.FOCUS_UNASSESSED, subject=subject))
    return tuple(gaps)


def has_coverage_gaps(job: ReviewJob, record: ReviewRecord) -> bool:
    """Whether publishing *record* as-is would leave coverage gaps.

    Applies `with_run_focus` before `coverage_gaps` — the exact sequence
    `_publish` runs — so synthesis-skip gates and the verdict gate agree.
    """
    return bool(coverage_gaps(job, with_run_focus(record, job.focus)))
