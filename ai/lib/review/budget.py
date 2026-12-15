"""Every bound on what a prompt may carry, and the one fit that spends them.

A prompt has a byte ceiling, and four things compete for it: the diff, the
pre-collected file contents, the incremental delta, and the fixed overhead the
template and the PR header cost. This module owns each of those numbers, so a
collector deciding what to gather and a phase deciding what to send read the
same figure rather than two that drifted apart.

The ceiling is derived, not declared. It starts from the resolved model's
context window, read from pi's provider catalogue with `MODEL_CONTEXT_TOKENS` as
the fallback (read by the id without its `@version`) when the catalogue cannot
be read or lacks the model. A catalogue that cannot be read is retried after a
short window, not cached for the process, and when the table cannot answer either
`UnknownModelWindow` quotes why it could not be read. It is capped at
``context.compact_at`` when that is set. It subtracts what the reply and the
CLI's own system prompt need, and prices the remainder in bytes at a density
floor — so it is a property of
the model a phase actually runs on rather than a constant that matched none of
them. `prompt_budget_bytes` is that derivation. A phase with no configured
model takes the unset-model floor rather than failing, because leaving the
choice to the backend is an ordinary setup; only a concrete model nobody has
measured raises `UnknownModelWindow`.

The byte figure can only ever be conservative: no byte count bounds a token
count without knowing the content's density, so `BYTES_PER_TOKEN_FLOOR` assumes
content denser than anything measured and the budget spends less than the
window allows. That is the intended direction — too generous is an API
rejection, too conservative is a shallower review.

`agent.types.RetryBudget` is a different thing that shares the word — it
budgets retries, not bytes.
"""

# doc-group: pipeline

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import agent.pi_models
from agent.context_ceiling import backend_ceiling, capped_window, machine_ceiling
from agent.failover import servable
from agent.models import ModelRef, unversioned_id
from agent.phases import collect_phase_chains, phase_chain, unset_review_phases
from agent.pi_models import listed_windows
from config.workbench_config import WorkbenchConfig
from core.phases import Backend, Phase
from review.grouping import classify_tier, format_profiles_section

# ── The token ceiling, and the bytes it buys ─────────────────────────────────

# Fallback when pi's provider catalogue cannot be read, or does not list the
# model. Keys are undated ids; a dated id (`<id>@<version>`) reads its undated
# entry. Figures originally come from `pi --list-models` (and from
# `result.modelUsage[*].contextWindow` in session logs). A model absent from
# both the catalogue and this table has no entry to guess at:
# `prompt_budget_bytes` refuses rather than defaulting, because every default
# is wrong in the expensive direction on the model it was not chosen for.
MODEL_CONTEXT_TOKENS = {
    "claude-sonnet-5": 1_000_000,
    # Absent until a review that resolved to it aborted on UnknownModelWindow.
    # 1M is what the provider catalogue reports (`pi --list-models`), which is
    # the same place a session log's contextWindow comes from.
    "claude-opus-5": 1_000_000,
    # Both 1M per the provider catalogue, the same source as the entries above.
    "claude-sonnet-5-5": 1_000_000,
    "claude-opus-5-5": 1_000_000,
    "claude-sonnet-4-6": 200_000,
    "claude-sonnet-4-5": 200_000,
    "claude-opus-4-6": 200_000,
    "claude-haiku-4-5": 200_000,
    # Absent until a self-review aborted on UnknownModelWindow when mise ls
    # timed out and the catalogue could not be read. 1M is what the provider
    # catalogue reports (`pi --list-models`).
    "gemini-4-neon": 1_000_000,
    # Carbon remains in default_thinking and in picker fixtures. 1M is what
    # the provider catalogue reports (`pi --list-models`), same source as neon.
    "gemini-4-carbon": 1_000_000,
}

# What a phase with no configured model is worth. `agent.phases.phase_model`
# returns None when no layer names a model, and the backend then serves the call
# from its own default — a model preflight cannot name, so its window is
# unknown here. That is an ordinary setup, not a misconfiguration, so it is
# budgeted conservatively rather than refused: the narrowest window in common
# use is safe whichever model the backend picks, where assuming a large one
# would budget a 200k model against a 1M window.
UNSET_MODEL_FLOOR_TOKENS = 200_000

# The reply is not free and comes out of the same window. Sized over the
# largest review output observed rather than the typical one, since the cost of
# being wrong is a truncated finding list.
COMPLETION_RESERVE_TOKENS = 32_000

