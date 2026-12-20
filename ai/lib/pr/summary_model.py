"""What a summary round is made of: its rows' vocabulary, and its identity.

The value types the summary comment is built from, and the two questions that
have to be answered the same way on both sides of a round trip through GitHub:
what outcome an Action cell reports, and which row a rendered row *is*.

Identity lives here rather than in the renderer for the reason `core.markdown`
holds both halves of cell escaping. A row is rendered to markdown, published,
and re-read on the next round to recover what the summary already carried, so
the fresh row and the published one must key alike. Deriving the key from the
rendered cells is what makes that true: the file cell reflects
`permalinks.anchored_line`'s runtime decision rather than the entry's own line
number, and a summary containing a markdown link renders nested. A key built
from the typed entry disagrees with the published row in exactly those two
cases — see `row_key_from_cells`.

What is not here: how a cell is built (`pr.summary_row`), how the body around
the table is rendered (`pr.summary_render`), how a published body is read back
(`pr.summary_scope`), and which rows a round may leave to an earlier comment
(`pr.summary_rounds`).
"""

# doc-group: publishing

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum, StrEnum

import core.markdown
import pr.permalinks
from pr.fix import ANSWER_PREFIX, FixOutcome, ItemOutcome
from pr.thread_models import (
    THREAD_ANCHOR, CommentItem, CommentSourceKind, ReportThread, finding_location,
)

TABLE_COLUMNS = ("Thread", "Reviewer", "File", "Action")


TABLE_HEADER = core.markdown.render_row(list(TABLE_COLUMNS))


TABLE_DIVIDER = core.markdown.table_divider(len(TABLE_COLUMNS))


# Outcomes that still owe an operator. They share this fold for the publish
# hold and for `needs_a_person`, not a single reviewer-facing heading: declined
# prints as a table Action cell, and needs-human as `### Questions` with no
# count of its own. The state file keeps the two apart because the reason each
# carries is worth telling apart.
NEEDS_A_PERSON = (FixOutcome.NEEDS_HUMAN, FixOutcome.DECLINED)


def unseen_comments(comments: list[dict]) -> list[dict]:
    """The comments no summary has reported yet.

    One spelling of the flag for its two readers — `RoundContent.unseen`, which
    decides whether a round has anything to say, and
    `_render_raw_comment_sections`, which prints them.
    """
    return [c for c in comments if not c.get("seen")]


@dataclass(frozen=True)
class RoundContent:
    """Everything one round of the fix pass has to say, in one value.

    The buckets are a mapping keyed by `FixOutcome` for the reason
    `_build_fix_record` takes one: the outcomes are `FixOutcome`'s to name, and
    a value spelling them out as fields has to grow a field — and every
    construction site an argument — each time that vocabulary does. A mapping
    also makes miswiring unrepresentable, since a bucket is reached by the
    outcome naming it rather than by position; the five keyword-only parameters
    `folded_item_ids` used to take were a guard against exactly that.

    The unseen top-level comments ride along because the questions a round is
    asked are asked of both halves at once — see `has_content`.
    `source_replies` is the operator's answer to each review body, keyed
    `rb-<reviewId>` as `FixSummary.source_replies` stores it; every round
    carries the whole set, and `pr.summary_rounds.RoundScope.covers_reply`
    decides which of them the round writes. It does not count towards
    `has_content`: a reply is published by the `--reply` that wrote it, or by
    the next summary a round has a reason to post. `record_items` is the
    whole fix record as entries (`record_entries`), each carrying its outcome:
    the review-body blocks read their dismissal lines and an unlisted
    reviewer off it, so a live round, whose buckets hold only what it touched,
    renders a block exactly as a `--finish` replay of the record does. Every
    field is required: the round that printed a table and recorded that it owed nothing
    was one caller passing a bucket another caller did not, and a default here
    would leave that available to the next construction site.
    """

    by_outcome: Mapping[FixOutcome, list[CommentItem]]
    issue_comments: list[dict]
    review_body_comments: list[dict]
    source_replies: Mapping[str, str]
    record_items: Sequence[CommentItem]

    def of(self, *outcomes: FixOutcome) -> list[CommentItem]:
        """The entries under these outcomes, in the order the outcomes are given.

        An outcome no entry reached contributes nothing rather than raising. A
        round is under no obligation to produce every outcome — the pass with
        nothing to fix produces three of them at most — so absence is an
        ordinary answer here, not a missing key.
        """
        return [e for o in outcomes for e in self.by_outcome.get(o, [])]

    @property
    def needs_a_person(self) -> list[CommentItem]:
        """The entries a reviewer has to answer, under every outcome meaning that.

        One coarsening, in one place. The state file keeps `DECLINED` apart from
        `NEEDS_HUMAN` because the reason each carries is worth telling apart,
        and they travel together to every reviewer-facing surface — see
        `NEEDS_A_PERSON`. Spelled out at a call site instead, a member added to
        that constant reaches the surfaces that read it and silently misses the
        ones that listed its members by hand.
        """
        return self.of(*NEEDS_A_PERSON)

    @property
    def unseen(self) -> list[dict]:
        """The top-level comments no summary has reported yet, both kinds at once."""
        return unseen_comments([*self.issue_comments, *self.review_body_comments])

    @property
    def has_content(self) -> bool:
        """Whether this round has anything for the fix summary to say.

        One owner for the question, because three callers have to agree on it:
        `summary_publish.post_fix_summary` renders nothing when the answer is
        no, `summary_publish.summary_still_owed` must leave a summary owed
        exactly when a render would produce one, and the no-fixable path
        decides from it whether to attempt the post at all. Asked separately
        they drift, and a bucket one of them forgets is a round whose table is
        printed and never published.

        An unseen issue or review-body comment counts on its own. The summary
        reports those too, so a round that settled no thread at all still has a
        table to render when one arrived unread.
        """
        return bool(any(self.by_outcome.values()) or self.unseen)


