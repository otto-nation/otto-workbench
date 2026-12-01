"""Persist which watch holds have already been paged.

State file: ``state_dir()/batch/watch.json``. Missing file → empty paged.
"""

# doc-group: batch

from __future__ import annotations

import json
from pathlib import Path

import core.serde
import core.workbench_paths
from batch.watch import WatchState

SCHEMA_VERSION = 1


def path() -> Path:
    """``state_dir()/batch/watch.json`` — the one file load/save share."""
    return core.workbench_paths.state_dir() / "batch" / "watch.json"


def load(p: Path | None = None) -> WatchState:
    """Read paged identities. A missing file is an empty set, not an error."""
    target = path() if p is None else p
    if not target.is_file():
        return WatchState(paged=set())
    try:
        data = json.loads(target.read_text())
        if data.get("schema_version") != SCHEMA_VERSION:
            return WatchState(paged=set())
        paged: set[tuple[str, str]] = set()
        for entry in data.get("paged", []):
            key, finding = entry.split("\t", 1)
            paged.add((key, finding))
        return WatchState(paged=paged)
    except (OSError, ValueError, TypeError, AttributeError):
        return WatchState(paged=set())


def save(state: WatchState, p: Path | None = None) -> None:
    """Write paged identities atomically."""
    target = path() if p is None else p
    payload = {
        "schema_version": SCHEMA_VERSION,
        "paged": sorted(f"{key}\t{finding}" for key, finding in state.paged),
    }
    core.serde.write_json(target, payload)
