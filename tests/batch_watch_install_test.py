"""`pr batch watch --install` / `--uninstall` timer units."""

import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
BIN_DIR = REPO_ROOT / "ai" / "bin"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.pr  # noqa: E402
import config.workbench_config  # noqa: E402
from batch.watch_install import (  # noqa: E402
    LABEL,
    PLIST,
    SYSTEMD_SERVICE,
    SYSTEMD_TIMER,
    SYSTEMD_USER_DIR,
    install,
    load_units,
    render_plist,
    render_service,
    render_timer,
    uninstall,
)


def _main(argv):
    try:
        return cli.pr.main(list(argv), bin_dir=BIN_DIR)
    except SystemExit as exc:
        return exc.code


def test_render_plist_runs_watch_once():
    xml = render_plist(Path("/wb"), 300, Path("/logs"))
    assert "batch" in xml
    assert "--once" in xml
    assert "<integer>300</integer>" in xml
    assert "AbandonProcessGroup" in xml
    assert "zsh/env.sh" in xml
    assert "workbench_env" in xml


def test_watch_interval_rejects_below_one():
    import pytest
    with pytest.raises(ValueError, match="watch_interval"):
        config.workbench_config.BatchConfig(watch_interval=0)
    with pytest.raises(ValueError, match="watch_interval"):
        config.workbench_config.BatchConfig(watch_interval=-1)


def test_uninstall_does_not_cancel_queue():
    calls = []
    uninstall(platform="darwin", unload=lambda: calls.append("unload"),
              remove=lambda: calls.append("remove"), set_watch=lambda v: calls.append(v))
    assert "unload" in calls
    assert True not in calls


def test_uninstall_sets_watch_false_and_does_not_cancel():
    calls = []
    uninstall(platform="linux", unload=lambda: calls.append("unload"),
              remove=lambda: calls.append("remove"), set_watch=lambda v: calls.append(v))
    assert calls == ["unload", "remove", False]


def test_render_plist_uses_program_arguments_not_a_sleep():
    xml = render_plist(Path("/wb"), 60, Path("/logs"))
    assert "<string>/bin/sh</string>" in xml
    assert "zsh/env.sh" in xml
    assert "workbench_env" in xml
    assert 'exec "/wb/ai/bin/pr" batch watch --once' in xml
    assert "sleep" not in xml
    assert "<key>RunAtLoad</key>" in xml
    assert "<true/>" in xml
    assert "/logs/batch-watch.log" in xml


def test_render_service_is_oneshot_watch_once():
    text = render_service(Path("/wb"))
    assert "Type=oneshot" in text
    assert "zsh/env.sh" in text
    assert "workbench_env" in text
    assert 'exec "/wb/ai/bin/pr" batch watch --once' in text
    assert "KillMode=process" in text


def test_render_timer_has_startup_and_active():
    text = render_timer(300)
    assert "OnStartupSec=300" in text
    assert "OnUnitActiveSec=300" in text


def test_timer_template_has_startup_and_active():
    text = (REPO_ROOT / "maintenance" / "batch-watch.timer").read_text()
    assert "OnStartupSec=" in text
    assert "OnUnitActiveSec=" in text


def test_install_darwin_writes_loads_and_sets_watch(tmp_path):
    written = []
    loaded = []
    watches = []
    install(
        platform="darwin",
        write=lambda path, content: written.append((path, content)),
        load=lambda: loaded.append("load"),
        set_watch=lambda v: watches.append(v),
        workbench_dir=Path("/wb"),
        interval=60,
        log_dir=tmp_path / "logs",
    )
    assert loaded == ["load"]
    assert watches == [True]
    assert len(written) == 1
    assert written[0][0] == PLIST
    assert "--once" in written[0][1]
    assert "<integer>60</integer>" in written[0][1]


