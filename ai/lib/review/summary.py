"""The machine-readable summary of a finished review, and its human rendering.

`review` prints a `REVIEW_SUMMARY:{json}` line that `pr` and the review
listing parse back, so this is the one place the summary's shape is decided.
It is the only reader that needs both halves of a review at once — the findings
document (counts, verdict) and the pipeline state (status, failure detail) —
which is why it sits above both rather than inside either.

The emitted shape is `ReviewSummaryReport`. In-process readers take the
dataclass; the dict exists only at the `json.dumps` call in `json_summary`.
The human renderer prints the same type.
"""

# doc-group: findings

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from agent.usage import format_tokens, parse_session_log
import agent.usage
import core.log
from pr.domains import ReviewVerdict
from review.paths import aggregate_session_usage, read_review_meta
import review.fix_logs
from review.convergence import fix_candidates
from review.document import ReviewDocument
from review.rounds import fix_gate
from review.state import (
    build_failure_detail, build_recoverable, read_pipeline_status,
    read_pipeline_warnings,
)
from review.types import SEVERITIES, ReviewMeta
from review.verdict import open_counts, resolve_review_verdict


def _empty_findings() -> dict[str, int]:
    return {**{s.json_key: 0 for s in SEVERITIES}, "total": 0}


def _workable_count(doc: ReviewDocument, meta: ReviewMeta) -> int:
    """Open findings a fix pass would still take.

    None once the loop is at its cap: `run_fix_pass` refuses there, and a count
    that said otherwise would have `pr fix` spawn a pass that does nothing, every time.
    """
    if not fix_gate(meta.rounds).allowed:
        return 0
    return len(fix_candidates(doc.open_findings, meta.held_nits, meta.churned, quiet=True))


@dataclass(frozen=True)
class ReviewSummaryReport:
    """One finished review, as the summary reports it.

    `to_json` is the dict `REVIEW_SUMMARY:` serialises. Field names and values
    match that dict byte-for-byte; a new field here is a change to the wire.
    """

    repo: str = ""
    pr_number: int | None = None
    head_sha: str | None = None
    head_ref: str | None = None
    base_ref: str | None = None
    review_type: str | None = None
    review_file: str = ""
    review_content: str | None = None
    findings: dict[str, int] = field(default_factory=_empty_findings)
    verdict: str = ""
    status: str = ""
    failure_detail: str = ""
    recoverable: bool | None = None
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    duration_ms: int = 0
    # The fix commit the pass left on the branch and nothing sent. Empty when
    # the pass pushed, found nothing to commit, or never ran — so a non-empty
    # value is always work owed rather than work done.
    #
    # Not in `to_json`. That dict is the `REVIEW_SUMMARY:` wire, and this
    # field's only reader is `pr.review_sync`, which is handed the typed report
    # in-process by `review.completion.record_domain`. Putting it on the wire
    # would widen a published contract for a value nothing out there reads.
    unpushed_fix_commit: str = ""
    # The latest commit this review answers "is a re-run needed" for
    # (`ReviewMeta.reviewed_through`). Not in `to_json` for the same reason
    # `unpushed_fix_commit` is not: in-process readers take the typed report.
    reviewed_through: str = ""
    # Open findings a fix pass would still take: not declined, not skipped,
    # and not in `ReviewMeta.held_nits` or `ReviewMeta.churned`. Counts findings, not static-analysis
    # violations (which `run_fix_pass` also acts on). Not in `to_json`;
    # `pr.review_sync` reads the typed report.
    workable: int = 0

    def to_json(self) -> dict:
        """The summary as the dict written to stdout."""
        return {
            "repo": self.repo,
            "pr_number": self.pr_number,
            "head_sha": self.head_sha,
            "head_ref": self.head_ref,
            "base_ref": self.base_ref,
            "review_type": None if self.review_type is None else str(self.review_type),
            "review_file": self.review_file,
            "review_content": self.review_content,
            "findings": self.findings,
            "verdict": self.verdict,
            "status": self.status,
            "failure_detail": self.failure_detail,
            "recoverable": self.recoverable,
            "cost_usd": self.cost_usd,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "duration_ms": self.duration_ms,
        }


def _read_review(path: Path | None) -> str | None:
    """The review's text, or None when there is no readable file at `path`."""
    if not path or not path.is_file():
        return None
    try:
        return path.read_text()
    except OSError:
        return None