def record_entries(
    recorded: Iterable[ItemOutcome], reviewers: Mapping[str, str],
    this_round: Mapping[FixOutcome, list[CommentItem]] | None = None,
) -> list[CommentItem]:
    """The fix record as entries: ``recorded`` with ``this_round`` folded over it.

    Keyed by item id, as `FixRecord.merge_into` folds a round into the state
    file, so this round's verdict on an item wins over an earlier round's. Each
    entry carries the outcome it settled to — a recorded one its own, a live
    one the bucket it sits in — and a recorded one its login from
    ``reviewers`` (`FixSummary.reviewers`). An id-less entry cannot be folded
    and is left out; a review-body item, the only reader's subject, always has
    an id. The replay passes no ``this_round``: its record is already whole.
    """
    merged = {o.id: CommentItem.from_outcome(o, reviewers.get(o.id, ""))
              for o in recorded if o.id}
    for outcome, bucket in (this_round or {}).items():
        merged.update({e.id: replace(e, outcome=outcome) for e in bucket if e.id})
    return list(merged.values())


def thread_covered_locations(
    entries: Iterable[CommentItem], threads_by_id: dict[str, ReportThread],
) -> frozenset[str]:
    """The locations a review thread in this round speaks for.

    One question with two readers: `duplicate_item_ids` folds a comment item
    at one of these locations out of the render, and
    `summary_scope.carried_over_rows` drops the published row restating it
    rather than carrying it back. Computed once here so the two cannot disagree
    about which locations a thread covers — a fold the carry-forward step does
    not recognise reinstates the duplicate the fold removed.
    """
    return frozenset(
        finding_location(e) for e in entries if e.id in threads_by_id
    ) - {""}


def normalised_finding_text(text: str) -> str:
    """One finding's prose, in the form two surfaces are compared in.

    Every run of non-alphanumerics collapses to a single space, so a trailing
    full stop, a backtick around an identifier and a line wrap cannot make one
    sentence two different strings. What is left is compared exactly — nothing
    here is a similarity score, and two texts either contain one another or do
    not.

    Shared with `summary_scope.carried_over_rows`, which has to recognise the
    published row of an item this render folded on text and has only the
    rendered summary cell to recognise it by.
    """
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


# How much text a containment match has to have under it. The fold's two
# directions are not equally costly: a false fold removes a reviewer's finding
# from the table entirely, while a missed one only prints a duplicate row, so
# the shorter of the two strings has to be long enough that its appearing inside
# the other is evidence rather than coincidence. Four words of normalised prose.
#
# ceiling: one length threshold for every finding, so a genuinely short
# restatement ("drop the retry") never folds and prints a duplicate row.
# Upgrade trigger: if a duplicate row is seen surviving the fold because its
# summary was under this length, key the text signal on the source comment's
# own sentence rather than on triage's summary of it, which is longer and is
# the reviewer's own words.
_MIN_RESTATEMENT_CHARS = 24


