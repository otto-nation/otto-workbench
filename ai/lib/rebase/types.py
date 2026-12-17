"""Enums, dataclasses, and report payloads for the rebase subsystem.

All wire-format types live here so that every ``rebase/`` module reaches them
through the same import and the binary can re-export them with one alias block.
"""

# doc-group: platform

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import ClassVar

import core.exit_codes
import core.log
import core.report
import gh.landed
import git.regenerate
import pr.context
import pr.domains
import pr.state
import rebase.inspect

RebaseStatus = pr.domains.RebaseStatus
Regenerator = git.regenerate.Regenerator


# ── Enums ───────────────────────────────────────────────────────────────────


class ConflictStrategy(StrEnum):
    """How a single conflicted file should be resolved."""
    REGENERATE = "regenerate"
    ACCEPT_THEIRS = "accept_theirs"
    DELETE = "delete"
    BINARY_ERROR = "binary_error"
    AI_MERGE = "ai_merge"

    @property
    def doc(self) -> "StrategyDoc":
        """What this class is and what each mode does with it (`_STRATEGY_DOCS`)."""
        return _STRATEGY_DOCS[self]


class DeleteSide(StrEnum):
    """Which side of a modify/delete conflict removed the file."""
    OURS_DELETED = "ours_deleted"
    THEIRS_DELETED = "theirs_deleted"


class ConflictOrientation(StrEnum):
    """Whether conflict stages and markers follow a rebase or a merge."""
    REBASE = "rebase"
    MERGE = "merge"


class GeneratedSignal(StrEnum):
    """Which signal identified a file as generated."""
    GITATTRIBUTES = "gitattributes"
    HEADER = "header"


class RefusalSignal(StrEnum):
    """Which check refused the rebase.

    The first three found the branch's work already present in the target ref;
    ``NO_MERGE_BASE`` and the two budget signals found the rebase itself unsafe
    to run against that ref. ``TRACKER_REFUSED`` found neither — it refuses
    because whether the branch landed could not be determined at all, the one
    signal that refuses on an absence rather than on evidence.

    The landed three take their wire values from ``branch_landed``, which owns
    both the checks and their names — ``push_intent`` reports on the same three
    signals, and a rename that reached only one of the two would leave the pair
    describing the same evidence in different words.
    """
    PR_MERGED = gh.landed.LandedSignal.PR_MERGED.value
    EMPTY_DIFF = gh.landed.LandedSignal.EMPTY_DIFF.value
    COMMITS_UPSTREAM = gh.landed.LandedSignal.COMMITS_UPSTREAM.value
    NO_MERGE_BASE = "no_merge_base"
    CONFLICTS_OVER_BUDGET = "conflicts_over_budget"
    RESOLUTIONS_OVER_BUDGET = "resolutions_over_budget"
    TRACKER_REFUSED = "tracker_refused"

    @property
    def doc(self) -> "SignalDoc":
        """Which status this signal reports and what it found (`_SIGNAL_DOCS`)."""
        return _SIGNAL_DOCS[self]


class ParseFailure(StrEnum):
    """Why AI output could not be parsed into resolved content."""
    MISSING_BOTH_MARKERS = "missing_both_markers"
    MISSING_BEGIN_MARKER = "missing_begin_marker"
    MISSING_END_MARKER = "missing_end_marker"
    END_BEFORE_BEGIN = "end_before_begin"
    SURVIVING_CONFLICT_MARKER = "surviving_conflict_marker"
    MISSING_BLOCK_MARKERS = "missing_markers_for_block"
    # An echo that trimming cannot repair: every line the model returned came
    # from the context, so removing the echo removes the resolution with it.
    #
    # There is no member for an ordinary echo, and deliberately so: one is
    # trimmed and the resolution used, which is a repair rather than a parse
    # failure. A member for it would be vocabulary no parser can produce,
    # which reads to the next person as a live failure mode that simply never
    # fires — see `conflicts.trim_echoed_context`.
    WHOLLY_ECHOED = "wholly_echoed_context"
    # Markers were right; the merged text does not parse as the language the
    # path claims. Distinct from a surviving conflict marker: those never made
    # it out of git's conflict syntax, and this one did, then failed the
    # language's own checker. See `core.syntax.check`.
    DOES_NOT_PARSE = "does_not_parse"


