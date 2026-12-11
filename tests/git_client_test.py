"""Tests for the git client.

Against a real repo rather than a mocked `subprocess`: every read here is a
claim about what git actually answers, and a mock that returns the string the
test author expected would pass whether or not the flag combination is right.
The one exception is the argv builder, which is pure and is asserted directly.
"""

import os
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import git.client  # noqa: E402
import core.proc  # noqa: E402
import core.timeouts  # noqa: E402

from conftest import git_in, init_worktree  # noqa: E402


def _commit(path: Path, name: str = "f.txt", content: str = "one") -> str:
    """Write a file and commit it, returning the resulting SHA.

    Setup runs through the shared runner rather than `git.client.run`, which is
    the subject here and never raises on a non-zero exit: a rejected commit
    would otherwise reach the test as `head_sha`'s empty-repo answer and fail
    whatever assertion came next, naming a SHA lookup rather than the commit.
    Identity is passed per command, never written into the repo's config.
    """
    (path / name).write_text(content)
    git_in(path, "add", "--", name)
    git_in(path, "-c", "user.email=t@example.com", "-c", "user.name=T",
           "commit", "-m", f"add {name}")
    return git.client.head_sha(cwd=path)


@pytest.fixture
def repo(tmp_path) -> Path:
    return init_worktree(tmp_path)


# ── argv ────────────────────────────────────────────────────────────────────


def test_argv_puts_config_before_the_subcommand():
    assert git.client._argv(("log",), {"core.editor": "true"}) == [
        "git", "-c", "core.editor=true", "log",
    ]


def test_argv_defaults_quote_path_off_for_path_listing():
    assert git.client._argv(("ls-files",), None) == [
        "git", "-c", "core.quotePath=false", "ls-files",
    ]


def test_argv_leaves_other_subcommands_alone():
    assert git.client._argv(("rev-parse", "HEAD"), None) == ["git", "rev-parse", "HEAD"]


def test_argv_lets_a_caller_override_the_quote_path_default():
    assert git.client._argv(("diff",), {"core.quotePath": "true"}) == [
        "git", "-c", "core.quotePath=true", "diff",
    ]


# ── Timeout policy ──────────────────────────────────────────────────────────


def test_a_metadata_read_takes_the_local_tier():
    assert git.client.timeout_for(("rev-parse", "HEAD")) == core.timeouts.LOCAL


def test_a_fetch_takes_the_transfer_tier():
    """--unshallow moves the whole history, so latency is not the bound."""
    assert git.client.timeout_for(("fetch", "--unshallow")) == core.timeouts.TRANSFER


@pytest.mark.parametrize("subcommand", [
    "worktree", "commit", "push", "rebase", "checkout", "stash", "add",
    "status", "merge", "grep",
])
def test_input_and_hook_bound_subcommands_run_unbounded(subcommand):
    """A fixed bound here reports a large repo, or a slow hook, as a breakage."""
    assert git.client.timeout_for((subcommand, "-m", "x")) is core.timeouts.UNBOUNDED


def test_a_merge_runs_unbounded():
    """`pr update` merges origin/main into a tree that cost 16.8s to rewrite."""
    assert git.client.timeout_for(
        ("merge", "--no-verify", "origin/main"),
    ) is core.timeouts.UNBOUNDED


@pytest.mark.parametrize("args", [
    ("checkout", "--theirs", "src/main.go"),
    ("checkout", "--ours", "src/main.go"),
    ("stash", "drop"),
])
def test_a_flat_cost_form_is_bounded_despite_its_subcommand(args):
    """Rewriting one named file, or deleting a ref, is not the tree's cost.

    Left on their subcommand's tier these two wait out a wedged git forever,
    which is the failure the bounds exist to catch arriving on the calls least
    able to be a large input.
    """
    assert git.client.timeout_for(args) == core.timeouts.LOCAL


def test_the_wider_form_of_the_same_subcommand_stays_unbounded():
    """The exception is the two-word form, not the subcommand it belongs to."""
    assert git.client.timeout_for(
        ("checkout", "-B", "feat/x", "origin/feat/x"),
    ) is core.timeouts.UNBOUNDED
    assert git.client.timeout_for(("stash", "pop")) is core.timeouts.UNBOUNDED


