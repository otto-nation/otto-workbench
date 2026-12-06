"""`pr` has two tables that must agree: `cli.registry.COMMANDS` declares each
subcommand's handler, and `cli.pr._CUSTOM` names the ones `pr` wraps itself.

A command left out of `_CUSTOM` is dispatched as a delegate — its handler is
called as `handler(argv)`. A handler written as `(argv, ctx, **kw)` therefore
registers cleanly, passes every registry check, and fails with a `TypeError`
only when someone runs it.
"""

import inspect
import sys
from pathlib import Path

import pytest

LIB_DIR = Path(__file__).resolve().parent.parent / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.dispatch  # noqa: E402
import cli.pr  # noqa: E402
from cli.registry import COMMANDS  # noqa: E402

DELEGATED = sorted(
    name for name, spec in COMMANDS.items()
    if spec.handler and name not in cli.pr._CUSTOM
)


def test_every_custom_handler_names_a_registered_command():
    assert sorted(set(cli.pr._CUSTOM) - set(COMMANDS)) == []


def test_every_command_without_a_handler_is_wrapped_by_pr():
    unwrapped = [n for n, s in COMMANDS.items() if not s.handler and n not in cli.pr._CUSTOM]
    assert unwrapped == []


def test_the_delegated_set_is_not_empty():
    # The parametrized test below would pass vacuously if the filter above
    # ever matched nothing.
    assert DELEGATED


@pytest.mark.parametrize("command", DELEGATED)
def test_a_delegated_handler_is_callable_with_argv_alone(command):
    handler = cli.dispatch.resolve(COMMANDS[command].handler)
    try:
        inspect.signature(handler).bind(["--probe"])
    except TypeError as exc:
        pytest.fail(
            f"pr {command}: {COMMANDS[command].handler} is dispatched as handler(argv) "
            f"but cannot be called that way ({exc}); add it to cli.pr._CUSTOM"
        )