def _restates(one: str, other: str) -> bool:
    """Whether two normalised texts are the same point, by exact containment.

    Symmetric because neither surface is reliably the fuller one: triage's
    summary of a review-body paragraph may expand on the inline comment it
    restates or be expanded on by it. The length gate applies to both, so the
    string found inside the other is always the one that had to be long enough.
    """
    if len(one) < _MIN_RESTATEMENT_CHARS or len(other) < _MIN_RESTATEMENT_CHARS:
        return False
    return one in other or other in one


@dataclass(frozen=True)
class ThreadRestatement:
    """One review thread's text, as a line-less comment item is matched to it.

    The second join signal, for the side of the fold `finding_location` cannot
    key: triage is asked for a line "if referenced in the item" and a prose
    paragraph often references none, so the location key is empty on exactly
    the copy the fold exists to remove.

    The reviewer still has to match, for the reason the location key requires it
    — two people writing about one point are writing about two different things
    — and a file named on both sides has to match too. Only the text is new.
    """

    thread_id: str
    reviewer: str
    file: str
    summary: str
    body: str

    def covers(self, entry: CommentItem) -> bool:
        """Whether `entry` is this thread's point, restated."""
        if (entry.reviewer or "") != self.reviewer:
            return False
        if entry.file and self.file and entry.file != self.file:
            return False
        said = normalised_finding_text(entry.summary)
        return any(_restates(said, mine) for mine in (self.summary, self.body))


def thread_restatements(
    entries: Iterable[CommentItem], threads_by_id: dict[str, ReportThread],
) -> tuple[ThreadRestatement, ...]:
    """The text each review thread in this round can be restated as.

    Two texts per thread, because the round holds two renderings of it: triage's
    one-line summary, which is what the table prints, and the reviewer's own
    comment body, which is what a top-level comment restating the point is most
    likely to have copied.
    """
    found = []
    for entry in entries:
        thread = threads_by_id.get(entry.id)
        if not thread:
            continue
        root = thread.comments[0] if thread.comments else {}
        found.append(ThreadRestatement(
            thread_id=entry.id,
            reviewer=entry.reviewer or thread.reviewer,
            file=entry.file or thread.file,
            summary=normalised_finding_text(entry.summary),
            body=normalised_finding_text(str(root.get("body", "") or "")),
        ))
    return tuple(found)


def duplicate_thread_map(
    entries: list[CommentItem], threads_by_id: dict[str, ReportThread],
) -> dict[str, str]:
    """Each comment item a review thread already covers, mapped to that thread's id.

    Triage decomposes a top-level comment into items without knowing which of
    its points an inline thread already carries, so one review finding can
    arrive twice — once as a thread and once as a fragment of the comment that
    restated it. Rendering both puts one point in the table under two outcomes
    that need not agree, which reads as the summary contradicting itself. The
    thread is the copy that stays: it is where the reply lands and where
    resolution is recorded.

    Two join signals, asked in that order. `finding_location` is the precise
    one and its ceiling comment names what its coarsening costs. An item it
    cannot key at all — no line, which is the ordinary shape of a decomposed
    item — falls to `ThreadRestatement`, where the same reviewer's text has to
    contain the item's or be contained by it. When several threads cover an
    item, the first in `entries` order is the one named.

    The one owner of the question, read by the fold (`duplicate_item_ids`) and
    by reconciliation, which hands a folded item its thread's settlement — two
    matchers would let an item be hidden from the table yet stay owed.
    """
    by_location: dict[str, str] = {}
    for e in entries:
        key = finding_location(e) if e.id in threads_by_id else ""
        if key:
            by_location.setdefault(key, e.id)
    restated = thread_restatements(entries, threads_by_id)
    covering: dict[str, str] = {}
    for e in entries:
        if e.id in threads_by_id or not pr.permalinks.comment_item_source(e).ok:
            continue
        location = finding_location(e)
        if location:
            thread_id = by_location.get(location)
        else:
            thread_id = next((r.thread_id for r in restated if r.covers(e)), None)
        if thread_id:
            covering[e.id] = thread_id
    return covering