def build_review_summary(repo: str, pr_number: str, review_file: str) -> ReviewSummaryReport | None:
    """The summary of a stored review, or None when there is no usable record.

    A directory with review.md (and even meta.json) but no review.json is
    stale — the same answer as a missing file — so callers that persist the
    report skip it rather than stamp a completed snapshot.
    """
    review_path = Path(review_file) if review_file else None
    # `review_content` is still the on-disk markdown for display; findings and
    # the verdict come from the record. A stale directory has no record, so
    # this returns None rather than an empty report.
    review_content = _read_review(review_path)
    doc = ReviewDocument.read(review_path)
    if doc is None:
        return None

    by_key = open_counts(doc)
    counts = {s.json_key: by_key[s.key] for s in SEVERITIES}
    total = sum(by_key.values())

    review_dir = Path(review_file).parent if review_file else None
    meta = doc.meta if doc.meta is not None else ReviewMeta()

    resolved = resolve_review_verdict(doc.record, meta)
    verdict = resolved.value if resolved else ""

    fix_pass = usage_logs(review_dir, "", "")
    usage = agent.usage.merge(
        [aggregate_session_usage(review_dir), *(parse_session_log(p) for p in fix_pass)])

    status = read_pipeline_status(review_dir)
    failure_detail = build_failure_detail(review_dir)
    recoverable = build_recoverable(review_dir)

    return ReviewSummaryReport(
        repo=repo,
        pr_number=int(pr_number) if pr_number else None,
        head_sha=meta.head_sha or None,
        head_ref=meta.head_ref or None,
        base_ref=meta.base_ref or None,
        review_type=meta.review_type,
        review_file=review_file,
        review_content=review_content,
        findings={**counts, "total": total},
        verdict=verdict,
        status=status,
        failure_detail=failure_detail,
        recoverable=recoverable,
        cost_usd=usage.cost,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cache_write_tokens=usage.cache_write_tokens,
        duration_ms=usage.duration_ms,
        unpushed_fix_commit=meta.unpushed_fix_commit,
        reviewed_through=meta.reviewed_through,
        workable=_workable_count(doc, meta),
    )


def json_summary(repo: str, pr_number: str, review_file: str) -> str:
    """Build a REVIEW_SUMMARY:{json} string for a review."""
    report = build_review_summary(repo, pr_number, review_file)
    if report is None:
        report = ReviewSummaryReport(
            repo=repo,
            pr_number=int(pr_number) if pr_number else None,
            review_file=review_file,
        )
    return f"REVIEW_SUMMARY:{json.dumps(report.to_json())}"


def usage_logs(review_dir: Path | None, session_log: str, post_session_log: str) -> list[str]:
    """Every session log this run's cost is read from: the run's own, and its fix pass's.

    The fix pass's logs are read from the copy `review.fix_logs` kept, keyed by
    this run's start, because the live ones are swept before the summary prints.
    """
    fix_pass = (
        review.fix_logs.logs_for(review_dir, read_review_meta(review_dir).started_at)
        if review_dir else []
    )
    return [log for log in (session_log, post_session_log) if log] + fix_pass


def format_usage(*log_paths: str, wall_clock_ms: int | None = None) -> str:
    logs = [p for p in log_paths if p and os.path.isfile(p)]
    if not logs:
        return ""

    usages = [parse_session_log(p) for p in logs]
    cost = sum(u.cost for u in usages)
    total = sum(u.total_tokens for u in usages)
    cached = sum(u.cache_read_tokens for u in usages)
    duration_ms = wall_clock_ms if wall_clock_ms is not None else sum(u.duration_ms for u in usages)

    if cost == 0.0 and total == 0 and duration_ms == 0:
        return ""

    tokens_part = f"{format_tokens(total)} tokens"
    if cached > 0:
        tokens_part += f" ({format_tokens(cached)} cached)"

    duration_s = duration_ms // 1000
    mins, secs = divmod(duration_s, 60)
    duration_fmt = f"{mins}m {secs}s" if mins > 0 else f"{secs}s"
    cost_fmt = f"${cost:.2f}"

    return f"  Usage:           {cost_fmt} · {tokens_part} · {duration_fmt}"


def format_findings_line(report: ReviewSummaryReport) -> str:
    parts = [
        f"{report.findings.get(sev.json_key, 0)} {sev.section.lower()}"
        for sev in SEVERITIES if report.findings.get(sev.json_key, 0) > 0
    ]
    return ", ".join(parts)


def format_verdict(report: ReviewSummaryReport) -> str:
    if not report.verdict:
        return ""
    try:
        return ReviewVerdict(report.verdict).prose
    except ValueError:
        return report.verdict


def print_summary(
    report: ReviewSummaryReport,
    session_log: str,
    pr_url: str = "",
    post_session_log: str = "",
    branch_name: str = "",
    wall_clock_ms: int | None = None,
) -> None:
    core.log.blank()
    core.log.info("─── Summary ───")

    findings = format_findings_line(report)
    if findings:
        core.log.dim(f"Findings:        {findings}")

    verdict = format_verdict(report)
    if verdict:
        core.log.dim(f"Verdict:         {verdict}")

    review_dir = Path(report.review_file).parent if report.review_file else None
    warnings = read_pipeline_warnings(review_dir)
    if warnings:
        core.log.warn(f"Incomplete:      {', '.join(warnings)}")

    core.log.dim(f"Review:          {report.review_file}")
    core.log.dim(f"Session log:     {session_log}")
    if post_session_log and os.path.isfile(post_session_log):
        core.log.dim(f"Post session:    {post_session_log}")
    if pr_url:
        core.log.dim(f"PR:              {pr_url}")
    elif branch_name:
        core.log.dim(f"Branch:          {branch_name}")
    usage_line = format_usage(*usage_logs(review_dir, session_log, post_session_log), wall_clock_ms=wall_clock_ms)
    if usage_line:
        core.log.dim(usage_line.strip())
    core.log.blank()
