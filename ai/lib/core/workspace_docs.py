"""The frontmatter contract for plans and specs in a repository's workspace.

A plan or spec under `<container>/workspace/{plans,specs}/` opens with a flat
frontmatter block. This module owns that contract: which keys exist, what each may
hold, and what a file is missing. Every consumer asks it, so none of them restates a
rule.

`status` and `branch` are always present. `branch` takes a branch name, `not-created`
(the work has no branch yet) or `n/a` (no branch applies), so a missing value never has
to be interpreted. Kind, date, title and progress are derived from the path and the
body, never stored.

Finished documents are moved into `archive/` under their kind (`plans/archive/`,
`specs/archive/`). An archived document keeps its frontmatter and its status, so a `shipped` one still
names the PR that shipped it, and it meets the same contract as a live one. What archiving does to a
document is only where it lives: the lister hides it unless asked, and a plan still finds a spec that
has been archived. `ARCHIVABLE` is the statuses that may be archived — work that is no longer live.

`parse`, `kind_of` and `derive` are pure: text and path arithmetic only, no filesystem.
`derive` reads what a document says about itself outside its frontmatter — the date in its
filename, its first heading, its checkbox counts — so a lister shows them without storing
a second copy that could disagree.

Public: `Kind`, `Status`, `DocMeta`, `Problem`, `Parsed`, `Tasks`, `Derived`, `WORKSPACE_DIRNAME`,
`ARCHIVE_DIRNAME`, `ARCHIVABLE`, `FRONTMATTER_DELIMITER`, `NOT_APPLICABLE`, `parse`, `kind_of`,
`is_archived`, `derive`, `lacks_frontmatter`.
"""

# doc-group: platform

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from pathlib import PurePosixPath

# The directory under a container that holds plans/ and specs/. bin/resolve-workspace
# spells the same name in bash; tests/workspace_docs_test.py fails when they differ.
WORKSPACE_DIRNAME = "workspace"
# The directory under plans/ and specs/ that holds finished documents.
ARCHIVE_DIRNAME = "archive"
FRONTMATTER_DELIMITER = "---"
NOT_CREATED = "not-created"
NOT_APPLICABLE = "n/a"

_KEYS = ("status", "branch", "spec", "pr")
_PR_RE = re.compile(r"[1-9][0-9]*")
_BRANCH_RE = re.compile(r"\S+")
_DATE_PREFIX_RE = re.compile(r"(\d{4}-\d{2}-\d{2})-")
_TASK_RE = re.compile(r"\s*[-*] \[([ xX])\](?:\s|$)")
_FENCE_RE = re.compile(r"\s{0,3}(`{3,}|~{3,})(.*)$")


class Kind(Enum):
    """A document's kind; its value is the directory under the workspace."""

    PLAN = "plans"
    SPEC = "specs"