class RunMode(StrEnum):
    """Mode selected by the CLI flags.

    Threaded through the rebase drivers in place of a bare ``fix`` boolean, so
    that resolving conflicts and pushing the result stay separable:
    ``--fix --no-push`` is a real combination, and inferring the push from the
    fix flag is what made it force-push anyway.
    """
    FIX = "fix"
    FIX_ONLY = "fix-no-push"
    PUSH = "push"
    REBASE_ONLY = "rebase-only"

    @property
    def resolves_conflicts(self) -> bool:
        """Whether the AI is allowed to resolve conflicts during the rebase."""
        return self in (RunMode.FIX, RunMode.FIX_ONLY)

    @property
    def reaches_remote(self) -> bool:
        """Whether the run pushes at all, wherever the push is issued from.

        Deliberately not the same question as "does this function push": FIX
        pushes from the rebase-completion path and PUSH pushes from main() via
        cmd_push, so a predicate for the latter reads False under PUSH even
        though the run force-pushes seconds later.  Conflating the two is what
        printed a manual-push hint ahead of an automatic push.
        """
        return self in (RunMode.FIX, RunMode.PUSH)


@dataclass(frozen=True)
class StrategyDoc:
    """What one conflict class is, and what `pr update` does with it per mode."""

    what: str
    without_fix: str
    with_fix: str


# Without --fix, a step continues only when every conflict in it is generated.
_CONTINUES = ("the rebase continues only when every conflict in the step is regenerate or "
              "accept_theirs and every rebuild succeeds; otherwise ")
_ABORTS = ("the run aborts to a clean tree (exit 3, tree clean), or pauses with "
           "--stop-on-conflict (exit 3, tree paused)")

_STRATEGY_DOCS = {
    ConflictStrategy.REGENERATE: StrategyDoc(
        what="A lockfile with a known regenerator: "
             + ", ".join(sorted(git.regenerate.LOCKFILE_REGENERATORS)),
        without_fix="rebuilt by its regenerator; " + _CONTINUES + _ABORTS,
        with_fix="rebuilt by its regenerator, deferred to the end of the step",
    ),
    ConflictStrategy.ACCEPT_THEIRS: StrategyDoc(
        what="A generated file (a regenerate=/linguist-generated gitattribute or a "
             "generated-file header)",
        without_fix="the incoming side is staged, then rebuilt by its regenerate= attribute "
                    "or the declared rebase.regenerate commands (left stale in files_stale "
                    "when there is neither); " + _CONTINUES + _ABORTS,
        with_fix="the incoming side is staged, then rebuilt by its regenerate= "
                 "attribute, the declared rebase.regenerate commands, or the repo's "
                 "conventional generate task (for example mise); a leftover stale "
                 "placeholder is not exempt from the survival audit",
    ),
    ConflictStrategy.DELETE: StrategyDoc(
        what="A modify/delete conflict: one side deleted the file",
        without_fix=_ABORTS,
        with_fix="the deletion is accepted (git rm --force)",
    ),
    ConflictStrategy.BINARY_ERROR: StrategyDoc(
        what="A binary file",
        without_fix=_ABORTS,
        with_fix="never resolved automatically: the rebase pauses with the file in files",
    ),
    ConflictStrategy.AI_MERGE: StrategyDoc(
        what="A hand-written text file",
        without_fix=_ABORTS,
        with_fix="merged by AI region by region; an answer that loses its markers, keeps a "
                 "conflict marker, or no longer parses (gofmt -e, ast.parse, bash -n, "
                 "JSON/YAML/TOML), or a resolution or splice that drops a cleanly merged "
                 "change, leaves the file unresolved and the rebase paused",
    ),
}


