"""Content-snapshot containment around the verify and suite phases.

Reproduces the real failure: a verify agent overwrote a tracked PR file with a
two-line fixture, and the pass committed it. These cases drive a real git repo
and a fake agent — they do not mock the restore function they exist to hold.
"""

import dataclasses
import sys
from pathlib import Path
from unittest.mock import Mock, patch

from conftest import git_out

LIB_DIR = str(Path(__file__).resolve().parent.parent / "ai" / "lib")
if LIB_DIR not in sys.path:
    sys.path.insert(0, LIB_DIR)

import agent.invoke
import fix.containment
import fix.engine
import fix.verify
import git.land
import review.fix
from core.proc import CmdResult
from config.workbench_config import FixConfig, WorkbenchConfig
from git.land import CommitStatus

from fix_containment_support import _advance, _repo, _tracked_ignored_repo
from fix_engine_support import StubAdapter, _answer
from review_fix_pass_support import (
    _PUSHED, _committed_paths, _make_job, git_wt, _answer as _review_answer,
)
from review_record_support import finding, record

SERVICES = "ansible/inventory/group_vars/homelab/services.yml"
ORIGINAL = "services:\n  foo: bar\n"
CLOBBER = "fixture\nline2\n"


def _script(tmp_path, body):
    path = tmp_path / "checks"
    path.write_text(f"#!/usr/bin/env bash\n{body}\n")
    path.chmod(0o755)
    return str(path)


class TestSnapshot:
    def test_a_content_change_is_visible(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "one\n"})
        before = fix.containment.take(wt)
        (wt / "a.py").write_text("two\n")
        after = fix.containment.take(wt)
        assert before.ok and after.ok
        assert before.by_path()["a.py"].sha != after.by_path()["a.py"].sha

    def test_a_gitignored_path_is_invisible(self, tmp_path):
        wt = _repo(tmp_path, {".gitignore": "*.cache\n", "a.py": "x\n"})
        (wt / "x.cache").write_text("nope\n")
        snap = fix.containment.take(wt)
        assert "x.cache" not in snap.by_path()

    def test_a_tracked_file_under_an_ignored_path_is_visible(self, tmp_path):
        wt = _tracked_ignored_repo(tmp_path)
        assert "build/tracked.txt" in fix.containment.take(wt).by_path()

    # passes-at-base: an unborn repo skipped the HEAD seed by never having one
    def test_an_unborn_repo_still_snapshots(self, tmp_path):
        wt = tmp_path / "unborn"
        wt.mkdir()
        git_out(wt, "init", "-q", "-b", "main")
        (wt / "a.py").write_text("x\n")
        snap = fix.containment.take(wt)
        assert snap.ok
        assert "a.py" in snap.by_path()

    def test_a_failed_read_is_not_an_empty_tree(self, tmp_path):
        snap = fix.containment.take(tmp_path)
        assert snap.ok is False
        assert snap.files == ()

    def test_the_snapshot_records_the_head_it_was_taken_at(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "one\n"})
        first = git_out(wt, "rev-parse", "HEAD").strip()
        assert fix.containment.take(wt).head == first
        _advance(wt, {"a.py": "two\n"})
        second = git_out(wt, "rev-parse", "HEAD").strip()
        assert second != first
        assert fix.containment.take(wt).head == second

    def test_the_index_is_seeded_from_the_sha_the_snapshot_records(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "one\n"})
        head = git_out(wt, "rev-parse", "HEAD").strip()
        seen = []
        real = fix.containment.git.client.run

        def spy(*args, **kwargs):
            seen.append(args)
            return real(*args, **kwargs)

        with patch.object(fix.containment.git.client, "run", spy):
            snap = fix.containment.take(wt)
        assert snap.head == head
        assert ("read-tree", head) in seen
        assert ("read-tree", "HEAD") not in seen

    def test_an_unborn_repo_records_no_head(self, tmp_path):
        wt = tmp_path / "unborn"
        wt.mkdir()
        git_out(wt, "init", "-q", "-b", "main")
        (wt / "a.py").write_text("x\n")
        snap = fix.containment.take(wt)
        assert snap.ok
        assert snap.head == ""

    def test_a_head_that_cannot_be_read_is_not_an_unborn_repo(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "one\n"})
        real = fix.containment.git.client.run

        def run(*args, **kwargs):
            if args[:1] == ("rev-parse",):
                return CmdResult(returncode=128, stderr="fatal: transient")
            return real(*args, **kwargs)

        with patch.object(fix.containment.git.client, "run", run):
            snap = fix.containment.take(wt)

        assert snap.ok is False
        assert snap.head == ""


