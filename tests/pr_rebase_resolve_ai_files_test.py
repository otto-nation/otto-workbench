"""Tests for rebase.resolve_ai.resolve_file_conflicts across conflict kinds."""

import contextlib
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import agent.invoke  # noqa: E402
import agent.retry  # noqa: E402
import git.regenerate  # noqa: E402
import rebase.types  # noqa: E402
import rebase.conflicts  # noqa: E402
import rebase.resolve_ai  # noqa: E402
import rebase.repo_regen  # noqa: E402
import rebase.survival  # noqa: E402
import core.log

from pr_rebase_support import _unconfigured, _TARGET


# ── _resolve_file_conflicts ───────────────────────────────────────────────


def test_resolve_file_conflicts_skips_binary():
    with tempfile.TemporaryDirectory() as tmpdir:
        binary_file = Path(tmpdir) / "image.png"
        binary_file.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
        with mock.patch.object(
            rebase.conflicts, "is_generated_file", return_value=None,
        ):
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["image.png"], tmpdir, "abc123", "feat: add image",
                target_ref=_TARGET,
            )
        assert not result.ok
        assert result.failed == ["image.png"]
        assert result.files == []


def test_resolve_file_conflicts_accepts_theirs_for_generated():
    with tempfile.TemporaryDirectory() as tmpdir:
        gen_file = Path(tmpdir) / "service.pb.go"
        gen_file.write_text("<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n")

        calls = []
        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with (
            mock.patch.object(
                rebase.conflicts, "is_generated_file",
                return_value=rebase.types.GeneratedSignal.GITATTRIBUTES,
            ),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["service.pb.go"], tmpdir, "abc123", "feat: add proto",
                target_ref=_TARGET,
            )

        assert result.files == ["service.pb.go"]
        assert ["git", "checkout", "--theirs", "service.pb.go"] in calls
        assert ["git", "add", "service.pb.go"] in calls
        assert result.ai_used is False
        assert result.generated_only is True


def test_resolve_file_conflicts_generated_before_binary():
    """Generated binary files should be accepted, not rejected as binary."""
    with tempfile.TemporaryDirectory() as tmpdir:
        gen_binary = Path(tmpdir) / "data.bin"
        gen_binary.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")

        calls = []
        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with (
            mock.patch.object(
                rebase.conflicts, "is_generated_file",
                return_value=rebase.types.GeneratedSignal.GITATTRIBUTES,
            ),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["data.bin"], tmpdir, "abc123", "feat: add data",
                target_ref=_TARGET,
            )

        assert result.files == ["data.bin"]
        assert ["git", "checkout", "--theirs", "data.bin"] in calls


def test_resolve_file_conflicts_handles_go_sum():
    with tempfile.TemporaryDirectory() as tmpdir:
        go_sum = Path(tmpdir) / "go.sum"
        go_sum.write_text("<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n")

        calls = []
        def fake_run(cmd, **kwargs):
            calls.append((cmd, kwargs.get("cwd")))
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with mock.patch("subprocess.run", side_effect=fake_run), \
             mock.patch.object(git.regenerate, "run_regeneration", return_value=True) as mock_regen:
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["go.sum"], tmpdir, "abc123", "feat: deps",
                target_ref=_TARGET,
            )

        assert result.files == ["go.sum"]
        assert result.stale == []
        cmds = [c[0] for c in calls]
        assert ["git", "checkout", "--theirs", "go.sum"] in cmds
        assert ["git", "add", "go.sum"] in cmds
        for cmd, call_cwd in calls:
            if cmd[0] == "git":
                assert call_cwd == tmpdir, f"{cmd} ran outside the worktree"
        mock_regen.assert_called_once()
        job = mock_regen.call_args[0][0]
        assert job.cmd == ("go", "mod", "tidy")
        assert job.stage_dir is True