@dataclass(frozen=True)
class SignalDoc:
    """Which `status` a refusal signal reports, and what it found."""

    status: str
    found: str


_SIGNAL_DOCS = {
    RefusalSignal.PR_MERGED: SignalDoc(RebaseStatus.ALREADY_LANDED.value, "GitHub reports the PR merged"),
    RefusalSignal.EMPTY_DIFF: SignalDoc(
        RebaseStatus.ALREADY_LANDED.value, "the branch has commits but no diff against its base — what a "
                          "squash merge leaves behind"),
    RefusalSignal.COMMITS_UPSTREAM: SignalDoc(
        RebaseStatus.ALREADY_LANDED.value, "every commit already has an upstream equivalent by patch id (same diff, per `git patch-id`)"),
    RefusalSignal.NO_MERGE_BASE: SignalDoc(
        RebaseStatus.UNRELATED_HISTORY.value, "the branch and its base share no commit"),
    RefusalSignal.CONFLICTS_OVER_BUDGET: SignalDoc(
        RebaseStatus.CONFLICTS_OVER_BUDGET.value, "conflicts span more files than automatic resolution "
                                 "should attempt; the rebase was aborted"),
    RefusalSignal.RESOLUTIONS_OVER_BUDGET: SignalDoc(
        RebaseStatus.CONFLICTS_OVER_BUDGET.value, "the same files conflict commit after commit, past the AI "
                                 "call budget; the rebase was aborted"),
    RefusalSignal.TRACKER_REFUSED: SignalDoc(
        RebaseStatus.TRACKER_UNREAD.value,
        "GitHub was not asked whether the PR merged (budget latch), so landing could not "
        "be ruled out"),
}


# ── Dataclasses ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ConflictBlock:
    """One conflict region within a file, with surrounding context."""
    index: int
    start: int
    end: int
    conflict: str
    context_before: str
    context_after: str

    @property
    def line_count(self) -> int:
        return self.end - self.start + 1


@dataclass(frozen=True)
class ConflictPlan:
    """Resolution strategy for a conflicted file, with strategy-specific detail."""
    strategy: ConflictStrategy
    regenerator: Regenerator | None = None
    delete_side: DeleteSide | None = None
    signal: GeneratedSignal | None = None


@dataclass(frozen=True)
class EchoSide:
    """One boundary's overlap between a resolution and the context beside it.

    Two numbers rather than one because they answer different questions.
    ``run`` is how many lines the overlap spans, which is what a repair has to
    remove — the whole run is duplicated in the spliced file, so a partial trim
    leaves half a duplicate behind. ``substantive`` is how much of that run is
    *evidence* of an echo rather than filler both sides produce independently,
    which is what decides whether to repair at all.

    Keeping them apart is what lets a one-line coincidence be tolerated while a
    three-line run containing one real echoed line is removed entire.
    """

    run: int = 0
    substantive: int = 0

    @property
    def echoed(self) -> bool:
        """Whether this side's overlap is read as an echo rather than a coincidence."""
        return self.substantive > MAX_ECHOED_CONTEXT_LINES


@dataclass(frozen=True)
class ContextEcho:
    """How much of a block's context a resolution repeated back, on each side."""

    head: EchoSide = field(default_factory=EchoSide)
    tail: EchoSide = field(default_factory=EchoSide)

    @property
    def found(self) -> bool:
        return self.head.echoed or self.tail.echoed

    @property
    def lines(self) -> int:
        """The larger side's substantive count — what a failure reason reports.

        The larger rather than the sum: with the budget at zero either side
        alone already fails, so the two can never combine into a verdict
        neither reaches on its own.
        """
        return max(self.head.substantive, self.tail.substantive)


@dataclass(frozen=True)
class Trim:
    """A resolution with any echoed context removed, and what came off.

    ``ok`` is False for the one echo trimming cannot repair: a resolution that
    was *entirely* context, where removing the echo leaves nothing to splice.
    That is not a resolution with a flaw to fix, it is an answer that never
    resolved anything, and it goes back to the model.
    """

    text: str = ""
    head: int = 0
    tail: int = 0
    ok: bool = True

    @property
    def trimmed(self) -> int:
        """How many echoed lines were removed."""
        return self.head + self.tail