def duplicate_item_ids(
    entries: list[CommentItem], threads_by_id: dict[str, ReportThread],
) -> set[str]:
    """Ids of comment items a review thread in the same table already covers.

    The key set of `duplicate_thread_map`, which says how the join is made.
    """
    return set(duplicate_thread_map(entries, threads_by_id))


def folded_item_ids(
    content: RoundContent, threads_by_id: dict[str, ReportThread],
) -> set[str]:
    """The ids no bucket will render, folded across every bucket at once.

    Which buckets a fold looks at is one decision, and this is where it is
    made. Folding is cross-bucket by nature — the thread that keeps a point may
    sit in a different bucket from the comment item restating it — so a caller
    holding only one bucket cannot answer for it, and a caller that rebuilt the
    list would be a second place to keep in step with the first.

    `summary_render.build_summary_body` reads this to drop the rows and the
    counts over them; `_warn_unattributed_fixes` reads it so what it counts is
    what the table goes on to publish. Both recompute rather than pass a set
    between them:
    it is a pure read of the buckets, so recomputing makes the two agree by
    construction, where a threaded value could arrive stale and put the count
    back out of step with the table — the very fault this answers.

    Every bucket the round has, not a list of them named here: an outcome added
    to the round's vocabulary is folded across from the moment it exists, where
    a signature naming the buckets would keep folding the old set until someone
    noticed.
    """
    return duplicate_item_ids(_every_entry(content), threads_by_id)


def folded_locations(
    content: RoundContent, threads_by_id: dict[str, ReportThread],
) -> frozenset[str]:
    """The locations this round's fold accounts for, across every bucket.

    `folded_item_ids` says which entries the fold removes; this says where
    they were. `summary_scope.carried_over_rows` needs the second question,
    because what it has to recognise is a *published* row at one of those
    locations — there is no entry of its own to match ids against.

    Cross-bucket for the reason `folded_item_ids` is, and reading the same
    buckets: the thread keeping a point and the item restating it need not
    share an outcome.
    """
    return thread_covered_locations(_every_entry(content), threads_by_id)


def folded_restatements(
    content: RoundContent, threads_by_id: dict[str, ReportThread],
) -> frozenset[str]:
    """The text of each item this round folded that had no location to fold at.

    The other half of what `summary_scope.carried_over_rows` needs, and needed
    for the same reason `folded_locations` is: a row this render folded was
    published under its own anchor before the fold could reach it, and carrying
    it forward verbatim would put back the duplicate the fold just removed. An
    item folded on text has no location, so `folded_locations` cannot name it
    and the published row would be carried every round for the life of the PR.

    Normalised here rather than at the comparison, because the published side
    has only the rendered summary cell to be recognised by and the two forms are
    only interchangeable if one function spells them.
    """
    entries = _every_entry(content)
    folded = duplicate_item_ids(entries, threads_by_id)
    return frozenset(
        normalised_finding_text(e.summary) for e in entries
        if e.id in folded and not finding_location(e)
    )


def _every_entry(content: RoundContent) -> list[CommentItem]:
    """Every entry the round holds, whichever bucket it sits in."""
    return [e for entries in content.by_outcome.values() for e in entries]


# The two anchor shapes a published row can be identified by. Not markdown
# primitives: what they match is a GitHub review thread and a decomposed
# comment item, which is PR vocabulary — `core.markdown` owns the cell, this
# owns what a cell of ours says.
#
# They live beside `row_key_from_cells` rather than beside the re-parser
# because identity is what reads them, and identity has one definition that
# both a freshly rendered row and a published one go through. What they are
# built from lives on `CommentSourceKind`, with the writer: a reader that
# restated the alternation would stop recognising a permalink this tool itself
# emits the moment a kind was added, and a row whose anchor no reader matches
# loses its identity between rounds.
ITEM_ANCHOR_RE = re.compile(
    r"#(?:" + "|".join(re.escape(a) for a in CommentSourceKind.anchors()) + r")-\d+")
THREAD_ANCHOR_RE = re.compile(r"#" + re.escape(THREAD_ANCHOR) + r"\d+")


