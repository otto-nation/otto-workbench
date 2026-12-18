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

LineSpan = tuple[int, int]


def _code_lines(text: str, strip_comments) -> list[tuple[int, str]]:
    """The non-blank, comment-stripped lines of `text` with their 1-based numbers."""
    out = []
    for number, raw in enumerate(text.split("\n"), start=1):
        stripped = strip_comments(raw).strip()
        if stripped:
            out.append((number, stripped))
    return out


def _fragments(evidence: str) -> list[list[str]]:
    """The evidence's fragments (split on a lone `...`) as lists of code lines."""
    parts = re.split(r"(?m)^\s*\.\.\.\s*$", evidence)
    return [[t for _, t in _code_lines(p, lambda s: s)] for p in parts if p.strip()]


def evidence_spans(evidence: str, content: str, strip_comments) -> list[LineSpan]:
    """Every (first, last) line span of `content` where an evidence fragment sits.

    Lines are compared whole after the same comment stripping and trimming the
    evidence match applies. A fragment that cannot be placed line for line
    contributes no span, so the caller leaves that finding's location alone.
    """
    file_lines = _code_lines(content, strip_comments)
    texts = [t for _, t in file_lines]
    spans: list[LineSpan] = []
    for fragment in _fragments(strip_comments_block(evidence, strip_comments)):
        starts = _starts(texts, fragment)
        spans.extend((file_lines[i][0], file_lines[i + len(fragment) - 1][0]) for i in starts)
    return spans


def _starts(texts: list[str], fragment: list[str]) -> list[int]:
    """Every index in `texts` where the `fragment` lines occur consecutively."""
    size = len(fragment)
    return [i for i in range(len(texts) - size + 1) if texts[i:i + size] == fragment]


def strip_comments_block(text: str, strip_comments) -> str:
    return "\n".join(strip_comments(line) for line in text.split("\n"))


def corrected_range(
    line: int, end_line: int | None, spans: list[LineSpan],
) -> tuple[int, int | None] | None:
    """The location to move a finding to, or None when it is already right.

    Right means the cited range overlaps a span. Otherwise it is the span
    nearest the cited start, so a quote that occurs twice resolves to the
    occurrence the agent was closest to.
    """
    if not spans:
        return None
    last = end_line if end_line is not None else line
    if any(start <= last and line <= stop for start, stop in spans):
        return None
    start, stop = min(spans, key=lambda s: min(abs(s[0] - line), abs(s[1] - line)))
    return start, (stop if stop > start else None)