@dataclass(frozen=True)
class ChunkedResolutions:
    """Per-block resolutions parsed out of one chunked answer.

    A type rather than the pair this returned, because the parser now reports a
    third thing: how many blocks it repaired on the way through. A caller wants
    the resolutions, the failure reason and the repair count, and a tuple that
    grew to three would have broken every call site to say so.
    """

    resolutions: list[str] | None = None
    reason: str = ""
    repaired: int = 0

    @property
    def ok(self) -> bool:
        return self.resolutions is not None


@dataclass(frozen=True)
class Resolution:
    """Files resolved in one rebase step, and which of those went wrong.

    A file is stale when it was staged from the incoming side but its
    regeneration command failed, so it never got merged with the target
    branch's changes.

    A file is *failed* when nothing resolved it at all — the AI's answer would
    not parse twice over, the file is binary, or a git command refused. The
    step carries on past one rather than returning nothing: every other file in
    the step is resolvable, and abandoning them throws away work the run has
    already paid for. What the caller does with a non-empty ``failed`` is stop
    *without* aborting, so the resolutions already staged survive for the
    resume — see `lifecycle.step_conflicts`.
    """
    files: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    # True when any file in the step went to the AI (AI_MERGE); generated-class
    # files are accepted or rebuilt without it.
    ai_used: bool = False
    # True when files resolved and every one used a generated-class strategy
    # (ACCEPT_THEIRS or REGENERATE).
    generated_only: bool = False

    @property
    def ok(self) -> bool:
        """No conflicted file in the step was an outright failure.

        A file in ``stale`` still makes this True: it was staged, just with a
        regenerate command that failed, so it is resolved-with-a-caveat rather
        than resolved clean.
        """
        return not self.failed


@dataclass
class ResolutionTally:
    """Files resolved and commits that conflicted across a whole rebase."""
    files: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)
    # Subset of ``stale`` restored from a prior stop; the only paths
    # step_advance retries, once, so a failing regenerator is not re-run
    # on every replayed commit.
    deferred: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    commits: int = 0
    # Files resolved to exactly one side anywhere in this rebase, and each
    # stopped commit's rendered regions. Advisory — they never refuse the
    # commit — but a push of them is held so somebody looks first.
    one_sided: list[str] = field(default_factory=list)
    one_sided_regions: list[str] = field(default_factory=list)
    # The branch tip the rebase started from: what an undo resets to, and what
    # a publish checks contains the remote head it is about to overwrite.
    pre_rebase_head: str = ""
    # How a successful default or --fix run resolved conflicts: none, generated,
    # or ai. Abort/pause paths never emit this.
    resolution: str = "none"
    # SHA the replay started after when a landed prefix was skipped; empty
    # when the whole branch was replayed.
    fork_point: str = ""
    # Original commits folded before replay. None when the run did not squash.
    # RebaseSummary stores the same fact as 0 so older state files still load.
    squashed_commits: int | None = None

    def note_one_sided(self, files: list[str], region: str) -> None:
        """Fold one stopped commit's one-sided files and rendered regions in.

        Idempotent per region: a stopped commit is re-audited after a refusal
        and after a resume, and a resume is seeded with the regions already seen.
        """
        self.one_sided.extend(f for f in files if f not in self.one_sided)
        if region not in self.one_sided_regions:
            self.one_sided_regions.append(region)

    def absorb(self, resolution: Resolution) -> None:
        """Fold one step's resolution into the running totals."""
        self.files.extend(resolution.files)
        self.stale.extend(resolution.stale)
        self.failed.extend(resolution.failed)
        # "ai" is sticky: one AI-merged file anywhere makes the whole run "ai".
        if not resolution.files:
            return
        if resolution.ai_used or not resolution.generated_only:
            self.resolution = "ai"
        elif self.resolution != "ai":
            self.resolution = "generated"

    @property
    def spread(self) -> int:
        """Distinct files this rebase has conflicted in so far."""
        return len(set(self.files))

    @property
    def depth(self) -> int:
        """Resolution calls this rebase has spent — one per file per commit."""
        return len(self.files)