def row_key_from_cells(cells: list[str]) -> str:
    """Identity of one summary row, from its cells. The whole definition.

    A thread anchor is identity on its own: one `#discussion_r` id names one
    review thread, which this renderer writes one row for. A comment anchor is
    not. Triage decomposes a top-level comment into N items, and every one of
    them links back to the one `#issuecomment` / `#pullrequestreview` permalink
    the comment has — so the anchor names the source the row was cut from,
    while the summary cell is what tells the siblings apart. Keying the
    siblings alike collapses them: each map built on this key keeps one row per
    key, so N findings reach the table as one.

    Falls back to the row's own text for a row with no permalink — a comment
    item whose source could not be resolved. Link targets and backticks are
    stripped so the same entry keys the same way however it was decorated, and
    the Action cell is left out of every form because a later round changing it
    (deferred to fixed) is exactly the case that must count as the same row.

    Cells, not the typed entry, are what identity is derived from, and the two
    are not interchangeable. The file cell carries whatever
    `permalinks.anchored_line` decided at render time, which is the bare path
    when the anchor could not be held in the SHA being linked — an entry with a
    line number renders, and must key as, a row without one. A summary
    containing a markdown link renders nested, and recovering it from the
    published row yields a different string than the entry's own summary. Both
    cases are ones where a key built from the entry disagrees with the row the
    reader sees, which is the disagreement this function exists to prevent.

    The anchor search runs over the whole row rather than the cell that carries
    the link, because that is what the published-row path has always done and
    narrowing it is a semantic change rather than a refactor.
    """
    row = " | ".join(cells)
    thread = THREAD_ANCHOR_RE.search(row)
    if thread:
        return thread.group(0)
    item = ITEM_ANCHOR_RE.search(row)
    if item:
        # ceiling: the summary cell is the whole of what separates one item
        # from its siblings, so a round that rewords an item's summary keys it
        # as a new row and the published one carries forward beside it.
        # Upgrade trigger: once a reworded item is seen rendering twice, write
        # the item's synthetic id into the row and key on that instead.
        return f"{item.group(0)} | {core.markdown.plain_cell(cells[0])}"
    return " | ".join(
        core.markdown.plain_cell(cell) for cell in cells[:len(TABLE_COLUMNS) - 1]
    )


def location_from_cells(cells: list[str]) -> str:
    """Reviewer and file cell of a row, stripped of decoration.

    The cell-level counterpart of `finding_location`: what two rows about one
    point at one line still share once the anchors, the pinned SHAs and the
    outcome cell are taken away. "" for a row naming no line, which can never
    establish that two rows are the same finding.

    Same coarsening, same tradeoff — see the ceiling comment on
    `finding_location` — and one step coarser again, because the reviewer and
    file cells are all a row carries to match on.

    The `@` the Reviewer cell is rendered with is stripped, because these keys
    are compared against `finding_location`'s, which carry the bare login. The
    two forms are only interchangeable if they spell the reviewer the same way.
    """
    if len(cells) < len(TABLE_COLUMNS):
        return ""
    location = core.markdown.plain_cell(cells[2])
    if ":" not in location:
        return ""
    reviewer = core.markdown.plain_cell(cells[1]).removeprefix("@")
    return f"{reviewer}|{location}"


def text_key_from_cells(cells: list[str]) -> str:
    """The Thread cell of a row, in the form the text fold compares.

    The cell-level counterpart of `normalised_finding_text`, for the half of the
    fold that has no location to key on.
    """
    if len(cells) < len(TABLE_COLUMNS):
        return ""
    return normalised_finding_text(core.markdown.plain_cell(cells[0]))


