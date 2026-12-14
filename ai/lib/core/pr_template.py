"""Where a repo's PR template is, and what it says — resolved in one place.

Three callers need the same answer: ``pr/describe.py`` for ``pr describe``,
``pr/create_content.py`` for ``pr create``, and the SessionStart hook that
tells the agent which template this repo ships. Before this module, the
since-retired Taskfile updater and ``pr describe`` each worked it out for
themselves and carried the candidate path list and the fallback
template as literals, under a comment asking whoever edited one to remember the
other. They had already drifted from GitHub: neither looked in ``docs/``, which
GitHub has always honoured, so a repo keeping its template there was told it had
none and got the fallback's headers pushed at it instead.

The resolution is a handful of ``stat`` calls against a checkout, so it is
re-derived on every read rather than recorded in config. A path cached in
``.workbench.yml`` is a second answer to a question the filesystem already
answers, and it is wrong the moment someone adds, moves, or deletes the file.
The rediscovery this module exists to stop was never the automation's — it was
the agent's, and the SessionStart line is what settles that.

The text is also parsed into ``## `` sections. Prose before the first heading is
preamble and never attaches to a section. ``## `` headings inside HTML comments
are ignored: they are not GitHub section boundaries, so they neither start a
section nor make the preceding live section optional via a deletability phrase
in that same comment. A section is optional when an HTML comment in its body
says to delete or remove the section; ``headers`` lists every heading and
``required_headers`` the ones a body must still carry. ``pr create`` and
``pr describe --body`` refuse a body that omits a required header, and the
SessionStart line names optional sections after ``optional:``. A required header
is present only when a line of the body is that heading (``line_is_heading``):
trailing whitespace is ignored, and a heading may carry extra text after the
header (``## Link ENG-123`` still counts as ``## Link``). A mention in prose, or
a nested heading such as ``### Follow-ups`` for ``## Follow-ups``, does not
count. A line equal to the heading counts wherever it sits, including inside a
fenced code block.

Bash reads through the CLI below rather than globbing for itself, the same way
it asks ``config_cli.py`` for a config value instead of parsing YAML twice. The
record it prints is:

    <relative path or empty><newline><template text>

The first line is the path relative to the repo root, empty when the repo ships
no template and the text that follows is this module's fallback. A path cannot
contain a newline, so the split is unambiguous — but note that a zero-byte
template yields a record with no newline at all, and a caller splitting on the
first one has to handle that rather than reading the path as the body.
"""

# doc-group: platform

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

# GitHub's single-file PR template, in all three directories it documents —
# `.github/`, the repo root, and `docs/` — and in both the lowercase and
# uppercase spellings that repos in the wild actually use.
#
# GitHub's filenames are not case sensitive and a checkout on a case-sensitive
# filesystem is, so both spellings are listed rather than one being assumed. The
# order only decides between two templates in one repo, which is a
# misconfiguration either way; what it must not do is miss a directory, which is
# what the two lists this replaces both did with `docs/`.
#
# ceiling: the single-file form only. GitHub also honours a
# `PULL_REQUEST_TEMPLATE/` directory of several templates in any of these three
# folders, and a `.txt` extension alongside `.md`. The directory form is left
# unresolved because GitHub picks between its templates by the `template` query
# parameter on the compare URL, which a resolver reading a checkout has no
# equivalent of — any choice here would be a guess at which one the author
# wanted. Upgrade if a repo we work in adopts the directory form: the resolver
# then needs a way to be told which template to use, not a better guess.
TEMPLATE_PATHS = (
    ".github/pull_request_template.md",
    ".github/PULL_REQUEST_TEMPLATE.md",
    "pull_request_template.md",
    "PULL_REQUEST_TEMPLATE.md",
    "docs/pull_request_template.md",
    "docs/PULL_REQUEST_TEMPLATE.md",
)

# What a repo that ships no template gets. Spelled here and rendered into
# `git.generated.md` by `git/bin/local/generate-git-rules`, so the sections the
# rules tell an agent to write are the sections the automation fills.
FALLBACK_TEMPLATE = "## Summary\n\n## Changes\n\n## Testing"

# A section header in a template: `##` followed by whitespace. Nested `###`
# headers are structure inside a section, not sections themselves, so a body is
# never asked to reproduce one.
_HEADER_PREFIX = "## "

# HTML comments only: a required section that says "Optionally add" or
# "If low risk" in prose must stay required. The inner pattern is the one
# templates actually write ("delete section if no issue", "Remove this section
# if none"). Other phrasings ("delete the section") do not match, so those
# sections stay required, which fails safe.
_HTML_COMMENT = re.compile(r"<!--(.*?)-->", re.DOTALL)
_DELETABLE_SECTION = re.compile(r"(?i)(?:delete|remove)(?: this)? section")

# Shared by the create and describe fill prompts so they cannot disagree about
# which sections a body may drop.
DELETABLE_SECTION_RULE = (
    "A section the template marks deletable — an HTML comment in its body "
    "saying to delete or remove the section — may be omitted when it has "
    "nothing to say. Required section headers must stay."
)

# Shared by every prompt that writes PR prose. The model sees commits and file
# names, not the semantics of the change, so a risk direction it states ("worst
# case, checks still run") is a guess that reads plausibly and may be inverted.
RISK_CLAIM_RULE = (
    "State no risk, worst case, blast radius or failure direction unless the "
    "commit messages state it; when they do, repeat it as written. Otherwise "
    "describe what changed and leave risk to the author."
)