def test_an_empty_argv_still_resolves_a_tier():
    assert git.client.timeout_for(()) == core.timeouts.LOCAL


def test_run_takes_no_timeout_from_its_caller():
    """The bound is the client's to decide, so there is nothing to override."""
    with pytest.raises(TypeError):
        git.client.run("rev-parse", "HEAD", timeout=1)


def test_an_expired_bound_arrives_as_a_failed_result(repo, monkeypatch):
    """Every read degrades to its default, so no call site needs a handler.

    The subcommand is a shell alias that sleeps rather than a real read: a read
    races the bound, and one that loses returns its own exit code instead, so
    the assertion would answer how fast the runner is rather than what an
    expired bound comes back as.
    """
    monkeypatch.setattr(git.client, "timeout_for", lambda args: 0.1)
    slow = {"alias.slow": "!sleep 5"}
    r = git.client.run("slow", cwd=repo, config=slow)
    assert r.returncode == core.proc.TIMEOUT_RETURNCODE
    assert "timed out after" in r.stderr
    assert git.client.out("slow", cwd=repo, config=slow, default="unknown") == "unknown"


# ── Runner ──────────────────────────────────────────────────────────────────


def test_run_reports_a_failure_without_raising(repo):
    r = git.client.run("rev-parse", "--verify", "nope", cwd=repo)
    assert not r.ok
    assert r.stderr


def test_run_carries_stderr_so_a_caller_can_name_the_cause(repo):
    r = git.client.run("checkout", "missing-branch", cwd=repo)
    assert "missing-branch" in r.combined_output


def test_out_strips_and_returns_stdout(repo):
    _commit(repo)
    assert git.client.out("log", "-1", "--format=%s", cwd=repo) == "add f.txt"


def test_out_falls_back_to_the_default_on_failure(repo):
    assert git.client.out("rev-parse", "nope", cwd=repo, default="unknown") == "unknown"


def test_ok_reads_the_exit_code(repo):
    _commit(repo)
    assert git.client.ok("diff", "--quiet", cwd=repo)
    (repo / "f.txt").write_text("two")
    assert not git.client.ok("diff", "--quiet", cwd=repo)


def test_lines_drops_blanks_and_returns_a_list(repo):
    _commit(repo, "a.txt")
    _commit(repo, "b.txt")
    assert sorted(git.client.lines("ls-files", cwd=repo)) == ["a.txt", "b.txt"]


def test_lines_is_empty_when_the_command_failed(repo):
    assert git.client.lines("ls-files", "--bogus-flag", cwd=repo) == []


def test_a_path_listing_read_returns_a_usable_pathspec(repo):
    """The reason `core.quotePath=false` is a property of the subcommand.

    With git's default escaping this name comes back as "\\303\\251.txt", which
    `git add` then resolves to nothing — the fix is staged as an empty commit
    and reported as applied.
    """
    (repo / "é.txt").write_text("x")
    listed = git.client.lines("ls-files", "--others", "--exclude-standard", cwd=repo)
    assert listed == ["é.txt"]
    assert git.client.run("add", "--", *listed, cwd=repo).ok
    assert git.client.lines("diff", "--cached", "--name-only", cwd=repo) == ["é.txt"]


# ── Unattended editor ───────────────────────────────────────────────────────


def test_unattended_env_pins_every_editor_variable(monkeypatch):
    for var in git.client.EDITOR_VARS:
        monkeypatch.setenv(var, "vim")
    monkeypatch.setenv("PATH", "/usr/bin")
    env = git.client.unattended_env()

    for var in git.client.EDITOR_VARS:
        assert env[var] == git.client.NO_EDITOR
    # Everything else is passed through — a git that cannot find its own
    # binaries is not an improvement on one that opens an editor.
    assert env["PATH"] == "/usr/bin"


