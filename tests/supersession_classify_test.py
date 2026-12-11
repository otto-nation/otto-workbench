"""Classification, short-circuit, and real-repo tests for supersession.

Split from supersession_test.py so the detection/cache suite stays under the
test-layout line cap.
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import core.proc
import git.client
import pr.state
import pr.supersession
from pr.domains import SupersessionDomain, SupersessionKind
from conftest import git_in, init_worktree

from supersession_support import (
    _READDS_DIFF,
    _detect,
    _detect_cached,
    _git_stub,
    _grep_cmds,
    _signals,
    _state_with,
    _subcommand,
)

# ── Exit-code classification & incomplete verdicts ──────────────────────────


_SIGNATURE_DIFF = (
    "diff --git a/ai/lib/foo.py b/ai/lib/foo.py\n"
    "--- a/ai/lib/foo.py\n"
    "+++ b/ai/lib/foo.py\n"
    "-def dropped_helper(x):\n"
    "+def dropped_helper(x, y=1):\n"
)

_DELETED_THEN_ADDED_DIFF = (
    "diff --git a/old.py b/old.py\n"
    "deleted file mode 100644\n"
    "--- a/old.py\n"
    "+++ /dev/null\n"
    "-def gone_helper(x):\n"
    "diff --git a/ai/lib/foo.py b/ai/lib/foo.py\n"
    "--- a/ai/lib/foo.py\n"
    "+++ b/ai/lib/foo.py\n"
    "+def dropped_helper(x):\n"
)


def _grep_cmds(calls):
    return [c for c in calls if _subcommand(c) == "grep"]


class TestGrepExitCodes:
    @pytest.mark.parametrize("grep_rc", [
        core.proc.TIMEOUT_RETURNCODE,
        128,
        -9,
    ])
    def test_a_grep_timeout_or_error_is_not_a_readd(self, grep_rc):
        verdict = _detect(
            diff=_READDS_DIFF, grep_rc=grep_rc, pickaxe="abc1234\n",
        )
        assert [s.kind for s in verdict.signals] == []
        assert verdict.complete is False

    def test_a_grep_timeout_is_warned(self, capsys):
        trail = MagicMock()
        with patch("core.proc.subprocess.run",
                   side_effect=_git_stub(
                       diff=_READDS_DIFF, grep_rc=core.proc.TIMEOUT_RETURNCODE,
                       pickaxe="abc1234\n",
                   )):
            pr.supersession.detect(
                Path("/fake"), "owner/repo", base="origin/main", trail=trail,
            )
        trail.warn.assert_called()
        assert trail.warn.call_args.args[0] == "supersession_incomplete"
        assert "git grep" in capsys.readouterr().err

    def test_an_incomplete_verdict_is_not_cached(self, tmp_path):
        _state_with(tmp_path, SupersessionDomain())
        verdict = _detect_cached(
            tmp_path, diff=_READDS_DIFF,
            grep_rc=core.proc.TIMEOUT_RETURNCODE, pickaxe="abc1234\n",
        )
        assert verdict.complete is False
        stored = pr.state.load_state(tmp_path).supersession
        assert stored.signals == []
        assert stored.head_sha == ""

    def test_a_failed_diff_is_incomplete_not_empty(self):
        verdict = _detect(diff_rc=128, diff=_READDS_DIFF, grep_rc=1,
                          pickaxe="abc1234\n")
        assert verdict.complete is False
        assert [s.kind for s in verdict.signals] == []

    def test_a_failed_pickaxe_is_incomplete(self):
        verdict = _detect(
            diff=_READDS_DIFF, pickaxe_rc=128, grep_rc=1, pickaxe="abc1234\n",
        )
        assert verdict.complete is False
        assert [s.kind for s in verdict.signals] == []

    def test_a_failed_path_log_is_incomplete(self):
        verdict = _detect(
            diff=_READDS_DIFF, path_log_rc=128, grep_rc=1, pickaxe="abc1234\n",
        )
        assert verdict.complete is False
        assert [s.kind for s in verdict.signals] == []


class TestSignatureEdits:
    def test_a_signature_edit_is_not_an_added_symbol(self):
        calls = []
        signals = _signals(
            diff=_SIGNATURE_DIFF, grep_rc=1, pickaxe="abc1234\n", calls=calls,
        )
        assert signals == []
        assert _grep_cmds(calls) == []

    def test_signature_edits_do_not_starve_the_preflight_cap(self):
        edited = "".join(
            f"diff --git a/ai/lib/f{n}.py b/ai/lib/f{n}.py\n"
            f"+++ b/ai/lib/f{n}.py\n"
            f"-def helper_{n}(x):\n"
            f"+def helper_{n}(x, y=1):\n"
            for n in range(10)
        )
        readded = (
            "diff --git a/ai/lib/foo.py b/ai/lib/foo.py\n"
            "+++ b/ai/lib/foo.py\n"
            "+def dropped_helper(x):\n"
        )
        signals = _signals(
            diff=edited + readded, grep_rc=1, pickaxe="abc1234\n",
        )
        readded_signals = [
            s for s in signals
            if s.kind == SupersessionKind.READDS_REMOVED_SYMBOL
        ]
        assert len(readded_signals) == 1
        assert "dropped_helper" in readded_signals[0].detail

    def test_a_deleted_file_does_not_leak_its_path_into_the_next_hunk(self):
        calls = []
        signals = _signals(
            diff=_DELETED_THEN_ADDED_DIFF, grep_rc=1, pickaxe="abc1234\n",
            calls=calls,
        )
        readded = [
            s for s in signals
            if s.kind == SupersessionKind.READDS_REMOVED_SYMBOL
        ]
        assert len(readded) == 1
        assert "ai/lib/foo.py" in readded[0].detail
        assert "old.py" not in readded[0].detail

    def test_an_added_plus_plus_line_does_not_rewrite_the_path(self):
        """A content line `++ x` is rendered `+++ x` after the hunk header."""
        diff = (
            "diff --git a/ai/lib/foo.py b/ai/lib/foo.py\n"
            "--- a/ai/lib/foo.py\n"
            "+++ b/ai/lib/foo.py\n"
            "@@ -0,0 +1,2 @@\n"
            "+++ not_a_path\n"
            "+def dropped_helper(x):\n"
        )
        signals = _signals(diff=diff, grep_rc=1, pickaxe="abc1234\n")
        readded = [
            s for s in signals
            if s.kind == SupersessionKind.READDS_REMOVED_SYMBOL
        ]
        assert len(readded) == 1
        assert "dropped_helper" in readded[0].detail
        assert "ai/lib/foo.py" in readded[0].detail


class TestPathFirstShortCircuit:
    def test_a_symbol_still_in_the_base_blob_skips_grep(self):
        calls = []
        signals = _signals(
            diff=_READDS_DIFF, blob_out="def dropped_helper(x):\n",
            grep_rc=1, pickaxe="abc1234\n", calls=calls,
        )
        assert signals == []
        assert _grep_cmds(calls) == []
        assert not any(
            _subcommand(c) == "log" and any(a.startswith("-S") for a in c)
            for c in calls
        )

    def test_a_brand_new_file_skips_grep(self):
        calls = []
        signals = _signals(
            diff=_READDS_DIFF, grep_rc=1, pickaxe="", calls=calls,
        )
        assert signals == []
        assert _grep_cmds(calls) == []

    def test_a_brand_new_symbol_in_an_existing_file_skips_grep(self):
        calls = []
        signals = _signals(
            diff=_READDS_DIFF, blob_out="def other_helper(x):\n",
            grep_rc=1, pickaxe="", calls=calls,
        )
        assert signals == []
        assert _grep_cmds(calls) == []


class TestMultiSymbolGrep:
    def test_several_deleted_symbols_share_one_grep(self):
        diff = "+++ b/ai/lib/foo.py\n" + "".join(
            f"+def helper_{n}(x):\n" for n in range(3)
        )
        calls = []
        signals = _signals(
            diff=diff, grep_rc=1, pickaxe="abc1234\n", calls=calls,
        )
        readded = [
            s for s in signals
            if s.kind == SupersessionKind.READDS_REMOVED_SYMBOL
        ]
        assert len(readded) == 3
        assert len(_grep_cmds(calls)) == 1

    def test_symbols_still_present_elsewhere_are_not_readded(self):
        diff = "+++ b/ai/lib/foo.py\n" + "".join(
            f"+def helper_{n}(x):\n" for n in range(3)
        )
        calls = []
        signals = _signals(
            diff=diff, grep_rc=0, grep_out="helper_0\nhelper_1\nhelper_2\n",
            pickaxe="abc1234\n", calls=calls,
        )
        assert [s.kind for s in signals] == []
        assert len(_grep_cmds(calls)) == 1

    def test_single_unmatched_symbol_avoids_redundant_confirm_grep(self):
        diff = "+++ b/ai/lib/foo.py\n" + "".join(
            f"+def helper_{n}(x):\n" for n in range(3)
        )
        calls = []
        signals = _signals(
            diff=diff, grep_rc=0, grep_out="helper_0\nhelper_1\n",
            pickaxe="abc1234\n", calls=calls,
        )
        assert [s.kind for s in signals] == []
        assert len(_grep_cmds(calls)) == 2

    def test_partial_match_confirmed_absent_is_a_readd(self):
        diff = "+++ b/ai/lib/foo.py\n" + "".join(
            f"+def helper_{n}(x):\n" for n in range(3)
        )
        calls = []
        signals = _signals(
            diff=diff,
            grep_results=[(0, "helper_0\n"), (1, "")],
            pickaxe="abc1234\n", calls=calls,
        )
        readded = [
            s for s in signals
            if s.kind == SupersessionKind.READDS_REMOVED_SYMBOL
        ]
        details = " ".join(s.detail for s in readded)
        assert "helper_1" in details
        assert "helper_2" in details
        assert "helper_0" not in details
        assert len(_grep_cmds(calls)) == 2

    def test_a_failed_confirmation_grep_is_incomplete(self):
        diff = "+++ b/ai/lib/foo.py\n" + "".join(
            f"+def helper_{n}(x):\n" for n in range(3)
        )
        verdict = _detect(
            diff=diff,
            grep_results=[(0, "helper_0\n"), (128, "")],
            pickaxe="abc1234\n",
        )
        assert verdict.complete is False
        assert [s.kind for s in verdict.signals] == []


def _commit(repo: Path, rel: str, content: str, msg: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    git_in(repo, "add", "--", rel)
    git_in(repo, "-c", "user.email=t@example.com", "-c", "user.name=T",
           "commit", "-m", msg)


class TestRealRepo:
    def test_a_signature_edit_is_not_a_readd(self, tmp_path):
        repo = init_worktree(tmp_path)
        _commit(
            repo, "dev-tooling/tasks/tests/test_rebase_regenerate.py",
            "def _check_attr(path: str) -> str:\n    return path\n",
            "add helper",
        )
        git_in(repo, "checkout", "-b", "feat")
        _commit(
            repo, "dev-tooling/tasks/tests/test_rebase_regenerate.py",
            "def _check_attr(path: str, attr: str = \"regenerate\") -> str:\n"
            "    return path\n",
            "widen helper",
        )
        greps = []
        real_run = git.client.run

        def spy(*args, **kwargs):
            if args and args[0] == "grep":
                greps.append(args)
            return real_run(*args, **kwargs)

        with patch.object(git.client, "run", side_effect=spy):
            verdict = pr.supersession.detect(repo, "owner/repo", base="main")
        assert [s.kind for s in verdict.signals] == []
        assert verdict.complete is True
        assert greps == []

    def test_a_deleted_then_readded_symbol_is_reported(self, tmp_path):
        repo = init_worktree(tmp_path)
        _commit(
            repo, "ai/lib/foo.py",
            "def dropped_helper(x):\n    return x\n",
            "add helper",
        )
        git_in(repo, "rm", "--", "ai/lib/foo.py")
        git_in(repo, "-c", "user.email=t@example.com", "-c", "user.name=T",
               "commit", "-m", "drop helper")
        git_in(repo, "checkout", "-b", "feat")
        _commit(
            repo, "ai/lib/foo.py",
            "def dropped_helper(x):\n    return x\n",
            "restore helper",
        )
        verdict = pr.supersession.detect(repo, "owner/repo", base="main")
        kinds = [s.kind for s in verdict.signals]
        assert SupersessionKind.READDS_REMOVED_SYMBOL in kinds
        assert verdict.complete is True

    def test_overlapping_substring_names_are_classified_exactly(self, tmp_path):
        repo = init_worktree(tmp_path)
        _commit(
            repo, "pkg/a.py",
            "def a_foo():\n    return 1\n\ndef foo_bar():\n    return 2\n",
            "add both",
        )
        git_in(repo, "rm", "--", "pkg/a.py")
        git_in(repo, "-c", "user.email=t@example.com", "-c", "user.name=T",
               "commit", "-m", "drop both")
        _commit(
            repo, "pkg/b.py",
            "def a_foo_bar():\n    return 3\n",
            "add overlapping",
        )
        git_in(repo, "checkout", "-b", "feat")
        _commit(
            repo, "pkg/a.py",
            "def a_foo():\n    return 1\n\ndef foo_bar():\n    return 2\n",
            "restore both",
        )
        verdict = pr.supersession.detect(repo, "owner/repo", base="main")
        details = " ".join(
            s.detail for s in verdict.signals
            if s.kind == SupersessionKind.READDS_REMOVED_SYMBOL
        )
        # a_foo_bar on main contains both as fixed-string substrings, so neither
        # name is absent from the tree. Fail open rather than invent a hold.
        assert "a_foo" not in details
        assert "foo_bar" not in details

    def test_grep_formatting_config_does_not_defeat_batch_grep(self, tmp_path):
        repo = init_worktree(tmp_path)
        _commit(
            repo, "pkg/a.py",
            "def moved_one():\n    return 1\n\ndef moved_two():\n    return 2\n",
            "add both",
        )
        git_in(repo, "rm", "--", "pkg/a.py")
        git_in(repo, "-c", "user.email=t@example.com", "-c", "user.name=T",
               "commit", "-m", "drop both")
        _commit(
            repo, "pkg/b.py",
            "def moved_one():\n    return 1\n\ndef moved_two():\n    return 2\n",
            "move both",
        )
        git_in(repo, "checkout", "-b", "feat")
        _commit(
            repo, "pkg/a.py",
            "def moved_one():\n    return 1\n\ndef moved_two():\n    return 2\n",
            "restore both",
        )
        git_in(repo, "config", "grep.lineNumber", "true")
        git_in(repo, "config", "grep.column", "true")
        git_in(repo, "config", "color.grep", "always")
        greps = []
        real_run = git.client.run

        def spy(*args, **kwargs):
            if args and args[0] == "grep":
                greps.append(args)
            return real_run(*args, **kwargs)

        with patch.object(git.client, "run", side_effect=spy):
            verdict = pr.supersession.detect(repo, "owner/repo", base="main")
        assert [s.kind for s in verdict.signals] == []
        assert verdict.complete is True
        assert len(greps) == 1