# The system prompt and tool schemas, which the CLI assembles where nothing
# here can see them. First-request overhead (session input minus counted
# prompt tokens) measured 43–51k on the Claude backend (n=4) and 8–26k on
# pi (n=31). Each backend's reserve covers its observed max with margin.
# An unknown backend takes the larger figure, because guessing small is the
# expensive direction. Pass `system` and `tools` to `count_tokens` and the
# reserve becomes a measurement.
OVERHEAD_RESERVE_TOKENS = 64_000
PI_OVERHEAD_RESERVE_TOKENS = 32_000

# ceiling: a density floor, not an estimate. No byte count can bound a token
# count — the same 480KB is 242k tokens of review prose and 457k of base64 — so
# this converts a token budget into bytes by assuming content denser than
# anything measured. Against 112 exactly-counted prompts on claude-sonnet-5 the
# observed range is 2.23–2.89 B/tok; 2.0 sits below the floor of that range.
# The corpus is one repo's Python and Markdown, so 2.23 is otto-workbench's
# floor and not a universal one, and hash- or base64-dense content goes lower
# still. Being too conservative costs a shallower review; being too generous
# costs an API rejection. Upgrade to an exact count when `count_tokens` can see
# the system prompt and tool schemas, or if a repo reports a rejection under
# this floor.
BYTES_PER_TOKEN_FLOOR = 2.0

# What a review is willing to spend on one prompt, as against what the model
# could physically hold. The two are different bounds and only one of them is
# about correctness: a 1M-token window permits a 1.8MB prompt, which is no
# cheaper to send for being permitted. This holds spend where it has been — it
# is the byte ceiling the budget carried when it was stated as tokens — so
# deriving the window stops an oversized prompt without silently buying a
# bigger one. Against 1,897 recorded renders the median prompt is 50KB and the
# p99 is 235KB, so this binds nothing that has actually run.
MAX_SPEND_BYTES = 480_000

TEMPLATE_OVERHEAD_BYTES = 20_000
MAX_FILE_BYTES = 100_000
MAX_TRUNCATED_LINES = 500
MAX_COMMIT_LOG_BYTES = 50_000
MAX_DELTA_DIFF_BYTES = 80_000
MAX_DELTA_LOG_BYTES = 20_000

# The template's own text and the block markup wrapping each section: bytes
# that reach the prompt without passing a lever, so the ladder cannot see them
# and would otherwise plan right up to the ceiling and render past it. This
# replaces a flat 120KB reserve that covered the same overshoot by also
# double-counting every section `review.prompt` measures exactly. Sized from
# `unaccounted_bytes` across 86 recorded renders — 2.3KB median, 9.6KB worst —
# with room above the worst case.
#
# Held back by `ladder_target_bytes` on the *first* render only, which is
# what the ladder plans against, rather than by `prompt_budget_bytes`, which
# is where a prompt is refused. The two have to differ: the ladder fills its
# sections to whatever target it is given, so a target equal to the ceiling
# is overshot by exactly this markup.
#
# The plan-render-verify loop then measures the real overshoot and ratchets
# the ladder down by it, so this figure is a prior for render one, not a
# bound the later renders still hide behind.
#
# ceiling: a first-render prior, because the markup is generated during the
# render the budget precedes. The loop now measures the overshoot; keep this
# figure only as the opening guess. Upgrade it if a first render is recorded
# with `unaccounted_bytes` above this figure, which is the same record that
# would show the prior had stopped covering what it is for.
RENDER_MARKUP_RESERVE_BYTES = 16_000

MIN_DIFF_BYTES = 20_000

# How little of a file a change may touch before its contents are the first
# thing a collection over budget gives up. Not a reason to withhold the file
# from a collection that fits: below this ratio the diff is a smaller share of
# the file, not a sufficient substitute for it — three lines of hunk context do
# not say whether a change holds the invariant twenty lines above it. Withholding
# a file that would have fit saves nothing either way, since the agent reads it
# back in its own turns and the same bytes reach the same context window.
#
# ceiling: density is (additions + deletions) / post-image lines, so a pure
# deletion reads denser than it is, which errs toward keeping the file — the
# safe direction now that this only orders a shortfall. A pure rename (no
# content edits) reports additions=0, deletions=0 rather than an absent count,
# so it computes as maximally sparse rather than wholly changed; that is the
# correct call here, not a case this errs on, since a rename with nothing
# changed inside it costs a review nothing to shed first. Upgrade to per-hunk
# coverage if hunk ranges are ever computed at collection time.
FILE_CONTENT_DENSITY_THRESHOLD = 0.15

