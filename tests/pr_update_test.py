"""Tests for `pr update` argv, validation, --plan / hold, and dispatch."""

import json
import sys
from pathlib import Path
from unittest import mock

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
LIB_DIR = REPO_ROOT / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import cli.pr_update  # noqa: E402
import core.command_contract  # noqa: E402
import core.publishing  # noqa: E402
from core.exit_codes import ExitCode  # noqa: E402
from core.proc import CmdResult  # noqa: E402
import git.client  # noqa: E402
import pr.context  # noqa: E402
import rebase.commands  # noqa: E402
import rebase.inspect  # noqa: E402
import rebase.merge  # noqa: E402
import rebase.types  # noqa: E402
import rebase.update  # noqa: E402
from rebase.pr_snapshot import LookupStatus  # noqa: E402
from rebase.types import RunMode  # noqa: E402
from rebase.update import Action, UpdatePlan  # noqa: E402


def test_conflicts_markdown_does_not_split_on_files():
    md = core.command_contract.render_markdown("pr update", cli.pr_update.CONTRACT)
    assert "`resolve each file in files hunk by hunk (never take a side whole)`" in md


def test_ambiguous_base_next_step_names_fork_point_for_rewritten_parent():
    steps = cli.pr_update.CONTRACT.next_steps(
        int(ExitCode.REFUSED), branch="feat")
    hint = next(s for s in steps if s.startswith("ambiguous_base:"))
    assert "pr update --strategy rebase --branch feat" in hint
    assert "pr update --strategy merge --branch feat" in hint
    assert "--fork-point <old parent tip>" in hint
    assert "parent was rewritten" in hint
    assert "--strategy rebase, a stack" in hint


def test_parser_accepts_plan_and_strategy():
    args = cli.pr_update.build_parser().parse_args(["--plan", "--strategy", "merge"])
    assert args.plan
    assert args.strategy == "merge"


def test_parser_accepts_rebase_flags():
    args = cli.pr_update.build_parser().parse_args([
        "--onto", "origin/main", "--fork-point", "abc", "--fix",
        "--stop-on-conflict", "--abort", "--no-push", "--push-only",
        "--expect", "deadbee", "--no-verify", "--force-landed",
    ])
    assert args.onto == "origin/main"
    assert args.fork_point == "abc"
    assert args.fix and args.stop_on_conflict and args.abort
    assert args.no_push and args.push_only
    assert args.expect == "deadbee"
    assert args.no_verify and args.force


def test_parse_args_none_reads_sys_argv_for_explicit_strategy(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["pr-update", "--strategy", "rebase"])
    args = cli.pr_update._parse_args(None)
    assert args.explicit_strategy is True
    assert args.strategy == "rebase"
    monkeypatch.setattr(sys, "argv", ["pr-update", "--strategy", "rebase"])
    empty = cli.pr_update._parse_args([])
    assert empty.explicit_strategy is False


def test_hidden_force_alias_is_dropped():
    parser = cli.pr_update.build_parser()
    strings = {s for a in parser._actions for s in a.option_strings}
    assert "--force-landed" in strings
    assert "--force" not in strings
    assert parser.parse_args(["--force-landed"]).force is True


def _ctx():
    ctx = mock.Mock(repo="o/r", pr_number=7, branch="feat")
    ctx.require_worktree.return_value = "/wt"
    return ctx


def _run(argv, plan=None, *, rebasing=False, merging=False):
    ctx = _ctx()
    trail = mock.MagicMock()
    choose = mock.Mock(return_value=plan) if plan is not None else mock.Mock()
    with mock.patch.object(pr.context, "resolve", return_value=ctx), \
         mock.patch.object(rebase.update, "gather", return_value=mock.Mock(snapshot=None)) as gather, \
         mock.patch.object(rebase.update, "choose", choose), \
         mock.patch.object(rebase.inspect, "rebase_in_progress",
                           return_value=rebasing), \
         mock.patch.object(rebase.inspect, "merge_in_progress",
                           return_value=merging), \
         mock.patch.object(rebase.types, "recorded_target_base",
                           return_value="origin/main"), \
         mock.patch.object(cli.pr_update.Trail, "start", return_value=trail):
        rc = cli.pr_update.main(argv)
    return rc, gather, choose


