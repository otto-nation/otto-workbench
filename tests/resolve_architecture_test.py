"""Tests for resolve-architecture CLI (ai/lib/cli/resolve_architecture.py + ai/bin/resolve-architecture)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import _load_lib, add_worktree, seed_repo

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
BIN = REPO_ROOT / "ai" / "bin" / "resolve-architecture"

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.resolve_architecture  # noqa: E402

_git_layout = _load_lib("git_layout")


@pytest.fixture(autouse=True)
def _clear_git_layout_cache():
    _git_layout._CONTAINERS.clear()
    yield
    _git_layout._CONTAINERS.clear()


def _run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(BIN), *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        check=False,
    )


def test_exits_2_with_empty_stdout_when_no_architecture_file_exists(container):
    feat = add_worktree(container, "feat")

    r = _run_cli(str(feat))

    assert r.returncode == 2
    assert r.stdout == ""
    assert "no architecture.md found" in r.stderr


def test_prints_private_architecture_path_from_worktree(container):
    priv = container / "architecture.md"
    priv.write_text("# Private\n")
    feat = add_worktree(container, "feat")

    r = _run_cli(str(feat))

    assert r.returncode == 0
    assert r.stdout.strip() == str(priv)
    assert r.stderr == ""


def test_prints_committed_path_and_warns_on_stderr_when_split(container):
    feat = add_worktree(container, "feat")
    committed = feat / ".agents" / "architecture.md"
    committed.parent.mkdir(parents=True)
    committed.write_text("# Committed\n")
    priv = container / "architecture.md"
    priv.write_text("# Private\n")

    r = _run_cli(str(feat))

    assert r.returncode == 0
    assert r.stdout.strip() == str(committed)
    assert str(priv) in r.stderr
    assert "both" in r.stderr


def test_ignores_claude_architecture_md_and_exits_2(container):
    feat = add_worktree(container, "feat")
    ignored = feat / ".claude" / "architecture.md"
    ignored.parent.mkdir(parents=True)
    ignored.write_text("# Ignored\n")

    r = _run_cli(str(feat))

    assert r.returncode == 2
    assert r.stdout == ""
    assert "no architecture.md found" in r.stderr


def test_target_private_prints_container_path_before_file_exists(container):
    feat = add_worktree(container, "feat")

    r = _run_cli("--target", "private", str(feat))

    assert r.returncode == 0
    assert r.stdout.strip() == str(container / "architecture.md")
    assert r.stderr == ""


def test_target_committed_prints_worktree_agents_path(container):
    feat = add_worktree(container, "feat")

    r = _run_cli("--target", "committed", str(feat))

    assert r.returncode == 0
    assert r.stdout.strip() == str(feat / ".agents" / "architecture.md")
    assert r.stderr == ""


def test_target_private_exits_1_in_plain_clone(tmp_path):
    repo = seed_repo(tmp_path / "repo")

    r = _run_cli("--target", "private", str(repo))

    assert r.returncode == 1
    assert r.stdout == ""
    assert "wt-init" in r.stderr


def test_missing_directory_exits_1(tmp_path):
    r = _run_cli(str(tmp_path / "does-not-exist"))

    assert r.returncode == 1
    assert r.stdout == ""
    assert "not a directory" in r.stderr


def test_json_output_reports_full_resolution_state(container):
    feat = add_worktree(container, "feat")
    committed = feat / ".agents" / "architecture.md"
    committed.parent.mkdir(parents=True)
    committed.write_text("# Committed\n")
    priv = container / "architecture.md"
    priv.write_text("# Private\n")

    r = _run_cli("--json", str(feat))

    assert r.returncode == 0
    payload = json.loads(r.stdout)
    assert payload["found"] is True
    assert payload["mode"] == "committed"
    assert payload["path"] == str(committed)
    assert payload["conflict"] is True
    assert payload["others"] == [str(priv)]
    assert payload["worktree"] == str(feat)
    assert payload["container"] == str(container)


def test_json_output_still_exits_2_when_not_found(container):
    r = _run_cli("--json", str(container / "main"))

    assert r.returncode == 2
    payload = json.loads(r.stdout)
    assert payload["found"] is False
    assert payload["mode"] == "none"
    assert payload["path"] is None


def test_json_with_target_private(container):
    feat = add_worktree(container, "feat")

    r = _run_cli("--target", "private", "--json", str(feat))

    assert r.returncode == 0
    payload = json.loads(r.stdout)
    assert payload == {
        "ok": True,
        "mode": "private",
        "path": str(container / "architecture.md"),
        "error": "",
    }


def test_version_flag_succeeds(capsys):
    rc = cli.resolve_architecture.main(["--version"])

    assert rc == 0
    assert "resolve-architecture" in capsys.readouterr().out