@dataclass(frozen=True)
class GeneratedFix:
    """Generated files held back from the AI fixer, and how they were repaired."""
    excluded: list[str] = field(default_factory=list)
    rebuilt: bool = False
    stale: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class RefDivergence:
    """How a local branch ref stands against origin's copy of it."""
    ahead: int = 0
    behind: int = 0
    comparable: bool = False

    @property
    def diverged(self) -> bool:
        """Each ref holds commits the other does not, so neither can be dropped."""
        return self.comparable and self.ahead > 0 and self.behind > 0

    @property
    def local_only_work(self) -> bool:
        """The local ref carries commits that resetting it to origin would drop."""
        return self.comparable and self.ahead > 0


# ── Constants ───────────────────────────────────────────────────────────────


REFUSAL_EXIT = core.exit_codes.ExitCode.REFUSED
CONFLICTS_EXIT = core.exit_codes.ExitCode.CONFLICTS
REFUSAL_OVERRIDE_FLAG = pr.domains.REBASE_LANDED_OVERRIDE
CONFLICT_FILE_BUDGET = 20

# The second half of the breaker, and the one that measures the cost. The file
# budget above bounds how *wide* a rebase conflicts; this bounds how *much* it
# spends, because the two come apart badly on a long branch: nine files
# conflicting in each of seven replayed commits reads as a spread of nine
# forever — well inside the file budget — while the run makes sixty-three AI
# calls against a branch whose work had already landed in another shape.
#
# Twice the file budget, derived rather than picked: a rebase may meet every
# file in its permitted spread twice over before this fires. A branch that
# genuinely conflicts more than that in the same files is replaying its own
# history against a base that already holds it, which is the case the refusal
# exists to stop.
CONFLICT_RESOLUTION_BUDGET = 2 * CONFLICT_FILE_BUDGET

MAX_REBASE_STEPS = 500
REGEN_MESSAGE = "chore: regenerate after rebase"
PUSH_REGEN_MESSAGE = "chore: regenerate generated files"
UNPUSHED_SUBJECT_LIMIT = 10

# How many *substantive* context lines a resolution may repeat before it is read
# as having echoed the context back rather than resolved the conflict.
#
# Zero, because the count this is measured against already discounts everything
# that matches by coincidence: lines the conflict region itself held, and the
# blank lines and bare block-closers `conflicts._STRUCTURAL_LINES` names. What
# is left is a line that says something, sitting outside the region being
# replaced and reproduced anyway — for which there is no innocent explanation,
# so one is enough.
#
# The budget belongs on substantive lines rather than raw matched ones. Against
# raw lines it has to be loose enough for a resolution that ends where the
# context begins, and a threshold loose enough for two coincidental blanks is
# also loose enough for a real one-line echo to pass.
#
# ceiling: an exact-match line filter, which cannot see a resolution that echoes
# its context with the indentation changed or a comment reflowed. Upgrade to a
# similarity ratio if a rejected-then-retried resolution is ever traced to an
# echo this missed on the first pass.
MAX_ECHOED_CONTEXT_LINES = 0

