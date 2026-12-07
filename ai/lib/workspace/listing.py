"""The plans and specs in each repository's workspace, with their metadata.

`list_repos(repo_dirs)` finds each repository's `<container>/workspace` and reads every
plan and spec directly in its `plans/` and `specs/`. The frontmatter and the derived
fields come from `core.workspace_docs`, so this module owns only what needs the
filesystem and git: reading the files, their modification time, whether a plan's spec
exists, which plans link to a spec, and which worktree holds a document's branch.

A document with invalid frontmatter is listed with its `problems` and no metadata,
rather than dropped: the lister is how an `Edit` that left a block invalid is noticed,
since the write guards can only judge a whole `Write`. A repository with no workspace
(an ordinary clone) has nothing to list and is skipped without comment; a file that
cannot be read is reported in `errors` and the rest still list.

`archive/` is not read. It holds work that is done, and it is not covered by the
guards, so its files carry no contract to check.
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
            "date": self.derived.date,
            "title": self.derived.title,
            "tasks": {"done": self.derived.tasks.done, "total": self.derived.tasks.total},
            "status": meta.status.value if meta else None,
            "branch": meta.branch if meta else None,
            "spec": meta.spec if meta else None,
            "pr": meta.pr if meta else None,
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


def list_repos(repo_dirs: list[Path]) -> Listing:
    """Every plan and spec in the workspace of each repository in *repo_dirs*."""
    docs: list[Doc] = []
    errors: list[ReadError] = []
    for container in containers_of(repo_dirs):
        found = list_container(container)
        docs.extend(found.docs)
        errors.extend(found.errors)
    return Listing(tuple(docs), tuple(errors))


@dataclass(frozen=True)
class _Raw:
    kind: core.workspace_docs.Kind
    name: str
    mtime: int
    text: str


@dataclass(frozen=True)
class _Links:
    """What the documents of one workspace say about each other, and where their branches are."""

    spec_names: frozenset[str]
    plans_by_spec: dict[str, list[str]]
    worktrees: git.topology.WorktreeIndex


def list_container(container: Path) -> Listing:
    """The documents of *container*'s workspace, sorted by kind then name; none when it has none."""
    workspace = container / core.workspace_docs.WORKSPACE_DIRNAME
    if not workspace.is_dir():
        return Listing((), ())
    raws, errors = _read_all(workspace)
    parsed = {(r.kind, r.name): core.workspace_docs.parse(r.kind, r.text) for r in raws}
    plans_by_spec: dict[str, list[str]] = {}
    for (kind, name), result in parsed.items():
        if kind is core.workspace_docs.Kind.PLAN and result.meta and result.meta.spec:
            plans_by_spec.setdefault(result.meta.spec, []).append(name)
    has_branch = any(r.meta and r.meta.has_branch for r in parsed.values())
    links = _Links(
        spec_names=frozenset(r.name for r in raws if r.kind is core.workspace_docs.Kind.SPEC),
        plans_by_spec=plans_by_spec,
        worktrees=(
            git.topology.worktrees_by_branch(str(container))
            if has_branch
            else git.topology.WorktreeIndex({}, {})
        ),
    )
    docs = [_doc(container.name, workspace, raw, parsed[(raw.kind, raw.name)], links) for raw in raws]
    return Listing(tuple(docs), tuple(errors))


def _read_all(workspace: Path) -> tuple[list[_Raw], list[ReadError]]:
    raws: list[_Raw] = []
    errors: list[ReadError] = []
    paths: list[tuple[core.workspace_docs.Kind, Path]] = []
    for kind in core.workspace_docs.Kind:
        try:
            entries = sorted(p for p in (workspace / kind.value).iterdir() if p.suffix == ".md")
        except FileNotFoundError:
            continue
        except OSError as exc:
            errors.append(ReadError(str(workspace / kind.value), str(exc)))
            continue
        paths.extend((kind, path) for path in entries if path.is_file())
    for kind, path in paths:
        raw = _read(kind, path)
        if isinstance(raw, ReadError):
            errors.append(raw)
        else:
            raws.append(raw)
    return raws, errors


def _read(kind: core.workspace_docs.Kind, path: Path) -> _Raw | ReadError:
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
        return _Raw(kind, path.name, int(path.stat().st_mtime), text)
    except OSError as exc:
        return ReadError(str(path), str(exc))


def _doc(repo: str, workspace: Path, raw: _Raw, result: core.workspace_docs.Parsed, links: _Links) -> Doc:
    meta = result.meta
    worktree = links.worktrees.for_branch(meta.branch) if meta and meta.has_branch else None
    is_plan = raw.kind is core.workspace_docs.Kind.PLAN
    return Doc(
        repo=repo,
        kind=raw.kind,
        name=raw.name,
        path=str(workspace / raw.kind.value / raw.name),
        mtime=raw.mtime,
        derived=core.workspace_docs.derive(raw.name, raw.text),
        meta=meta,
        problems=result.problems,
        worktree=str(worktree) if worktree else None,
        spec_exists=(meta.spec in links.spec_names) if meta and meta.spec else None,
        linked_plans=() if is_plan else tuple(links.plans_by_spec.get(raw.name, [])),
    )