class TestRestore:
    def test_a_failed_snapshot_reverts_nothing(self, tmp_path, capsys):
        wt = _repo(tmp_path, {"a.py": "one\n"})
        before = fix.containment.take(wt)
        (wt / "a.py").write_text(CLOBBER)
        result = fix.containment.restore(
            wt, before, fix.containment.Snapshot(ok=False),
            artifacts=tmp_path / "art", phase="verify", trail=None,
        )
        assert result.paths == ()
        assert (wt / "a.py").read_text() == CLOBBER
        assert "leaving it as-is" in capsys.readouterr().err

    def test_restore_puts_pre_phase_bytes_back_and_saves_the_clobber(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "one\n"})
        artifacts = tmp_path / "art"
        before = fix.containment.take(wt)
        (wt / "a.py").write_text(CLOBBER)
        after = fix.containment.take(wt)
        result = fix.containment.restore(
            wt, before, after, artifacts=artifacts, phase="verify", trail=None,
        )
        assert result.paths == ("a.py",)
        assert (wt / "a.py").read_text() == "one\n"
        assert (result.saved_to / "a.py").read_text() == CLOBBER


    def test_restore_returns_binary_content_byte_for_byte(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "one\n"})
        blob = bytes(range(256)) + b"\xff\xfe"
        (wt / "img.bin").write_bytes(blob)
        before = fix.containment.take(wt)
        (wt / "img.bin").write_bytes(b"clobbered")
        after = fix.containment.take(wt)
        fix.containment.restore(
            wt, before, after, artifacts=tmp_path / "art", phase="verify", trail=None,
        )
        assert (wt / "img.bin").read_bytes() == blob


