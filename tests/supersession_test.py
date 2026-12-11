"""Tests for supersession: is this branch's reason to exist already gone?

The branch is fixing code `main` has already deleted. Each
signal is driven on its own, because the value of the preflight is that any one
of them can fire — a branch can be superseded without having been rebased, and
a rebase is not on its own a reason to withhold anything.
"""

import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import core.proc
import gh.client
import git.client
import pr.state
import pr.supersession
from pr.domains import SupersessionDomain, SupersessionKind, SupersessionSignal
import git.topology
from conftest import git_in, init_worktree

_CLEAN_LOG = "1700000000 1700000000\n"
_SKEWED_LOG = "1700000000 1700864000\n"
_READDS_DIFF = "+++ b/ai/lib/foo.py\n+def dropped_helper(x):\n     pass\n"
_HEAD_SHA = "a" * 40
_BASE_SHA = "b" * 40


def _completed(returncode, stdout=""):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr="")


def _subcommand(cmd) -> str:
    """The git subcommand, past any `-c key=value` the client prefixes it with.

    Mirrors how `git.client._argv` builds argv — a second way of prefixing the
    subcommand there needs this to learn about it.
    """
    rest = cmd[1:]
    while rest[:1] == ["-c"]:
        rest = rest[2:]
    return rest[0] if rest else ""


def _git_stub(*, log_out=_CLEAN_LOG, diff="", grep_rc=0, grep_out="",
              grep_results=None, pickaxe="", blob_out=None, diff_rc=0,
              pickaxe_rc=0, path_log_rc=0, gh_out="", gh_rc=0, gh_exc=None,
              calls=None):
    """A `subprocess.run` stand-in answering every call the preflight makes.

    Dispatch is on the git subcommand rather than on call order, so a test that
    only cares about the pickaxe does not have to know how many `rev-parse`
    calls precede it. `cat-file` defaults to missing (the file is gone from
    the base) so the historical tests still reach grep via path history.
    """
    def run(cmd, **kwargs):
        if calls is not None:
            calls.append(cmd)
        if cmd[0] == "gh":
            if gh_exc is not None:
                raise gh_exc
            return _completed(gh_rc, stdout=gh_out)
        sub = _subcommand(cmd)
        if sub == "rev-parse":
            ref = cmd[cmd.index("rev-parse") + 1]
            return _completed(0, stdout=(_HEAD_SHA if ref == "HEAD"
                                         else _BASE_SHA) + "\n")
        if "--reverse" in cmd:
            return _completed(0, stdout=log_out)
        if sub == "diff":
            return _completed(diff_rc, stdout=diff)
        if sub == "cat-file":
            if blob_out is None:
                return _completed(1)
            return _completed(0, stdout=blob_out)
        if sub == "grep":
            if grep_results:
                rc, out = grep_results.pop(0)
                return _completed(rc, stdout=out)
            return _completed(grep_rc, stdout=grep_out)
        if sub == "log" and any(a.startswith("-S") for a in cmd):
            return _completed(pickaxe_rc, stdout=pickaxe)
        if sub == "log":
            return _completed(path_log_rc, stdout=pickaxe)
        return _completed(0, stdout=pickaxe)
    return run


def _detect(**kwargs):
    """`detect` against a stubbed git, with the default branch already known."""
    with patch("core.proc.subprocess.run",
                      side_effect=_git_stub(**kwargs)):
        return pr.supersession.detect(Path("/fake"), "owner/repo", base="origin/main")


def _signals(**kwargs):
    return _detect(**kwargs).signals


# ── Detection ───────────────────────────────────────────────────────────────


