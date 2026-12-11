"""Tests for prototypes: the workspace contract, rounds, grounding, gc and serving
(ai/lib/workspace/prototypes.py, ai/lib/workspace/prototype_serve.py, ai/lib/cli/prototype.py)."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from workspace_support import make_container, reset_workspace

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
PROTOTYPE = REPO_ROOT / "ai" / "bin" / "prototype"
PLANS = REPO_ROOT / "ai" / "bin" / "plans"

if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.prototype  # noqa: E402
import core.workspace_docs  # noqa: E402
import workspace.prototype_serve  # noqa: E402
import workspace.prototypes  # noqa: E402

WS = "/repo/workspace"
DAY = 86400


@pytest.fixture(scope="module")
def _container(tmp_path_factory) -> Path:
    return make_container(tmp_path_factory.mktemp("ws"))


@pytest.fixture
def container(_container: Path) -> Path:
    reset_workspace(_container)
    return _container


def run_prototype(container: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(PROTOTYPE), *args, "--repo-dir", str(container / "main")],
        capture_output=True, text=True, check=False, env={**os.environ, **(env or {})},
    )


def ground(round_dir: Path) -> None:
    (round_dir / workspace.prototypes.GROUNDING_FILE).write_text(
        "# Grounding\n\n## Real: copied\n\n- tokens from app.css\n\n## Proposed\n\n- nothing new\n")
    (round_dir / "index.html").write_text("<h1>prototype</h1>")


# ── the workspace contract ────────────────────────────────────────────────


@pytest.mark.parametrize("path", [
    f"{WS}/prototypes/loan-screen/v1/index.html",
    f"{WS}/prototypes/loan-screen/v12/css/app.css",
])
def test_a_file_inside_a_round_is_a_prototype_path(path):
    assert core.workspace_docs.prototype_path(path, WS) is None


@pytest.mark.parametrize("path", [
    f"{WS}/prototypes/index.html",
    f"{WS}/prototypes/loan-screen/index.html",
    f"{WS}/prototypes/loan-screen/v1",
    f"{WS}/prototypes/Loan_Screen/v1/index.html",
    f"{WS}/prototypes/loan-screen/round1/index.html",
    f"{WS}/prototypes/loan-screen/v0/index.html",
])
def test_a_misplaced_file_under_prototypes_is_a_problem(path):
    assert core.workspace_docs.prototype_path(path, WS) is not None


def test_a_path_outside_prototypes_is_not_judged_here():
    assert core.workspace_docs.prototype_path(f"{WS}/plans/x.md", WS) is None
    assert not core.workspace_docs.in_prototypes(f"{WS}/prototypes-old/x/v1/a.html", WS)


def test_plans_check_allows_a_prototype_file_without_judging_its_content():
    done = subprocess.run([str(PLANS), "check", "--workspace", WS, "--path", f"{WS}/prototypes/t/v1/a.js"],
                          input="not markdown at all", capture_output=True, text=True, check=False)
    assert (done.returncode, done.stderr) == (0, "")


def test_plans_check_refuses_a_misplaced_prototype_file_and_names_the_command():
    done = subprocess.run([str(PLANS), "check", "--workspace", WS, "--path", f"{WS}/prototypes/a.html"],
                          input="x", capture_output=True, text=True, check=False)
    assert done.returncode == 4
    assert "prototype new" in done.stderr


# ── rounds ────────────────────────────────────────────────────────────────


def test_the_first_round_holds_the_grounding_template(container):
    ws = container / "workspace"
    first = workspace.prototypes.new_round(ws, "loan-screen")
    assert first == ws / "prototypes" / "loan-screen" / "v1"
    assert workspace.prototypes.GROUNDING_TEMPLATE == (first / workspace.prototypes.GROUNDING_FILE).read_text()


def test_a_new_round_copies_the_latest_and_never_touches_the_earlier_one(container):
    ws = container / "workspace"
    v1 = workspace.prototypes.new_round(ws, "t")
    ground(v1)
    v2 = workspace.prototypes.new_round(ws, "t")
    (v2 / "index.html").write_text("<h1>changed</h1>")
    assert v2.name == "v2"
    assert (v1 / "index.html").read_text() == "<h1>prototype</h1>"
    assert (v2 / workspace.prototypes.GROUNDING_FILE).read_text() == (v1 / workspace.prototypes.GROUNDING_FILE).read_text()


def test_a_round_can_start_from_an_earlier_one(container):
    ws = container / "workspace"
    v1 = workspace.prototypes.new_round(ws, "t")
    (v1 / "a.txt").write_text("one")
    v2 = workspace.prototypes.new_round(ws, "t")
    (v2 / "a.txt").write_text("two")
    v3 = workspace.prototypes.new_round(ws, "t", base=1)
    assert v3.name == "v3" and (v3 / "a.txt").read_text() == "one"


def test_a_bad_topic_or_a_missing_base_is_refused(container):
    ws = container / "workspace"
    with pytest.raises(ValueError, match="kebab-case"):
        workspace.prototypes.new_round(ws, "Bad_Topic")
    with pytest.raises(ValueError, match="no rounds yet"):
        workspace.prototypes.new_round(ws, "fresh", base=1)
    workspace.prototypes.new_round(ws, "fresh")
    with pytest.raises(ValueError, match="no round v9"):
        workspace.prototypes.new_round(ws, "fresh", base=9)


def test_resolve_round_defaults_to_the_latest(container):
    ws = container / "workspace"
    workspace.prototypes.new_round(ws, "t")
    v2 = workspace.prototypes.new_round(ws, "t")
    assert workspace.prototypes.resolve_round(ws, "t") == v2
    assert workspace.prototypes.resolve_round(ws, "t", 1).name == "v1"
    with pytest.raises(ValueError, match="prototype new nope"):
        workspace.prototypes.resolve_round(ws, "nope")


# ── grounding ─────────────────────────────────────────────────────────────


def test_an_unfilled_template_is_not_grounded(container):
    first = workspace.prototypes.new_round(container / "workspace", "t")
    assert "placeholders" in (workspace.prototypes.grounding_problem(first) or "")


def test_a_missing_grounding_file_or_section_is_not_grounded(tmp_path):
    assert "missing" in (workspace.prototypes.grounding_problem(tmp_path) or "")
    (tmp_path / workspace.prototypes.GROUNDING_FILE).write_text("## Real\n\nsomething\n")
    assert "## Proposed" in (workspace.prototypes.grounding_problem(tmp_path) or "")


def test_a_filled_file_is_grounded(container):
    first = workspace.prototypes.new_round(container / "workspace", "t")
    ground(first)
    assert workspace.prototypes.grounding_problem(first) is None


def test_serve_refuses_an_ungrounded_round_before_binding_anything(container):
    workspace.prototypes.new_round(container / "workspace", "t")
    done = run_prototype(container, "serve", "t", "--via", "tailnet")
    assert done.returncode == 4
    assert "placeholders" in done.stderr


# ── gc ────────────────────────────────────────────────────────────────────


def _age(path: Path, days: float) -> None:
    then = time.time() - days * DAY
    for base, dirs, files in os.walk(path):
        for name in (*dirs, *files):
            os.utime(os.path.join(base, name), (then, then))
    os.utime(path, (then, then))


def test_stale_names_only_rounds_untouched_for_the_age(container):
    ws = container / "workspace"
    old = workspace.prototypes.new_round(ws, "old")
    new = workspace.prototypes.new_round(ws, "new")
    _age(old, 40)
    assert [r.path for r in workspace.prototypes.stale(ws, 30, time.time())] == [old]
    assert new.exists()


def test_a_recent_write_deep_in_a_round_keeps_it(container):
    ws = container / "workspace"
    old = workspace.prototypes.new_round(ws, "t")
    (old / "css").mkdir()
    (old / "css" / "app.css").write_text("x")
    _age(old, 40)
    (old / "css" / "app.css").write_text("edited")
    assert workspace.prototypes.stale(ws, 30, time.time()) == []


def test_gc_is_a_dry_run_until_apply(container):
    ws = container / "workspace"
    old = workspace.prototypes.new_round(ws, "t")
    _age(old, 40)
    dry = run_prototype(container, "gc")
    assert dry.returncode == 0 and "would delete" in dry.stdout and old.exists()
    done = run_prototype(container, "gc", "--apply")
    assert done.returncode == 0 and not old.exists()
    assert not (ws / "prototypes" / "t").exists()


def test_remove_refuses_a_path_that_is_not_a_round_inside_the_prototypes_root(container, tmp_path):
    ws = container / "workspace"
    outside = tmp_path / "t" / "v1"
    outside.mkdir(parents=True)
    with pytest.raises(ValueError, match="refusing to delete"):
        workspace.prototypes.remove(ws, [workspace.prototypes.Round("t", 1, outside, 0.0)])
    assert outside.exists()
    with pytest.raises(ValueError, match="refusing to delete"):
        workspace.prototypes.remove(ws, [workspace.prototypes.Round("t", 1, ws / "plans", 0.0)])


# ── choosing and running the transport ────────────────────────────────────


def _which(found: bool):
    return lambda _name: "/usr/bin/xdg-open" if found else None


@pytest.mark.parametrize(("platform", "env", "opener", "expected"), [
    ("darwin", {}, False, True),
    ("darwin", {"SSH_CONNECTION": "1 2 3 4"}, False, False),
    ("linux", {"DISPLAY": ":0"}, True, True),
    ("linux", {"WAYLAND_DISPLAY": "wayland-0"}, True, True),
    ("linux", {}, True, False),
    ("linux", {"DISPLAY": ":0"}, False, False),
    ("linux", {"DISPLAY": ":0", "SSH_CONNECTION": "1 2 3 4"}, True, False),
])
def test_has_browser(platform, env, opener, expected):
    assert workspace.prototype_serve.has_browser(platform, env, _which(opener)) is expected


def _fake_tailscale(tmp_path: Path, ip: str, name: str) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "tailscale"
    script.write_text(
        "#!/bin/sh\n"
        f'case "$1" in ip) echo "{ip}" ;; status) echo \'{{"Self": {{"DNSName": "{name}"}}}}\' ;; esac\n'
    )
    script.chmod(0o755)
    return {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}


def test_the_endpoint_comes_from_tailscale_and_prefers_the_magicdns_name(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", _fake_tailscale(tmp_path, "100.1.2.3", "box.tail1234.ts.net.")["PATH"])
    assert workspace.prototype_serve.tailnet_endpoint() == workspace.prototype_serve.Endpoint("100.1.2.3", "box.tail1234.ts.net")


def test_a_host_with_no_tailnet_address_is_an_error_not_a_wider_bind(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", _fake_tailscale(tmp_path, "", "")["PATH"])
    with pytest.raises(workspace.prototype_serve.TailnetError, match="no IPv4"):
        workspace.prototype_serve.tailnet_endpoint()
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    with pytest.raises(workspace.prototype_serve.TailnetError, match="not installed"):
        workspace.prototype_serve.tailnet_endpoint()


def test_serve_without_a_tailnet_exits_unavailable_and_serves_nothing(container, monkeypatch, capsys):
    ground(workspace.prototypes.new_round(container / "workspace", "t"))

    def no_tailnet() -> workspace.prototype_serve.Endpoint:
        raise workspace.prototype_serve.TailnetError("tailscale is not installed on this host")

    def must_not_serve(*_args: object) -> None:
        raise AssertionError("served without an endpoint")

    monkeypatch.setattr(workspace.prototype_serve, "tailnet_endpoint", no_tailnet)
    monkeypatch.setattr(workspace.prototype_serve, "serve", must_not_serve)
    assert cli.prototype.main(["serve", "t", "--via", "tailnet", "--repo-dir", str(container / "main")]) == 69
    assert "not installed" in capsys.readouterr().err


def _get(url: str) -> tuple[bytes, str | None]:
    with urllib.request.urlopen(url, timeout=5) as page:
        return page.read(), page.headers["Cache-Control"]


def _other_local_address_refuses(port: int) -> bool:
    """Whether a connection to this host's non-loopback address is refused (True when there is none)."""
    try:
        other = socket.gethostbyname(socket.gethostname())
    except OSError:
        return True
    if other == "127.0.0.1":
        return True
    try:
        socket.create_connection((other, port), timeout=2).close()
    except OSError:
        return True
    return False


