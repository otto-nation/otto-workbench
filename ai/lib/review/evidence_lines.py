"""Where a finding's quoted evidence sits in its file.

Evidence verification proves the quote is in the file; it says nothing about
the `line`/`end_line` the finding cites. A finding anchored a few lines off
posts its comment on the wrong code, or falls outside every diff hunk and is
demoted to the review body. The evidence is the thing the agent copied from the
file, so it is the authority: when the cited range does not contain it, the
range moves to where it is.
"""

# doc-group: findings

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

StripComments = Callable[[str], str]


@dataclass(frozen=True)
class LineSpan:
    """An inclusive range of 1-based file lines."""

    start: int
    end: int

    def overlaps(self, start: int, end: int) -> bool:
        return self.start <= end and start <= self.end

    def distance_from(self, line: int) -> int:
        return min(abs(self.start - line), abs(self.end - line))


@dataclass(frozen=True)
class CitedLines:
    """Where a finding points: `end_line` is None for a single line."""

    line: int
    end_line: int | None = None


def _code_lines(text: str, strip_comments: StripComments) -> list[tuple[int, str]]:
    """The non-blank, comment-stripped lines of `text` with their 1-based numbers."""
    stripped = strip_comments(text).split("\n")
    return [(n, t.strip()) for n, t in enumerate(stripped, start=1) if t.strip()]


def _fragments(evidence: str, strip_comments: StripComments) -> list[list[str]]:
    """The evidence's fragments (split on a lone `...`) as lists of code lines."""
    parts = re.split(r"(?m)^\s*\.\.\.\s*$", evidence)
    fragments = [[t for _, t in _code_lines(p, strip_comments)] for p in parts if p.strip()]
    return [f for f in fragments if f]


def _next_start(texts: list[str], fragment: list[str], begin: int) -> int | None:
    """The first index at or after `begin` where `fragment` occurs line for line."""
    size = len(fragment)
    for i in range(begin, len(texts) - size + 1):
        if texts[i:i + size] == fragment:
            return i
    return None


def evidence_spans(evidence: str, content: str, strip_comments: StripComments) -> list[LineSpan]:
    """Every span of `content` where the evidence sits, its fragments in order.

    Lines are compared whole after the same comment stripping and trimming the
    evidence match applies. Each span starts at an occurrence of the first
    fragment and ends where the last fragment follows it, so a boilerplate
    fragment (`}`, `return nil`) elsewhere in the file is never a span of its
    own. Evidence that cannot be placed line for line, in order, yields none,
    and the caller leaves that finding's location alone.
    """
    fragments = _fragments(evidence, strip_comments)
    file_lines = _code_lines(content, strip_comments)
    texts = [t for _, t in file_lines]
    if not fragments or not texts:
        return []
    spans: list[LineSpan] = []
    begin = 0
    while (first := _next_start(texts, fragments[0], begin)) is not None:
        end = _chain_end(texts, fragments, first)
        if end is not None:
            spans.append(LineSpan(file_lines[first][0], file_lines[end][0]))
        begin = first + 1
    return spans


def _chain_end(texts: list[str], fragments: list[list[str]], first: int) -> int | None:
    """The index of the last line of the fragments chained from `first`, or None."""
    end = first + len(fragments[0]) - 1
    for fragment in fragments[1:]:
        start = _next_start(texts, fragment, end + 1)
        if start is None:
            return None
        end = start + len(fragment) - 1
    return end


def corrected_range(
    line: int, end_line: int | None, spans: list[LineSpan],
) -> CitedLines | None:
    """The location to move a finding to, or None when it is already right.

    Right means the cited range overlaps a span. Otherwise it is the span
    nearest the cited start, so a quote that occurs twice resolves to the
    occurrence the agent was closest to.
    """
    if not spans:
        return None
    last = end_line if end_line is not None else line
    if any(s.overlaps(line, last) for s in spans):
        return None
    nearest = min(spans, key=lambda s: s.distance_from(line))
    return CitedLines(nearest.start, nearest.end if nearest.end > nearest.start else None)