def test_resolve_file_conflicts_calls_claude():
    with tempfile.TemporaryDirectory() as tmpdir:
        conflict_file = Path(tmpdir) / "main.go"
        conflict_content = "<<<<<<< HEAD\nold code\n=======\nnew code\n>>>>>>> abc123\n"
        conflict_file.write_text(conflict_content)

        resolved_output = "<<<RESOLVED>>>\nmerged code\n<<<END_RESOLVED>>>\n"

        calls = []
        def fake_run(cmd, **kwargs):
            calls.append((cmd, kwargs.get("cwd")))
            if cmd[:3] == ["claude", "-p", "--bare"]:
                return subprocess.CompletedProcess(
                    args=cmd, returncode=0,
                    stdout=resolved_output, stderr="",
                )
            if _unconfigured(cmd)[:3] == ["git", "cat-file", "blob"] and ":2:" in cmd[-1]:
                return subprocess.CompletedProcess(
                    args=cmd, returncode=0,
                    stdout="base version\n", stderr="",
                )
            if _unconfigured(cmd)[:2] == ["git", "diff"] and "REBASE_HEAD^" in cmd:
                return subprocess.CompletedProcess(
                    args=cmd, returncode=0,
                    stdout="diff output\n", stderr="",
                )
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with mock.patch("subprocess.run", side_effect=fake_run):
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["main.go"], tmpdir, "abc123", "feat: refactor",
                target_ref=_TARGET,
            )

        assert result.files == ["main.go"]
        assert result.ai_used is True
        assert result.generated_only is False
        assert conflict_file.read_text() == "merged code\n"
        # git add must target the worktree
        git_add_calls = [(c, w) for c, w in calls if c == ["git", "add", "main.go"]]
        assert len(git_add_calls) == 1
        assert git_add_calls[0][1] == tmpdir
        # Verify context-fetching git calls were made: each conflict stage read
        # once, which is both the prompt's target side and the survival check's
        # three versions.
        stage_reads = sorted(
            _unconfigured(c)[-1] for c, _ in calls
            if _unconfigured(c)[:3] == ["git", "cat-file", "blob"]
        )
        assert stage_reads == [":1:main.go", ":2:main.go", ":3:main.go"]
        diff_calls = [c for c, _ in calls if "REBASE_HEAD^" in str(c)]
        assert len(diff_calls) == 1


def test_resolve_file_conflicts_delete_not_labeled_generated():
    plan = rebase.types.ConflictPlan(strategy=rebase.types.ConflictStrategy.DELETE) \
        if hasattr(rebase.types, "ConflictPlan") else mock.Mock(
            strategy=rebase.types.ConflictStrategy.DELETE)
    with (
        mock.patch.object(rebase.conflicts, "classify_conflict", return_value=plan),
        mock.patch.object(rebase.resolve_ai, "dispatch_conflict", return_value=True),
        mock.patch.object(
            rebase.resolve_ai.regen_dispatch, "run_deferred_regenerations",
            return_value=[],
        ),
    ):
        result = rebase.resolve_ai.resolve_file_conflicts(
            ["gone.go"], "/tmp", "abc", "feat: x", target_ref=_TARGET,
        )
    assert result.files == ["gone.go"]
    assert result.ai_used is False
    assert result.generated_only is False
    tally = rebase.types.ResolutionTally()
    tally.absorb(result)
    assert tally.resolution != "generated"


def _lifecycle_step(resolution):
    import rebase.lifecycle as lifecycle
    tally = rebase.types.ResolutionTally()
    with (
        mock.patch.object(lifecycle.agent.backend, "is_available", return_value=True),
        mock.patch.object(lifecycle.agent.backend, "environment_error", return_value=None),
        mock.patch.object(lifecycle.rebase_inspect, "rebase_head_info", return_value=("abc", "s")),
        mock.patch.object(lifecycle.rebase_inspect, "remaining_rebase_commits", return_value=0),
        mock.patch.object(lifecycle.rebase_resolve, "resolve_file_conflicts", return_value=resolution),
        mock.patch.object(lifecycle.regen_dispatch, "rebuild_stale"),
        mock.patch.object(lifecycle.git.client, "lines", return_value=[]),
        mock.patch.object(lifecycle, "_halt_if_discarding", return_value=None),
        mock.patch.object(lifecycle, "rebase_continue", return_value=mock.Mock(ok=True)),
    ):
        rc = lifecycle.step_conflicts(
            "/tmp", mock.Mock(), rebase.types.RunMode.FIX, resolution.files, tally,
            target_ref=_TARGET, force=True,
        )
    assert rc is None
    return tally