def test_serve_binds_only_the_tailnet_address_and_serves_the_round(container, tmp_path):
    ground(workspace.prototypes.new_round(container / "workspace", "t"))
    env = {**os.environ, **_fake_tailscale(tmp_path, "127.0.0.1", "")}
    proc = subprocess.Popen(
        [str(PROTOTYPE), "serve", "t", "--via", "tailnet", "--ttl", "0.005", "--repo-dir", str(container / "main")],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
    )
    watchdog = threading.Timer(30, proc.kill)  # a server that never starts fails the read instead of hanging
    watchdog.start()
    try:
        url = proc.stdout.readline().strip()
        assert url.startswith("http://127.0.0.1:"), proc.stderr.read() if proc.poll() is not None else url
        assert _get(url) == (b"<h1>prototype</h1>", "no-store")
        # Loopback is the bound address here, so another local address is refused.
        assert _other_local_address_refuses(int(url.rsplit(":", 1)[1].rstrip("/")))
        # The time limit ends the server on its own.
        assert proc.wait(timeout=60) == 0
    finally:
        watchdog.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_serve_refuses_symlinks_outside_the_round(container, tmp_path):
    round_dir = workspace.prototypes.new_round(container / "workspace", "t")
    ground(round_dir)
    outside = tmp_path / "secret.txt"
    outside.write_text("secret")
    (round_dir / "leak.txt").symlink_to(outside)
    (round_dir / "inner.txt").symlink_to(round_dir / "index.html")
    (round_dir / "sub").mkdir()
    (round_dir / "sub" / "index.html").symlink_to(outside)
    env = {**os.environ, **_fake_tailscale(tmp_path, "127.0.0.1", "")}
    proc = subprocess.Popen(
        [str(PROTOTYPE), "serve", "t", "--via", "tailnet", "--ttl", "0.02", "--repo-dir", str(container / "main")],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
    )

    def status(url: str) -> int:
        try:
            return urllib.request.urlopen(url, timeout=5).status
        except urllib.error.HTTPError as exc:
            return exc.code

    try:
        base = proc.stdout.readline().strip()
        assert status(base + "index.html") == 200
        assert status(base + "inner.txt") == 200
        assert status(base + "leak.txt") == 403
        assert status(base + "sub/") == 403
    finally:
        proc.kill()
        proc.wait()