class TestHeadMoved:
    """HEAD advancing mid-phase is not the phase's write.

    The shared default-branch worktree is fast-forwarded by another process
    while a comments pass runs. Reverting every path whose bytes differ from
    the snapshot would put the old checkout back over the new one.
    """

    def _restore(self, wt, before, tmp_path, trail=None):
        after = fix.containment.take(wt)
        return fix.containment.restore(
            wt, before, after, artifacts=tmp_path / "art", phase="extra-worktree",
            trail=trail,
        ), tmp_path / "art"

    def test_a_fast_forward_leaves_the_new_checkout_alone(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "v1\n", "old.py": "old\n", "keep.py": "k\n"})
        before = fix.containment.take(wt)
        _advance(wt, {"a.py": "v2\n", "new.py": "new\n"}, delete=["old.py"])

        result, art = self._restore(wt, before, tmp_path)

        assert result.paths == ()
        assert result.saved_to is None
        assert (wt / "a.py").read_text() == "v2\n"
        assert (wt / "new.py").read_text() == "new\n"
        assert not (wt / "old.py").exists()
        assert git_out(wt, "status", "--porcelain") == ""
        assert not (art / "containment").exists()

    def test_an_agent_write_after_the_move_restores_the_new_head_content(
        self, tmp_path,
    ):
        wt = _repo(tmp_path, {"a.py": "v1\n"})
        before = fix.containment.take(wt)
        _advance(wt, {"a.py": "v2\n"})
        (wt / "a.py").write_text(CLOBBER)
        (wt / "stray.py").write_text("stray\n")

        result, _art = self._restore(wt, before, tmp_path)

        assert result.paths == ("a.py", "stray.py")
        assert (wt / "a.py").read_text() == "v2\n"
        assert not (wt / "stray.py").exists()
        assert (result.saved_to / "a.py").read_text() == CLOBBER
        assert (result.saved_to / "stray.py").read_text() == "stray\n"
        assert git_out(wt, "status", "--porcelain") == ""

    def test_a_file_dirty_before_the_pass_survives_a_move_elsewhere(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "v1\n", "b.py": "b1\n"})
        (wt / "b.py").write_text("dirty\n")
        before = fix.containment.take(wt)
        _advance(wt, {"a.py": "v2\n"}, paths=["a.py"])

        result, _art = self._restore(wt, before, tmp_path)

        assert result.paths == ()
        assert (wt / "b.py").read_text() == "dirty\n"
        assert (wt / "a.py").read_text() == "v2\n"

    def test_a_dirty_file_the_agent_rewrites_after_a_move_goes_back_to_dirty(
        self, tmp_path,
    ):
        wt = _repo(tmp_path, {"a.py": "v1\n", "b.py": "b1\n"})
        (wt / "b.py").write_text("dirty\n")
        before = fix.containment.take(wt)
        _advance(wt, {"a.py": "v2\n"}, paths=["a.py"])
        (wt / "b.py").write_text(CLOBBER)

        result, _art = self._restore(wt, before, tmp_path)

        assert result.paths == ("b.py",)
        assert (wt / "b.py").read_text() == "dirty\n"
        assert (wt / "a.py").read_text() == "v2\n"

    def test_an_agent_deleting_a_pre_pass_untracked_file_is_reverted_after_a_move(
        self, tmp_path,
    ):
        wt = _repo(tmp_path, {"a.py": "v1\n"})
        (wt / "u.txt").write_text("mine\n")
        before = fix.containment.take(wt)
        _advance(wt, {"a.py": "v2\n"}, paths=["a.py"])
        (wt / "u.txt").unlink()

        result, _art = self._restore(wt, before, tmp_path)

        assert result.paths == ("u.txt",)
        assert (wt / "u.txt").read_text() == "mine\n"

    def test_an_agent_checkout_of_a_pre_pass_dirty_file_is_reverted_after_a_move(
        self, tmp_path,
    ):
        wt = _repo(tmp_path, {"a.py": "v1\n", "b.py": "b1\n"})
        (wt / "b.py").write_text("dirty\n")
        before = fix.containment.take(wt)
        _advance(wt, {"a.py": "v2\n"}, paths=["a.py"])
        git_out(wt, "checkout", "--", "b.py")

        result, _art = self._restore(wt, before, tmp_path)

        assert result.paths == ("b.py",)
        assert (wt / "b.py").read_text() == "dirty\n"

    def test_an_agent_undoing_the_move_on_a_path_is_reverted(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "v1\n"})
        before = fix.containment.take(wt)
        _advance(wt, {"a.py": "v2\n", "new.py": "new\n"})
        (wt / "a.py").write_text("v1\n")
        (wt / "new.py").unlink()

        result, _art = self._restore(wt, before, tmp_path)

        assert result.paths == ("a.py", "new.py")
        assert (wt / "a.py").read_text() == "v2\n"
        assert (wt / "new.py").read_text() == "new\n"

    def test_an_unreadable_moved_head_reverts_nothing(self, tmp_path, capsys):
        wt = _repo(tmp_path, {"a.py": "v1\n"})
        before = fix.containment.take(wt)
        (wt / "a.py").write_text(CLOBBER)
        after = dataclasses.replace(fix.containment.take(wt), head="0" * 40)
        trail = Mock()

        result = fix.containment.restore(
            wt, before, after, artifacts=tmp_path / "art", phase="extra-worktree",
            trail=trail,
        )

        assert result.paths == ()
        assert (wt / "a.py").read_text() == CLOBBER
        assert "leaving it as-is" in capsys.readouterr().err
        assert trail.warn.call_args.args[0] == "fix_containment_unread"

    def test_a_reset_to_an_older_head_leaves_the_new_checkout_alone(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "v1\n", "keep.py": "k\n"})
        _advance(wt, {"a.py": "v2\n", "new.py": "new\n"})
        before = fix.containment.take(wt)
        git_out(wt, "reset", "-q", "--hard", "HEAD~1")

        result, art = self._restore(wt, before, tmp_path)

        assert result.paths == ()
        assert (wt / "a.py").read_text() == "v1\n"
        assert not (wt / "new.py").exists()
        assert git_out(wt, "status", "--porcelain") == ""
        assert not (art / "containment").exists()

    def test_a_reset_keeps_a_file_that_was_already_dirty(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "v1\n", "keep.py": "k\n"})
        _advance(wt, {"a.py": "v2\n"})
        (wt / "keep.py").write_text("dirty\n")
        before = fix.containment.take(wt)
        git_out(wt, "reset", "-q", "--keep", "HEAD~1")

        result, _art = self._restore(wt, before, tmp_path)

        assert result.paths == ()
        assert (wt / "a.py").read_text() == "v1\n"
        assert (wt / "keep.py").read_text() == "dirty\n"

    def test_the_trail_records_both_heads_of_a_revert_after_a_move(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "v1\n"})
        before = fix.containment.take(wt)
        _advance(wt, {"a.py": "v2\n"})
        (wt / "a.py").write_text(CLOBBER)
        trail = Mock()

        self._restore(wt, before, tmp_path, trail=trail)

        old = git_out(wt, "rev-parse", "HEAD~1").strip()
        new = git_out(wt, "rev-parse", "HEAD").strip()
        assert trail.warn.call_args.args[0] == "fix_containment_reverted"
        data = trail.warn.call_args.kwargs["data"]
        assert data["head_before"] == old
        assert data["head_after"] == new

    def test_an_unreadable_head_after_the_pass_reverts_nothing(self, tmp_path, capsys):
        wt = _repo(tmp_path, {"a.py": "v1\n"})
        before = fix.containment.take(wt)
        (wt / "a.py").write_text(CLOBBER)
        real = fix.containment.git.client.run

        def run(*args, **kwargs):
            if args[:1] == ("rev-parse",):
                return CmdResult(returncode=128, stderr="fatal: transient")
            return real(*args, **kwargs)

        trail = Mock()
        with patch.object(fix.containment.git.client, "run", run):
            after = fix.containment.take(wt)
        result = fix.containment.restore(
            wt, before, after, artifacts=tmp_path / "art", phase="extra-worktree",
            trail=trail,
        )

        assert result.paths == ()
        assert (wt / "a.py").read_text() == CLOBBER
        assert trail.warn.call_args.args[0] == "fix_containment_unread"

    # passes-at-base: the unmoved path is the existing one this must not slow
    def test_an_unmoved_head_never_reads_a_head_tree(self, tmp_path):
        wt = _repo(tmp_path, {"a.py": "v1\n"})
        before = fix.containment.take(wt)
        (wt / "a.py").write_text(CLOBBER)
        after = fix.containment.take(wt)
        with patch.object(
            fix.containment, "read_tree", side_effect=AssertionError("read"),
        ):
            result = fix.containment.restore(
                wt, before, after, artifacts=tmp_path / "art", phase="verify",
                trail=None,
            )
        assert result.paths == ("a.py",)
        assert (wt / "a.py").read_text() == "v1\n"


