"""Prototypes in a repository's workspace: rounds, the grounding contract, and garbage collection.

A prototype is a folder of plain web files at `<workspace>/prototypes/<topic>/v<N>/`. Each round is a whole
prototype; a new round starts as a copy of the last one and earlier rounds are never overwritten
(`new_round`). The workspace sits at the repository's container, outside every checkout, so prototypes
never reach a pull request and `gc` can delete a stale round without touching any branch.

A round is *grounded*: `grounding.md` lists what the prototype copied from the real product (styling
tokens, components, data shapes, the capabilities a control relies on) and what it proposes that
the product does not have today. `grounding_problem` is what `prototype serve` checks before showing a
round, so a prototype cannot reach a reviewer without saying which of its parts are real.

`stale(workspace, age_days, now)` names the rounds nothing has written to for that long and
`remove` deletes them, refusing any path that is not a round directory inside the prototypes root.

Public: `GROUNDING_FILE`, `GROUNDING_TEMPLATE`, `INDEX_FILE`, `Round`, `workspace_of`, `rounds`,
`new_round`, `resolve_round`, `grounding_problem`, `stale`, `remove`.
"""

# doc-group: platform

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

import core.workspace_docs
import workspace.listing
from core.workspace_docs import PROTOTYPES_DIRNAME, WORKSPACE_DIRNAME

GROUNDING_FILE = "grounding.md"
INDEX_FILE = "index.html"
UNFILLED = "<fill in>"

GROUNDING_TEMPLATE = f"""\
# Grounding

A prototype is based on what the product is today. List where each part came from; anything the
product does not have goes under Proposed, and is marked in the prototype itself.

## Real: copied from the product

| What | Source: file path, schema, or the running screen |
|---|---|
| Styling tokens and components | {UNFILLED} |
| Data fields, enum values and error states | {UNFILLED} |
| Capabilities the controls rely on | {UNFILLED} |

## Proposed: not in the product today

| What | Why the design needs it |
|---|---|
| {UNFILLED} | {UNFILLED} |
"""

_GROUNDING_HEADINGS = ("## Real", "## Proposed")


@dataclass(frozen=True)
class Round:
    """One round of one topic: its directory and the newest modification time of anything inside."""

    topic: str
    number: int
    path: Path
    touched: float


def workspace_of(repo_dir: Path) -> Path | None:
    """The workspace of the repository *repo_dir* belongs to, or None for an ordinary clone."""
    found = workspace.listing.containers_of([repo_dir])
    return found[0] / WORKSPACE_DIRNAME if found else None


def _newest(path: Path) -> float:
    """The latest modification time of *path* and everything under it."""
    times = [path.stat().st_mtime]
    for base, dirs, files in os.walk(path):
        times.extend(_mtime(os.path.join(base, name)) for name in (*dirs, *files))
    return max(times)


def _mtime(path: str) -> float:
    """The modification time of *path* itself (a symlink is not followed); 0 when it vanished."""
    try:
        return os.lstat(path).st_mtime
    except OSError:
        return 0.0


def rounds(workspace_dir: Path) -> list[Round]:
    """Every round under *workspace_dir*'s prototypes directory, by topic then round number."""
    root = workspace_dir / PROTOTYPES_DIRNAME
    found: list[Round] = []
    if not root.is_dir():
        return found
    topics = sorted(p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and core.workspace_docs.is_slug(p.name))
    for topic in topics:
        found.extend(_topic_dir_rounds(topic))
    return sorted(found, key=lambda r: (r.topic, r.number))


def _topic_dir_rounds(topic: Path) -> list[Round]:
    found: list[Round] = []
    for entry in topic.iterdir():
        number = core.workspace_docs.round_number(entry.name)
        if number is not None and entry.is_dir() and not entry.is_symlink():
            found.append(Round(topic.name, number, entry, _newest(entry)))
    return found


def _topic_rounds(workspace_dir: Path, topic: str) -> list[Round]:
    return [r for r in rounds(workspace_dir) if r.topic == topic]