def test_plan_exits_zero_even_when_the_decision_is_hold(capsys):
    plan = UpdatePlan(action=Action.HOLD, base="main", hold_reason="unknown_pr",
                      lookup=LookupStatus.UNKNOWN)
    rc, _, _ = _run(["--plan"], plan)
    assert rc == int(ExitCode.OK)
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert payload["status"] == "hold"
    assert payload["reason"] == "unknown_pr"


def test_hold_without_plan_exits_refused(capsys):
    plan = UpdatePlan(action=Action.HOLD, base="main", hold_reason="pr_merged",
                      lookup=LookupStatus.FOUND, pr_number=7)
    rc, _, _ = _run([], plan)
    assert rc == int(ExitCode.REFUSED)
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert payload["reason"] == "pr_merged"


def test_bare_rebase_is_push_mode_not_fix():
    plan = UpdatePlan(action=Action.REBASE, base="main", lookup=LookupStatus.NO_PR,
                      target_ref="origin/main")
    with mock.patch.object(rebase.commands, "cmd_start", return_value=0) as start, \
         mock.patch.object(rebase.commands, "cmd_push", return_value=0) as push, \
         mock.patch("core.publishing.run"), \
         mock.patch.object(core.publishing, "held", return_value=False):
        rc, _, _ = _run([], plan)
    assert rc == 0
    assert start.call_args[0][2] is RunMode.PUSH
    assert start.call_args.kwargs["stop_on_conflict"] is False
    assert start.call_args.kwargs["remembered_tip"] == ""
    push.assert_called_once()


def test_rebase_threads_pre_fetch_remembered_tip():
    plan = UpdatePlan(action=Action.REBASE, base="main", lookup=LookupStatus.NO_PR,
                      target_ref="origin/main", remembered_tip="abc" * 8)
    with mock.patch.object(rebase.commands, "cmd_start", return_value=0) as start, \
         mock.patch.object(rebase.commands, "cmd_push", return_value=0), \
         mock.patch("core.publishing.run"), \
         mock.patch.object(core.publishing, "held", return_value=False):
        rc, _, _ = _run([], plan)
    assert rc == 0
    assert start.call_args.kwargs["remembered_tip"] == "abc" * 8


def test_fix_rebase_is_fix_mode():
    plan = UpdatePlan(action=Action.REBASE, base="main", lookup=LookupStatus.NO_PR,
                      target_ref="origin/main")
    with mock.patch.object(rebase.commands, "cmd_start", return_value=0) as start, \
         mock.patch.object(rebase.commands, "cmd_push", return_value=0) as push, \
         mock.patch("core.publishing.run"):
        rc, _, _ = _run(["--fix"], plan)
    assert rc == 0
    assert start.call_args[0][2] is RunMode.FIX
    push.assert_not_called()


def test_stop_on_conflict_does_not_fix():
    plan = UpdatePlan(action=Action.REBASE, base="main", lookup=LookupStatus.NO_PR,
                      target_ref="origin/main")
    with mock.patch.object(rebase.commands, "cmd_start", return_value=0) as start, \
         mock.patch.object(rebase.commands, "cmd_push", return_value=0), \
         mock.patch("core.publishing.run"):
        rc, _, _ = _run(["--stop-on-conflict"], plan)
    assert rc == 0
    assert start.call_args.kwargs["stop_on_conflict"] is True
    assert start.call_args[0][2] is RunMode.PUSH


def test_merge_path_calls_cmd_merge_not_inline_git():
    plan = UpdatePlan(action=Action.MERGE, base="main", lookup=LookupStatus.FOUND,
                      pr_number=7, remote_sha="abc" * 8, target_ref="origin/main",
                      lease_expect="abc" * 8)
    with mock.patch.object(rebase.merge, "cmd_merge", return_value=0) as merge, \
         mock.patch.object(rebase.commands, "cmd_push") as push, \
         mock.patch.object(git.client, "run") as git_run, \
         mock.patch("core.publishing.run"):
        rc, _, _ = _run([], plan)
    assert rc == 0
    merge.assert_called_once()
    assert merge.call_args[0][2] is RunMode.PUSH
    assert merge.call_args.kwargs["target_ref"] == "origin/main"
    assert merge.call_args.kwargs["lease_expect"] == "abc" * 8
    assert merge.call_args.kwargs["verify"] is True
    push.assert_not_called()
    git_run.assert_not_called()