def test_lifecycle_step_conflicts_fix_preserves_generated_and_ai_resolution():
    gen = rebase.types.Resolution(files=["a.pb.go"], generated_only=True)
    assert _lifecycle_step(gen).resolution == "generated"
    ai = rebase.types.Resolution(files=["a.go"], ai_used=True)
    assert _lifecycle_step(ai).resolution == "ai"


def _merge_fix(resolution):
    import rebase.merge as merge
    tally = rebase.types.ResolutionTally()
    with (
        mock.patch.object(merge.agent.backend, "is_available", return_value=True),
        mock.patch.object(merge.agent.backend, "environment_error", return_value=None),
        mock.patch.object(merge, "_merge_head_info", return_value=("abc", "s")),
        mock.patch.object(merge.rebase_resolve, "resolve_file_conflicts", return_value=resolution),
        mock.patch.object(merge, "_audit_one_sided", return_value=True),
        mock.patch.object(merge, "_complete", return_value=0) as complete,
    ):
        rc = merge._fix_conflicts(
            "/tmp", mock.Mock(), rebase.types.RunMode.FIX, resolution.files, tally,
            target_ref=_TARGET, lease_expect=None, verify=False, snapshot=None,
            trail=None,
        )
    assert rc == 0
    complete.assert_called_once()
    return tally


def test_merge_fix_conflicts_preserves_generated_and_ai_resolution():
    gen = rebase.types.Resolution(files=["a.pb.go"], generated_only=True)
    assert _merge_fix(gen).resolution == "generated"
    ai = rebase.types.Resolution(files=["a.go"], ai_used=True)
    assert _merge_fix(ai).resolution == "ai"


def _fake_run_with_context(extra_handler=None):
    """Return a fake subprocess.run that handles context-fetching git calls."""
    def fake_run(cmd, **kwargs):
        unconfigured = _unconfigured(cmd)
        if unconfigured[:3] == ["git", "cat-file", "blob"]:
            arg = cmd[-1]
            # Every stage is given distinct, present content by default so a
            # test built on this helper that exercises survival/loss behavior
            # (`judge_answer`, `stage_texts`) gets real base/replayed text
            # rather than the generic fallback's "empty file present", which
            # a real missing stage would never produce (git exits non-zero).
            if ":1:" in arg:
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="base\n", stderr="")
            if ":2:" in arg:
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="target\n", stderr="")
            if ":3:" in arg:
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="replayed\n", stderr="")
        if unconfigured[:2] == ["git", "diff"] and "REBASE_HEAD^" in cmd:
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="diff\n", stderr="")
        if extra_handler:
            result = extra_handler(cmd, **kwargs)
            if result is not None:
                return result
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")
    return fake_run


def test_resolve_file_conflicts_claude_failure_returns_none():
    with tempfile.TemporaryDirectory() as tmpdir:
        conflict_file = Path(tmpdir) / "main.go"
        conflict_file.write_text("<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n")

        def handler(cmd, **kwargs):
            if cmd[:3] == ["claude", "-p", "--bare"]:
                return subprocess.CompletedProcess(
                    args=cmd, returncode=1, stdout="", stderr="error",
                )

        with mock.patch("subprocess.run", side_effect=_fake_run_with_context(handler)):
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["main.go"], tmpdir, "abc123", "feat: refactor",
                target_ref=_TARGET,
            )

        assert not result.ok
        assert result.failed == ["main.go"]