def test_install_linux_writes_service_and_timer(tmp_path):
    written = {}
    install(
        platform="linux",
        write=lambda path, content: written.__setitem__(path, content),
        load=lambda: None,
        set_watch=lambda v: None,
        workbench_dir=Path("/wb"),
        interval=120,
        log_dir=tmp_path / "logs",
    )
    service = written[SYSTEMD_USER_DIR / SYSTEMD_SERVICE]
    timer = written[SYSTEMD_USER_DIR / SYSTEMD_TIMER]
    assert "Type=oneshot" in service
    assert "--once" in service
    assert "OnStartupSec=120" in timer
    assert "OnUnitActiveSec=120" in timer


def test_install_creates_log_dir(tmp_path):
    log = tmp_path / "logs"
    assert not log.exists()
    install(
        platform="darwin",
        write=lambda path, content: None,
        load=lambda: 0,
        set_watch=lambda v: None,
        workbench_dir=Path("/wb"),
        interval=60,
        log_dir=log,
    )
    assert log.is_dir()


def test_cli_install_without_checkout_is_usage(monkeypatch, capsys):
    monkeypatch.setattr(
        config.workbench_config, "load_config_or_default",
        lambda *_a, **_k: config.workbench_config.WorkbenchConfig())
    called = []
    monkeypatch.setattr(
        "batch.watch_install.install", lambda **k: called.append(k))
    assert _main(["batch", "watch", "--install"]) == 2
    err = capsys.readouterr().err
    assert "checkout" in err
    assert "not implemented" not in err
    assert called == []


def test_cli_install_persists_checkout_and_is_quiet(monkeypatch, capsys):
    writes = []
    installs = []
    monkeypatch.setattr(
        config.workbench_config, "load_config_or_default",
        lambda *_a, **_k: config.workbench_config.WorkbenchConfig(
            batch=config.workbench_config.BatchConfig(watch_interval=60)))
    monkeypatch.setattr(
        "config.workbench_config_write.set_value",
        lambda key, value, *a, **k: writes.append((key, value)))
    def fake_install(**k):
        installs.append(k)
        return 0
    monkeypatch.setattr("batch.watch_install.install", fake_install)
    assert _main(["batch", "watch", "--install", "--checkout", "/wt"]) == 0
    out = capsys.readouterr()
    assert out.out == ""
    assert ("batch.watch_checkouts", "[/wt]") in writes
    assert installs


def test_cli_install_persists_every_checkout(monkeypatch, capsys):
    writes = []
    monkeypatch.setattr(
        config.workbench_config, "load_config_or_default",
        lambda *_a, **_k: config.workbench_config.WorkbenchConfig(
            batch=config.workbench_config.BatchConfig(watch_interval=60)))
    monkeypatch.setattr(
        "config.workbench_config_write.set_value",
        lambda key, value, *a, **k: writes.append((key, value)))
    monkeypatch.setattr("batch.watch_install.install", lambda **k: 0)
    assert _main(["batch", "watch", "--install",
                  "--checkout", "/wt-a", "--checkout", "/wt-b"]) == 0
    assert capsys.readouterr().out == ""
    assert ("batch.watch_checkouts", "[/wt-a, /wt-b]") in writes


def test_install_does_not_set_watch_when_load_fails(tmp_path):
    watches = []
    removed = []
    status = install(
        platform="darwin",
        write=lambda path, content: None,
        load=lambda: 1,
        set_watch=lambda v: watches.append(v),
        workbench_dir=Path("/wb"),
        interval=60,
        log_dir=tmp_path / "logs",
        remove=lambda: removed.append("remove"),
    )
    assert True not in watches
    assert status != 0
    assert removed == ["remove"]


def test_install_linux_does_not_set_watch_when_load_fails(tmp_path):
    watches = []
    status = install(
        platform="linux",
        write=lambda path, content: None,
        load=lambda: 1,
        set_watch=lambda v: watches.append(v),
        workbench_dir=Path("/wb"),
        interval=60,
        log_dir=tmp_path / "logs",
    )
    assert True not in watches
    assert status != 0


