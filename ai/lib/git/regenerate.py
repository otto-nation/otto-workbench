"""Lockfile regeneration registry and runner.

Owns the mapping from lockfile basenames to the commands that rebuild them,
the mise detection that decides how to invoke those commands, and the runner
that stages the result.  Everything here is repo-agnostic — it knows what
*kind* of file a lockfile is, not which repo it belongs to.

Higher layers (``rebase``) own the repo-specific half: which regeneration
commands a repo declares, how generated files are queued for rebuild, and
how stale files are reported.  That split is what lets ``git.land`` import
this module without pulling in ``config`` or ``pr``.
"""

# doc-group: platform

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import core.heavy_gate
import core.log
import core.proc
import core.timeouts
from core.proc import CmdResult
from core.trail import Trail
import git.client
import git.topology


# ── Data types ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Regenerator:
    """A command that rebuilds a generated file from its source."""
    cmd: tuple[str, ...]
    stage_dir: bool = False


@dataclass
class RegenJob:
    """A deferred regeneration command and the files it covers."""
    regen_dir: str
    cmd: tuple[str, ...]
    stage_dir: bool = False
    files: list[str] = field(default_factory=list)


class RegenQueue:
    """Deferred regeneration commands, deduplicated by (directory, command).

    Also holds the complement — generated files no command was found for.
    They are staged from the incoming side and never rebuilt, which is the
    same end state as a regeneration that failed, so they belong in the same
    stale report rather than passing as cleanly resolved.
    """

    def __init__(self) -> None:
        self._jobs: dict[tuple[str, tuple[str, ...]], RegenJob] = {}
        self.unrebuildable: list[str] = []

    def add(
        self, regen_dir: Path, filepath: str,
        cmd: tuple[str, ...], stage_dir: bool = False,
    ) -> None:
        key = (str(regen_dir), cmd)
        job = self._jobs.setdefault(
            key, RegenJob(regen_dir=str(regen_dir), cmd=cmd, stage_dir=stage_dir),
        )
        job.files.append(filepath)

    def mark_unrebuildable(self, filepath: str) -> None:
        self.unrebuildable.append(filepath)

    def __iter__(self) -> Iterator[RegenJob]:
        return iter(self._jobs.values())


# ── Lockfile registry ───────────────────────────────────────────────────────

# Keys are basenames — find_regenerator looks up os.path.basename(filepath),
# so a key containing a path separator would never match.
# yarn and bun have no lockfile-only flag in the versions we target, so they
# run a full install and its lifecycle scripts as a side effect of resolution.
LOCKFILE_REGENERATORS: dict[str, Regenerator] = {
    "go.sum":            Regenerator(("go", "mod", "tidy"), stage_dir=True),
    "pnpm-lock.yaml":    Regenerator(("pnpm", "install", "--lockfile-only")),
    "package-lock.json": Regenerator(("npm", "install", "--package-lock-only")),
    "yarn.lock":         Regenerator(("yarn", "install")),
    "bun.lock":          Regenerator(("bun", "install")),
    "bun.lockb":         Regenerator(("bun", "install")),
    "Cargo.lock":        Regenerator(("cargo", "generate-lockfile")),
    "uv.lock":           Regenerator(("uv", "lock")),
    "poetry.lock":       Regenerator(("poetry", "lock", "--no-update")),
    "composer.lock":     Regenerator(("composer", "update", "--lock")),
    "Gemfile.lock":      Regenerator(("bundle", "lock")),
}


def find_regenerator(filepath: str) -> Regenerator | None:
    """Look up a regeneration command by lockfile basename."""
    return LOCKFILE_REGENERATORS.get(os.path.basename(filepath))


# ── Mise detection ──────────────────────────────────────────────────────────