class Status(Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    IN_PROGRESS = "in-progress"
    SHIPPED = "shipped"
    PARKED = "parked"
    SUPERSEDED = "superseded"


# What may be archived: work that is no longer live. A draft, an approved or an in-progress
# document is still going to be read, so moving it away from the others would hide it.
ARCHIVABLE = frozenset({Status.SHIPPED, Status.SUPERSEDED, Status.PARKED})

# A branch exists by the time work has started, so `not-created` there is a stale value.
_BRANCH_EXISTS = frozenset({Status.IN_PROGRESS, Status.SHIPPED})


@dataclass(frozen=True)
class DocMeta:
    status: Status
    branch: str
    spec: str | None = None
    pr: str | None = None

    @property
    def has_branch(self) -> bool:
        """Whether `branch` names a real branch rather than a sentinel."""
        return self.branch not in (NOT_CREATED, NOT_APPLICABLE)


@dataclass(frozen=True)
class Problem:
    field: str
    message: str


@dataclass(frozen=True)
class Parsed:
    """What `parse` found: the metadata when it is complete, and every problem."""

    meta: DocMeta | None
    problems: tuple[Problem, ...]

    @property
    def ok(self) -> bool:
        return not self.problems


def kind_of(path: str, workspace: str) -> Kind | None:
    """The kind of document *path* is, or None when it is not a plan or spec.

    Matched on whole path segments: the file must be a `.md` directly inside
    `<workspace>/plans` or `<workspace>/specs`, or inside their `archive/`, so
    `<workspace>/plans-old/x.md` and `<workspace>/plans/sub/x.md` are not documents.
    """
    target = PurePosixPath(path)
    if target.suffix != ".md":
        return None
    for kind in Kind:
        home = PurePosixPath(workspace) / kind.value
        if target.parent in (home, home / ARCHIVE_DIRNAME):
            return kind
    return None


def is_archived(path: str, workspace: str) -> bool:
    """Whether *path* is a plan or spec inside an `archive/` directory."""
    target = PurePosixPath(path)
    return kind_of(path, workspace) is not None and target.parent.name == ARCHIVE_DIRNAME


@dataclass(frozen=True)
class Tasks:
    """Checkbox counts: `done` of `total` `- [ ]` / `- [x]` items outside code fences."""

    done: int
    total: int


@dataclass(frozen=True)
class Derived:
    """What a document shows about itself outside its frontmatter; None when it shows nothing."""

    date: str | None
    title: str | None
    tasks: Tasks


def derive(name: str, text: str) -> Derived:
    """The date, title and task counts of the document called *name* with content *text*.

    The date is the `YYYY-MM-DD-` prefix of the filename and the title the first `# `
    heading; a line inside a fenced code block is neither a heading nor a task,
    so an example in a plan does not count as work.
    """
    date = _DATE_PREFIX_RE.match(name)
    title: str | None = None
    done = total = 0
    fence: str | None = None
    for line in text.removeprefix("\ufeff").splitlines():
        after = _fence_after(line, fence)
        # A line inside a fence, or the one that opens or closes it, is neither heading nor task.
        if fence is not None or after is not None:
            fence = after
            continue
        if title is None and line.startswith("# "):
            title = line[2:].strip() or None
        task = _TASK_RE.match(line)
        if task:
            total += 1
            done += task.group(1) != " "
    return Derived(date.group(1) if date else None, title, Tasks(done, total))


def _fence_after(line: str, fence: str | None) -> str | None:
    """The fence marker still open after *line*, given *fence* was open before it.

    A fence opens with three or more backticks or tildes and closes with at least as many
    of the same character and nothing after them; a backtick fence's info string cannot
    itself hold a backtick, which is what tells it from inline code.
    """
    found = _FENCE_RE.match(line)
    if not found:
        return fence
    marker, info = found.groups()
    if fence is None:
        return None if marker[0] == "`" and "`" in info else marker
    closes = marker[0] == fence[0] and len(marker) >= len(fence) and not info.strip()
    return None if closes else fence


def parse(kind: Kind, text: str) -> Parsed:
    """Check *text*, a plan or spec of *kind*, against the contract."""
    fields, problems = _fields(text)
    if fields is None:
        return Parsed(None, tuple(problems))
    status = _status(fields, problems)
    branch = _branch(fields, status, problems)
    spec = _spec(fields, kind, problems)
    pr = _pr(fields, status, problems)
    for key in fields:
        if key not in _KEYS:
            problems.append(Problem(key, f"unknown key '{key}'; expected one of {', '.join(_KEYS)}"))
    if problems or status is None or branch is None:
        return Parsed(None, tuple(problems))
    return Parsed(DocMeta(status, branch, spec, pr), ())


def lacks_frontmatter(text: str) -> bool:
    """Whether *text* does not open with a frontmatter block at all.

    That is a document written before the contract, as opposed to one whose block is there
    and wrong: only the first can be given a block without overwriting anything it said.
    """
    lines = text.removeprefix("\ufeff").splitlines()
    return not lines or lines[0].rstrip() != FRONTMATTER_DELIMITER


def _fields(text: str) -> tuple[dict[str, str] | None, list[Problem]]:
    if lacks_frontmatter(text):
        return None, [Problem("frontmatter", "no frontmatter: the file must open with a '---' block")]
    lines = text.removeprefix("\ufeff").splitlines()
    fields: dict[str, str] = {}
    problems: list[Problem] = []
    for line in lines[1:]:
        if line.rstrip() == FRONTMATTER_DELIMITER:
            return fields, problems
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep or not key or key != key.strip():
            problems.append(Problem("frontmatter", f"not a 'key: value' line: {line!r}"))
            continue
        if key in fields:
            problems.append(Problem(key, f"'{key}' is set twice"))
            continue
        fields[key] = value.strip().strip("'\"")
    problems.append(Problem("frontmatter", "frontmatter is not closed by a '---' line"))
    return None, problems


def _status(fields: dict[str, str], problems: list[Problem]) -> Status | None:
    raw = fields.get("status")
    if raw is None:
        problems.append(Problem("status", "status is required"))
        return None
    try:
        return Status(raw)
    except ValueError:
        allowed = ", ".join(s.value for s in Status)
        problems.append(Problem("status", f"status '{raw}' is not one of: {allowed}"))
        return None


def _branch(fields: dict[str, str], status: Status | None, problems: list[Problem]) -> str | None:
    raw = fields.get("branch")
    if raw is None:
        problems.append(Problem(
            "branch",
            f"branch is required: a branch name, '{NOT_CREATED}' or '{NOT_APPLICABLE}'"))
        return None
    if not _BRANCH_RE.fullmatch(raw):
        problems.append(Problem("branch", f"branch '{raw}' is not a single token"))
        return None
    if raw == NOT_CREATED and status in _BRANCH_EXISTS:
        problems.append(Problem(
            "branch", f"branch cannot be '{NOT_CREATED}' once status is {status.value}"))
        return None
    return raw


def _spec(fields: dict[str, str], kind: Kind, problems: list[Problem]) -> str | None:
    raw = fields.get("spec")
    if raw is None:
        return None
    if kind is not Kind.PLAN:
        problems.append(Problem("spec", "spec is set on plans only"))
        return None
    if "/" in raw or not raw.endswith(".md"):
        problems.append(Problem("spec", f"spec '{raw}' must be a bare spec filename ending in .md"))
        return None
    return raw


def _pr(fields: dict[str, str], status: Status | None, problems: list[Problem]) -> str | None:
    raw = fields.get("pr")
    if raw is None:
        if status is Status.SHIPPED:
            problems.append(Problem("pr", "pr is required once status is shipped"))
        return None
    if not _PR_RE.fullmatch(raw):
        problems.append(Problem("pr", f"pr '{raw}' must be a PR number"))
        return None
    return raw
