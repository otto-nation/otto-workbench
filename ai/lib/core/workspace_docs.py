"""The frontmatter and filename contract for plans and specs in a repository's workspace.

A plan or spec under `<container>/workspace/{plans,specs}/` is named `<slug>.md` (lowercase
kebab-case, with no date prefix and no `-plan`/`-spec`/`-design` suffix) and opens with a flat
frontmatter block. This module owns that contract: which filenames and keys are valid, what each
may hold, and what a file is missing. Every consumer asks it, so none of them restates a rule.

`status`, `branch` and `created` are always present. `branch` takes one or more comma-separated
branch names, `not-created` (the work has no branch yet) or `n/a` (no branch applies), so a
missing value never has to be interpreted. `created` is `YYYY-MM-DD`. `pr` takes one or more
comma-separated PR numbers (required once `status` is `shipped`). Kind, updated time, title and
progress are derived from the path, filesystem metadata and body, never stored in frontmatter.

Finished documents are moved into `archive/` under their kind (`plans/archive/`,
`specs/archive/`). An archived document keeps its frontmatter and its status, so a `shipped` one still
names the PR(s) that shipped it, and it meets the same contract as a live one. What archiving does to a
document is only where it lives: the lister hides it unless asked, and a plan still finds a spec that
has been archived. `ARCHIVABLE` is the statuses that may be archived — work that is no longer live.

`parse`, `check_name`, `normalize_name`, `kind_of` and `derive` are pure: text and path arithmetic
only, no filesystem. `derive` reads what a document says about itself outside its frontmatter —
its first heading and its checkbox counts — so a lister shows them without storing a second copy
that could disagree.

The workspace also holds prototypes, `prototypes/<topic>/v<N>/...` — whole folders of plain web files,
not documents, so they carry no frontmatter. `prototype_path` judges only where such a file may sit.

Public: `Kind`, `Status`, `DocMeta`, `Problem`, `Parsed`, `Tasks`, `Derived`, `WORKSPACE_DIRNAME`,
`ARCHIVE_DIRNAME`, `PROTOTYPES_DIRNAME`, `TMP_SCRATCH_DIR`, `ARCHIVABLE`, `FRONTMATTER_DELIMITER`,
`NOT_CREATED`, `NOT_APPLICABLE`, `parse`, `check_name`, `normalize_name`, `kind_of`, `is_archived`,
`in_workspace`, `in_prototypes`, `is_slug`, `prototype_path`, `round_number`, `derive`, `lacks_frontmatter`.
"""

# doc-group: platform

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from enum import Enum
from pathlib import PurePosixPath

# The directory under a container that holds plans/ and specs/. bin/resolve-workspace
# spells the same name in bash; tests/workspace_docs_test.py fails when they differ.
WORKSPACE_DIRNAME = "workspace"
# The directory under plans/ and specs/ that holds finished documents.
ARCHIVE_DIRNAME = "archive"
# The directory under the workspace that holds prototypes, one `<topic>/v<N>/` folder per round.
PROTOTYPES_DIRNAME = "prototypes"
# Where PR bodies, comment replies, issue descriptions and scratch files belong instead of the workspace.
TMP_SCRATCH_DIR = "/tmp/workbench"
FRONTMATTER_DELIMITER = "---"
NOT_CREATED = "not-created"
NOT_APPLICABLE = "n/a"

_KEYS = ("status", "branch", "created", "spec", "pr", "prototypes")
_PR_RE = re.compile(r"[1-9][0-9]*")
_BRANCH_TOKEN_RE = re.compile(r"[^\s,]+")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-(.+)$")
_PARTIAL_DATE_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-(.+)$")
_SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
_ROUND_RE = re.compile(r"v([1-9][0-9]*)")
_REDUNDANT_SUFFIX_RE = re.compile(r"-(plan|spec|design)$")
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
    created: str
    spec: str | None = None
    pr: str | None = None
    # Comma-separated topics under `<workspace>/prototypes/` that prototype this document's design.
    prototypes: str | None = None

    @property
    def has_branch(self) -> bool:
        """Whether `branch` names at least one real branch rather than a sentinel."""
        return self.branch not in (NOT_CREATED, NOT_APPLICABLE)

    @property
    def branches(self) -> tuple[str, ...]:
        """The real branches `branch` names, in order; empty when `branch` is a sentinel."""
        if not self.has_branch:
            return ()
        return tuple(part.strip() for part in self.branch.split(",") if part.strip())

    @property
    def prototype_topics(self) -> tuple[str, ...]:
        """The prototype topics `prototypes` names, in order; empty when `prototypes` is None."""
        if self.prototypes is None:
            return ()
        return tuple(part.strip() for part in self.prototypes.split(",") if part.strip())

    @property
    def prs(self) -> tuple[str, ...]:
        """The PR numbers `pr` names, in order; empty when `pr` is None."""
        if self.pr is None:
            return ()
        return tuple(part.strip() for part in self.pr.split(",") if part.strip())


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