# mise accepts any of these config filenames; a project may use any one of
# them, so checking only the undotted mise.toml misses most real repos.
MISE_CONFIG_NAMES = (
    "mise.toml",
    ".mise.toml",
    "mise.local.toml",
    ".mise.local.toml",
    ".config/mise.toml",
    ".config/mise/config.toml",
    ".mise/config.toml",
    "mise/config.toml",
    ".tool-versions",
)

# What mise prints when a config in the cwd is not trusted. gh.client retries
# past the file; batch.outcomes names the failure; trust_mise_config is the
# worktree-lifecycle half that trusts a copy matching the default branch.
MISE_UNTRUSTED = re.compile(r"Config files? in (.+?) (?:is|are) not trusted")


def detect_mise(target_dir: str, repo_root: str) -> bool:
    """Check if mise is available and configured for this directory."""
    if not shutil.which("mise"):
        return False
    d = Path(target_dir).resolve()
    root = Path(repo_root).resolve()
    while True:
        if any((d / name).is_file() for name in MISE_CONFIG_NAMES):
            return True
        if d == root or d.parent == d:
            return False
        d = d.parent


def _default_rev(cwd: str) -> str | None:
    """The commit-ish to read default-branch content from, or None.

    ``origin/<default>`` when that ref exists, else the local default branch.
    Either missing is a comparison failure, not a reason to trust.
    """
    default = git.topology.default_branch(cwd)
    for rev in (f"origin/{default}", default):
        if git.client.ok("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}", cwd=cwd):
            return rev
    return None


def _blob_at(worktree: str, rev: str, rel: str) -> str:
    r = git.client.run(
        "rev-parse", "--verify", "--quiet", f"{rev}:{rel}", cwd=worktree,
    )
    return r.stdout.strip() if r.ok else ""


def _trusted_blobs(worktree: str, rev: str, rel: str) -> set[str]:
    blobs = {_blob_at(worktree, rev, rel)}
    mb = git.client.out("merge-base", "HEAD", rev, cwd=worktree)
    if mb and mb != rev:
        blobs.add(_blob_at(worktree, mb, rel))
    blobs.discard("")
    return blobs


def _same_bytes_as_default(cfg: Path, worktree: str) -> str | None:
    """Empty if *cfg* matches the default branch or merge-base; otherwise why not.

    Never raises: a comparison that cannot be made is not a match.
    """
    try:
        rel = cfg.resolve().relative_to(Path(worktree).resolve()).as_posix()
        rev = _default_rev(worktree)
        if rev is None:
            return f"could not resolve the default branch in {worktree}"
        blobs = _trusted_blobs(worktree, rev, rel)
        if not blobs:
            return f"{rel} is absent on {rev}"
        work = git.client.run("hash-object", str(cfg), cwd=worktree)
        if not work.ok:
            return f"could not hash {cfg}"
        if work.stdout.strip() not in blobs:
            return f"{rel} differs from {rev} and merge-base"
        return None
    except Exception as exc:
        return f"could not compare {cfg} to the default branch: {exc}"


def trust_mise_config(worktree: str) -> None:
    """Trust mise config files in *worktree* so a child hook can run tasks.

    Only a file whose bytes match the same path on the repo's default branch
    or at ``merge-base(HEAD, default)`` is trusted. A stale feature branch
    whose mise config still matches the fork point is accepted; a PR that
    edited the file is not. This is a widening of the boundary, not a proof
    of safety: the default branch may have since changed that file, and the
    merge-base is computed against PR-controlled history. ``author:@me`` is
    not enough: PR content can come from a fork or a collaborator commit, and
    trusting lets mise run arbitrary tasks that persist in the user's trust
    store. A file that differs from both, is absent on the default branch, or
    whose comparison fails is left untrusted — the reason is logged and the
    caller continues. A failed ``mise trust`` is the same: logged, never
    fatal; an untrusted config surfaces as the hook's own error.
    """
    if not shutil.which("mise"):
        return
    root = Path(worktree)
    for name in MISE_CONFIG_NAMES:
        if not name.endswith(".toml"):
            continue
        cfg = root / name
        if not cfg.is_file():
            continue
        reason = _same_bytes_as_default(cfg, worktree)
        if reason is not None:
            core.log.warn(f"mise trust of {cfg} skipped — {reason}")
            continue
        result = _mise_trust(cfg)
        if not result.ok:
            core.log.warn(core.proc.failure_message(
                f"mise trust of {cfg} failed — continuing", result,
            ))