def test_gc_apply_continues_past_a_failed_deletion_and_exits_nonzero(container, monkeypatch, capsys):
    ws = container / "workspace"
    first = workspace.prototypes.new_round(ws, "a")
    second = workspace.prototypes.new_round(ws, "b")
    _age(first, 40)
    _age(second, 40)
    real = workspace.prototypes.remove

    def flaky(w, victims):
        if victims[0].topic == "a":
            raise OSError("boom")
        real(w, victims)

    monkeypatch.setattr(workspace.prototypes, "remove", flaky)
    code = cli.prototype.main(["gc", "--apply", "--repo-dir", str(container / "main")])
    out = capsys.readouterr()
    assert code == 1
    assert "boom" in out.err
    assert first.exists() and not second.exists()
    assert "1 deleted" in out.out


def test_new_round_cleans_up_partial_directory_when_population_fails(container, monkeypatch):
    ws = container / "workspace"
    workspace.prototypes.new_round(ws, "t")

    def broken(*a, **k):
        raise OSError("disk")

    monkeypatch.setattr(workspace.prototypes.shutil, "copytree", broken)
    with pytest.raises(OSError):
        workspace.prototypes.new_round(ws, "t")
    assert not (ws / "prototypes" / "t" / "v2").exists()
    assert [r.number for r in workspace.prototypes.rounds(ws)] == [1]


