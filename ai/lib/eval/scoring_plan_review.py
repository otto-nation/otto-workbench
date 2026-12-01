"""The plan-review eval task: read a plan against its repo, score the defects named.

A case holds a small repo whose `plan.md` was written before the code it asks
for, and a manifest of the defects planted in that plan. A reviewer is asked to
check the plan against the repo and name what would stop an implementer: a cited
API the repo does not have, a design choice left open, a missing file list, a
phase that cannot be committed on its own, an out-of-scope item no issue tracks.
A control case plants nothing, so a reviewer that cries wolf is told apart from
one that reads.

| Score field | Meaning here |
|---|---|
| `recall` | Share of the planted defects the reviewer named, by kind and by the text it quotes |
| `precision` | Share of the reviewer's reports that name a planted defect |

A report matches a planted defect when its `kind` is the defect's and the text
it quotes holds the defect's `anchor`, a short phrase copied from `plan.md`.
Each report matches at most one defect and each defect at most one report. A
case with no defects scores recall 1.0, and a reviewer that reports nothing
scores precision 1.0, since there was nothing to get wrong.

This task is the measurement that decides whether a plan-review phase is built
at all. It borrows the disprove phase's deep tier and its read-only agent
because no `Phase.PLAN_REVIEW` exists, and the prompt below is the draft that
phase would ship. The accept thresholds are fixed here, before any live run, so
the result cannot move them.
"""

# doc-group: eval

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import agent.backend
import agent.phases
import agent.session
import agent.usage
from agent.registry import PHASES
from core.phases import Effort, Phase
from eval.scoring import ScoringResult
import eval.task
from eval.task import RunArtifacts, RunOptions, create_temp_repo, outcome_for

# Accept the plan-review idea only if the arm with the rules prefix reaches both
# over three runs per case, and beats the same task served without the prefix by
# `MIN_GAIN` on recall. A null result drops the phase, and is a finished experiment.
ACCEPT_RECALL = 0.75
ACCEPT_PRECISION = 0.75
MIN_GAIN = 0.15

PLAN_FILE = "plan.md"


class DefectKind(StrEnum):
    MISSING_API = "missing-api"
    OPEN_CHOICE = "open-choice"
    NO_FILE_LIST = "no-file-list"
    UNCOMMITTABLE_PHASE = "uncommittable-phase"
    UNTRACKED_OUT_OF_SCOPE = "untracked-out-of-scope"


_STANDARD = {
    DefectKind.MISSING_API: "every function, class, flag or file the plan cites exists in the repo, with the "
                            "signature the plan uses",
    DefectKind.OPEN_CHOICE: "no design choice is left for the implementer to settle",
    DefectKind.NO_FILE_LIST: "each phase names the exact files it touches",
    DefectKind.UNCOMMITTABLE_PHASE: "each phase can be committed alone with the repo still working",
    DefectKind.UNTRACKED_OUT_OF_SCOPE: "each out-of-scope entry names the issue that tracks it",
}


@dataclass(frozen=True)
class PlantedDefect:
    """One defect planted in a case's plan."""

    kind: DefectKind
    anchor: str


@dataclass(frozen=True)
class Report:
    """One defect a reviewer named."""

    kind: str
    quote: str


def parse_defects(manifest: dict) -> list[PlantedDefect]:
    """The manifest's planted defects; empty for a control case. Raises `ValueError` for one a run could not score."""
    out = []
    for raw in manifest.get("defects", []):
        defect = PlantedDefect(kind=DefectKind(raw["kind"]), anchor=raw["anchor"])
        if not _norm(defect.anchor):
            raise ValueError(f"{defect.kind}: an empty anchor matches every report")
        out.append(defect)
    return out


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def build_prompt(output_path: str, max_turns: int) -> str:
    """The draft plan-review prompt: the standard, the file to read, and the artifact to write."""
    standard = "\n".join(f"- `{kind}`: {rule}" for kind, rule in _STANDARD.items())
    return (
        f"You are reviewing an implementation plan before any code is written. The plan is `{PLAN_FILE}` "
        "in the current directory; the repository around it is what it would change. You may only read.\n\n"
        "Check the plan against this standard and the code, and report each place it fails:\n"
        f"{standard}\n\n"
        "Verify a cited API by opening the file, not by trusting the plan. Report only what you can "
        "point at; a plan that meets the standard gets an empty list. At most "
        f"{max_turns} turns.\n\n"
        f"Write JSON to `{output_path}`: "
        '`{"defects": [{"kind": "<one of the kinds above>", "quote": "<the plan text at fault, verbatim>", '
        '"why": "<one sentence>"}]}`.'
    )