class TestDetect:
    def test_a_healthy_branch_raises_nothing(self):
        assert _signals() == []

    def test_rebase_skew_is_reported(self):
        signals = _signals(log_out=_SKEWED_LOG)
        assert [s.kind for s in signals] == [SupersessionKind.REBASE_SKEW]
        assert "10 day(s)" in signals[0].detail

    def test_rebase_skew_alone_does_not_hold(self):
        """Every long-lived branch has one. Holding on it would fire on health."""
        assert _signals(log_out=_SKEWED_LOG)[0].holds is False

    def test_a_same_week_rebase_is_not_skew(self):
        assert _signals(log_out="1700000000 1700100000\n") == []

    def test_unreadable_dates_are_not_a_finding(self):
        """A hint that cannot be computed is not evidence of anything."""
        assert _signals(log_out="not a timestamp\n") == []

    def test_a_readded_symbol_is_reported(self):
        signals = _signals(diff=_READDS_DIFF, grep_rc=1, pickaxe="abc1234\n")
        assert [s.kind for s in signals] == [
            SupersessionKind.READDS_REMOVED_SYMBOL,
        ]
        assert "dropped_helper" in signals[0].detail
        assert "abc1234" in signals[0].detail

    def test_a_readded_symbol_holds(self):
        signals = _signals(diff=_READDS_DIFF, grep_rc=1, pickaxe="abc1234\n")
        assert signals[0].holds is True

    def test_a_symbol_the_base_still_has_is_not_readded(self):
        assert _signals(diff=_READDS_DIFF, grep_rc=0) == []

    def test_a_symbol_the_base_never_had_is_just_new(self):
        """Absent from the base with no history of it is what new code looks like."""
        assert _signals(diff=_READDS_DIFF, grep_rc=1, pickaxe="") == []

    def test_the_superseding_pr_is_surfaced(self):
        signals = _signals(
            diff=_READDS_DIFF, grep_rc=1, pickaxe="abc1234\n",
            gh_out="#42 refactor: drop dropped_helper\n",
        )
        assert [s.kind for s in signals] == [
            SupersessionKind.READDS_REMOVED_SYMBOL,
            SupersessionKind.SUPERSEDING_PR,
        ]
        assert "#42 refactor: drop dropped_helper" in signals[1].detail

    @pytest.mark.parametrize(
        "gh_kwargs",
        [
            pytest.param({"gh_rc": 1}, id="failed"),
            pytest.param(
                {"gh_exc": subprocess.TimeoutExpired(["gh"], 1)}, id="stalled",
            ),
        ],
    )
    # passes-at-base: it passed while really sleeping; only the waiting went
    def test_a_failed_or_stalled_search_still_leaves_the_local_signal(
        self, gh_kwargs, monkeypatch,
    ):
        """No network, or a network that never answers, is a reason to say less —
        not a reason to say nothing."""
        # A TimeoutExpired earns gh.client's transient ladder, which serves a
        # real 2s + 4s before giving up. This asserts on the signals that
        # survive a failed search, never on the waiting, so the ladder is
        # collected rather than served — the same seam gh_client_test's
        # `no_sleep` fixture uses, and for the same reason.
        monkeypatch.setattr(gh.client, "sleep", lambda _: None)
        signals = _signals(
            diff=_READDS_DIFF, grep_rc=1, pickaxe="abc1234\n", **gh_kwargs,
        )
        assert [s.kind for s in signals] == [
            SupersessionKind.READDS_REMOVED_SYMBOL,
        ]

    def test_nothing_is_searched_for_when_nothing_was_readded(self):
        """This is a preflight — the network call is earned, not routine."""
        calls = []
        _detect(diff=_READDS_DIFF, grep_rc=0, calls=calls)
        assert [c for c in calls if c[0] == "gh"] == []

    def test_the_symbol_scan_is_capped(self):
        diff = "+++ b/ai/lib/foo.py\n" + "".join(
            f"+def helper_{n}(x):\n" for n in range(25)
        )
        signals = _signals(diff=diff, grep_rc=1, pickaxe="abc1234\n")
        readded = [s for s in signals
                   if s.kind == SupersessionKind.READDS_REMOVED_SYMBOL]
        assert len(readded) == pr.supersession._PREFLIGHT_SYMBOL_LIMIT

    def test_the_search_is_capped_harder(self):
        diff = "+++ b/ai/lib/foo.py\n" + "".join(
            f"+def helper_{n}(x):\n" for n in range(25)
        )
        calls = []
        _detect(diff=diff, grep_rc=1, pickaxe="abc1234\n",
                gh_out="#42 t\n", calls=calls)
        assert (len([c for c in calls if c[0] == "gh"])
                == pr.supersession._PREFLIGHT_SEARCH_LIMIT)

    def test_the_findings_reach_the_trail(self):
        trail = MagicMock()
        with patch("core.proc.subprocess.run",
                          side_effect=_git_stub(log_out=_SKEWED_LOG)):
            pr.supersession.detect(Path("/fake"), "owner/repo",
                                base="origin/main", trail=trail)
        assert trail.info.call_args.kwargs["data"]["signals"] == [
            SupersessionKind.REBASE_SKEW,
        ]

    def test_the_base_is_resolved_when_the_caller_does_not_know_it(self):
        """The one caller that has already paid for it passes it; the rest don't."""
        with patch.object(git.topology, "default_branch",
                          return_value="trunk") as resolve, \
             patch("core.proc.subprocess.run",
                          side_effect=_git_stub()):
            pr.supersession.detect(Path("/fake"), "owner/repo")
        assert resolve.called

    def test_the_verdict_carries_the_shas_it_was_computed_against(self):
        verdict = _detect()
        assert (verdict.head_sha, verdict.base_sha) == (_HEAD_SHA, _BASE_SHA)

    def test_an_unresolvable_ref_leaves_the_sha_empty(self):
        """Empty is what keeps a verdict computed against nothing from being reused."""
        with patch("core.proc.subprocess.run",
                          return_value=_completed(1)):
            verdict = pr.supersession.detect(Path("/fake"), "owner/repo",
                                          base="origin/main")
        assert (verdict.head_sha, verdict.base_sha) == ("", "")


