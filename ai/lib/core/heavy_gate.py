"""Process-wide registry for a nested heavy-queue hold.

Layer 1 on purpose: `git` and `fix` acquire a hold without importing
`otto_queue`. `cli` installs the factory that actually waits for a slot.
With no factory (tests, or a caller that never loaded `cli`) `hold` is a
no-op, so existing call sites keep working.
"""

# doc-group: platform

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from enum import StrEnum
from pathlib import Path
from typing import Protocol

GateFactory = Callable[..., AbstractContextManager["HeavyHold"]]


class HeavyWork(StrEnum):
    """The compute/hook boundary asking for a nested slot.

    Every member but `GENERATE` asks for a heavy slot. `GENERATE` is one agent
    call (a PR's title and body) that a lighter outer ticket wraps, so the
    agent slot is held for that call alone.
    """

    COMMIT = "commit"
    PUSH = "push"
    VERIFY = "verify"
    REGEN = "regen"
    GENERATE = "generate"


class GateUnavailable(RuntimeError):
    """A nested heavy slot could not be obtained.

    ``retryable`` is True when the refusal was only "no room yet" (the wait ran
    out or the ledger was busy), so asking again may succeed.
    """

    def __init__(self, message: str = "", *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


class HeavyHold(Protocol):
    """One admitted hold. Callers merge `env` and pass `wrap_argv` to children."""

    env: Mapping[str, str]

    def wrap_argv(self, argv: list[str]) -> list[str]: ...

    def record(self, exit_status: int) -> None: ...


class _NoHold:
    """Identity hold used when nothing is installed or hooks are off."""

    def __init__(self) -> None:
        self.env: dict[str, str] = {}

    def wrap_argv(self, argv: list[str]) -> list[str]:
        return list(argv)

    def record(self, exit_status: int) -> None:
        return None


NO_HOLD: HeavyHold = _NoHold()

_factory: GateFactory | None = None


def install(factory: GateFactory | None) -> None:
    """Install or clear the process-wide hold factory."""
    global _factory
    _factory = factory


@contextmanager
def hold(work: HeavyWork, *, cwd: str | Path, label: str,
         hooks: bool = True) -> Iterator[HeavyHold]:
    """Yield a hold for *work*, or `NO_HOLD` when nothing would wait."""
    if _factory is None or not hooks:
        yield NO_HOLD
        return
    with _factory(work, cwd=cwd, label=label, hooks=hooks) as slot:
        yield slot
