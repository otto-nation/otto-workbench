"""The plans and specs in each repository's workspace, with their metadata.

`list_repos(repo_dirs)` finds each repository's `<container>/workspace` and reads every
plan and spec directly in its `plans/` and `specs/`, and in their `archive/`. The frontmatter
and the derived fields come from `core.workspace_docs`, so this module owns only what needs the
filesystem and git: reading the files, their modification time, whether a plan's spec
exists, which plans link to a spec, and which worktree holds a document's branch.

A document with invalid frontmatter is listed with its `problems` and no metadata,
rather than dropped: the lister is how an `Edit` that left a block invalid is noticed,
since the write guards can only judge a whole `Write`. A repository with no workspace
(an ordinary clone) has nothing to list and is skipped without comment; a file that
cannot be read is reported in `errors` and the rest still list.

An archived document (`core.workspace_docs.ARCHIVE_DIRNAME`) is read like any other, and carries
`archived`, but is left out of the listing unless the caller asks for it (`include_archived`), so
finished work does not crowd out live work. It still counts when documents are linked: a plan whose
spec has been archived has a spec that exists, and an archived plan still names its spec's
`linked_plans`.
"""

# doc-group: platform

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import core.workspace_docs
import git.topology
import core.project_context


@dataclass(frozen=True)
class Doc:
    """One plan or spec: where it is, what it says in frontmatter, and what it derives."""

    repo: str
    kind: core.workspace_docs.Kind
    name: str
    path: str
    mtime: int
    derived: core.workspace_docs.Derived
    # Whether the file lives under `archive/`.
    archived: bool
    meta: core.workspace_docs.DocMeta | None
    problems: tuple[core.workspace_docs.Problem, ...]
    # The worktree on `meta.branch`, None when the branch is a sentinel or has none.
    worktree: str | None
    # Plans only: whether the spec a plan names exists in specs/.
    spec_exists: bool | None
    # Specs only: the plans naming this spec, in name order.
    linked_plans: tuple[str, ...]

    def to_json(self) -> dict:
        meta = self.meta
        return {
            "repo": self.repo,
            "kind": self.kind.name.lower(),
            "name": self.name,
            "path": self.path,
            "mtime": self.mtime,
            "archived": self.archived,
            "date": meta.created if meta else self.derived.date,
            "created": meta.created if meta else None,
            "title": self.derived.title,
            "tasks": {"done": self.derived.tasks.done, "total": self.derived.tasks.total},
            "status": meta.status.value if meta else None,
            "branch": meta.branch if meta else None,
            "spec": meta.spec if meta else None,
            "pr": meta.pr if meta else None,
            "prototypes": list(meta.prototype_topics) if meta else [],
            "worktree": self.worktree,
            "spec_exists": self.spec_exists,
            "linked_plans": list(self.linked_plans),
            "problems": [{"field": p.field, "message": p.message} for p in self.problems],
        }


@dataclass(frozen=True)
class ReadError:
    path: str
    message: str


@dataclass(frozen=True)
class Listing:
    docs: tuple[Doc, ...]
    errors: tuple[ReadError, ...]


def containers_of(repo_dirs: list[Path]) -> list[Path]:
    """The bare-repo container of each repository in *repo_dirs*, each named once, in order.

    A repository that is an ordinary clone has no container and is dropped.
    """
    found: dict[str, Path] = {}
    for repo_dir in repo_dirs:
        # resolve_architecture's layout also resolves a bare container with no worktree,
        # which git_layout.container_dir (--show-toplevel based) answers None for.
        container = core.project_context.resolve_architecture(Path(repo_dir)).container
        if container:
            found.setdefault(os.path.realpath(container), Path(container))
    return list(found.values())


def list_repos(repo_dirs: list[Path], include_archived: bool = False) -> Listing:
    """Every plan and spec in the workspace of each repository in *repo_dirs*.

    Archived documents are left out unless *include_archived*.
    """
    docs: list[Doc] = []
    errors: list[ReadError] = []
    for container in containers_of(repo_dirs):
        found = list_container(container, include_archived)
        docs.extend(found.docs)
        errors.extend(found.errors)
    return Listing(tuple(docs), tuple(errors))


@dataclass(frozen=True)
class _Raw:
    kind: core.workspace_docs.Kind
    name: str
    archived: bool
    mtime: int
    text: str


@dataclass(frozen=True)
class _Links:
    """What the documents of one workspace say about each other, and where their branches are."""

    spec_names: frozenset[str]
    plans_by_spec: dict[str, list[str]]
    worktrees: git.topology.WorktreeIndex


