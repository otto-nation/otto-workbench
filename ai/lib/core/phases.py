"""The vocabulary a phase is named in: what runs, at what depth, in what mode.

Enums and the prefix their keys are built from. The shapes that describe an
inventory of phases — `PhaseSpec`, `EffortPreset`, `ItemScaling`,
`RetryBudget` — live one layer up, in the module that owns the phase
inventory's shapes.

Split from them because the config types its fields with these names: with the
vocabulary in the agent layer, the config would import the agent layer while the
agent layer imports the config. A vocabulary has no dependencies, so it goes
below both.
"""

# doc-group: pipeline

from __future__ import annotations

from enum import StrEnum

# Prefix on every per-phase override env key. Read by `Phase`'s two derived
# keys and by `agent.phases`' three global ones.
#
# ``WORKBENCH_AI_`` rather than the old ``CLAUDE_REVIEW_``: these keys size
# agent invocations across the whole workbench, not just reviews, and the
# backend behind them is a choice (``_PROVIDER``) rather than a given.
ENV_PREFIX = "WORKBENCH_AI_"


class PhaseDomain(StrEnum):
    """Which entry point runs a phase.

    A phase belongs to exactly one `pr` domain, and the domain is what says
    where its artifacts live: only ``REVIEW`` phases write into the review
    directory, so only they name a log or a findings file. Without it, adding a
    fix phase for another domain would silently mint review artifact names for
    a phase that never enters a review.
    """

    REVIEW = "review"
    COMMENTS = "comments"
    CI = "ci"
    REBASE = "rebase"
    DESCRIBE = "describe"
    FOCUS = "focus"
    EXPLAIN = "explain"


class PhaseShape(StrEnum):
    """Which backend entry point a phase is run through.

    The three shapes are the three things ``agent.backend`` can do, so a phase's
    shape decides which ``agent.invoke`` function will accept it. A read-only
    reviewer handed to the fix runner, or a stateless prompt handed a session
    log it will never write, is a mistake the shape catches at the owner rather
    than in a backend argument that is silently ignored.
    """

    PROMPT = "prompt"
    AGENT = "agent"
    FIX = "fix"


class Phase(StrEnum):
    """One agent invocation the workbench sizes from a registry entry.

    Both the config key and the override env keys are derived from the member's
    value, so adding a phase means one member here plus one ``agent.registry``
    entry — callers, preflight checks, and failure hints all read the derived
    keys rather than spelling them out. Deriving both from one place is what
    keeps ``agent.phases.<phase>`` and ``WORKBENCH_AI_<PHASE>_*`` naming the
    same phase; the member name is a second spelling that could drift from it.

    A member is a name and nothing more. Everything else about a phase — the
    entry point that runs it, its defaults, the files it writes — lives on its
    ``PhaseSpec``, so the vocabulary answers no question that needs the
    inventory.
    """

    SINGLE = "single"
    HOLISTIC = "holistic"
    SCOUT = "scout"
    GROUP = "group"
    SYNTHESIS = "synthesis"
    DISPROVE = "disprove"
    FIX = "fix"
    FIX_VERIFY = "fix_verify"
    FIX_PLAN = "fix_plan"
    FIX_IMPLEMENT = "fix_implement"
    FIX_ESCALATE = "fix_escalate"
    COMMENTS_FIX = "comments_fix"
    COMMENTS_VERIFY = "comments_verify"
    COMMENTS_TRIAGE = "comments_triage"
    COMMENTS_PLAN = "comments_plan"
    COMMENTS_IMPLEMENT = "comments_implement"
    COMMENTS_ESCALATE = "comments_escalate"
    CI_FIX = "ci_fix"
    CI_VERIFY = "ci_verify"
    CI_PLAN = "ci_plan"
    CI_IMPLEMENT = "ci_implement"
    REBASE = "rebase"
    PREPUSH_FIX = "prepush_fix"
    PREPUSH_PLAN = "prepush_plan"
    PREPUSH_IMPLEMENT = "prepush_implement"
    DESCRIBE = "describe"
    # PR title and body for a new PR — `pr create`
    CREATE = "create"
    # Expand operator --focus text with the deep model — `pr focus` / `--expand-focus`
    FOCUS = "focus"
    # Plain-English before/after PR explanation — pr explain
    EXPLAIN = "explain"

    @property
    def model_env_key(self) -> str:
        return f"{ENV_PREFIX}{self.upper()}_MODEL"

    @property
    def thinking_env_key(self) -> str:
        return f"{ENV_PREFIX}{self.upper()}_THINKING"


class Mode(StrEnum):
    """What the review is reviewing: an open PR or the working branch.

    Vocabulary rather than review state: two phases render a different prompt
    template per mode, and ``PhaseSpec`` is what says which. Owning it here is
    what lets the spec answer that without importing the review layer.
    """

    PR = "pr"
    SELF = "self"


class Effort(StrEnum):
    """Review depth. Selects a preset of budgets, thresholds, and phase skips."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Thinking(StrEnum):
    """Extended-thinking level passed through to the backend.

    Pi's vocabulary, the widest any backend reads: Pi maps each level onto the
    model's own setting and clamps one the model lacks. A level is comparable
    only within one model — `high` on two providers is not the same depth.
    """

    OFF = "off"
    MINIMAL = "minimal"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"


class Tier(StrEnum):
    """How much model a phase needs — the key it reads its model by from `models.*`.

    Provider-neutral on purpose: which model is `deep` is a per-machine answer in
    the config file, so no phase names a model and no vendor's tier words are
    part of the vocabulary.
    """

    DEEP = "deep"
    STANDARD = "standard"
    LIGHT = "light"


class Backend(StrEnum):
    """Which CLI serves AI calls.

    Here rather than in the agent layer because the config layer needs the type
    to declare its own backend field, and the agent layer already imports the
    config one — defining it there would close the cycle. ``agent.backend``
    re-exports it, so callers that have always read ``Backend`` from there
    still can.
    """

    CLAUDE = "claude"
    PI = "pi"


class AgentKind(StrEnum):
    """Which reviewer agent definition a phase runs under.

    ``REVIEWER_LITE`` skips context gathering, so it only suits phases that are
    handed everything they need up front.

    Every member here is a review persona forbidden from editing the workspace.
    Phases that write to the branch pass ``None`` instead of an ``AgentKind`` —
    see ``agent.invoke.run_fix``.
    """

    REVIEWER = "reviewer"
    REVIEWER_LITE = "reviewer-lite"
