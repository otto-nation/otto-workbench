"""Tests for `pr update` argv and --plan / hold exits."""

import json
import sys
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.pr_update  # noqa: E402
import core.command_contract  # noqa: E402
from core.exit_codes import ExitCode  # noqa: E402
from core.proc import CmdResult  # noqa: E402
import git.client  # noqa: E402
import pr.context  # noqa: E402
import rebase.commands  # noqa: E402
import rebase.update  # noqa: E402
from rebase.pr_snapshot import LookupStatus  # noqa: E402
from rebase.update import Action, UpdatePlan  # noqa: E402


def test_conflicts_markdown_does_not_split_on_files():
    md = core.command_contract.render_markdown("pr update", cli.pr_update.CONTRACT)
    assert "`resolve each file in files hunk by hunk (never take a side whole)`" in md


def test_parser_accepts_plan_and_strategy():
    args = cli.pr_update.build_parser().parse_args(["--plan", "--strategy", "merge"])
    assert args.plan
    assert args.strategy == "merge"


def _ctx():
    ctx = mock.Mock(repo="o/r", pr_number=7, branch="feat")
    ctx.require_worktree.return_value = "/wt"
    return ctx


def _run(argv, plan):
    ctx = _ctx()
    trail = mock.Mock()
    with mock.patch.object(pr.context, "resolve", return_value=ctx), \
         mock.patch.object(rebase.update, "gather", return_value=object()), \
         mock.patch.object(rebase.update, "choose", return_value=plan), \
         mock.patch.object(cli.pr_update.Trail, "start", return_value=trail):
        return cli.pr_update.main(argv)


def test_plan_exits_zero_even_when_the_decision_is_hold(capsys):
    plan = UpdatePlan(action=Action.HOLD, base="main", hold_reason="unknown_pr",
                      lookup=LookupStatus.UNKNOWN)
    rc = _run(["--plan"], plan)
    assert rc == int(ExitCode.OK)
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert payload["status"] == "hold"
    assert payload["reason"] == "unknown_pr"


def test_hold_without_plan_exits_refused(capsys):
    plan = UpdatePlan(action=Action.HOLD, base="main", hold_reason="pr_merged",
                      lookup=LookupStatus.FOUND, pr_number=7)
    rc = _run([], plan)
    assert rc == int(ExitCode.REFUSED)
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert payload["reason"] == "pr_merged"


def test_rebase_path_passes_fix():
    plan = UpdatePlan(action=Action.REBASE, base="main", lookup=LookupStatus.NO_PR)
    with mock.patch("cli.pr_rebase.main", return_value=0) as rebase_main:
        rc = _run([], plan)
    assert rc == 0
    argv = rebase_main.call_args[0][0]
    assert argv[:4] == ["--repo-dir", "/wt", "--branch", "feat"]
    assert "--fix" in argv
    assert "--stop-on-conflict" not in argv


def test_stop_on_conflict_does_not_pass_fix():
    plan = UpdatePlan(action=Action.REBASE, base="main", lookup=LookupStatus.NO_PR)
    with mock.patch("cli.pr_rebase.main", return_value=0) as rebase_main:
        rc = _run(["--stop-on-conflict"], plan)
    assert rc == 0
    argv = rebase_main.call_args[0][0]
    assert "--stop-on-conflict" in argv
    assert "--fix" not in argv


def test_merge_conflicts_exit_conflicts(capsys):
    plan = UpdatePlan(action=Action.MERGE, base="main", lookup=LookupStatus.FOUND,
                      pr_number=7, remote_sha="abc" * 8)
    failed = mock.Mock(ok=False)
    with mock.patch.object(git.client, "run", return_value=failed), \
         mock.patch.object(git.client, "lines", return_value=["a.py"]), \
         mock.patch("core.publishing.run"):
        rc = _run([], plan)
    assert rc == int(ExitCode.CONFLICTS)
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert payload["files"] == ["a.py"]
    assert payload["remote_sha"] == "abc" * 8


def test_conflicts_next_step_covers_merge_commit_then_push():
    """After compaction the Next: block is what names --no-verify, not memory."""
    expect = "d" * 40
    lines = cli.pr_update.CONTRACT.next_steps(
        int(ExitCode.CONFLICTS),
        when="merge",
        worktree="/wt",
        branch="feat",
        remote_sha=expect,
    )
    joined = "\n".join(lines)
    assert "git -C /wt add" in joined
    assert "git -C /wt commit --no-verify" in joined
    assert f"pr push --expect {expect} --no-verify --branch feat" in joined
    extra = next(ln for ln in lines if "extra non-merge" in ln)
    assert f"pr push --expect {expect} --branch feat" in extra
    assert "--no-verify" not in extra
    assert "pr rebase prints" not in joined


def test_conflicts_next_step_without_when_is_not_merge_only():
    lines = cli.pr_update.CONTRACT.next_steps(int(ExitCode.CONFLICTS))
    joined = "\n".join(lines)
    assert "commit --no-verify" not in joined
    assert "pr push --expect" not in joined
    assert "pr rebase prints" not in joined


def test_conflicts_next_step_rebase_defers_to_pr_rebase():
    lines = cli.pr_update.CONTRACT.next_steps(
        int(ExitCode.CONFLICTS), when="rebase", branch="feat",
    )
    assert lines == ["pr rebase prints the rebase Next: block; follow that"]