# ── Verdict ─────────────────────────────────────────────────────────────────


class TestVerdict:
    def test_nothing_found_is_not_superseded(self):
        assert pr.supersession.Verdict().superseded is False

    def test_context_alone_is_not_superseded(self):
        verdict = pr.supersession.Verdict([SupersessionSignal(
            SupersessionKind.REBASE_SKEW, "d", holds=False,
        )])
        assert verdict.superseded is False
        assert verdict.holding == []

    def test_evidence_is_superseded(self):
        holds = SupersessionSignal(SupersessionKind.READDS_REMOVED_SYMBOL, "d")
        verdict = pr.supersession.Verdict([
            SupersessionSignal(SupersessionKind.REBASE_SKEW, "d", holds=False),
            holds,
        ])
        assert verdict.superseded is True
        assert verdict.holding == [holds]


# ── The cache ───────────────────────────────────────────────────────────────


def _state_with(tmp_path, domain: SupersessionDomain) -> Path:
    state = pr.state.new_state("owner/repo", "feat/x", 1, _HEAD_SHA, "/wt")
    pr.state.apply(state, domain)
    pr.state.save_state(tmp_path, state)
    return tmp_path


def _detect_cached(target_dir, **kwargs):
    calls = kwargs.pop("calls", [])
    with patch("core.proc.subprocess.run",
                      side_effect=_git_stub(calls=calls, **kwargs)):
        return pr.supersession.detect_cached(
            Path("/fake"), "owner/repo", target_dir, base="origin/main",
        )


