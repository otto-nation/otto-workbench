"""Turns a domain's plan / implement / escalate stages on from one switch.

The engine's stage hooks are defaulted off. A domain names its stages in a
`Stages` and calls `apply` from its adapter's constructor: the hooks are set
when ``fix.plan_stage`` is on and the plan phase can actually run, and cleared
otherwise. ``fix.plan_stage`` is the one switch for every domain — comments and
CI read the same key. Off, or when the deep tier is unset or a light model is
forced, the adapter is its domain's single-agent path and the only trace is one
error line.

`pr_files` is the shared answer to "which files does this branch touch", the
set a plan's `outside_pr` flag is judged against.
"""

# doc-group: pipeline

from __future__ import annotations

from dataclasses import dataclass

import agent.models
import agent.phases
import core.log
import git.client
import git.topology
from config.workbench_config import load_config_or_default
from core.phases import Phase


@dataclass(frozen=True)
class Stages:
    """The phases one domain runs its staged pass with.

    ``fallback`` is the domain's own single-agent phase, named in the error line
    when the stages cannot run so the operator sees which path they got instead.
    ``escalate`` is None for a domain with no escalation pass.
    """

    plan: Phase
    implement: Phase
    fallback: Phase
    escalate: Phase | None = None


def apply(adapter, stages: Stages) -> None:
    """Set or clear the staged-pass hooks on *adapter* from config."""
    cfg = adapter.config or load_config_or_default(adapter.workdir)
    adapter.config = cfg
    if not cfg.fix.plan_stage:
        clear(adapter)
        return
    reason = unavailable(cfg, stages)
    if reason:
        core.log.error(reason)
        clear(adapter)
        return
    adapter.plan_phase = stages.plan
    adapter.implement_phase = stages.implement
    adapter.escalate_phase = stages.escalate


def active(cfg, stages: Stages) -> bool:
    """True when the staged path will run for *stages* under *cfg*."""
    return bool(cfg.fix.plan_stage) and not unavailable(cfg, stages)


def unavailable(cfg, stages: Stages) -> str:
    """Why the plan stage cannot run, or empty when it can."""
    if not cfg.models.deep:
        return (
            "plan stage cannot run: deep tier is unset — "
            f"using today's {stages.fallback.value} path"
        )
    try:
        agent.phases.resolve_phase_model(stages.plan, None, cfg)
    except (agent.phases.ReviewModelTooLight, agent.models.UnsetTier) as exc:
        return (
            f"plan stage cannot run: {exc} — "
            f"using today's {stages.fallback.value} path"
        )
    return ""


def clear(adapter) -> None:
    """Leave *adapter* on its single-agent path."""
    adapter.plan_phase = None
    adapter.implement_phase = None
    adapter.escalate_phase = None


def pr_files(adapter) -> frozenset[str] | None:
    """Names from ``git diff --name-only <merge-base default>...HEAD``."""
    default = git.topology.default_branch_cached(adapter.workdir)
    if not default:
        return None
    base = git.client.out("merge-base", default, "HEAD", cwd=adapter.workdir)
    if not base:
        return None
    names = git.client.lines(
        "diff", "--name-only", f"{base}...HEAD", cwd=adapter.workdir,
    )
    return frozenset(names)
