"""Shared stubs for supersession tests."""

import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import pr.state
import pr.supersession
from pr.domains import SupersessionDomain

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


def _grep_cmds(calls):
    return [c for c in calls if _subcommand(c) == "grep"]