class TestDetectCached:
    _CACHED = SupersessionSignal(
        SupersessionKind.SUPERSEDING_PR, "#42 from the state file",
    )

    def _stored(self, tmp_path, **overrides):
        fields = dict(head_sha=_HEAD_SHA, base_sha=_BASE_SHA,
                      signals=[self._CACHED])
        fields.update(overrides)
        return _state_with(tmp_path, SupersessionDomain(**fields))

    def test_a_matching_verdict_is_reused(self, tmp_path):
        verdict = _detect_cached(self._stored(tmp_path))
        assert verdict.signals == [self._CACHED]

    def test_a_matching_verdict_costs_no_search(self, tmp_path):
        """The network call is the whole reason this cache exists."""
        calls = []
        _detect_cached(self._stored(tmp_path), calls=calls,
                       diff=_READDS_DIFF, grep_rc=1, pickaxe="abc1234\n",
                       gh_out="#7 t\n")
        assert [c for c in calls if c[0] == "gh"] == []

    def test_a_moved_head_recomputes(self, tmp_path):
        verdict = _detect_cached(self._stored(tmp_path, head_sha="c" * 40))
        assert verdict.signals == []

    def test_a_moved_base_recomputes(self, tmp_path):
        """A branch re-adds nothing until the hour `main` deletes something."""
        verdict = _detect_cached(
            self._stored(tmp_path, base_sha="c" * 40),
            diff=_READDS_DIFF, grep_rc=1, pickaxe="abc1234\n",
        )
        assert [s.kind for s in verdict.signals] == [
            SupersessionKind.READDS_REMOVED_SYMBOL,
        ]

    def test_a_verdict_keyed_on_nothing_is_never_reused(self, tmp_path):
        """Empty SHAs are what an unresolvable ref stored — not a cache key."""
        with patch("core.proc.subprocess.run",
                          return_value=_completed(1)):
            verdict = pr.supersession.detect_cached(
                Path("/fake"), "owner/repo",
                self._stored(tmp_path, head_sha="", base_sha=""),
                base="origin/main",
            )
        assert verdict.signals == []

    def test_a_fresh_verdict_is_written_back(self, tmp_path):
        _state_with(tmp_path, SupersessionDomain())
        _detect_cached(tmp_path, diff=_READDS_DIFF, grep_rc=1,
                       pickaxe="abc1234\n")
        stored = pr.state.load_state(tmp_path).supersession
        assert stored.matches(_HEAD_SHA, _BASE_SHA)
        assert [s.kind for s in stored.signals] == [
            SupersessionKind.READDS_REMOVED_SYMBOL,
        ]

    def test_no_state_file_yet_computes_and_stores_nothing(self, tmp_path):
        """The command that owns the state writes it moments later anyway."""
        verdict = _detect_cached(tmp_path, log_out=_SKEWED_LOG)
        assert [s.kind for s in verdict.signals] == [
            SupersessionKind.REBASE_SKEW,
        ]
        assert pr.state.load_state(tmp_path) is None

    def test_no_target_dir_at_all_still_answers(self, tmp_path):
        """`pr comments` outside a resolved target is still owed a verdict."""
        verdict = _detect_cached(None, log_out=_SKEWED_LOG)
        assert [s.kind for s in verdict.signals] == [
            SupersessionKind.REBASE_SKEW,
        ]

    def test_the_reuse_is_recorded_on_the_trail(self, tmp_path):
        trail = MagicMock()
        with patch("core.proc.subprocess.run",
                          side_effect=_git_stub()):
            pr.supersession.detect_cached(
                Path("/fake"), "owner/repo", self._stored(tmp_path),
                base="origin/main", trail=trail,
            )
        assert trail.info.call_args.kwargs["data"]["head_sha"] == _HEAD_SHA


# ── Reporting ───────────────────────────────────────────────────────────────


class TestReport:
    def test_nothing_found_says_nothing(self, capsys):
        pr.supersession.report(pr.supersession.Verdict())
        assert capsys.readouterr().err == ""

    def test_the_output_names_the_signal_that_fired(self, capsys):
        pr.supersession.report(pr.supersession.Verdict([
            SupersessionSignal(SupersessionKind.REBASE_SKEW,
                               "replayed onto a moved base", holds=False),
            SupersessionSignal(SupersessionKind.READDS_REMOVED_SYMBOL,
                               "`foo` is gone from origin/main"),
        ]))
        err = capsys.readouterr().err
        assert "[rebase_skew] replayed onto a moved base" in err
        assert "[readds_removed_symbol] `foo` is gone from origin/main" in err

    def test_context_alone_is_still_printed(self, capsys):
        """It does not hold anything, but it is why the branch looks the way it does."""
        pr.supersession.report(pr.supersession.Verdict([SupersessionSignal(
            SupersessionKind.REBASE_SKEW, "replayed", holds=False,
        )]))
        assert "[rebase_skew] replayed" in capsys.readouterr().err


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