def test_resolve_file_conflicts_claude_exit0_with_conflict_markers():
    """S4: claude returns exit 0 but output still contains conflict markers."""
    with tempfile.TemporaryDirectory() as tmpdir:
        conflict_file = Path(tmpdir) / "main.go"
        conflict_file.write_text("<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n")

        bad_output = "<<<RESOLVED>>>\n<<<<<<< HEAD\nstill broken\n=======\nstill bad\n>>>>>>> abc\n<<<END_RESOLVED>>>\n"

        def handler(cmd, **kwargs):
            if cmd[:3] == ["claude", "-p", "--bare"]:
                return subprocess.CompletedProcess(
                    args=cmd, returncode=0, stdout=bad_output, stderr="",
                )

        with mock.patch("subprocess.run", side_effect=_fake_run_with_context(handler)):
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["main.go"], tmpdir, "abc123", "feat: refactor",
                target_ref=_TARGET,
            )

        assert not result.ok
        assert result.failed == ["main.go"]


def test_resolve_file_conflicts_keeps_going_past_one_unresolvable_file():
    """One bad answer must not cost the files that resolved fine.

    This returned None at the first failure, and the caller turned that into
    `git rebase --abort` — so one unparseable resolution threw away every file
    the run had already resolved and every commit it had already replayed.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        for name in ("good.go", "bad.go", "also_good.go"):
            (Path(tmpdir) / name).write_text(
                "<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n",
            )

        def handler(cmd, **kwargs):
            if cmd[:3] != ["claude", "-p", "--bare"]:
                return None
            # The prompt reaches the CLI on stdin, not in argv.
            if "bad.go" in kwargs.get("input", ""):
                return subprocess.CompletedProcess(
                    args=cmd, returncode=0, stdout="no markers here", stderr="",
                )
            return subprocess.CompletedProcess(
                args=cmd, returncode=0,
                stdout="<<<RESOLVED>>>\nmerged\n<<<END_RESOLVED>>>\n", stderr="",
            )

        with mock.patch("subprocess.run", side_effect=_fake_run_with_context(handler)):
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["good.go", "bad.go", "also_good.go"], tmpdir,
                "abc123", "feat: refactor", target_ref=_TARGET,
            )

        assert result.failed == ["bad.go"]
        assert result.files == ["good.go", "also_good.go"]
        # The file *after* the failure was resolved on disk, not merely listed.
        # That is the difference between carrying on and reporting late, and
        # it is the half a count of names cannot show.
        assert (Path(tmpdir) / "also_good.go").read_text() == "merged\n"
        assert "<<<<<<<" in (Path(tmpdir) / "bad.go").read_text()


def test_resolve_file_conflicts_opens_a_span_per_conflicted_file():
    """The trail claim the skill makes, made true.

    SKILL.md tells an operator to read "a timed pair of events per conflicted
    file" to tell a progressing run from a wedged one. There was one span in
    the whole flow, and the common path emitted only a completion event — so
    the file being worked on right now was invisible, which is exactly the
    question that section claims to answer.
    """
    trail = mock.MagicMock()
    trail.span.return_value = contextlib.nullcontext()

    with tempfile.TemporaryDirectory() as tmpdir:
        for name in ("a.go", "b.go"):
            (Path(tmpdir) / name).write_text(
                "<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n",
            )

        def handler(cmd, **kwargs):
            if cmd[:3] != ["claude", "-p", "--bare"]:
                return None
            return subprocess.CompletedProcess(
                args=cmd, returncode=0,
                stdout="<<<RESOLVED>>>\nmerged\n<<<END_RESOLVED>>>\n", stderr="",
            )

        with mock.patch("subprocess.run", side_effect=_fake_run_with_context(handler)):
            rebase.resolve_ai.resolve_file_conflicts(
                ["a.go", "b.go"], tmpdir, "abc123", "feat: x",
                target_ref=_TARGET, trail=trail,
            )

    opened = [c[0][0] for c in trail.span.call_args_list]
    assert opened == ["resolve_file:a.go", "resolve_file:b.go"]


def test_resolve_file_conflicts_git_add_failure_is_reported_per_file():
    """M1: git add failure is reported per file, not by aborting the run."""
    with tempfile.TemporaryDirectory() as tmpdir:
        conflict_file = Path(tmpdir) / "main.go"
        conflict_file.write_text("<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n")

        resolved_output = "<<<RESOLVED>>>\nmerged\n<<<END_RESOLVED>>>\n"

        def handler(cmd, **kwargs):
            if cmd[:3] == ["claude", "-p", "--bare"]:
                return subprocess.CompletedProcess(
                    args=cmd, returncode=0, stdout=resolved_output, stderr="",
                )
            if cmd == ["git", "add", "main.go"]:
                return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="")

        with mock.patch("subprocess.run", side_effect=_fake_run_with_context(handler)):
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["main.go"], tmpdir, "abc123", "feat: refactor",
                target_ref=_TARGET,
            )

        assert not result.ok
        assert result.failed == ["main.go"]


def test_resolve_file_conflicts_go_mod_uses_ai_merge():
    """go.mod is hand-maintained — it goes through AI merge, not accept-theirs."""
    with tempfile.TemporaryDirectory() as tmpdir:
        go_mod = Path(tmpdir) / "go.mod"
        go_mod.write_text("<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n")

        with mock.patch.object(
            rebase.resolve_ai, "resolve_single_file", return_value="go.mod",
        ) as mock_ai, \
             mock.patch.object(git.regenerate, "run_regeneration") as mock_regen:
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["go.mod"], tmpdir, "abc123", "feat: deps",
                target_ref=_TARGET,
            )

        assert result.files == ["go.mod"]
        mock_ai.assert_called_once()
        mock_regen.assert_not_called()


def test_resolve_file_conflicts_regenerates_pnpm_lockfile():
    """pnpm-lock.yaml is accepted-theirs and regenerated — the original bug case."""
    with tempfile.TemporaryDirectory() as tmpdir:
        lockfile = Path(tmpdir) / "pnpm-lock.yaml"
        lockfile.write_text("<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n")

        calls = []
        def fake_run(cmd, **kwargs):
            calls.append((cmd, kwargs.get("cwd")))
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with mock.patch("subprocess.run", side_effect=fake_run), \
             mock.patch.object(git.regenerate, "run_regeneration", return_value=True) as mock_regen:
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["pnpm-lock.yaml"], tmpdir, "abc123", "feat: deps",
                target_ref=_TARGET,
            )

        assert result.files == ["pnpm-lock.yaml"]
        cmds = [c[0] for c in calls]
        assert ["git", "checkout", "--theirs", "pnpm-lock.yaml"] in cmds
        mock_regen.assert_called_once()
        job = mock_regen.call_args[0][0]
        assert job.cmd == ("pnpm", "install", "--lockfile-only")
        assert job.stage_dir is False


def test_resolve_file_conflicts_handles_delete_conflict():
    """Delete conflicts route through _resolve_delete_conflict."""
    with tempfile.TemporaryDirectory() as tmpdir:
        filepath = "old_module.go"
        f = Path(tmpdir) / filepath
        f.write_text("content")

        plan = rebase.types.ConflictPlan(
            rebase.types.ConflictStrategy.DELETE,
            delete_side=rebase.types.DeleteSide.THEIRS_DELETED,
        )
        with mock.patch.object(
            rebase.conflicts, "classify_conflict", return_value=plan,
        ), mock.patch.object(
            rebase.conflicts, "resolve_delete_conflict", return_value=True,
        ) as mock_delete:
            result = rebase.resolve_ai.resolve_file_conflicts(
                [filepath], tmpdir, "abc123", "feat: cleanup",
                target_ref=_TARGET,
            )

        assert result.files == [filepath]
        mock_delete.assert_called_once_with(
            filepath, "abc123", tmpdir, rebase.types.DeleteSide.THEIRS_DELETED,
            orientation=rebase.types.ConflictOrientation.REBASE, trail=None,
        )


def test_resolve_file_conflicts_skips_regen_when_a_file_is_unresolved():
    """Generators import the tree; conflict markers in another file crash them."""
    with tempfile.TemporaryDirectory() as tmpdir:
        (Path(tmpdir) / "bad.go").write_text(
            "<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n",
        )
        (Path(tmpdir) / "go.sum").write_text(
            "<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n",
        )

        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="", stderr="",
            )

        trail = mock.MagicMock()
        trail.span.return_value = contextlib.nullcontext()
        with mock.patch("subprocess.run", side_effect=fake_run), \
             mock.patch.object(
                 rebase.resolve_ai, "resolve_single_file", return_value=None,
             ), \
             mock.patch.object(
                 rebase.resolve_ai.regen_dispatch, "run_deferred_regenerations",
             ) as mock_regen, \
             mock.patch.object(core.log, "warn") as mock_warn:
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["go.sum", "bad.go"], tmpdir, "abc123", "feat: deps",
                target_ref=_TARGET, trail=trail,
            )

        mock_regen.assert_not_called()
        assert result.files == ["go.sum"]
        assert result.failed == ["bad.go"]
        assert result.stale == ["go.sum"]
        warning = mock_warn.call_args[0][0]
        assert warning == (
            "not regenerated: go.sum — other conflicts are unresolved; "
            "will rebuild on resume"
        )
        assert trail.error.call_args_list == []
        trail.warn.assert_called_once()
        assert trail.warn.call_args[0][0] == "regenerate_deferred"
        assert "go.sum" in trail.warn.call_args[0][1]
        assert "regeneration failed" not in str(trail.warn.call_args)


def test_resolve_file_conflicts_runs_regen_when_every_file_resolves():
    """A clean step still rebuilds queued generated files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        (Path(tmpdir) / "go.sum").write_text(
            "<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n",
        )

        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="", stderr="",
            )

        with mock.patch("subprocess.run", side_effect=fake_run), \
             mock.patch.object(
                 rebase.resolve_ai.regen_dispatch, "run_deferred_regenerations",
                 return_value=[],
             ) as mock_regen:
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["go.sum"], tmpdir, "abc123", "feat: deps",
                target_ref=_TARGET,
            )

        mock_regen.assert_called_once()
        assert result.files == ["go.sum"]
        assert result.failed == []
        assert result.stale == []