@dataclass(frozen=True)
class TemplateSection:
    """One ``## `` heading and the body that follows it, up to the next heading.

    ``required`` is False when an HTML comment in that body says to delete or
    remove the section. Preamble text is never a section, so a comment there
    cannot flip the first heading.
    """

    header: str
    body: str
    required: bool


def line_is_heading(line: str, header: str) -> bool:
    """True when *line* is *header* as a markdown heading.

    Trailing whitespace on the line is ignored. The line matches when it
    equals the header, or when it starts with the header followed by
    whitespace (so ``## Link ENG-123`` still counts as ``## Link``). A
    deeper heading such as ``### Follow-ups`` does not match ``## Follow-ups``.
    The line is not unindented and fences are not special-cased: a line
    equal to the heading counts wherever it sits.
    """
    stripped = line.rstrip()
    if stripped == header:
        return True
    return (
        stripped.startswith(header)
        and len(stripped) > len(header)
        and stripped[len(header)].isspace()
    )


def _is_deletable(body: str) -> bool:
    def _comment_is_live_section_marker(comment: str) -> bool:
        # A commented-out ``## `` heading is not this section; a delete/remove
        # phrase in that comment belongs to the hidden heading, not the live one.
        if any(line.lstrip().startswith(_HEADER_PREFIX) for line in comment.splitlines()):
            return False
        return bool(_DELETABLE_SECTION.search(comment))

    return any(_comment_is_live_section_marker(comment) for comment in _HTML_COMMENT.findall(body))


def _blank_html_comments(text: str) -> str:
    """*text* with HTML comments replaced by spaces, newlines kept.

    Headings inside ``<!-- ... -->`` are not GitHub section headers — they do
    not render — so they must not become required PR-body sections. Blanking
    rather than deleting keeps line indexes aligned with the original text, so
    section bodies still include the comments ``_is_deletable`` reads.
    """
    def repl(match: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", match.group(0))
    return _HTML_COMMENT.sub(repl, text)


def _parse_sections(text: str) -> list[TemplateSection]:
    lines = text.splitlines()
    visible = _blank_html_comments(text).splitlines()
    starts = [i for i, line in enumerate(visible) if line.startswith(_HEADER_PREFIX)]
    sections: list[TemplateSection] = []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(lines)
        body = "\n".join(lines[start + 1:end])
        sections.append(TemplateSection(
            header=lines[start].strip(),
            body=body,
            required=not _is_deletable(body),
        ))
    return sections


@dataclass(frozen=True)
class PRTemplate:
    """A repo's PR template, checked in or fallen back to.

    ``path`` is relative to the repo root and empty when nothing is checked in,
    which is also what ``found`` reports — two readings of one fact, named
    rather than left for each caller to infer from an empty string.
    """

    text: str
    path: str

    @property
    def found(self) -> bool:
        """Whether the repo ships a template of its own."""
        return bool(self.path)

    @property
    def sections(self) -> list[TemplateSection]:
        """``## `` headings in order, each with the body that follows it."""
        return _parse_sections(self.text)

    @property
    def headers(self) -> list[str]:
        """Every ``## `` section heading, required or not."""
        return [section.header for section in self.sections]

    @property
    def required_headers(self) -> list[str]:
        """The section headers a body using this template must carry."""
        return [section.header for section in self.sections if section.required]


def load(root: Path) -> PRTemplate:
    """Resolve the PR template for the checkout at ``root``.

    Every candidate is repo-root-relative, so ``root`` must be the top of the
    work tree — resolved from a subdirectory, every candidate misses and the
    repo looks like one shipping no template.

    An unreadable file is treated as absent rather than raised. The callers are
    a PR description generator and a context line; neither is improved by
    failing over a template whose permissions are wrong, and both degrade to the
    fallback the same way a repo with no template does. A file that exists and
    is readable but is not valid UTF-8 — a binary file mistakenly named like a
    template — degrades the same way: ``read_text`` raises ``UnicodeDecodeError``
    rather than ``OSError`` for that case, so both are caught here.
    """
    for candidate in TEMPLATE_PATHS:
        path = root / candidate
        if not path.is_file():
            continue
        try:
            return PRTemplate(text=path.read_text(), path=candidate)
        except (OSError, UnicodeDecodeError):
            continue
    return PRTemplate(text=FALLBACK_TEMPLATE, path="")


def main(argv: list[str] | None = None) -> int:
    """Print the record documented in the module docstring, for bash.

    Exits 0 whether or not a template was found — "this repo ships none" is an
    answer, not a failure, and the empty first line carries it. A non-zero exit
    is reserved for a caller naming a root that is not a directory, which is a
    caller bug rather than a repo state.
    """
    parser = argparse.ArgumentParser(
        description="Resolve a repo's PR template path and contents.")
    parser.add_argument(
        "--root", default=".",
        help="repo root to resolve against (default: the working directory)")
    parser.add_argument(
        "--fallback", action="store_true",
        help="print the fallback template alone, resolving no repo")
    ns = parser.parse_args(argv)

    # The rules generator wants the fallback itself, not a repo's answer. Asked
    # for outright rather than extracted from a record resolved against an empty
    # directory: that spelling needs a temp directory to clean up and a second
    # stage to strip the path line, and a shell pipeline's exit status is the
    # stripper's rather than this program's.
    if ns.fallback:
        print(FALLBACK_TEMPLATE)
        return 0

    root = Path(ns.root)
    if not root.exists():
        print(f"no such directory: {root}", file=sys.stderr)
        return 1
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 1

    template = load(root)
    print(template.path)
    print(template.text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