def in_workspace(path: str, workspace: str) -> bool:
    """Whether *path* lies anywhere inside *workspace*."""
    target = PurePosixPath(path)
    root = PurePosixPath(workspace)
    return target != root and root in target.parents


def is_slug(name: str) -> bool:
    """Whether *name* is lowercase kebab-case: `a-z`, `0-9` and single hyphens."""
    return _SLUG_RE.fullmatch(name) is not None


def round_number(name: str) -> int | None:
    """The N of a prototype round directory named `v<N>`, or None when *name* is not one."""
    match = _ROUND_RE.fullmatch(name)
    return int(match.group(1)) if match else None


def in_prototypes(path: str, workspace: str) -> bool:
    """Whether *path* lies inside `<workspace>/prototypes/`."""
    return PurePosixPath(workspace) / PROTOTYPES_DIRNAME in PurePosixPath(path).parents


def prototype_path(path: str, workspace: str) -> Problem | None:
    """Judge a path under `<workspace>/prototypes/`; None when it is `<topic>/v<N>/<file...>`.

    Only the shape is judged: the topic is a slug, the round is `v<N>`, and a file sits inside it.
    A path outside `<workspace>/prototypes/` is not this function's business and is also None.
    """
    if not in_prototypes(path, workspace):
        return None
    root = PurePosixPath(workspace) / PROTOTYPES_DIRNAME
    target = PurePosixPath(path)
    parts = target.relative_to(root).parts
    shape = f"{PROTOTYPES_DIRNAME}/<topic>/v<N>/<file>"
    if len(parts) < 3 or not is_slug(parts[0]) or round_number(parts[1]) is None:
        return Problem("path", f"a prototype file lives at {shape}: a kebab-case topic, a round named v1, v2, ..., then the file")
    return None


def check_name(name: str, field: str = "filename") -> Problem | None:
    """Check that *name* is a valid `<slug>.md` plan or spec filename."""
    if "/" in name or not name.endswith(".md"):
        return Problem(field, f"{field} '{name}' must be a bare '<slug>.md' filename ending in .md")
    stem = name[:-3]
    if _DATE_PREFIX_RE.match(stem) or _PARTIAL_DATE_PREFIX_RE.match(stem):
        return Problem(
            field,
            f"{field} '{name}' must not start with a date prefix; put the date in 'created: YYYY-MM-DD' in frontmatter",
        )
    if not _SLUG_RE.fullmatch(stem):
        return Problem(
            field,
            f"{field} '{name}' must be lowercase kebab-case '<slug>.md' (a-z, 0-9, hyphens)",
        )
    suffix = _REDUNDANT_SUFFIX_RE.search(stem)
    if suffix:
        return Problem(
            field,
            f"{field} '{name}' must not end with '-{suffix.group(1)}.md'; the directory already names the kind",
        )
    return None


def normalize_name(name: str) -> tuple[str, str | None]:
    """Turn a legacy filename *name* into `(canonical_name, extracted_date_or_none)`.

    Strips a leading `YYYY-MM-DD-` (or `YYYY-MM-`) prefix, strips trailing `-plan`, `-spec`
    or `-design` suffixes, lowercases, and replaces non-alphanumeric runs with hyphens.
    """
    stem = name[:-3] if name.endswith(".md") else name
    extracted_date: str | None = None
    found = _DATE_PREFIX_RE.match(stem)
    if found:
        raw_date, stem = found.group(1), found.group(2)
        try:
            date.fromisoformat(raw_date)
            extracted_date = raw_date
        except ValueError:
            pass
    else:
        partial = _PARTIAL_DATE_PREFIX_RE.match(stem)
        if partial:
            stem = partial.group(1)
    slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")
    while True:
        stripped = _REDUNDANT_SUFFIX_RE.sub("", slug).strip("-")
        if stripped == slug or not stripped:
            break
        slug = stripped
    return f"{slug or 'doc'}.md", extracted_date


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
    """The date (if any), title and task counts of the document called *name* with content *text*.

    The title is the first `# ` heading; a line inside a fenced code block is neither a heading
    nor a task, so an example in a plan does not count as work.
    """
    found = _DATE_PREFIX_RE.match(name[:-3] if name.endswith(".md") else name)
    doc_date: str | None = None
    if found:
        try:
            date.fromisoformat(found.group(1))
            doc_date = found.group(1)
        except ValueError:
            doc_date = None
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
    return Derived(doc_date, title, Tasks(done, total))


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