def list_container(container: Path, include_archived: bool = False) -> Listing:
    """The documents of *container*'s workspace, by kind, live before archived, then name; none when it has none.

    Archived documents are read either way, because links between documents cross into `archive/`;
    they are listed only when *include_archived*.
    """
    workspace = container / core.workspace_docs.WORKSPACE_DIRNAME
    if not workspace.is_dir():
        return Listing((), ())
    raws, errors = _read_all(workspace)
    parsed = {(r.kind, r.archived, r.name): core.workspace_docs.parse(r.kind, r.text, name=r.name) for r in raws}
    plans_by_spec: dict[str, set[str]] = {}
    for (kind, _archived, name), result in parsed.items():
        if kind is core.workspace_docs.Kind.PLAN and result.meta and result.meta.spec:
            plans_by_spec.setdefault(result.meta.spec, set()).add(name)
    has_branch = any(r.meta and r.meta.has_branch for r in parsed.values())
    links = _Links(
        spec_names=frozenset(r.name for r in raws if r.kind is core.workspace_docs.Kind.SPEC),
        plans_by_spec={spec: sorted(names) for spec, names in plans_by_spec.items()},
        worktrees=(
            git.topology.worktrees_by_branch(str(container))
            if has_branch
            else git.topology.WorktreeIndex({}, {})
        ),
    )
    shown = [r for r in raws if include_archived or not r.archived]
    docs = [_doc(container.name, workspace, raw, parsed[(raw.kind, raw.archived, raw.name)], links) for raw in shown]
    return Listing(tuple(docs), tuple(errors))


def _scan(directory: Path) -> list[Path] | ReadError:
    """The `.md` files directly in *directory*, sorted; none when it is missing, a ReadError when unreadable."""
    try:
        entries = sorted(p for p in directory.iterdir() if p.suffix == ".md")
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError as exc:
        return ReadError(str(directory), str(exc))
    return [p for p in entries if p.is_file()]


def _scan_kind(home: Path) -> tuple[list[tuple[bool, Path]], ReadError | None]:
    """The live then archived files of one kind directory, as (archived, path); and the error that stopped it.

    An unreadable kind directory hides its archive too, so that is one error rather than two.
    """
    found: list[tuple[bool, Path]] = []
    for directory, archived in ((home, False), (home / core.workspace_docs.ARCHIVE_DIRNAME, True)):
        scanned = _scan(directory)
        if isinstance(scanned, ReadError):
            return found, scanned
        found.extend((archived, path) for path in scanned)
    return found, None


def _read_all(workspace: Path) -> tuple[list[_Raw], list[ReadError]]:
    raws: list[_Raw] = []
    errors: list[ReadError] = []
    paths: list[tuple[core.workspace_docs.Kind, bool, Path]] = []
    for kind in core.workspace_docs.Kind:
        found, error = _scan_kind(workspace / kind.value)
        paths.extend((kind, archived, path) for archived, path in found)
        if error:
            errors.append(error)
    for kind, archived, path in paths:
        raw = _read(kind, archived, path)
        if isinstance(raw, ReadError):
            errors.append(raw)
        else:
            raws.append(raw)
    return raws, errors


def _read(kind: core.workspace_docs.Kind, archived: bool, path: Path) -> _Raw | ReadError:
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
        return _Raw(kind, path.name, archived, int(path.stat().st_mtime), text)
    except OSError as exc:
        return ReadError(str(path), str(exc))


def _path_of(workspace: Path, raw: _Raw) -> Path:
    home = workspace / raw.kind.value
    return (home / core.workspace_docs.ARCHIVE_DIRNAME if raw.archived else home) / raw.name


def _doc(repo: str, workspace: Path, raw: _Raw, result: core.workspace_docs.Parsed, links: _Links) -> Doc:
    meta = result.meta
    worktree = (
        next((wt for b in meta.branches if (wt := links.worktrees.for_branch(b))), None)
        if meta and meta.has_branch
        else None
    )
    is_plan = raw.kind is core.workspace_docs.Kind.PLAN
    return Doc(
        repo=repo,
        kind=raw.kind,
        name=raw.name,
        path=str(_path_of(workspace, raw)),
        mtime=raw.mtime,
        derived=core.workspace_docs.derive(raw.name, raw.text),
        archived=raw.archived,
        meta=meta,
        problems=result.problems,
        worktree=str(worktree) if worktree else None,
        spec_exists=(meta.spec in links.spec_names) if meta and meta.spec else None,
        linked_plans=() if is_plan else tuple(links.plans_by_spec.get(raw.name, [])),
    )