def test_resolve_file_conflicts_regen_failure_warns():
    """Regeneration failure warns, marks the file stale, and doesn't abort."""
    with tempfile.TemporaryDirectory() as tmpdir:
        lockfile = Path(tmpdir) / "pnpm-lock.yaml"
        lockfile.write_text("<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n")

        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with mock.patch("subprocess.run", side_effect=fake_run), \
             mock.patch.object(git.regenerate, "run_regeneration", return_value=False), \
             mock.patch.object(core.log, "warn") as mock_warn:
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["pnpm-lock.yaml"], tmpdir, "abc123", "feat: deps",
                target_ref=_TARGET,
            )

        assert result.files == ["pnpm-lock.yaml"]
        assert result.stale == ["pnpm-lock.yaml"]
        mock_warn.assert_called_once()
        assert "pnpm-lock.yaml" in mock_warn.call_args[0][0]


def test_resolve_file_conflicts_generated_without_regenerator_is_stale():
    """A generated file nothing can rebuild is reported stale, not resolved.

    Taking theirs stages an artifact generated before the base moved, so a repo
    that declares no rebuild leaves it as wrong as a rebuild that failed.
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        gen_file = Path(tmpdir) / "service.pb.go"
        gen_file.write_text("<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n")

        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with (
            mock.patch.object(
                rebase.conflicts, "is_generated_file",
                return_value=rebase.types.GeneratedSignal.GITATTRIBUTES,
            ),
            mock.patch.object(rebase.repo_regen, "repo_regenerators", return_value=()),
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["service.pb.go"], tmpdir, "abc123", "feat: add proto",
                target_ref=_TARGET,
            )

        assert result.files == ["service.pb.go"]
        assert result.stale == ["service.pb.go"]


def test_resolve_file_conflicts_generated_with_regenerator_is_not_stale():
    """A rebuilt generated file is resolved outright — nothing left to redo."""
    with tempfile.TemporaryDirectory() as tmpdir:
        gen_file = Path(tmpdir) / "service.pb.go"
        gen_file.write_text("<<<<<<< HEAD\nold\n=======\nnew\n>>>>>>> abc\n")
        regenerator = rebase.types.Regenerator(("mise", "run", "generate"))

        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with (
            mock.patch.object(
                rebase.conflicts, "is_generated_file",
                return_value=rebase.types.GeneratedSignal.GITATTRIBUTES,
            ),
            mock.patch.object(rebase.repo_regen, "repo_regenerators", return_value=(regenerator,)),
            mock.patch.object(git.regenerate, "run_regeneration", return_value=True) as mock_regen,
            mock.patch("subprocess.run", side_effect=fake_run),
        ):
            result = rebase.resolve_ai.resolve_file_conflicts(
                ["service.pb.go"], tmpdir, "abc123", "feat: add proto",
                target_ref=_TARGET,
            )

        assert result.files == ["service.pb.go"]
        assert result.stale == []
        assert mock_regen.call_args[0][0].cmd == regenerator.cmd


class TestAChunkedSpliceMustKeepTheCleanChanges:
    """A chunked answer only replaces conflict blocks, but those blocks can
    still drop a target change git had placed in the markers.
    """

    _STAGES = rebase.conflicts.StageTexts(
        base="a\nb\nc\nd\ne\nf\ng\n",
        target="a\nBM\nc\nD\ne\nf\ng\n",
        replayed="a\nB\nc\nd\ne\nF\ng\n",
    )
    # Conflict expanded to include the target's clean D, so taking the
    # replayed side of the markers drops every target change.
    _CONTENT = (
        "a\n"
        "<<<<<<< HEAD\nBM\nc\nD\n=======\nB\nc\nd\n>>>>>>> abc\n"
        "e\nF\ng\n"
    )
    _TAKEN_REPLAYED = "B\nc\nd\n"
    _MERGED = "BM+B\nc\nD\n"
    _SPLICED_REPLAYED = "a\nB\nc\nd\ne\nF\ng\n"
    _SPLICED_MERGED = "a\nBM+B\nc\nD\ne\nF\ng\n"

    @staticmethod
    def _answer(body: str) -> str:
        return (
            f"{rebase.conflicts.RESOLVE_BEGIN}_1\n{body}"
            f"{rebase.conflicts.RESOLVE_END}_1\n"
        )

    def _resolve(self, tmp_path, answer_text, retried, content=None, stages=None):
        content = self._CONTENT if content is None else content
        stages = self._STAGES if stages is None else stages
        path = tmp_path / "f.txt"
        path.write_text(content)
        blocks = rebase.conflicts.extract_conflict_blocks(content)

        def fake_run_prompt(*args, usable, retry_hint, **kwargs):
            if not usable(answer_text):
                retried.append(retry_hint(answer_text))
            return mock.Mock(exit_code=0, text=answer_text)

        trail = mock.MagicMock()
        with mock.patch.object(
            rebase.conflicts, "stage_texts", return_value=stages,
        ), mock.patch.object(
            rebase.conflicts, "get_commit_diff", return_value="",
        ), mock.patch.object(
            rebase.conflicts, "git_add", return_value=True,
        ), mock.patch.object(
            agent.invoke, "run_prompt", side_effect=fake_run_prompt,
        ):
            result = rebase.resolve_ai.resolve_chunked(
                "f.txt", path, content, blocks, "abc123", "feat: x",
                str(tmp_path), target_ref=_TARGET, trail=trail,
            )
        return result, path, trail

    def test_taking_the_replayed_side_is_retried_and_never_written(self, tmp_path):
        retried = []

        result, path, trail = self._resolve(
            tmp_path, self._answer(self._TAKEN_REPLAYED), retried,
        )

        assert result is None
        assert path.read_text() == self._CONTENT
        assert len(retried) == 1
        assert retried[0].startswith(agent.retry.DROPPED_CHANGE_HINT)
        assert trail.failure.call_args.kwargs["data"]["filepath"] == "f.txt"
        assert trail.failure.call_args.kwargs["data"]["losses"] == [
            rebase.survival.Loss(
                kind=rebase.survival.LossKind.FILE_TAKEN_WHOLE,
                side=rebase.survival.Side.TARGET,
            ).describe(),
        ]

    def test_the_audit_runs_on_the_spliced_file_not_the_block(self, tmp_path):
        retried = []

        with mock.patch.object(
            rebase.survival, "audit", wraps=rebase.survival.audit,
        ) as audit:
            self._resolve(tmp_path, self._answer(self._TAKEN_REPLAYED), retried)

        assert audit.call_args.kwargs["resolved"] == self._SPLICED_REPLAYED

    # passes-at-base: a splice that keeps every clean change already wrote
    def test_a_merged_splice_is_written(self, tmp_path):
        retried = []

        result, path, _ = self._resolve(
            tmp_path, self._answer(self._MERGED), retried,
        )

        assert result == "f.txt"
        assert path.read_text() == self._SPLICED_MERGED
        assert retried == []

    # passes-at-base: advisory one-sided findings were never a chunked refusal
    def test_a_one_sided_advisory_splice_is_written(self, tmp_path):
        """Hold stays advisory: a colliding region resolved to one side is not refused."""
        content = (
            "a\n"
            "<<<<<<< HEAD\nBM\n=======\nB\n>>>>>>> abc\n"
            "c\nD\ne\nF\ng\n"
        )
        path = tmp_path / "f.txt"
        path.write_text(content)
        blocks = rebase.conflicts.extract_conflict_blocks(content)
        answer = self._answer("B\n")
        retried = []

        def fake_run_prompt(*args, usable, retry_hint, **kwargs):
            if not usable(answer):
                retried.append(retry_hint(answer))
            return mock.Mock(exit_code=0, text=answer)

        with mock.patch.object(
            rebase.conflicts, "stage_texts", return_value=self._STAGES,
        ), mock.patch.object(
            rebase.conflicts, "get_commit_diff", return_value="",
        ), mock.patch.object(
            rebase.conflicts, "git_add", return_value=True,
        ), mock.patch.object(
            agent.invoke, "run_prompt", side_effect=fake_run_prompt,
        ):
            result = rebase.resolve_ai.resolve_chunked(
                "f.txt", path, content, blocks, "abc123", "feat: x",
                str(tmp_path), target_ref=_TARGET,
            )

        assert result == "f.txt"
        assert path.read_text() == "a\nB\nc\nD\ne\nF\ng\n"
        assert retried == []

    def test_an_untouched_end_resolved_literal_is_written(self, tmp_path):
        """A splice is audited as text, not re-wrapped in RESOLVE markers."""
        prefix = "note: <<<END_RESOLVED>>>\n"
        content = (
            prefix
            + "<<<<<<< HEAD\nBM\nc\nD\n=======\nB\nc\nd\n>>>>>>> abc\n"
            + "e\nF\ng\n"
        )
        stages = rebase.conflicts.StageTexts(
            base=prefix + "a\nb\nc\nd\ne\nf\ng\n",
            target=prefix + "a\nBM\nc\nD\ne\nf\ng\n",
            replayed=prefix + "a\nB\nc\nd\ne\nF\ng\n",
        )
        expected = prefix + "BM+B\nc\nD\ne\nF\ng\n"
        retried = []

        result, path, _ = self._resolve(
            tmp_path, self._answer(self._MERGED), retried,
            content=content, stages=stages,
        )

        assert result == "f.txt"
        assert path.read_text() == expected
        assert retried == []