def _mise_trust(cfg: Path) -> CmdResult:
    return core.proc.run(
        ["mise", "trust", "--quiet", str(cfg)], timeout=core.timeouts.QUICK,
    )


# ── Subprocess runner ───────────────────────────────────────────────────────


def try_run(
    cmd: list[str], *, cwd: str, timeout: float | None = core.timeouts.UNBOUNDED,
    wrap=None, env: dict[str, str] | None = None,
) -> CmdResult | None:
    """Run a command, returning None if it could not be launched or finished.

    subprocess.run raises instead of exiting 127 when the executable is absent,
    not executable, or cwd is unusable. All of these mean the command never
    ran, so the caller should fall back or report the file as stale. An expired
    ``timeout`` is the same answer for the same reason: no usable output.

    Unbounded by default because the caller that omits a bound is running a
    project's own regeneration command — an arbitrary build step whose runtime
    belongs to the project, not to us. Callers with a bound take a tier from
    ``timeouts``; see that module for why the number is not theirs to pick.
    """
    argv = wrap(cmd) if wrap is not None else cmd
    try:
        p = subprocess.run(
            argv, capture_output=True, text=True, cwd=cwd, timeout=timeout,
            env=env,
        )
        return CmdResult(p.returncode, p.stdout or "", p.stderr or "")
    except OSError as exc:
        core.log.dim(f"Could not launch {' '.join(cmd)}: {exc}")
        return None
    except subprocess.TimeoutExpired:
        core.log.dim(f"Timed out after {timeout:g}s: {' '.join(cmd)}")
        return None


# ── Regeneration runner ─────────────────────────────────────────────────────


def _job_files_relative_to_regen(job: RegenJob, *, cwd: str) -> set[str]:
    """``job.files`` as paths relative to ``job.regen_dir``.

    Callers pass repo-relative or absolute paths; ``git diff --relative``
    lists unmerged paths relative to the regeneration directory.
    """
    regen = Path(job.regen_dir).resolve()
    root = Path(cwd).resolve()
    relative: set[str] = set()
    for f in job.files:
        p = Path(f)
        absolute = p if p.is_absolute() else root / p
        try:
            relative.add(absolute.resolve().relative_to(regen).as_posix())
        except ValueError:
            core.log.warn(f"{f} is outside {job.regen_dir}; cannot match it to unmerged paths")
            relative.add(Path(f).as_posix())
    return relative


def _stage_dir_failed(job: RegenJob, trail: Trail | None) -> bool:
    if trail:
        trail.error("regeneration", f"git add -u failed in {job.regen_dir}")
    core.log.warn(
        f"git add -u failed after regeneration in {Path(job.regen_dir).name}/",
    )
    return False


def _stage_regenerated(
    job: RegenJob, *, cwd: str, trail: Trail | None,
) -> bool:
    """Stage the files a regeneration produced. Returns True on success.

    ``stage_dir`` runs ``git add -u`` so a command that rewrites more than
    ``job.files`` still stages everything it touched. Hand-written files that
    are still unmerged must stay unresolved: a bare ``add -u`` would stage
    their conflict markers and let the rebase continue.
    """
    if not job.stage_dir:
        # Stage every file even if one fails — don't short-circuit.
        results = [git.client.ok("add", f, cwd=cwd) for f in job.files]
        return all(results)

    unmerged = git.client.run(
        "diff", "--name-only", "--diff-filter=U", "--relative", "-z",
        cwd=job.regen_dir,
    )
    changed = git.client.run(
        "diff", "--name-only", "--relative", "-z", cwd=job.regen_dir,
    )
    if not (unmerged.ok and changed.ok):
        return _stage_dir_failed(job, trail)

    # An exclude pathspec does not hold back an unmerged entry from
    # `add -u`, so name what to stage instead of what to skip.
    held = set(unmerged.stdout.split("\0")) - _job_files_relative_to_regen(
        job, cwd=cwd,
    )
    paths = [p for p in changed.stdout.split("\0") if p and p not in held]
    if not paths:
        return True
    literal = [f":(literal){p}" for p in paths]
    if git.client.ok("add", "-u", "--", *literal, cwd=job.regen_dir):
        return True
    return _stage_dir_failed(job, trail)