# Below this a file is never sparse whatever its density: the bytes a shortfall
# would recover are smaller than the turn the agent spends reading it back.
FILE_CONTENT_MIN_SIZE = 5120

# How much of somebody else's prose a prompt quotes back: a prior review's body,
# a review comment, the root of a thread being re-reviewed. Each one is a
# gist — enough for the agent to recognise what was said and go read the thread
# — and there is no bound on how many of them a busy PR contributes, which is
# why the cap is per-body rather than on the section they land in.
MAX_REVIEW_BODY_LEN = 200

# The issue body is fixed overhead in every phase's prompt, so a long ticket
# cannot spend the budget the diff is meant to fill.
MAX_ISSUE_CONTEXT_BYTES = 8_192

# The focus section is fixed overhead in every reviewing prompt and is never
# cut to fit, so both what one requested area may say and how many there may
# be are bounded: `review` refuses past either rather than truncating.
MAX_FOCUS_BYTES = 4096
MAX_FOCUS_AREAS = 5
DERIVED_AREA_RESERVE_BYTES = 512
# Bounded so the hint never crowds the diff.
MAX_TEST_HINT_BYTES = 4096
# The writer's list is bounded so the document stays reviewable.
MAX_CLAIMS = 12
# Each claim field is bounded so the document stays reviewable.
MAX_CLAIM_BYTES = 512
# Turns are D12's proxy: half of MAX_CLAIMS, claims batched two to a turn.
CLAIM_TURN_ALLOWANCE = 6
# The writer's list is bounded so the document stays reviewable.
MAX_BEHAVIOURS = 12
# Each behaviour field is bounded so the document stays reviewable.
MAX_BEHAVIOUR_BYTES = 512
# Questions are for what only the author can answer, so a handful is plenty;
# past it the reviewer is filing findings as questions.
MAX_QUESTIONS = 5
# Verified notes are reassurance, collapsed in the comment; bounded so they do
# not become a second findings list.
MAX_VERIFIED = 8

# How many paths either file list in the delta section spells out before it
# summarises the rest. A list is orientation, not content — the diff above it is
# what the agent reviews — so the tail costs bytes no reader spends. Both lists
# were uncapped until a rebased branch produced 4,974 delta files for a 107-file
# PR and 260KB of `- \`path\`` lines pushed the synthesis prompt 75% past its
# budget. `review.collect` bounds the count itself now, by narrowing the delta to
# the review's surface; this bounds the rendering, so no future way of
# over-counting can spend the whole budget on it.
MAX_DELTA_LIST_ENTRIES = 200

# Below this the diff fence holds a fragment of one hunk, which reads as
# corruption rather than as context. The delta section drops its diff entirely
# at that point and the full diff — which covers the same files from the base —
# is what the agent reviews from.
MIN_DELTA_DIFF_BYTES = 2_048


def _parse_pi_list_models(text: str) -> dict[str, int]:
    """Model id -> context window, taking the minimum across providers.

    Keyed by the model column exactly as listed, so a dated Vertex id stays
    dated (`claude-haiku-4-5@20251001`) — the spelling an operator configures
    and the provider serves. Only the fallback table is read by the undated id
    (`agent.models.unversioned_id`).
    """
    windows: dict[str, int] = {}
    for (_provider, model), tokens in listed_windows(text).items():
        previous = windows.get(model)
        if previous is None or tokens < previous:
            windows[model] = tokens
    return windows


def _pi_catalogue_windows(cwd: Path | str) -> dict[str, int]:
    """Context windows from the catalogue of the pi that would run in *cwd*.

    Read through `agent.pi_models.catalogue_for`, the one place the workbench
    lists models, so the budget and the spawn's model check consult the same
    binary — two pi versions serve different models. Raises
    `agent.pi_models.CatalogueUnreadable` when no listing can be read;
    `model_window_tokens` falls back to the table and, if that cannot answer
    either, quotes the reason.
    """
    return _parse_pi_list_models(agent.pi_models.catalogue_for(cwd))