def test_rounds_and_remove_reject_symlinked_topic_directories(container, tmp_path):
    ws = container / "workspace"
    external = tmp_path / "ext"
    (external / "v1").mkdir(parents=True)
    (ws / "prototypes").mkdir(parents=True, exist_ok=True)
    (ws / "prototypes" / "linked").symlink_to(external, target_is_directory=True)
    assert workspace.prototypes.rounds(ws) == []
    fake = workspace.prototypes.Round("linked", 1, ws / "prototypes" / "linked" / "v1", 0.0)
    with pytest.raises(ValueError):
        workspace.prototypes.remove(ws, [fake])
    assert (external / "v1").exists()
    (ws / "prototypes" / "Bad_Topic" / "v1").mkdir(parents=True)
    bad = workspace.prototypes.Round("Bad_Topic", 1, ws / "prototypes" / "Bad_Topic" / "v1", 0.0)
    with pytest.raises(ValueError):
        workspace.prototypes.remove(ws, [bad])


def test_new_round_copied_from_an_old_round_is_not_stale(container):
    ws = container / "workspace"
    old = workspace.prototypes.new_round(ws, "t")
    _age(old, 40)
    new = workspace.prototypes.new_round(ws, "t")
    assert [r.path for r in workspace.prototypes.stale(ws, 30, time.time())] == [old]
    assert new.exists()