def test_merge_forwards_no_verify():
    plan = UpdatePlan(action=Action.MERGE, base="main", lookup=LookupStatus.FOUND,
                      pr_number=7, remote_sha="abc" * 8, target_ref="origin/main",
                      lease_expect="abc" * 8)
    with mock.patch.object(rebase.merge, "cmd_merge", return_value=0) as merge, \
         mock.patch("core.publishing.run"):
        rc, _, _ = _run(["--no-verify"], plan)
    assert rc == 0
    assert merge.call_args.kwargs["verify"] is False


def test_fetch_failure_prints_error_json(capsys):
    ctx = _ctx()
    trail = mock.MagicMock()
    failed = CmdResult(returncode=128, stderr="could not read")
    with mock.patch.object(pr.context, "resolve", return_value=ctx), \
         mock.patch.object(git.client, "run", return_value=failed), \
         mock.patch.object(rebase.inspect, "rebase_in_progress", return_value=False), \
         mock.patch.object(rebase.inspect, "merge_in_progress", return_value=False), \
         mock.patch.object(cli.pr_update.Trail, "start", return_value=trail):
        rc = cli.pr_update.main([])
    assert rc == int(ExitCode.FAILURE)
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[0])
    assert payload["status"] == "error"
    assert payload["detail"] == "git fetch origin failed: could not read"


@pytest.mark.parametrize("flags", [
    ["--fix", "--stop-on-conflict"],
    ["--push-only", "--fix"],
    ["--push-only", "--stop-on-conflict"],
    ["--push-only", "--abort"],
    ["--push-only", "--no-push"],
    ["--push-only", "--plan"],
    ["--push-only", "--onto", "origin/main"],
    ["--push-only", "--fork-point", "abc"],
    ["--push-only", "--force-landed"],
    ["--push-only", "--strategy", "rebase"],
    ["--expect", "deadbee"],
    ["--abort", "--fix"],
    ["--abort", "--no-push"],
    ["--plan", "--fix"],
    ["--plan", "--no-push"],
    ["--fork-point", "abc", "--strategy", "merge"],
    ["--force-landed", "--strategy", "merge"],
])
def test_invalid_flag_combinations_exit_2(flags):
    with pytest.raises(SystemExit) as exc:
        cli.pr_update._parse_args(flags)
    assert exc.value.code == 2


def test_fork_point_with_auto_merge_exits_2(capsys):
    plan = UpdatePlan(action=Action.MERGE, base="main", lookup=LookupStatus.FOUND,
                      target_ref="origin/main")
    rc, _, _ = _run(["--fork-point", "abc"], plan)
    assert rc == int(ExitCode.USAGE)
    assert "--fork-point/--force-landed only apply to rebase" in capsys.readouterr().err


def test_force_landed_with_auto_merge_exits_2(capsys):
    plan = UpdatePlan(action=Action.MERGE, base="main", lookup=LookupStatus.FOUND,
                      target_ref="origin/main")
    rc, _, _ = _run(["--force-landed"], plan)
    assert rc == int(ExitCode.USAGE)
    assert "--fork-point/--force-landed only apply to rebase" in capsys.readouterr().err


def test_resume_rebase_skips_choose():
    with mock.patch.object(rebase.commands, "cmd_start", return_value=0) as start, \
         mock.patch.object(rebase.commands, "cmd_push", return_value=0), \
         mock.patch("core.publishing.run"):
        rc, gather, choose = _run([], rebasing=True)
    assert rc == 0
    gather.assert_not_called()
    choose.assert_not_called()
    start.assert_called_once()


def test_resume_contradictory_strategy_exits_2(capsys):
    rc, gather, choose = _run(["--strategy", "merge"], rebasing=True)
    assert rc == int(ExitCode.USAGE)
    gather.assert_not_called()
    choose.assert_not_called()
    assert "contradicts an in-progress rebase" in capsys.readouterr().err