def test_cli_install_nonzero_when_load_fails(monkeypatch):
    writes = []
    monkeypatch.setattr(
        config.workbench_config, "load_config_or_default",
        lambda *_a, **_k: config.workbench_config.WorkbenchConfig(
            batch=config.workbench_config.BatchConfig(watch_checkouts=["/wt"])))
    monkeypatch.setattr(
        "config.workbench_config_write.set_value",
        lambda key, value, *a, **k: writes.append((key, value)))
    monkeypatch.setattr("batch.watch_install.write_file", lambda *a, **k: None)
    monkeypatch.setattr("batch.watch_install.load_units", lambda platform: 1)
    monkeypatch.setattr("batch.watch_install.remove_units", lambda platform: None)
    assert _main(["batch", "watch", "--install"]) != 0
    assert ("batch.watch", "true") not in writes


def test_cli_install_does_not_persist_checkout_when_load_fails(monkeypatch):
    writes = []
    monkeypatch.setattr(
        config.workbench_config, "load_config_or_default",
        lambda *_a, **_k: config.workbench_config.WorkbenchConfig(
            batch=config.workbench_config.BatchConfig(watch_interval=60)))
    monkeypatch.setattr(
        "config.workbench_config_write.set_value",
        lambda key, value, *a, **k: writes.append((key, value)))
    monkeypatch.setattr("batch.watch_install.write_file", lambda *a, **k: None)
    monkeypatch.setattr("batch.watch_install.load_units", lambda platform: 1)
    monkeypatch.setattr("batch.watch_install.remove_units", lambda platform: None)
    assert _main(["batch", "watch", "--install", "--checkout", "/wt"]) != 0
    assert ("batch.watch_checkouts", "[/wt]") not in writes


def _run_recording(calls, rc_for):
    def fake_run(cmd, *a, **k):
        argv = list(cmd)
        calls.append(argv)
        return subprocess.CompletedProcess(argv, rc_for(argv))
    return fake_run


def test_load_units_darwin_unloads_if_loaded_then_loads(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "batch.watch_install.subprocess.run",
        _run_recording(calls, lambda argv: 0))
    assert load_units("darwin") == 0
    assert calls == [
        ["launchctl", "list", LABEL],
        ["launchctl", "unload", str(PLIST)],
        ["launchctl", "load", str(PLIST)],
    ]


def test_load_units_darwin_skips_unload_when_not_loaded(monkeypatch):
    calls = []
    monkeypatch.setattr(
        "batch.watch_install.subprocess.run",
        _run_recording(calls, lambda argv: 1 if argv[1] == "list" else 0))
    assert load_units("darwin") == 0
    assert calls == [
        ["launchctl", "list", LABEL],
        ["launchctl", "load", str(PLIST)],
    ]


def test_load_units_timeout_is_nonzero(monkeypatch):
    def boom(*_a, **_k):
        raise subprocess.TimeoutExpired("launchctl", 1)
    monkeypatch.setattr("batch.watch_install.subprocess.run", boom)
    assert load_units("darwin") == 1


def test_unload_units_timeout_is_swallowed(monkeypatch):
    def boom(*_a, **_k):
        raise subprocess.TimeoutExpired("launchctl", 1)
    monkeypatch.setattr("batch.watch_install.subprocess.run", boom)
    from batch.watch_install import unload_units
    unload_units("darwin")


def test_load_units_returns_nonzero_load_status(monkeypatch):
    monkeypatch.setattr(
        "batch.watch_install.subprocess.run",
        _run_recording([], lambda argv: 5 if argv[1] == "load" else 1))
    assert load_units("darwin") == 5
    monkeypatch.setattr(
        "batch.watch_install.subprocess.run",
        _run_recording([], lambda argv: 7 if "enable" in argv else 0))
    assert load_units("linux") == 7


def test_cli_uninstall_is_quiet_and_does_not_cancel(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(
        "batch.watch_install.uninstall",
        lambda **k: calls.append("uninstall"))
    assert _main(["batch", "watch", "--uninstall"]) == 0
    out = capsys.readouterr()
    assert out.out == ""
    assert calls == ["uninstall"]