class UnknownModelWindow(RuntimeError):
    """A model that is in neither pi's catalogue nor the fallback table.

    Raised rather than defaulted, because a model nobody has measured is as
    likely to be narrower than the floor as wider, and guessing wide is the
    expensive direction. A phase with no configured model is not this case —
    see `UNSET_MODEL_FLOOR_TOKENS`.
    """

    def __init__(
        self, model: str, detail: str = "", *, catalogue: dict[str, int] | None = None,
        unreadable: str = "",
    ):
        self.model = model
        if not detail:
            # Both sources, not just the fallback table: when the catalogue is
            # readable it usually knows more models than MODEL_CONTEXT_TOKENS
            # ever will, and a reader chasing a typo'd model name wants the
            # full list this process could actually have resolved against.
            catalogue = catalogue or {}
            known = ", ".join(sorted(set(MODEL_CONTEXT_TOKENS) | set(catalogue)))
            # The catalogue's failure is quoted rather than summarised: "could not be
            # read" alone sends the operator after the model id when the cause was a
            # listing that timed out on a loaded machine.
            where = (
                "review.budget.MODEL_CONTEXT_TOKENS, and pi's provider catalogue "
                f"could not be read: {unreadable}"
                if unreadable else
                "pi's provider catalogue or review.budget.MODEL_CONTEXT_TOKENS"
            )
            detail = (
                f"no context window on record for model {model!r} — not in "
                f"{where}. Known models: {known}"
            )
        super().__init__(detail)

    @classmethod
    def too_narrow(
        cls, model: str, window: int, backend: Backend | None = None,
    ) -> "UnknownModelWindow":
        """A window the reserves alone exhaust, so no prompt could ever fit.

        Every recorded window is at least 200,000 against 96,000 of reserves on
        Claude (64,000 on pi), so in practice this is a ``context.compact_at``
        set below them. It is raised rather than clamped because the
        alternative is a negative budget that `_fit_budget`'s `max(0, ...)`
        guards absorb without complaint — every phase would then refuse every
        prompt, and the reason would be a setting nobody would think to look at.
        """
        reserved = COMPLETION_RESERVE_TOKENS + overhead_reserve_tokens(backend)
        return cls(model, (
            f"{model!r} is budgeted against a {window:,}-token window, which its "
            f"reserves ({reserved:,}) exhaust — no prompt could fit. Raise "
            f"context.compact_at above {reserved:,} if it is set, or do not "
            f"review with this model."
        ))


def model_window_tokens(
    model: str | None, *, cwd: Path | str, backend: Backend | None = None,
) -> int:
    """The context window ``model`` is budgeted against, reviewing in *cwd*.

    No model (the backend's default serves the phase) budgets at
    `UNSET_MODEL_FLOOR_TOKENS`. Otherwise: the provider catalogue of the pi that
    would run in *cwd*, then `MODEL_CONTEXT_TOKENS`. Anything else raises
    `UnknownModelWindow`, whatever the ceiling below.

    Capped where *backend* compacts under ``context.compact_at`` — on Claude
    Code the window the CLI clamps it to, on Pi the ceiling itself — since a
    prompt planned past it would be summarised before the agent had worked on
    it, and it is what the operator chose to pay per request. ``None`` asks the
    selected backend.
    """
    if backend is None:
        from agent.backend import selected_backend

        backend = selected_backend()
    compact_at = backend_ceiling(machine_ceiling(), backend)
    if not model:
        return capped_window(UNSET_MODEL_FLOOR_TOKENS, compact_at)
    unreadable = ""
    try:
        catalogue = _pi_catalogue_windows(cwd)
    except agent.pi_models.CatalogueUnreadable as exc:
        catalogue = {}
        unreadable = str(exc)
    window = catalogue.get(model)
    if window is None:
        window = MODEL_CONTEXT_TOKENS.get(unversioned_id(model))
    if window is None:
        raise UnknownModelWindow(model, catalogue=catalogue, unreadable=unreadable)
    return capped_window(window, compact_at)


def overhead_reserve_tokens(backend: Backend | None = None) -> int:
    """Tokens reserved for CLI system prompt and tool schemas on ``backend``.

    ``None`` asks the selected backend. An unknown or unselected backend takes
    the larger reserve — guessing small is the expensive direction.
    """
    if backend is None:
        from agent.backend import selected_backend

        backend = selected_backend()
    if backend is Backend.PI:
        return PI_OVERHEAD_RESERVE_TOKENS
    return OVERHEAD_RESERVE_TOKENS