class _ActionVocabulary(StrEnum):
    """Shared shape for the two halves of the Action-cell vocabulary.

    A member's *value* is its opening — the prefix a published cell is
    recognised by — so the member is its own parse key, and an f-string built
    on the member writes exactly what `matching` will later read back out of
    the published comment. That is the whole of what one owner buys: the
    wording cannot be declared in one place and parsed in another, because
    there is only the one place.

    `outcome` is what a cell carrying this opening *reports*, which is not the
    same question as which bucket rendered it. A FIXED row can render
    `ADDRESSED_IN` when the pass cannot name the commit, so the outcome rides
    on the member and the bucket stays a fact about the caller. The published
    marker carries the bucket; the cell is the citation.

    Subclassing `StrEnum` rather than holding a table of dataclasses keeps the
    member set closed at class-definition time. A registry populated as modules
    import is only complete once every module that contributes to it has been
    imported, which is the sweep test's weakness moved into the type.
    """

    def __new__(cls, opening: str, outcome: FixOutcome) -> _ActionVocabulary:
        obj = str.__new__(cls, opening)
        obj._value_ = opening
        obj.outcome = outcome
        return obj

    @classmethod
    def vocabularies(cls) -> tuple[type[_ActionVocabulary], ...]:
        """Both halves, live and retired, in the order a reader should see them.

        Every reader goes through this rather than naming one enum, because a
        published cell is as likely to carry a retired opening as a live one —
        the comment outlives the builder.
        """
        return (ActionCell, RetiredActionCell)

    @classmethod
    def members(cls) -> tuple[_ActionVocabulary, ...]:
        """Every opening either half declares, longest first.

        Longest-first is the scan order, and it is what makes an opening that
        extends another safe. "Fix applied (commit not recorded)" opens with
        the retired "Fix applied", and the longer one is the more specific
        claim about what the cell says — so resolving to it is right, not a
        collision to be legislated away. The predecessor of this scan walked a
        dict in insertion order, which made the answer depend on declaration
        order and needed a test forbidding overlap to stay correct.
        """
        return tuple(sorted(
            (m for v in cls.vocabularies() for m in v),
            key=lambda m: len(m.value), reverse=True,
        ))

    @classmethod
    def matching(cls, cell: str) -> _ActionVocabulary | None:
        """The member whose opening this cell carries, or None for one we did not write."""
        for member in cls.members():
            if cell.startswith(member.value):
                return member
        return None

    @classmethod
    def openings(cls) -> tuple[str, ...]:
        """Every opening as a plain string, for `str.startswith`."""
        return tuple(m.value for m in cls.members())