class TestVerifyOverwrite:
    """The incident: verify overwrote a tracked PR file with a two-line fixture."""

    @patch("git.push.push", return_value=_PUSHED)
    def test_the_tree_keeps_the_original_and_the_commit_does_not_carry_it(
        self, _push, git_wt, tmp_path, capsys,
    ):
        services = git_wt / SERVICES
        services.parent.mkdir(parents=True)
        services.write_text(ORIGINAL)
        git_out(git_wt, "add", "-A")
        git_out(git_wt, "commit", "-qm", "inventory")
        rec = record(finding("M1", "Missing helper", path="helper.py", checkbox=True))
        job = _make_job(
            git_wt, tmp_path, rec=rec, files=["helper.py", SERVICES],
        )

        def agent_run():
            (git_wt / "helper.py").write_text("def helper(): pass\n")

        def verify(*_a, **_k):
            services.write_text(CLOBBER)
            return {}

        with patch.object(fix.verify, "run", side_effect=verify):
            with patch.object(
                agent.invoke, "run_fix",
                side_effect=_review_answer(job, {"M1": "fixed"}, work=agent_run),
            ):
                review.fix.run_fix_pass(job)

        assert services.read_text() == ORIGINAL
        assert SERVICES not in _committed_paths(git_wt)
        assert "helper.py" in _committed_paths(git_wt)
        err = capsys.readouterr().err
        assert SERVICES in err
        saved = Path(job.artifact_dir) / "containment" / "verify" / SERVICES
        assert saved.read_text() == CLOBBER