# rerere is held off for the whole of an AI-resolved rebase, and the `false` is
# load bearing — omitting the key does not do this.
#
# git enables rerere on its own whenever `$GIT_DIR/rr-cache` exists, so once any
# run has created that directory the feature is on for good, with no config
# entry anywhere naming it. Only an explicit `false` overrides the auto-detect.
#
# What that cost when it was on: every conflict the AI resolved was recorded
# into the cache as the postimage for that hunk, unreviewed. `rr-cache` lives in
# the *common* directory, so one cache is shared by every worktree of the repo,
# and a later plain `git rebase` — no AI, no prompt, rerere unset in the
# operator's own config — silently replays it. That is how a resolution that
# duplicated a shell function came back after being fixed by hand.
#
# It lives here, in the module every other one in `rebase/` already imports,
# because a merge git performs on this run's behalf is not only a `git rebase`:
# `git stash pop` replays the worktree onto the rewritten branch and is as able
# to reuse a cached resolution as any rebase step. Holding it off in `lifecycle`
# alone left that one uncovered, which is the same regression in a second
# doorway — so the constant sits where both doors can reach it rather than
# being re-derived beside each.
#
# The reuse this gives up was measured before it was removed rather than assumed
# away: at the time, the trail held 371 conflict resolutions and no replay at
# all. The standing reason behind that number is structural — rerere keys on the
# exact hunk and a rebase meets each distinct conflict once, so the cache can
# only pay off across runs, which is the same cross-run reach that made it
# unsafe. Re-measure with `otto-log` before reviving this; do not trust the
# count above to have stayed true.
RERERE_CONFIG = {"rerere.enabled": "false"}


# ── Report payloads ─────────────────────────────────────────────────────────


def warn_files_stale(files: list[str]) -> None:
    """Warn that generated files were staged from the incoming side, unmerged."""
    if files:
        core.log.warn(
            "not regenerated: " + ", ".join(files)
            + " — content is the incoming side, unmerged"
        )


@dataclass(frozen=True)
class ConflictReport:
    """Unresolved-conflict snapshot — the exit-code-3 payload on stdout."""
    status: str
    files: list[str]
    rebase_head: str
    rebase_head_subject: str
    remaining_commits: int
    aborted: bool = False
    tree: str = "paused"
    classes: dict[str, str] = field(default_factory=dict)
    files_stale: list[str] = field(default_factory=list)
    pre_rebase_head: str = ""

    @classmethod
    def from_repo(
        cls, cwd: str, status: str = RebaseStatus.CONFLICTS.value,
        *, aborted: bool = False, tree: str = "paused",
        classes: dict[str, str] | None = None,
        files_stale: list[str] | None = None,
        pre_rebase_head: str = "",
    ) -> "ConflictReport":
        sha, subject = rebase.inspect.rebase_head_info(cwd)
        return cls(
            status=status,
            files=rebase.inspect.detect_conflicts(cwd),
            rebase_head=sha,
            rebase_head_subject=subject,
            remaining_commits=rebase.inspect.remaining_rebase_commits(cwd),
            aborted=aborted,
            tree=tree,
            classes=dict(classes or {}),
            files_stale=list(files_stale or []),
            pre_rebase_head=pre_rebase_head,
        )

    def emit(self) -> None:
        core.report.emit_json(asdict(self))
        warn_files_stale(self.files_stale)