def test_conflicts_next_step_merge_local_does_not_push():
    lines = cli.pr_update.CONTRACT.next_steps(
        int(ExitCode.CONFLICTS),
        when="merge_local",
        worktree="/wt",
        branch="feat",
    )
    joined = "\n".join(lines)
    assert "git -C /wt commit --no-verify" in joined
    assert "pr push --expect" not in joined
    assert "pr create --draft --branch feat" in joined


def test_merge_conflicts_on_unpushed_branch_do_not_print_push(capsys):
    plan = UpdatePlan(action=Action.MERGE, base="main", lookup=LookupStatus.NO_PR)
    failed = mock.Mock(ok=False)
    with mock.patch.object(git.client, "run", return_value=failed), \
         mock.patch.object(git.client, "lines", return_value=["a.py"]), \
         mock.patch("core.publishing.run"):
        rc = _run([], plan)
    assert rc == int(ExitCode.CONFLICTS)
    err = capsys.readouterr().err
    assert "pr push --expect" not in err
    assert "<remote_sha>" not in err
    assert "pr create --draft --branch feat" in err
    assert "commit --no-verify" in err


def test_merge_conflicts_print_the_no_verify_push(capsys):
    expect = "abc" * 8
    plan = UpdatePlan(action=Action.MERGE, base="main", lookup=LookupStatus.FOUND,
                      pr_number=7, remote_sha=expect)
    failed = mock.Mock(ok=False)
    with mock.patch.object(git.client, "run", return_value=failed), \
         mock.patch.object(git.client, "lines", return_value=["a.py"]), \
         mock.patch("core.publishing.run"):
        rc = _run([], plan)
    assert rc == int(ExitCode.CONFLICTS)
    err = capsys.readouterr().err
    assert f"pr push --expect {expect} --no-verify --branch feat" in err
    assert "commit --no-verify" in err


def test_merge_runs_unattended_with_no_edit(capsys):
    plan = UpdatePlan(action=Action.MERGE, base="main", lookup=LookupStatus.FOUND,
                      pr_number=7, remote_sha="abc" * 8)
    with mock.patch.object(git.client, "run", return_value=mock.Mock(ok=True)) as run, \
         mock.patch.object(git.client, "unattended_env", return_value={"GIT_EDITOR": ":"}) as env, \
         mock.patch("core.publishing.run"), \
         mock.patch.object(rebase.commands, "cmd_push_head", return_value=0):
        rc = _run([], plan)
    assert rc == 0
    env.assert_called_once_with()
    args, kwargs = run.call_args
    assert args[:3] == ("merge", "--no-verify", "--no-edit")
    assert kwargs["env"] == {"GIT_EDITOR": ":"}


def test_merge_pushes_under_the_pre_merge_tip(capsys):
    expect = "d" * 40
    plan = UpdatePlan(action=Action.MERGE, base="main", lookup=LookupStatus.FOUND,
                      pr_number=7, remote_sha=expect)
    with mock.patch.object(git.client, "run", return_value=mock.Mock(ok=True)), \
         mock.patch("core.publishing.run"), \
         mock.patch.object(rebase.commands, "cmd_push_head", return_value=0) as push:
        rc = _run([], plan)
    assert rc == 0
    assert push.call_args.kwargs["expect"] == expect
    assert push.call_args.kwargs["verify"] is False
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert payload["status"] == "merge"
    assert payload["pushed"] is True
    assert payload["remote_sha"] == expect


def test_merge_non_conflict_failure_prints_error_json(capsys):
    plan = UpdatePlan(action=Action.MERGE, base="main", lookup=LookupStatus.FOUND,
                      pr_number=7, remote_sha="abc" * 8)
    failed = CmdResult(returncode=1, stderr="not something we can merge")
    with mock.patch.object(git.client, "run", return_value=failed), \
         mock.patch.object(git.client, "lines", return_value=[]), \
         mock.patch("core.publishing.run"):
        rc = _run([], plan)
    assert rc == int(ExitCode.FAILURE)
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert payload["status"] == "error"
    assert payload["strategy"] == "merge"
    assert payload["detail"] == "git merge failed: not something we can merge"


def test_fetch_failure_prints_error_json(capsys):
    ctx = _ctx()
    trail = mock.Mock()
    failed = CmdResult(returncode=128, stderr="could not read")
    with mock.patch.object(pr.context, "resolve", return_value=ctx), \
         mock.patch.object(git.client, "run", return_value=failed), \
         mock.patch.object(cli.pr_update.Trail, "start", return_value=trail):
        rc = cli.pr_update.main([])
    assert rc == int(ExitCode.FAILURE)
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert payload["status"] == "error"
    assert payload["detail"] == "git fetch origin failed: could not read"


def test_merge_without_a_remote_tip_skips_the_push(capsys):
    plan = UpdatePlan(action=Action.MERGE, base="main", lookup=LookupStatus.NO_PR)
    with mock.patch.object(git.client, "run", return_value=mock.Mock(ok=True)), \
         mock.patch("core.publishing.run"), \
         mock.patch.object(rebase.commands, "cmd_push_head") as push:
        rc = _run([], plan)
    assert rc == 0
    push.assert_not_called()
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert payload["pushed"] is False
