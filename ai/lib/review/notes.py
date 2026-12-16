"""Questions and Verified notes as inline review threads.

A question or a verified note that names a file and a line inside the diff is
posted as an inline comment of its own, so the author answers it where it
applies; one with no anchor stays in the review body, where it has always been.
`place_notes` splits a record that way: the comments to post, and the record
the body is rendered from, minus every note now carried inline.

A posted note opens with its tag (`posted_note_tag`) and carries two hidden
markers, the stable ID a later round matches a reply thread back to (`note_stable_id`)
and its kind (`review.grammar.note_marker`), which is what `resolve_verified_threads`
reads. A note already on the PR from an earlier round is dropped, not posted
again — `review.dedup` is the one comparison.
"""

# doc-group: publishing

from __future__ import annotations

from dataclasses import dataclass, replace

import core.log
import core.publishing
from gh.pr_data import PRData
from pr.comments import resolve_thread
from review.dedup import dedup_against_posted
from review.format import DIFF_SIDE_RIGHT, anchor_in_diff, parse_diff_hunks
from review.grammar import (
    FindingIdentity, NoteKind, note_kind_of, note_marker, posted_note_tag, sid_marker,
)
from review.record import Question, ReviewRecord, VerifiedNote
from review.types import Finding


def note_stable_id(path: str | None, line: int | None, body: str) -> str:
    """The stable ID of a question or verified note, the same one at post time and in the next round."""
    return FindingIdentity.of_fields(path or "", line, body).stable_id


@dataclass(frozen=True)
class PlacedNote:
    """A note that will be posted inline: the record entry it came from and where it lands."""

    source: Question | VerifiedNote
    full_path: str

    @property
    def kind(self) -> NoteKind:
        return NoteKind.QUESTION if isinstance(self.source, Question) else NoteKind.VERIFIED

    def comment(self) -> dict:
        """The GitHub inline review comment for this note."""
        s = self.source
        note_id = s.id if isinstance(s, Question) else ""
        head = (
            posted_note_tag(self.kind, note_id)
            + sid_marker(note_stable_id(s.path, s.line, s.body))
            + note_marker(self.kind)
        )
        return {
            "path": self.full_path, "side": DIFF_SIDE_RIGHT, "line": s.line,
            "body": f"{head} {s.body}",
        }


@dataclass(frozen=True)
class NotePlacement:
    """Which notes go inline, and the record the body is rendered from.

    `full` is the record less the notes already on the PR; `placed` are the
    ones that go inline. `record` is `full` less `placed`, which is what the
    body shows. `full` is kept so a retry against a fresher diff can re-anchor
    `placed`, or give them back to the body when it gives up on inline posting.
    """

    full: ReviewRecord
    placed: tuple[PlacedNote, ...] = ()

    @classmethod
    def empty(cls, record: ReviewRecord) -> "NotePlacement":
        return cls(record)

    @property
    def record(self) -> ReviewRecord:
        inline = {id(p.source) for p in self.placed}
        return replace(
            self.full,
            questions=tuple(q for q in self.full.questions if id(q) not in inline),
            verified=tuple(v for v in self.full.verified if id(v) not in inline),
        )

    @property
    def comments(self) -> list[dict]:
        return [p.comment() for p in self.placed]

    def reanchor(self, diff_text: str) -> "NotePlacement":
        """This placement against a fresher diff; a note that no longer anchors returns to the body."""
        hunks = parse_diff_hunks(diff_text)
        kept = []
        for p in self.placed:
            path = anchor_in_diff(p.source.path, p.source.line, hunks)
            if path:
                kept.append(replace(p, full_path=path))
        return replace(self, placed=tuple(kept))


def _anchorable(note: Question | VerifiedNote) -> bool:
    return bool(note.path) and note.line is not None


def place_notes(
    record: ReviewRecord, diff_text: str, repo: str, pr: str,
    pr_data: PRData | None, *, dry_run: bool = False,
) -> NotePlacement:
    """Split `record`'s questions and verified notes into inline comments and the rest.

    A note with a path and a line inside a diff hunk is anchored. An anchored
    note already on the PR is dropped outright — a duplicate is the one thing
    not posted anywhere — which is checked only when posting for real, as
    findings' dedup is.
    """
    hunks = parse_diff_hunks(diff_text)
    candidates: list[PlacedNote] = []
    for note in (*record.questions, *record.verified):
        if not _anchorable(note):
            continue
        full_path = anchor_in_diff(note.path, note.line, hunks)
        if full_path:
            candidates.append(PlacedNote(note, full_path))

    duplicates: set[int] = set()
    if candidates and not dry_run:
        probes = [
            Finding(id="", severity="", seq=i, path=p.full_path, line=p.source.line,
                    end_line=None, body=p.source.body, full_path=p.full_path)
            for i, p in enumerate(candidates)
        ]
        _, dups = dedup_against_posted(probes, repo, pr, pr_data)
        duplicates = {f.seq for f in dups}
        if duplicates:
            core.log.info(f"Skipped {len(duplicates)} questions or notes duplicating existing comments")

    dropped = {id(p.source) for i, p in enumerate(candidates) if i in duplicates}
    full = replace(
        record,
        questions=tuple(q for q in record.questions if id(q) not in dropped),
        verified=tuple(v for v in record.verified if id(v) not in dropped),
    )
    return NotePlacement(full, tuple(p for i, p in enumerate(candidates) if i not in duplicates))


def resolve_verified_threads(repo: str, pr_data: PRData) -> int:
    """Resolve every open thread rooted at one of our `[Verified]` comments, and return how many.

    Idempotent: a resolved thread is skipped, so running it at the start of
    every post resolves last round's notes and leaves this round's for the next.
    A thread another person replied to is left open — a reply to a note that
    says "checked, no issue" is the author disagreeing, and a resolve cannot be
    undone from our side. The threads come from the consolidated PR query the
    post already holds, so an incomplete fetch resolves the ones it reached and
    says so; the next post reaches the rest.
    """
    bot = pr_data.viewer_login.lower()
    if not bot:
        core.log.warn("Could not tell which threads are ours — [Verified] threads left open")
        return 0
    if not pr_data.threads_complete:
        core.log.warn("Thread fetch was incomplete — some [Verified] threads may stay open until the next post")
    resolved = 0
    for thread in pr_data.review_threads:
        comments = thread.get("comments", {}).get("nodes", [])
        if thread.get("isResolved") or not comments:
            continue
        logins = [(c.get("author") or {}).get("login", "").lower() for c in comments]
        if logins[0] != bot or note_kind_of(comments[0].get("body", "")) is not NoteKind.VERIFIED:
            continue
        if any(login != bot for login in logins[1:]):
            continue
        if resolve_thread(thread["id"], repo):
            resolved += 1
        elif core.publishing.enabled():
            core.log.warn(f"Could not resolve [Verified] thread {thread['id']}")
    if resolved:
        core.log.info(f"Resolved {resolved} [Verified] thread{'s' if resolved != 1 else ''} from earlier rounds")
    return resolved
