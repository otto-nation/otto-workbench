"""Layer 9 — command entry points. May import: core, config, git, gh, agent, pr, fix, rebase, review, batch, board, eval, retro, wiki, memory, pi_sessions, otto_queue, workspace, slack.

The top of the stack, and the only layer allowed to see all of it. A binary
under `ai/bin/` is a shim over one module here: the argument parser, the
`main(argv) -> int`, and the flow that calls the library. Nothing imports `cli`,
which is what keeps an entry point from becoming somewhere to park a helper —
a module here has no callers to answer to, so its upward edges are never
checked.
"""

from __future__ import annotations

import core.heavy_gate


def _lazy_open(work, *, cwd, label, hooks=True):
    import cli.heavy_gate
    return cli.heavy_gate.open_hold(work, cwd=cwd, label=label, hooks=hooks)


core.heavy_gate.install(_lazy_open)