class TestSuiteAndDirty:
    @patch("git.push.push", return_value=_PUSHED)
    def test_a_suite_write_to_an_in_scope_file_is_reverted(self, _push, tmp_path):
        wt = _repo(tmp_path, {"a.py": "orig\n"})
        clobber = _script(tmp_path, f"printf '%s\\n' suite > {wt / 'a.py'}")
        adapter = StubAdapter(wt)
        adapter.config = WorkbenchConfig(
            fix=FixConfig(verify_command=clobber, verify_timeout=30))

        def run_fix(_phase, _prompt, **_k):
            (wt / "a.py").write_text("fixed\n")
            return _answer(adapter)(_phase, _prompt, **_k)

        with patch.object(agent.invoke, "run_fix", side_effect=run_fix):
            fix.engine.run(adapter)

        assert (wt / "a.py").read_text() == "fixed\n"

    def test_verify_rewrite_of_an_already_dirty_file_restores_pre_verify(
        self, tmp_path,
    ):
        wt = _repo(tmp_path, {"a.py": "orig\n"})
        (wt / "a.py").write_text("dirty\n")
        adapter = StubAdapter(wt)

        def verify(*_a, **_k):
            (wt / "a.py").write_text(CLOBBER)
            return {}

        with patch.object(agent.invoke, "run_fix", side_effect=_answer(adapter)):
            fix.engine.run(adapter, verify=verify)

        assert (wt / "a.py").read_text() == "dirty\n"

    def test_a_verify_write_to_a_tracked_ignored_file_is_reverted(self, tmp_path):
        wt = _tracked_ignored_repo(tmp_path)
        adapter = StubAdapter(wt)

        def verify(*_a, **_k):
            (wt / "build" / "tracked.txt").write_text("CLOBBER\n")
            return {}

        with patch.object(agent.invoke, "run_fix", side_effect=_answer(adapter)):
            fix.engine.run(adapter, verify=verify)

        assert (wt / "build" / "tracked.txt").read_text() == "v1\n"
        saved = adapter.artifacts / "containment" / "verify" / "build" / "tracked.txt"
        assert saved.read_text() == "CLOBBER\n"

    @patch("git.push.push", return_value=_PUSHED)
    def test_the_fix_agents_edit_to_an_anchor_survives_verify(self, _push, tmp_path):
        wt = _repo(tmp_path, {"a.py": "orig\n"})
        adapter = StubAdapter(wt)

        def run_fix(_phase, _prompt, **_k):
            (wt / "a.py").write_text("fixed\n")
            return _answer(adapter)(_phase, _prompt, **_k)

        def verify(*_a, **_k):
            (wt / "a.py").write_text(CLOBBER)
            return {}

        with patch.object(agent.invoke, "run_fix", side_effect=run_fix):
            fix.engine.run(adapter, verify=verify)

        assert (wt / "a.py").read_text() == "fixed\n"
