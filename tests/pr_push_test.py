"""Tests for `pr push --expect`: HEAD pushed with a lease, PushDomain recorded, no rebase."""

import json
import sys
from pathlib import Path
from unittest import mock

from batch_git_support import advance, remote_and_clone, remote_tip
from conftest import assert_no_worktree_exit, commit_all, git_in, git_out

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import pytest  # noqa: E402

import cli.pr  # noqa: E402
import cli.pr_push  # noqa: E402
import core.publishing  # noqa: E402
import git.client  # noqa: E402
import git.push  # noqa: E402
import gh.owners  # noqa: E402
import pr.context  # noqa: E402
import pr.state  # noqa: E402
import rebase.commands  # noqa: E402
import rebase.inspect  # noqa: E402
import rebase.land  # noqa: E402


def _ctx(work):
    return pr.context.resolve_at(pr.context.ContextDepth.LOCAL, repo_dir=str(work))


def _commit(work) -> str:
    (work / "fix.txt").write_text("fix\n")
    commit_all(work, "fix: x")
    return git_out(work, "rev-parse", "HEAD").strip()


def _push(work, expect, **kw) -> int:
    with core.publishing.run(post=True):
        return rebase.commands.cmd_push_head(str(work), _ctx(work), expect=expect, **kw)


def test_head_fast_forwards_onto_the_tip_it_expected(tmp_path):
    pair = remote_and_clone(tmp_path)
    tip = remote_tip(pair.origin, "feat")
    head = _commit(pair.work)
    assert _push(pair.work, tip) == 0
    assert remote_tip(pair.origin, "feat") == head


def test_a_tip_somebody_moved_is_not_overwritten(tmp_path):
    pair = remote_and_clone(tmp_path)
    planned = remote_tip(pair.origin, "feat")
    theirs = advance(pair.seed, "feat", "theirs.txt")
    _commit(pair.work)
    assert _push(pair.work, planned) == 1
    assert remote_tip(pair.origin, "feat") == theirs


def test_expect_naming_local_head_fast_forwards(tmp_path):
    pair = remote_and_clone(tmp_path)
    head = _commit(pair.work)
    assert _push(pair.work, head) == 0
    assert remote_tip(pair.origin, "feat") == head


def test_an_abbreviated_expect_leases_on_the_full_remote_tip(tmp_path):
    pair = remote_and_clone(tmp_path)
    tip = remote_tip(pair.origin, "feat")
    _commit(pair.work)
    with mock.patch.object(
            rebase.land, "land_rebased", wraps=rebase.land.land_rebased) as landed:
        assert _push(pair.work, git.client.abbrev(tip)) == 0
    assert landed.call_args.kwargs["args"] == (
        f"--force-with-lease=refs/heads/feat:{tip}",
    )


def test_a_branch_missing_from_origin_gets_its_own_error(tmp_path, capsys):
    pair = remote_and_clone(tmp_path)
    planned = remote_tip(pair.origin, "feat")
    _commit(pair.work)
    missing = rebase.lease.PushPlan(
        rebase.lease.PushPlanKind.STALE, "", planned, "feat")
    with mock.patch.object(rebase.lease, "for_push", return_value=missing):
        assert _push(pair.work, planned) == 1
    err = capsys.readouterr().err
    assert "origin has no branch feat" in err
    assert "stale --expect" not in err


def test_a_moved_origin_is_refused_without_force_advice(tmp_path, capsys):
    pair = remote_and_clone(tmp_path)
    planned = remote_tip(pair.origin, "feat")
    theirs = advance(pair.seed, "feat", "theirs.txt")
    _commit(pair.work)
    assert _push(pair.work, planned) == 1
    err = capsys.readouterr().err
    assert "stale --expect" in err
    assert "--force" not in err
    assert remote_tip(pair.origin, "feat") == theirs


def test_a_race_after_planning_is_a_stale_lease(tmp_path, capsys):
    pair = remote_and_clone(tmp_path)
    planned = remote_tip(pair.origin, "feat")
    _commit(pair.work)
    advance(pair.seed, "feat", "theirs.txt")
    with mock.patch.object(git.push, "remote_head", return_value=planned):
        assert _push(pair.work, planned) == 1
    err = capsys.readouterr().err
    assert "stale lease" in err
    assert "--force" not in err


def test_a_landed_push_records_where_the_branch_stands_and_no_rebase(tmp_path):
    pair = remote_and_clone(tmp_path)
    tip = remote_tip(pair.origin, "feat")
    _commit(pair.work)
    assert _push(pair.work, tip) == 0
    state = pr.state.load_state(_ctx(pair.work).target_dir)
    assert (state.push.ahead, bool(state.push.updated_at)) == (0, True)
    assert (state.rebase.updated_at, state.rebase.force_pushed) == ("", False)


def test_a_refused_push_records_nothing(tmp_path):
    pair = remote_and_clone(tmp_path)
    planned = remote_tip(pair.origin, "feat")
    advance(pair.seed, "feat", "theirs.txt")
    _commit(pair.work)
    assert _push(pair.work, planned) == 1
    assert pr.state.load_state(_ctx(pair.work).target_dir) is None


def test_with_the_gate_shut_nothing_reaches_the_remote(tmp_path):
    pair = remote_and_clone(tmp_path)
    tip = remote_tip(pair.origin, "feat")
    _commit(pair.work)
    assert rebase.commands.cmd_push_head(str(pair.work), _ctx(pair.work), expect=tip) == 1
    assert remote_tip(pair.origin, "feat") == tip