def _held_try_run(
    job: RegenJob, run_cmd: list[str], cmd: list[str],
) -> CmdResult | None:
    """Run the regen command (and mise retry) under one nested heavy hold."""
    with core.heavy_gate.hold(
        core.heavy_gate.HeavyWork.REGEN, cwd=job.regen_dir,
        label=f"regen ({Path(job.regen_dir).name})",
    ) as slot:
        extra = {**os.environ, **slot.env} if slot.env else None
        r = try_run(run_cmd, cwd=job.regen_dir, wrap=slot.wrap_argv, env=extra)
        # A missing binary raises FileNotFoundError rather than reporting the
        # command-not-found code, and a tool-managed binary is only on PATH inside
        # `mise exec`. Retry there.
        missing = r is None or r.returncode == core.proc.MISSING_RETURNCODE
        if missing and run_cmd[:1] != ["mise"] and shutil.which("mise"):
            run_cmd[:] = ["mise", "exec", "--"] + cmd
            core.log.info(f"Retrying with mise: {' '.join(run_cmd)}")
            r = try_run(
                run_cmd, cwd=job.regen_dir, wrap=slot.wrap_argv, env=extra,
            )
        slot.record(1 if r is None else r.returncode)
        return r


def run_regeneration(
    job: RegenJob, *, cwd: str, trail: Trail | None = None,
) -> bool:
    """Run a regeneration command and stage the result. Returns success."""
    repo_root = git.client.out("rev-parse", "--show-toplevel", cwd=cwd) or cwd

    cmd = list(job.cmd)
    use_mise = detect_mise(job.regen_dir, repo_root)
    run_cmd = ["mise", "exec", "--"] + cmd if use_mise else list(cmd)
    core.log.info(f"Regenerating: {' '.join(run_cmd)} (in {Path(job.regen_dir).name}/)")
    try:
        r = _held_try_run(job, run_cmd, cmd)
    except core.heavy_gate.GateUnavailable:
        return False
    use_mise = run_cmd[:1] == ["mise"]

    if r is None:
        if trail:
            trail.error("regeneration", f"could not run {cmd[0]} in {job.regen_dir}",
                        data={"cmd": cmd})
        core.log.warn(f"Regeneration failed: could not run {cmd[0]}")
        return False

    if r.returncode != 0:
        if trail:
            trail.failure("regeneration", f"{' '.join(cmd)} failed in {job.regen_dir}",
                          output=r.combined_output,
                          data={"cmd": cmd, "exit_code": r.returncode})
        core.log.warn(f"Regeneration failed: {' '.join(cmd)} (exit {r.returncode})")
        if r.stderr.strip():
            core.log.dim(r.stderr.strip()[:core.proc.DETAIL_LIMIT])
        return False

    if not _stage_regenerated(job, cwd=cwd, trail=trail):
        return False

    if r.stderr.strip():
        core.log.dim(r.stderr.strip()[:core.proc.DETAIL_LIMIT])
    if trail:
        trail.info("regeneration", f"regenerated {', '.join(job.files)}",
                   data={"cmd": cmd, "dir": job.regen_dir, "mise": use_mise})
    core.log.ok(f"Regenerated: {', '.join(job.files)}")
    return True