def prompt_budget_tokens(
    model: str | None, backend: Backend | None = None, *, cwd: Path | str,
) -> int:
    """What one prompt to ``model`` may cost, in tokens.

    The window less what the reply needs and less the system prompt and tool
    schemas the CLI adds out of sight, priced for ``backend``.
    """
    window = model_window_tokens(model, cwd=cwd, backend=backend)
    budget = window - COMPLETION_RESERVE_TOKENS - overhead_reserve_tokens(backend)
    if budget <= 0:
        raise UnknownModelWindow.too_narrow(model, window, backend)
    return budget


def prompt_budget_bytes(
    model: str | None, backend: Backend | None = None, *, cwd: Path | str,
) -> int:
    """What one prompt to ``model`` may cost, in bytes of rendered prompt.

    The lesser of what the model can hold and what a review will spend. The
    first is the token budget priced at `BYTES_PER_TOKEN_FLOOR`, a bound rather
    than an estimate — see that constant for why a byte ceiling can only be
    conservative. The second is `MAX_SPEND_BYTES`, which keeps a large window
    from quietly becoming a large bill.

    So a wide-window model budgets at today's spend and a narrow one budgets
    below it, which is the case the fused constant got wrong. Raises
    `UnknownModelWindow` for a model with no recorded window.
    """
    capability = int(
        prompt_budget_tokens(model, backend, cwd=cwd) * BYTES_PER_TOKEN_FLOOR
    )
    return min(capability, MAX_SPEND_BYTES)


def ladder_target_bytes(
    model: str | None, backend: Backend | None = None, *, cwd: Path | str,
) -> int:
    """What the budget ladder may plan to spend, below the refusal ceiling.

    `prompt_budget_bytes` is where a prompt is refused; this is what the ladder
    aims at on the first render, and the gap between them is
    `RENDER_MARKUP_RESERVE_BYTES`. They have to be two numbers: the ladder
    plans its sections up to whatever it is given and the render then adds
    markup no lever sized, so a ladder aimed at the ceiling overshoots it by
    exactly the bytes the reserve exists to cover. Later renders ratchet from
    the measured overshoot rather than subtracting this prior again.
    """
    return prompt_budget_bytes(model, backend, cwd=cwd) - RENDER_MARKUP_RESERVE_BYTES


# ── A chain of models: the narrowest window in it ─────────────────────────────


def runnable_refs(chain: Sequence[ModelRef]) -> list[ModelRef]:
    """The references in *chain* the selected backend can run: the primary, then each servable backup.

    A backup naming a provider the backend does not serve is skipped at spawn
    (`agent.failover.servable`), so it must not narrow the budget either.
    """
    from agent.backend import served_provider

    runnable, _ = servable(chain[1:], served_provider() if len(chain) > 1 else None)
    return [chain[0], *runnable]


def phase_chain_models(
    phase: Phase, explicit_model: str | None, cfg: WorkbenchConfig,
) -> list[str | None]:
    """The model ids *phase*'s prompt must fit, in the order they would run.

    ``[None]`` for a phase no layer names a model for, which budgets at the
    unset-model floor.
    """
    chain = phase_chain(phase, explicit_model, cfg)
    return [ref.id for ref in runnable_refs(chain)] if chain else [None]


def chain_window_tokens(
    models: Sequence[str | None], *, cwd: Path | str, backend: Backend | None = None,
) -> int:
    """The smallest context window among *models*, the one a prompt must fit to be sent to any.

    A chain fails over mid-call, so a prompt sized for its widest member is
    rejected by the narrower one that then serves it. Each window is the one
    `model_window_tokens` budgets, capped by ``context.compact_at``.
    """
    return min(model_window_tokens(model, cwd=cwd, backend=backend) for model in models)


def chain_budget_bytes(
    models: Sequence[str | None], backend: Backend | None = None, *, cwd: Path | str,
) -> int:
    """`prompt_budget_bytes` for the member of *models* whose budget is smallest."""
    return min(prompt_budget_bytes(model, backend, cwd=cwd) for model in models)


def chain_ladder_target_bytes(
    models: Sequence[str | None], backend: Backend | None = None, *, cwd: Path | str,
) -> int:
    """`ladder_target_bytes` for the member of *models* whose target is smallest."""
    return min(ladder_target_bytes(model, backend, cwd=cwd) for model in models)