def test_unattended_env_pins_a_supplied_base_too(monkeypatch):
    """A caller that builds a whole env must not be the way back in.

    The eval harness hands the backends a complete mapping with its recording
    shims on PATH, so the pins have to be applied over that rather than over
    `os.environ` — which is also what keeps the shims in front.
    """
    monkeypatch.delenv("GIT_EDITOR", raising=False)
    env = git.client.unattended_env({"PATH": "/stub", "GIT_EDITOR": "vim"})
    assert env == {
        "PATH": "/stub",
        **{var: git.client.NO_EDITOR for var in git.client.EDITOR_VARS},
    }


def test_git_resolves_to_a_no_op_editor_under_the_pinned_env(repo, monkeypatch):
    """The precedence this defends against, asserted against git itself.

    `GIT_EDITOR` outranks `core.editor`, so a caller passing the config alone
    leaves an operator's `export GIT_EDITOR=vim` in charge. Clearing the
    variable is not enough either, which is why these are pinned rather than
    removed: with nothing set and no config, git falls through its own table to
    a full-screen editor — the kind that hung a rebase for 45 minutes on a pipe
    with no terminal.

    Which editor that is belongs to the build, not to git: a stock build falls
    through to `vi`, Debian's to the `editor` alternative. So the assertion is
    that the fallback is a real editor rather than the no-op — naming one makes
    the test a claim about the runner's git package, which is how it passed
    locally and failed on CI.

    `TERM` is pinned for the same reason. On `TERM=dumb`, which a GitHub runner
    exports, git refuses the fallback altogether and exits non-zero with no
    answer — leaving the cleared case asserting nothing at all.
    """
    monkeypatch.setenv("GIT_EDITOR", "vim")
    monkeypatch.setenv("TERM", "xterm")

    leaked = git.client.run("var", "GIT_EDITOR", cwd=repo)
    cleared = git.client.run(
        "var", "GIT_EDITOR", cwd=repo,
        env={k: v for k, v in os.environ.items()
             if k not in git.client.EDITOR_VARS},
    )
    pinned = git.client.run(
        "var", "GIT_EDITOR", cwd=repo, env=git.client.unattended_env(),
    )

    assert leaked.stdout.strip() == "vim"
    assert cleared.ok and cleared.stdout.strip() not in ("", git.client.NO_EDITOR)
    assert pinned.stdout.strip() == git.client.NO_EDITOR


# ── Formatting ──────────────────────────────────────────────────────────────


def test_abbrev_shortens_a_sha_to_what_git_itself_shows(repo):
    sha = _commit(repo)
    assert git.client.abbrev(sha) == git.client.head_sha(cwd=repo, short=True)


def test_abbrev_leaves_a_sha_nobody_recorded_empty():
    """An empty sha must not become a stub — a caller's own `or` fallback owns that."""
    assert git.client.abbrev("") == ""


# ── Reads ───────────────────────────────────────────────────────────────────


def test_head_sha_full_and_short(repo):
    sha = _commit(repo)
    assert len(sha) == 40
    short = git.client.head_sha(cwd=repo, short=True)
    assert sha.startswith(short)


def test_head_sha_is_empty_before_the_first_commit(repo):
    assert git.client.head_sha(cwd=repo) == ""


def test_same_commit_full_and_abbrev_are_equal(repo):
    sha = _commit(repo)
    short = git.client.head_sha(cwd=repo, short=True)
    assert git.client.same_commit(sha, short, cwd=repo)
    assert git.client.same_commit(short, sha, cwd=repo)


def test_same_commit_distinct_commits_are_not_equal(repo):
    first = _commit(repo)
    second = _commit(repo, "g.txt")
    assert not git.client.same_commit(first, second, cwd=repo)


def test_same_commit_unresolvable_abbrev_matches_by_prefix(tmp_path):
    full = "aaaaaaa1111bbbb2222cccc3333dddd4444eeee"
    assert git.client.same_commit(full[:7], full, cwd=tmp_path)
    assert not git.client.same_commit("aaaaaaa", "bbbbbbb", cwd=tmp_path)
    assert not git.client.same_commit("", full, cwd=tmp_path)
    assert not git.client.same_commit("", "", cwd=tmp_path)