@dataclass
class RebaseOutcome:
    """Result of a rebase — owns state persistence and JSON reporting."""

    # JSON keys emit() writes, in that order. The contract lists these, not
    # every dataclass field: lease_expect, aborted, classes and target_base
    # are state-only. force_pushed is omitted when it is None.
    EMITTED: ClassVar[tuple[str, ...]] = (
        "status",
        "strategy",
        "commits_replayed",
        "conflicts_resolved",
        "files_resolved",
        "files_stale",
        "files_one_sided",
        "one_sided_regions",
        "pre_rebase_head",
        "resolution",
        "fork_point",
        "squashed_commits",
        "force_pushed",
    )
    status: RebaseStatus = RebaseStatus.COMPLETED
    commits_replayed: int = 0
    conflicts_resolved: int = 0
    files_resolved: list[str] = field(default_factory=list)
    files_stale: list[str] = field(default_factory=list)
    force_pushed: bool | None = None
    # The remote tip the replay was based on, remembered from before the fetch.
    # Saved because `pr update --no-push` finishes the rebase in one run and
    # pushes in the next, and by then the only readings still available are the
    # rewritten local tip and a tracking ref the fetch has moved — the two
    # values a lease must not be built from.
    lease_expect: str = ""
    files_one_sided: list[str] = field(default_factory=list)
    one_sided_regions: list[str] = field(default_factory=list)
    pre_rebase_head: str = ""
    aborted: bool = False
    classes: dict[str, str] = field(default_factory=dict)
    resolution: str = "none"
    # SHA the replay started after when a landed prefix was skipped; empty
    # when the whole branch was replayed. Defaulted so older constructors stay
    # valid.
    fork_point: str = ""
    # Original commits folded before replay. None (not 0) when the run did
    # not squash, so JSON cannot be read as "squashed zero commits".
    squashed_commits: int | None = None
    # How the branch was updated. Defaulted so older constructors and state
    # files load as a rebase.
    strategy: str = "rebase"
    # Keyword-only and required: the recorded base is what a caller reading
    # state.json uses to tell which branch a run actually replayed onto, so a
    # default here would let an outcome report a base the rebase never used.
    target_base: str = field(kw_only=True)

    def save(self, ctx: pr.context.ResolvedContext) -> None:
        state = load_or_init(ctx)
        pr.state.apply(state, pr.domains.RebaseSummary(
            status=self.status.value,
            target_base=self.target_base,
            commits_replayed=self.commits_replayed,
            conflicts_resolved=self.conflicts_resolved,
            files_resolved=self.files_resolved,
            files_stale=self.files_stale,
            force_pushed=self.force_pushed is True,
            lease_expect=self.lease_expect,
            files_one_sided=self.files_one_sided,
            one_sided_regions=self.one_sided_regions,
            pre_rebase_head=self.pre_rebase_head,
            aborted=self.aborted,
            classes=self.classes,
            fork_point=self.fork_point,
            squashed_commits=self.squashed_commits or 0,
            strategy=self.strategy,
            updated_at=pr.state.now_iso(),
        ))
        pr.state.save_state(ctx.target_dir, state)

    def emit(self) -> None:
        report: dict = {}
        for name in self.EMITTED:
            if name == "force_pushed" and self.force_pushed is None:
                continue
            value = getattr(self, name)
            if name == "status":
                value = value.value
            elif name == "fork_point":
                # Always present: empty fork_point becomes null, so a reader
                # never has to treat a missing key as 0.
                value = value or None
            report[name] = value
        core.report.emit_json(report)
        warn_files_stale(self.files_stale)


@dataclass(frozen=True)
class RefusalReport:
    """A refusal to rebase — the exit-code-4 payload on stdout.

    One shape for every refusal, whatever refused: a caller reads ``signal`` to
    learn which check fired and ``status`` to learn what it concluded, rather
    than telling payloads apart by which keys they happen to carry.
    """
    branch: str
    signal: str
    detail: str
    # None on the tracker path, which runs before the branch is checked out:
    # HEAD is someone else's there, so any count would describe the wrong
    # branch.  Null says "not measured" rather than reporting a wrong number.
    commits_ahead: int | None = None
    pr_number: int | None = None
    status: str = RebaseStatus.ALREADY_LANDED.value
    override: str = REFUSAL_OVERRIDE_FLAG

    def emit(self) -> None:
        core.report.emit_json(asdict(self))


# ── State helpers ───────────────────────────────────────────────────────────


def load_or_init(ctx: pr.context.ResolvedContext) -> pr.state.PRState:
    """Load existing state or create a fresh one from resolved context."""
    return pr.state.load_or_init(
        target_dir=ctx.target_dir,
        repo=ctx.repo,
        branch=ctx.branch,
        pr_number=ctx.pr_number,
        head_sha=ctx.head_sha,
        worktree_root=str(ctx.require_worktree()),
    )


def recorded_target_base(ctx: pr.context.ResolvedContext) -> str | None:
    """The ``target_base`` a prior run of this command recorded, if any.

    Read-only — ``load_or_init`` never writes, so calling this to peek at state
    has no side effect on a run that ends up resolving its own target ref.
    """
    return load_or_init(ctx).rebase.target_base or None