def collection_budget_bytes(
    explicit_model: str | None = None,
    *,
    project_root: Path | str,
    backend: Backend | None = None,
) -> int:
    """The ceiling collection may gather against, across every review phase.

    Collection runs once and its result is read by every phase, so it has no
    single model to budget against. It takes the smallest phase budget: what
    fits the tightest-windowed phase fits all of them, whereas the largest
    would hand a phase more than its model can hold. That includes each
    phase's backups, which serve it when its primary fails over. Raises
    `UnknownModelWindow` if any phase resolves a model with no recorded window.

    ``project_root`` is the worktree being reviewed, so a per-phase model set
    in its `.workbench.yml` is one of the models this minimum is taken over.
    Without it the phases resolve against the global scope alone and collection
    can be sized against a ceiling no phase actually budgets to. It is also
    the directory whose pi supplies the context windows.

    A phase with no configured model counts at the unset-model floor, so
    collection never outgrows what that phase's prompt is budgeted against.
    """
    models: list[str | None] = [
        ref.id for chain in collect_phase_chains(explicit_model, project_root).values()
        for ref in runnable_refs(chain)
    ]
    if unset_review_phases(explicit_model, project_root):
        models.append(None)
    return chain_ladder_target_bytes(models, backend, cwd=project_root)


def fixed_preflight_bytes(
    instructions_md: str,
    architecture_md: str,
    review_checklists: dict[str, str],
    review_profiles: list | None = None,
) -> int:
    """The bytes of preflight data no budget lever can shrink.

    `instructions_md` and `architecture_md` are the project context files,
    `review_checklists` is every checklist keyed by name, and `review_profiles`
    is every profile the repo declares — the sections that go into a prompt
    whole or not at all. The diff, the pre-collected file contents, the
    incremental delta and the commit log are all levers a fit can pull, so
    none of them is here.

    Profiles are measured as `format_profiles_section` will render them, not as
    the sum of their source files: the rendered section carries a heading and a
    preamble no source file holds, and a rule's text is reordered rather than
    copied. Every profile is counted, because a prompt with no file filter
    renders every one of them. A caller that scoped the profiles itself — a
    group prompt matches its own files and registers the result as its own
    section — asks `review.prompt` to skip the project context here rather than
    being reserved for twice.

    Taken as values rather than as a `PreflightData`: the collector holds them
    as locals before it has a `PreflightData` to put them in, and this module
    knowing that type would invert the dependency. A caller that has one reads
    the fields off it, and one that does not spends nothing.
    """
    return (
        len(instructions_md.encode())
        + len(architecture_md.encode())
        + sum(len(v.encode()) for v in review_checklists.values())
        + len(format_profiles_section(review_profiles or []).encode())
    )


# ── File fitting ─────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class FileFit:
    """Which pre-collected files fit under a ceiling, and which did not.

    `included` and `permissions` are keyed the same way — a path present in
    one is present in the other. `omitted` is every path `fit_files` ranked
    below the ceiling; a caller names those paths to whoever reads the prompt
    rather than letting them go missing silently.
    """

    included: dict[str, str]
    permissions: dict[str, str]
    omitted: list[str]

    @property
    def any_included(self) -> bool:
        """Whether the fit kept at least one file."""
        return bool(self.included)


def fit_files(
    contents: dict[str, str],
    permissions: dict[str, str],
    ceiling: int,
) -> FileFit:
    """The files from `contents` that fit in `ceiling` bytes, cheapest useful first.

    `contents` is every candidate file's text, keyed by path. `permissions` is
    the per-path mode string a caller read for each of them, carried alongside
    so it never has to be re-associated with whatever subset makes the cut.
    `ceiling` is the total bytes the kept files may spend together.

    Ranked by `(classify_tier, size)` — the cheapest useful file first — so a
    ceiling too low for everything still buys the files most worth having.
    Which files are worth shedding first is `_fit_to_budget`'s question, not
    this one's: it sheds sparse files to cover an overflow before calling here,
    so what arrives is already the set worth ranking on tier and size alone.
    """
    sizes = {p: len(c.encode()) for p, c in contents.items()}
    included: dict[str, str] = {}
    included_perms: dict[str, str] = {}
    omitted: list[str] = []
    remaining = max(0, ceiling)
    for path in sorted(contents, key=lambda p: (classify_tier(p), sizes[p])):
        if sizes[path] <= remaining:
            included[path] = contents[path]
            included_perms[path] = permissions.get(path, "")
            remaining -= sizes[path]
        else:
            omitted.append(path)
    return FileFit(included, included_perms, omitted)