def test_current_branch_names_the_checked_out_branch(repo):
    _commit(repo)
    assert git.client.current_branch(cwd=repo) == "main"


def test_current_branch_answers_head_when_detached(repo):
    sha = _commit(repo)
    git_in(repo, "checkout", "--detach", sha)
    assert git.client.current_branch(cwd=repo) == "HEAD"


def test_current_branch_is_empty_outside_a_repo(tmp_path):
    assert git.client.current_branch(cwd=tmp_path) == ""


def test_is_dirty_sees_an_untracked_file(repo):
    _commit(repo)
    assert not git.client.is_dirty(cwd=repo)
    (repo / "new.txt").write_text("x")
    assert git.client.is_dirty(cwd=repo)


def test_is_dirty_sees_a_staged_change(repo):
    _commit(repo)
    (repo / "f.txt").write_text("two")
    git_in(repo, "add", "--", "f.txt")
    assert git.client.is_dirty(cwd=repo)


def test_is_dirty_reads_an_unreadable_worktree_as_dirty(repo, capsys):
    """Regression: a `status` that failed is not a `status` that came back empty.

    The index is corrupted rather than the call mocked — what git does with a
    worktree it cannot read is the behaviour the answer rests on. Callers gate
    `git reset --hard` and the fix pass's commit on it, so "don't know" has to
    arrive as dirty and has to say so.
    """
    _commit(repo)
    (repo / ".git" / "index").write_bytes(b"not an index")
    assert git.client.is_dirty(cwd=repo)
    assert "treating it as dirty" in capsys.readouterr().err


def test_is_dirty_reads_a_path_that_is_not_a_repo_as_dirty(tmp_path):
    """The same answer git's own "not a git repository" has to produce."""
    assert git.client.is_dirty(cwd=tmp_path)


def test_is_dirty_reads_a_killed_status_as_dirty(repo, monkeypatch):
    """The shape the failure took under load: no output on either stream.

    A `status` killed by a SIGPIPE or an expired bound leaves exactly what a
    clean tree leaves, so only the exit code tells them apart — which is why
    this read cannot go through `out`.
    """
    _commit(repo)
    monkeypatch.setattr(
        core.proc, "run", lambda *a, **kw: core.proc.CmdResult(core.proc.TIMEOUT_RETURNCODE, "", ""),
    )
    assert git.client.is_dirty(cwd=repo)


def test_commit_exists_distinguishes_a_real_sha(repo):
    sha = _commit(repo)
    assert git.client.commit_exists(sha, cwd=repo)
    assert not git.client.commit_exists("0" * 40, cwd=repo)


def test_commit_exists_rejects_a_non_commit_object(repo):
    _commit(repo)
    blob = git.client.out("rev-parse", "HEAD:f.txt", cwd=repo)
    assert blob
    assert not git.client.commit_exists(blob, cwd=repo)


def test_commits_ahead_counts_only_what_the_rev_adds(repo):
    base = _commit(repo)
    _commit(repo, "g.txt")
    _commit(repo, "h.txt")
    assert git.client.commits_ahead(repo, target_ref=base) == 2


def test_commits_ahead_is_zero_for_a_rev_with_nothing_of_its_own(repo):
    base = _commit(repo)
    assert git.client.commits_ahead(repo, target_ref=base) == 0


def test_commits_ahead_measures_the_rev_it_is_given(repo):
    """The recorded-commit caller passes one; a count off HEAD would describe
    whatever the worktree moved on to.
    """
    base = _commit(repo)
    mid = _commit(repo, "g.txt")
    _commit(repo, "h.txt")
    assert git.client.commits_ahead(repo, target_ref=base, rev=mid) == 1


def test_commits_ahead_is_zero_for_a_ref_git_cannot_resolve(repo):
    """"Nothing to answer for", not an error — both callers read it that way."""
    _commit(repo)
    assert git.client.commits_ahead(repo, target_ref="origin/never-fetched") == 0