def read_reports(output_path: str) -> list[Report]:
    """The reviewer's reports. An unreadable file is no reports, which scores as a reviewer that found nothing."""
    try:
        raw = json.loads(Path(output_path).read_text())["defects"]
        return [Report(kind=str(r["kind"]), quote=str(r["quote"])) for r in raw]
    except (OSError, ValueError, KeyError, TypeError):
        return []


def score_reports(defects: list[PlantedDefect], reports: list[Report]) -> tuple[float, float]:
    """`(share of defects named, share of reports that name a defect)`."""
    open_defects = list(defects)
    matched = 0
    for report in reports:
        hit = next((d for d in open_defects
                    if d.kind.value == report.kind and _norm(d.anchor) in _norm(report.quote)), None)
        if hit is not None:
            open_defects.remove(hit)
            matched += 1
    recall = matched / len(defects) if defects else 1.0
    precision = matched / len(reports) if reports else 1.0
    return recall, precision


class PlanReviewTask:
    """Run a plan reviewer over a case's plan and score the defects it names."""

    name = "plan-review"
    # ceiling: borrows the disprove phase's model tier, budget and read-only agent.
    # Upgrade trigger: when the arms show a gain and `Phase.PLAN_REVIEW` is built,
    # point this at it so the eval measures the model production would run.
    phase = Phase.DISPROVE

    def run(self, case_dir: Path, opts: RunOptions) -> RunArtifacts:
        manifest = json.loads((case_dir / "manifest.json").read_text())
        defects = parse_defects(manifest)
        repo_dir = create_temp_repo(str(case_dir / "src"), prefix="eval-plan-review-")
        log_dir = tempfile.mkdtemp(prefix="eval-plan-review-log-")
        session_log = str(Path(log_dir) / "session.jsonl")
        output = Path(log_dir) / "plan-review.json"
        output.touch()

        settings = eval.task.resolved_settings(self, opts.model)
        effort = Effort(opts.effort)
        max_turns = agent.phases.phase_turns(Phase.DISPROVE, effort)
        rc = agent.backend.invoke_agent(agent.backend.AgentInvocation(
            prompt=build_prompt(str(output), max_turns),
            cwd=repo_dir,
            session_log=session_log,
            output_path=str(output),
            add_dirs=agent.session.build_add_dirs(repo_dir, log_dir),
            agent=PHASES[Phase.DISPROVE].agent,
            max_turns=max_turns,
            max_budget=agent.phases.phase_budget(Phase.DISPROVE, effort),
            model=settings.model,
            thinking=settings.thinking,
            provider=settings.provider,
            compact_at=settings.compact_at,
            phase=str(Phase.DISPROVE),
            task="eval-plan-review",
            repo="eval/corpus",
            rules_home=opts.rules_home,
        ))
        usage = agent.usage.parse_session_log(session_log)
        reports = read_reports(str(output))
        return RunArtifacts(
            exit_code=rc, usage=usage, outcome=outcome_for(usage),
            temp_dirs=[repo_dir, log_dir],
            data={
                "reports": [{"kind": r.kind, "quote": r.quote} for r in reports],
                "summary": f"reports: {len(reports)}, planted: {len(defects)}",
                "_reports": reports,
            },
        )

    def score(self, artifacts: RunArtifacts, manifest: dict) -> ScoringResult:
        recall, precision = score_reports(
            parse_defects(manifest), artifacts.data.get("_reports", []),
        )
        usage = artifacts.usage
        return ScoringResult(
            entry_name="", model="", run_index=0,
            outcome=artifacts.outcome,
            recall=recall, precision=precision,
            cost_usd=usage.cost, duration_ms=usage.duration_ms,
            input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
            billed_input=usage.billed_input,
            cache_read_ratio=usage.cache_read_ratio,
        )