def test_a_rebase_in_progress_is_refused_before_anything_is_pushed(tmp_path):
    pair = remote_and_clone(tmp_path)
    tip = remote_tip(pair.origin, "feat")
    _commit(pair.work)
    with mock.patch.object(rebase.inspect, "rebase_in_progress", return_value=True):
        assert _push(pair.work, tip) == 1
    assert remote_tip(pair.origin, "feat") == tip


def test_pr_push_lands_through_the_pr_entry_point(tmp_path):
    pair = remote_and_clone(tmp_path)
    tip = remote_tip(pair.origin, "feat")
    head = _commit(pair.work)
    code = cli.pr.main(["--repo-dir", str(pair.work), "push", "--expect", tip],
                       bin_dir=REPO_ROOT / "ai" / "bin")
    assert code == 0
    assert remote_tip(pair.origin, "feat") == head


def test_pr_push_branch_from_another_checkout_does_not_touch_the_remote(
        tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    pair = remote_and_clone(tmp_path)
    tip = remote_tip(pair.origin, "feat")
    git_in(pair.work, "checkout", "-q", "-b", "other")
    (pair.work / "other.txt").write_text("other\n")
    commit_all(pair.work, "other")
    before = git_out(pair.work, "ls-remote", "origin")

    assert_no_worktree_exit(
        capsys, "feat", cli.pr_push.main,
        ["--repo-dir", str(pair.work), "--branch", "feat", "--expect", tip],
    )

    after = git_out(pair.work, "ls-remote", "origin")
    assert after == before
    assert "refs/heads/other" not in after


def test_pr_push_refuses_a_moved_remote_with_exit_1(tmp_path):
    pair = remote_and_clone(tmp_path)
    planned = remote_tip(pair.origin, "feat")
    theirs = advance(pair.seed, "feat", "theirs.txt")
    _commit(pair.work)
    assert cli.pr_push.main(["--repo-dir", str(pair.work), "--expect", planned]) == 1
    assert remote_tip(pair.origin, "feat") == theirs


@pytest.mark.parametrize("argv", [[], ["--expect", ""]])
def test_pr_push_needs_a_sha_to_lease_on(argv, tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.pr_push.main(["--repo-dir", str(tmp_path), *argv])
    assert exc.value.code == 2
    if argv:
        assert "--expect needs the SHA" in capsys.readouterr().err


_REGENERATING_HOOK = """#!/bin/sh
if [ -f .git/regenerated ]; then exit 0; fi
: > .git/regenerated
echo 'regenerated' > gen.txt
echo 'docs are stale — regenerated them' >&2
exit 1
"""


def test_a_regenerating_hook_is_committed_with_the_plain_push_subject(
        tmp_path, live_git_hooks):
    pair = remote_and_clone(tmp_path)
    (pair.work / "gen.txt").write_text("stale\n")
    commit_all(pair.work, "chore: add generated file")
    git_in(pair.work, "push", "-q", "origin", "feat")

    hooks = tmp_path / "hooks"
    hooks.mkdir()
    hook = hooks / "pre-push"
    hook.write_text(_REGENERATING_HOOK)
    hook.chmod(0o755)
    git_in(pair.work, "config", "core.hooksPath", str(hooks))

    tip = remote_tip(pair.origin, "feat")
    _commit(pair.work)
    assert _push(pair.work, tip) == 0
    assert git_out(pair.work, "log", "-1", "--pretty=%s").strip() == (
        "chore: regenerate generated files"
    )
    assert remote_tip(pair.origin, "feat") == git_out(
        pair.work, "rev-parse", "HEAD",
    ).strip()


def _events():
    import core.workbench_paths

    root = core.workbench_paths.trail_dir()
    return [json.loads(line) for p in sorted(root.glob("*.jsonl"))
            for line in p.read_text().splitlines() if line.strip()]


def test_pr_push_trails_an_owner_boundary_refusal(tmp_path, monkeypatch):
    monkeypatch.setenv("WORKBENCH_STATE_DIR", str(tmp_path / "state"))
    pair = remote_and_clone(tmp_path)
    tip = remote_tip(pair.origin, "feat")
    refusal = gh.owners.OwnerBoundaryError(gh.owners.Verdict.refuse("commit names me/lib#12"))
    with mock.patch.object(rebase.commands, "cmd_push_head", side_effect=refusal):
        with pytest.raises(gh.owners.OwnerBoundaryError):
            cli.pr_push.main(["--repo-dir", str(pair.work), "--expect", tip])
    events = [e for e in _events() if e.get("script") == "pr push"]
    assert any("owner_boundary" in json.dumps(e) and "me/lib#12" in json.dumps(e)
               for e in events)


def test_pr_push_exits_75_when_the_push_times_out_on_the_queue(tmp_path):
    pair = remote_and_clone(tmp_path)
    tip = remote_tip(pair.origin, "feat")
    _commit(pair.work)
    timed_out = git.land.LandResult(
        git.land.CommitStatus.PUSH_FAILED,
        sha="abc1234",
        error="entry 18258 found no room in 3600s",
        push=git.push.PushResult(
            git.push.PushStatus.REFUSED, sha="abc1234", branch="feat",
            refusal=git.push.Refusal.QUEUE_TIMEOUT,
            output="entry 18258 found no room in 3600s",
        ),
    )
    with mock.patch.object(rebase.land, "land_rebased", return_value=timed_out):
        assert _push(pair.work, tip) == 75