def parse(kind: Kind, text: str, name: str | None = None) -> Parsed:
    """Check *text* (and *name*, when given), a plan or spec of *kind*, against the contract."""
    name_problems: list[Problem] = []
    if name is not None:
        problem = check_name(name, "filename")
        if problem is not None:
            name_problems.append(problem)
    fields, problems = _fields(text)
    if fields is None:
        return Parsed(None, tuple(name_problems + problems))
    problems = name_problems + problems
    status = _status(fields, problems)
    branch = _branch(fields, status, problems)
    created = _created(fields, problems)
    spec = _spec(fields, kind, problems)
    pr = _pr(fields, status, problems)
    prototypes = _prototypes(fields, problems)
    for key in fields:
        if key not in _KEYS:
            problems.append(Problem(key, f"unknown key '{key}'; expected one of {', '.join(_KEYS)}"))
    if problems or status is None or branch is None or created is None:
        return Parsed(None, tuple(problems))
    return Parsed(DocMeta(status, branch, created, spec, pr, prototypes), ())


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
            f"branch is required: one or more branch names, '{NOT_CREATED}' or '{NOT_APPLICABLE}'"))
        return None
    parts = [part.strip() for part in raw.split(",")]
    if not parts or any(not _BRANCH_TOKEN_RE.fullmatch(part) for part in parts):
        problems.append(Problem("branch", f"branch '{raw}' must be one or more comma-separated branch tokens"))
        return None
    if len(parts) > 1 and any(part in (NOT_CREATED, NOT_APPLICABLE) for part in parts):
        problems.append(Problem(
            "branch", f"branch '{raw}' cannot mix '{NOT_CREATED}' or '{NOT_APPLICABLE}' with another branch"))
        return None
    if len(set(parts)) != len(parts):
        problems.append(Problem("branch", f"branch '{raw}' lists the same branch twice"))
        return None
    normalized = ", ".join(parts)
    if normalized == NOT_CREATED and status in _BRANCH_EXISTS:
        problems.append(Problem(
            "branch", f"branch cannot be '{NOT_CREATED}' once status is {status.value}"))
        return None
    return normalized


def _created(fields: dict[str, str], problems: list[Problem]) -> str | None:
    raw = fields.get("created")
    if raw is None:
        problems.append(Problem("created", "created is required: YYYY-MM-DD"))
        return None
    if not _DATE_RE.fullmatch(raw):
        problems.append(Problem("created", f"created '{raw}' must be YYYY-MM-DD"))
        return None
    try:
        date.fromisoformat(raw)
    except ValueError:
        problems.append(Problem("created", f"created '{raw}' is not a valid calendar date"))
        return None
    return raw


def _spec(fields: dict[str, str], kind: Kind, problems: list[Problem]) -> str | None:
    raw = fields.get("spec")
    if raw is None:
        return None
    if kind is not Kind.PLAN:
        problems.append(Problem("spec", "spec is set on plans only"))
        return None
    problem = check_name(raw, "spec")
    if problem is not None:
        problems.append(problem)
        return None
    return raw


def _prototypes(fields: dict[str, str], problems: list[Problem]) -> str | None:
    raw = fields.get("prototypes")
    if raw is None:
        return None
    parts = [part.strip() for part in raw.split(",")]
    if any(not is_slug(part) for part in parts):
        problems.append(Problem("prototypes", f"prototypes '{raw}' must be one or more comma-separated kebab-case prototype topics"))
        return None
    if len(set(parts)) != len(parts):
        problems.append(Problem("prototypes", f"prototypes '{raw}' lists the same topic twice"))
        return None
    return ", ".join(parts)


def _pr(fields: dict[str, str], status: Status | None, problems: list[Problem]) -> str | None:
    raw = fields.get("pr")
    if raw is None:
        if status is Status.SHIPPED:
            problems.append(Problem("pr", "pr is required once status is shipped"))
        return None
    parts = [part.strip() for part in raw.split(",")]
    if not parts or any(not _PR_RE.fullmatch(part) for part in parts):
        problems.append(Problem("pr", f"pr '{raw}' must be one or more comma-separated PR numbers"))
        return None
    if len(set(parts)) != len(parts):
        problems.append(Problem("pr", f"pr '{raw}' lists the same PR number twice"))
        return None
    return ", ".join(parts)