class ActionCell(_ActionVocabulary):
    """Every Action cell this renderer writes, and what each one reports.

    One declaration per wording, read by the builder that prints it and by the
    table that parses it back. The reply-side counterpart of
    `thread_replies.GENERATED_REPLY_PREFIXES`, and read two ways: to tell a
    cell we produced apart from one somebody rewrote by hand, and to tell a
    round that changed a row's outcome from one that only re-worded it.

    Naming the outcome on the member is what makes the second reading possible.
    One outcome is written several ways — a fix reported with a commit one
    round and without one the next, see `summary_row.fixed_status_for` — so a
    cell compared against a cell reports a change that did not happen, and
    restates the row for the life of the PR.

    The members with a variable tail are built through `fixed_in`,
    `addressed_in` and `deferred` rather than by interpolating a literal. Each
    writes the member as its opening, so a dynamic cell cannot carry a wording
    this enum has not declared — which is the half of the invariant a sweep
    test used to be the only guard for.

    A wording no builder produces any more belongs in `RetiredActionCell`, not
    here: a published summary outlives the code that wrote it, and dropping an
    opening freezes every row still carrying it.
    """

    FIXED_IN = ("Fixed in ", FixOutcome.FIXED)
    COMMIT_FAILED = ("Fix applied (commit failed — pre-commit hook?)", FixOutcome.FIXED)
    UNATTRIBUTED = ("Fix applied (commit not recorded)", FixOutcome.FIXED)
    PUSH_HELD = ("Fix committed locally (push held pending discussion)", FixOutcome.FIXED)
    PUSH_FAILED = ("Fix committed locally (push failed)", FixOutcome.FIXED)
    PUSH_LOST = (
        "Fix committed locally (push reported success, remote does not have it)",
        FixOutcome.FIXED)
    PUSH_UNVERIFIED = (
        "Fix committed and pushed (could not reach the remote to confirm)",
        FixOutcome.FIXED)
    PENDING = ("Fix pending", FixOutcome.FIXED)
    DEFERRED = ("Deferred", FixOutcome.DEFERRED)
    ADDRESSED_IN = ("Addressed in ", FixOutcome.ALREADY_ADDRESSED)
    OUTSIDE_THE_PASS = ("Addressed outside the fix pass", FixOutcome.SETTLED_ELSEWHERE)
    DISMISSED = ("Dismissed (invalid)", FixOutcome.DISMISSED)
    DECLINED = ("Declined", FixOutcome.DECLINED)
    CONTESTED = ("Contested — needs discussion", FixOutcome.NEEDS_HUMAN)
    CONFLICTING = ("Conflicting reviewer feedback", FixOutcome.NEEDS_HUMAN)
    QUESTION = ("Question for the author", FixOutcome.NEEDS_HUMAN)
    COMPLEX = ("Too complex to auto-fix", FixOutcome.NEEDS_HUMAN)
    NEEDS_DISCUSSION = ("Needs discussion", FixOutcome.NEEDS_HUMAN)

    @classmethod
    def fixed_in(
        cls, sha: str, repo: str, host: str = "", *, verified: bool | None = None,
        answer: str = "",
    ) -> str:
        """The status cell that names the commit carrying a row.

        One spelling for every surface that claims a fix landed: the fixed rows,
        and the satisfied rows a commit made true after the reviewer asked.

        The hedge is a suffix rather than a different opening, so `matching`
        still reads the row as FIXED from `FIXED_IN`. A wording that changed the
        opening would make an unverified row differ from its own published copy
        on every comparison, and restate it for the life of the PR.

        Only an explicit False hedges. None is a pass that never ran the gate —
        including every satisfied row, where the reviewer themself confirmed the
        behaviour and no gate could say more than they did.

        `answer` is what a question's row tells its reviewer, after the commit
        and the hedge. A suffix for the same reason the hedge is: the opening is
        what `matching` reads, and it must not move.
        """
        cell = f"{cls.FIXED_IN}[`{sha}`]({pr.permalinks.commit_permalink(repo, sha, host)})"
        if verified is False:
            cell += " (unverified)"
        return cls.with_answer(cell, answer)

    @staticmethod
    def with_answer(cell: str, answer: str) -> str:
        """`cell` followed by a question's answer, or unchanged when there is none."""
        return f"{cell} — {ANSWER_PREFIX} {answer}" if answer else cell

    @classmethod
    def addressed_in(
        cls, sha: str, repo: str, host: str = "", *, verified: bool | None = None,
    ) -> str:
        """The status cell that names the tree that already satisfies a row.

        Same shape as `fixed_in`: the Action is a commit, not a verdict word.
        The hedge is a suffix for the same reason it is on `fixed_in` — so
        `matching` still reads the opening as ADDRESSED_IN.
        """
        cell = f"{cls.ADDRESSED_IN}[`{sha}`]({pr.permalinks.commit_permalink(repo, sha, host)})"
        return f"{cell} (unverified)" if verified is False else cell

    @classmethod
    def deferred(cls, issue_id: str = "", issue_url: str = "") -> str:
        """The status cell for a deferred row, naming its tracking issue if it has one.

        A deferral with no issue behind it renders the bare opening, which is
        also what a run that could not file the issue leaves — see
        `comments_fix.CloseoutDebt.deferred_issue`, which is what tells the two
        apart for the operator. The row reads the same either way, and reads as
        DEFERRED in all three shapes.
        """
        if issue_id and issue_url:
            return f"{cls.DEFERRED} → [{issue_id}]({issue_url})"
        if issue_id:
            return f"{cls.DEFERRED} → {issue_id}"
        return cls.DEFERRED


class RetiredActionCell(_ActionVocabulary):
    """Openings no builder produces any more, kept so live PRs keep parsing.

    A summary comment outlives the code that wrote its cells. An opening this
    tool has stopped emitting still opens rows on open PRs, and dropping it
    reads every one of them as hand-written — frozen at whatever the published
    comment said, for the life of the PR. So a wording is retired here, never
    deleted.

    A separate enum rather than a flag on `ActionCell`, so a builder cannot
    reach one by accident: there is no live member to name, and the sweep test
    asserts that every cell a builder emits matches an `ActionCell` and not one
    of these. A flag would leave a retired member exactly as reachable as a live
    one, and "not emittable" would be a naming convention.

    The three bare `Fix…` openings are what the live wordings used to be
    matched by — one opening standing in for a family of longer cells. Each
    full cell is now its own member, so the bare forms emit nothing, but a
    comment published before that change carries them and must still parse.
    """

    APPLIED = ("Fix applied", FixOutcome.FIXED)
    COMMITTED_LOCALLY = ("Fix committed locally", FixOutcome.FIXED)
    COMMITTED_AND_PUSHED = ("Fix committed and pushed", FixOutcome.FIXED)
    IN_DESCRIPTION = ("Added to the PR description (no commit)", FixOutcome.FIXED)
    ALREADY_ADDRESSED = ("Already addressed", FixOutcome.ALREADY_ADDRESSED)


