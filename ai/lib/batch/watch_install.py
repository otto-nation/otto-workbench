"""Render and load/unload the `pr batch watch` timer units.

`--install` writes a launchd plist or a systemd oneshot+timer that runs
`pr batch watch --once`. `--uninstall` removes those units and does not
cancel in-flight otto-queue jobs. Callers inject `write` / `load` /
`unload` / `remove` so tests never invoke launchctl or systemctl.
"""

# doc-group: batch

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import core.serde
import core.timeouts

LABEL = "com.otto-workbench.batch-watch"
PLIST = Path.home() / "Library/LaunchAgents" / f"{LABEL}.plist"
SYSTEMD_TIMER = "otto-workbench-batch-watch.timer"
SYSTEMD_SERVICE = "otto-workbench-batch-watch.service"
SYSTEMD_USER_DIR = Path.home() / ".config/systemd/user"

_MAINTENANCE = Path(__file__).resolve().parents[3] / "maintenance"


def current_platform() -> str:
    return "darwin" if sys.platform == "darwin" else "linux"


def log_dir(platform: str) -> Path:
    if platform == "darwin":
        return Path.home() / "Library/Logs/otto-workbench"
    return Path.home() / ".local/state/otto-workbench"


def render_plist(workbench_dir: Path, interval: int, log_dir: Path) -> str:
    return _render(
        _MAINTENANCE / "batch-watch.plist.template",
        workbench_dir=workbench_dir,
        interval=interval,
        log_dir=log_dir,
    )


def render_service(workbench_dir: Path) -> str:
    return _render(
        _MAINTENANCE / "batch-watch.service",
        workbench_dir=workbench_dir,
        interval=0,
        log_dir=Path("."),
    )


def render_timer(interval: int) -> str:
    return _render(
        _MAINTENANCE / "batch-watch.timer",
        workbench_dir=Path("."),
        interval=interval,
        log_dir=Path("."),
    )


def write_file(path: Path, content: str) -> None:
    """Replace *path* with *content* atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        dir=path.parent, prefix=f"{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(content)
        core.serde.replace_file(Path(tmp), path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def load_units(platform: str) -> int:
    try:
        if platform == "darwin":
            return _load_darwin()
        return _load_linux()
    except (OSError, subprocess.TimeoutExpired):
        return 1


def _load_darwin() -> int:
    listed = subprocess.run(
        ["launchctl", "list", LABEL], check=False, capture_output=True,
        timeout=core.timeouts.LOCAL)
    if listed.returncode == 0:
        subprocess.run(
            ["launchctl", "unload", str(PLIST)],
            check=False, capture_output=True, timeout=core.timeouts.LOCAL)
    return subprocess.run(
        ["launchctl", "load", str(PLIST)], check=False,
        timeout=core.timeouts.LOCAL).returncode


def _load_linux() -> int:
    reload = subprocess.run(
        ["systemctl", "--user", "daemon-reload"], check=False,
        timeout=core.timeouts.LOCAL)
    if reload.returncode != 0:
        return reload.returncode
    return subprocess.run(
        ["systemctl", "--user", "enable", "--now", SYSTEMD_TIMER],
        check=False, timeout=core.timeouts.LOCAL).returncode


def unload_units(platform: str) -> None:
    try:
        if platform == "darwin":
            subprocess.run(["launchctl", "unload", str(PLIST)], check=False,
                           timeout=core.timeouts.LOCAL)
            return
        subprocess.run(
            ["systemctl", "--user", "disable", "--now", SYSTEMD_TIMER], check=False,
            timeout=core.timeouts.LOCAL)
    except (OSError, subprocess.TimeoutExpired):
        return


def remove_units(platform: str) -> None:
    if platform == "darwin":
        PLIST.unlink(missing_ok=True)
        return
    (SYSTEMD_USER_DIR / SYSTEMD_SERVICE).unlink(missing_ok=True)
    (SYSTEMD_USER_DIR / SYSTEMD_TIMER).unlink(missing_ok=True)


def install(
    *,
    platform: str,
    write: Callable[[Path, str], None],
    load: Callable[[], int],
    set_watch: Callable[[bool], None],
    workbench_dir: Path,
    interval: int,
    log_dir: Path,
    remove: Callable[[], None] | None = None,
) -> int:
    log_dir.mkdir(parents=True, exist_ok=True)
    if platform == "darwin":
        write(PLIST, render_plist(workbench_dir, interval, log_dir))
    else:
        write(SYSTEMD_USER_DIR / SYSTEMD_SERVICE, render_service(workbench_dir))
        write(SYSTEMD_USER_DIR / SYSTEMD_TIMER, render_timer(interval))
    status = load()
    if status:
        if remove is not None:
            remove()
        return status
    set_watch(True)
    return 0


def uninstall(
    *,
    platform: str,
    unload: Callable[[], None],
    remove: Callable[[], None],
    set_watch: Callable[[bool], None],
) -> None:
    unload()
    remove()
    set_watch(False)


def _render(
    template: Path, *, workbench_dir: Path, interval: int, log_dir: Path,
) -> str:
    return (
        template.read_text()
        .replace("__WORKBENCH_DIR__", str(workbench_dir))
        .replace("__INTERVAL__", str(interval))
        .replace("__LOG_DIR__", str(log_dir))
    )