def new_round(workspace_dir: Path, topic: str, base: int | None = None) -> Path:
    """Create the next round of *topic* and return it.

    The round starts as a copy of round *base* (default: the latest), grounding file included,
    or as an empty directory holding the grounding template when the topic has no round yet. The
    directory is claimed with an atomic `mkdir`, so two callers cannot both take the same number.
    """
    if not core.workspace_docs.is_slug(topic):
        raise ValueError(f"topic '{topic}' must be lowercase kebab-case (a-z, 0-9, hyphens)")
    existing = _topic_rounds(workspace_dir, topic)
    source = None
    if existing:
        by_number = {r.number: r for r in existing}
        source = by_number.get(base) if base is not None else existing[-1]
        if source is None:
            raise ValueError(f"topic '{topic}' has no round v{base}")
    elif base is not None:
        raise ValueError(f"topic '{topic}' has no rounds yet, so there is nothing to start v{base} from")
    number = (existing[-1].number if existing else 0) + 1
    topic_dir = workspace_dir / PROTOTYPES_DIRNAME / topic
    topic_dir.mkdir(parents=True, exist_ok=True)
    while True:
        target = topic_dir / f"v{number}"
        try:
            target.mkdir()
            break
        except FileExistsError:
            number += 1
    try:
        if source is not None:
            shutil.copytree(source.path, target, symlinks=True, dirs_exist_ok=True)
            os.utime(target, None)
        else:
            (target / GROUNDING_FILE).write_text(GROUNDING_TEMPLATE, encoding="utf-8")
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise
    return target


def resolve_round(workspace_dir: Path, topic: str, number: int | None = None) -> Path:
    """The directory of round *number* of *topic* (default: the latest); ValueError when there is none."""
    existing = _topic_rounds(workspace_dir, topic)
    if not existing:
        raise ValueError(f"no prototypes for topic '{topic}'; `prototype new {topic}` makes the first round")
    if number is None:
        return existing[-1].path
    for entry in existing:
        if entry.number == number:
            return entry.path
    raise ValueError(f"topic '{topic}' has no round v{number}")


def grounding_problem(round_dir: Path) -> str | None:
    """Why *round_dir* may not be shown yet, or None when its grounding file is in order.

    The file must exist, carry both the Real and Proposed sections, and hold no template
    placeholder: an unfilled one is a prototype that has not said where any of it came from.
    """
    path = round_dir / GROUNDING_FILE
    if not path.is_file():
        return f"{path} is missing: list what the prototype copied from the product and what it proposes"
    text = path.read_text(encoding="utf-8", errors="replace")
    missing = [h for h in _GROUNDING_HEADINGS if not any(line.startswith(h) for line in text.splitlines())]
    if missing:
        return f"{path} has no '{missing[0]}' section"
    if UNFILLED in text:
        return f"{path} still has the {UNFILLED} placeholders: say where each part of the prototype came from"
    return None


def stale(workspace_dir: Path, age_days: float, now: float) -> list[Round]:
    """The rounds nothing under them has been written to for *age_days* as of *now* (epoch seconds)."""
    cutoff = now - age_days * 86400
    return [r for r in rounds(workspace_dir) if r.touched < cutoff]


def remove(workspace_dir: Path, victims: list[Round]) -> None:
    """Delete each round of *victims*, then any topic directory left empty.

    Each path is re-checked against the prototypes root: it must be a real directory (not a symlink)
    named `v<N>` directly inside a topic directory inside that root, so a caller handing this a
    wrong `Round` cannot delete anything else.
    """
    root = (workspace_dir / PROTOTYPES_DIRNAME).resolve()
    for victim in victims:
        path = victim.path
        inside = (
            path.parent.parent.resolve() == root
            and core.workspace_docs.round_number(path.name) is not None
            and not path.parent.is_symlink()
            and core.workspace_docs.is_slug(path.parent.name)
            and path.resolve().parent.parent == root
        )
        if path.is_symlink() or not path.is_dir() or not inside:
            raise ValueError(f"refusing to delete {path}: not a prototype round inside {root}")
        shutil.rmtree(path)
        try:
            path.parent.rmdir()
        except OSError:
            pass