class HumanReason(Enum):
    """Why a thread was routed to a human, in both spellings it is written in.

    `value` is the machine-readable token stamped on the entry's `reason`.
    `to_outcome` persists it as `ItemOutcome.reason`, and a later `--finish`
    reads it back out of the state file to render the Action cell through
    `prose_for` — that round trip is why the values must stay stable. They also
    leave the process verbatim, in the stdout JSON report and the
    `publishing_hold` trail entry, but neither of those interprets them.

    `--track` and the deferral replies read neither: both work the deferred
    bucket, whose `reason` is free text ("agent could not auto-fix") and never
    a member of this enum.

    `cell` is the `ActionCell` the summary table shows for this reason, and
    `prose` is that member's wording. The member is named rather than the
    wording restated, so the five needs-human openings are declared once,
    beside every other Action cell, and a token cannot reach the published
    comment the way `needs_discussion` once did.
    """

    CONTESTED = ("contested", ActionCell.CONTESTED)
    CONFLICTING = ("conflicting", ActionCell.CONFLICTING)
    QUESTION = ("question", ActionCell.QUESTION)
    COMPLEX = ("complex", ActionCell.COMPLEX)
    NEEDS_DISCUSSION = ("needs_discussion", ActionCell.NEEDS_DISCUSSION)

    def __new__(cls, value: str, cell: ActionCell) -> HumanReason:
        obj = object.__new__(cls)
        obj._value_ = value
        obj.cell = cell
        return obj

    @property
    def prose(self) -> str:
        """The Action cell text for this reason — the member's own wording."""
        return self.cell.value

    @classmethod
    def prose_for(cls, reason: str) -> str:
        """The Action cell text for `reason`, readable whatever it holds.

        A reason no member claims — an older state file, a hand-edited entry —
        falls back to the generic prose rather than being emitted raw, since an
        unrecognised token in a published comment is the failure this maps away.
        """
        try:
            return cls(reason).prose
        except ValueError:
            return cls.NEEDS_DISCUSSION.prose


# Every opening either half of the vocabulary declares, for `str.startswith`.
# Derived rather than listed: a wording added to `ActionCell` is one this
# recognises without a second edit, which is the duplication that froze rows.
GENERATED_ACTION_PREFIXES = _ActionVocabulary.openings()


def action_outcome(cell: str) -> FixOutcome | None:
    """The outcome an Action cell reports, or None for one we did not write.

    Read on both sides of the comparison `RoundScope.covers` makes: the cell a
    published comment carries, and the one this round's render would put in its
    place. Two cells reporting the same outcome in different words is the case
    the table exists to answer, so both sides have to come through here.

    None is not "some outcome we cannot name" but "no claim to compare
    against": a cell a person wrote, or a wording retired before this
    vocabulary was. Both are rows `summary_scope.hand_written_rows` owns, and
    reading either as an outcome would let every round's own render differ from
    it and restate the row.
    """
    member = _ActionVocabulary.matching(cell)
    return member.outcome if member else None


def is_generated_action(cell: str) -> bool:
    """Whether an Action cell on a legacy row is still one of ours, in template shape.

    Read only for rows of a comment written before rows were marked — a marked
    row's authorship is its digest (`published_record.row_is_intact`).

    ceiling: an opening is the whole test, so a hand edit that appends to a
    generated cell ("Fixed in `abc` — but see below") still reads as generated
    and is overwritten on the next round. Confined to legacy comments. Upgrade
    trigger: once `gh search prs --author @me --state open --created
    "<2026-10-02"` returns nothing, delete this with
    `summary_scope._legacy_row`.
    """
    return cell.startswith(GENERATED_ACTION_PREFIXES)


@dataclass(frozen=True)
class HeldRow:
    """A published summary row whose Action cell a human wrote.

    `published` is re-emitted in place of `replaced_by`, which is what this
    render would otherwise have said. Both halves are carried so the run can
    report the swap in full: a hand edit is only defensible as a hand edit if
    the reader can see what the generated cell would have claimed instead.
    """

    key: str
    published: str
    replaced_by: str
