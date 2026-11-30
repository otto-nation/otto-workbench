"""`pr batch watch` CLI: --once/--install/--uninstall and usage."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
BIN_DIR = REPO_ROOT / "ai" / "bin"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.pr  # noqa: E402
import cli.pr_batch  # noqa: E402
import config.workbench_config  # noqa: E402


def _main(argv):
    try:
        return cli.pr.main(list(argv), bin_dir=BIN_DIR)
    except SystemExit as exc:
        return exc.code


def test_watch_without_flag_is_usage():
    assert _main(["batch", "watch"]) == 2


def test_once_without_checkout_is_usage(monkeypatch):
    monkeypatch.setattr(
        config.workbench_config, "load_config_or_default",
        lambda *_a, **_k: config.workbench_config.WorkbenchConfig())
    assert _main(["batch", "watch", "--once"]) == 2


def test_contract_lists_watch_once():
    flags = " ".join(f for g in cli.pr_batch.CONTRACT.groups for f in g.flags)
    assert "watch --once" in flags
    assert "watch --install" in flags
