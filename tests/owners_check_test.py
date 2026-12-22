"""cli.owners_check: the guards' entry point to the owner boundary."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import cli.owners_check
import gh.owners

from conftest import REPO_ROOT, remote_repo, run_checked


def test_a_read_exits_zero_unconfigured(tmp_path, capsys):
    assert cli.owners_check.main(["--cwd", str(tmp_path), "--", "gh pr view 1"]) == 0


def test_an_upstream_write_exits_two_with_the_reason(github_owners, tmp_path, capsys):
    github_owners({"work": ["otto-nation"]})
    repo = remote_repo(tmp_path / "r", "git@github.com:stranger/lib.git")
    code = cli.owners_check.main(["--cwd", str(repo), "--", "gh issue create --title x"])
    assert code == cli.owners_check.REFUSED
    assert "stranger" in capsys.readouterr().err


def test_an_own_write_exits_zero(github_owners, tmp_path):
    github_owners({"work": ["otto-nation"]})
    repo = remote_repo(tmp_path / "r", "git@github.com:otto-nation/svc.git")
    assert cli.owners_check.main(["--cwd", str(repo), "--", "gh issue create --title x"]) == 0


def test_split_words_are_rejoined_with_their_quoting(github_owners, tmp_path):
    github_owners({"work": ["otto-nation"]})
    repo = remote_repo(tmp_path / "r", "git@github.com:otto-nation/svc.git")
    assert cli.owners_check.main(
        ["--cwd", str(repo), "--", "gh", "issue", "create", "--title", "a; cd /"]) == 0
    assert cli.owners_check.main(
        ["--cwd", str(repo), "--", "gh", "issue", "comment", "1", "--repo", "stranger/lib"]
    ) == cli.owners_check.REFUSED


def test_the_override_does_not_reach_the_guards_check(github_owners, tmp_path, monkeypatch):
    github_owners({"work": ["otto-nation"]})
    monkeypatch.setenv(gh.owners.ALLOW_UPSTREAM_ENV, "1")
    code = cli.owners_check.main(["--cwd", str(tmp_path), "--", "gh issue create --repo stranger/lib"])
    assert code == cli.owners_check.REFUSED


def test_configured_reports_unset_with_the_fix(capsys):
    assert cli.owners_check.main(["--configured"]) == cli.owners_check.NOT_CONFIGURED
    assert gh.owners.FIX_COMMAND in capsys.readouterr().err


def test_configured_reports_a_broken_map(github_owners, capsys):
    github_owners({"work": ["acme"], "personal": ["acme"]})
    assert cli.owners_check.main(["--configured"]) == cli.owners_check.NOT_CONFIGURED
    assert "acme" in capsys.readouterr().err


def test_configured_is_quiet_when_set(github_owners, capsys):
    github_owners({"work": ["acme"]})
    assert cli.owners_check.main(["--configured"]) == 0
    assert capsys.readouterr().err == ""


def test_the_shim_runs_the_same_check(github_owners, tmp_path):
    github_owners({"work": ["otto-nation"]})
    result = run_checked(
        [str(REPO_ROOT / "ai" / "bin" / "owners-check"), "--cwd", str(tmp_path), "--",
         "gh issue create --repo stranger/lib"],
        env=dict(os.environ), check=False)
    assert result.returncode == 2
    assert "stranger" in result.stderr


def test_classify_answers_write_on_a_wrapped_write(capsys):
    assert cli.owners_check.main(
        ["--classify", "--", "sudo gh issue comment 1 -b x"]) == 0
    assert capsys.readouterr().out == "write\n"


def test_classify_answers_read_and_exits_zero_on_a_read(capsys):
    assert cli.owners_check.main(["--classify", "--", "gh pr list"]) == 0
    assert capsys.readouterr().out == "read\n"


@pytest.mark.parametrize("command", [
    "gh api repos/o/r/pulls/12/comments/345/replies -f body=Fixed",
    "gh api -X POST 'repos/o/r/pulls/12/comments/345/replies' -f body=x",
    "/usr/bin/gh api repos/o/r/pulls/12/comments/345/replies -f body=x",
    "gh -R o/r api repos/o/r/pulls/12/comments/345/replies -f body=x",
    "gh api graphql -f query='mutation { resolveReviewThread(input:{threadId:\"T\"}) { thread { id } } }'",
    "gh api graphql -f query='mutation { addPullRequestReviewThreadReply(input:{}) { comment { id } } }'",
])
def test_classify_names_a_raw_thread_answer(capsys, command):
    assert cli.owners_check.main(["--classify", "--", command]) == 0
    assert capsys.readouterr().out == "thread-answer\n"


@pytest.mark.parametrize("command", [
    "gh api repos/o/r/pulls/12/comments --paginate",
    "echo gh api repos/o/r/pulls/12/comments/345/replies",
    "gh api repos/o/r/pulls/12/comments --paginate && echo /pulls/12/comments/345/replies",
    "pr comments --finish --post",
])
def test_classify_does_not_name_other_commands_a_thread_answer(capsys, command):
    assert cli.owners_check.main(["--classify", "--", command]) == 0
    assert capsys.readouterr().out != "thread-answer\n"


def test_classify_answers_write_on_an_unparseable_command(capsys):
    assert cli.owners_check.main(["--classify", "--", "gh pr comment 'unterminated"]) == 0
    assert capsys.readouterr().out == "write\n"


def test_classify_answers_write_on_a_slack_post(capsys):
    command = "workbench-slack post --channel C0123 --text hi --post"
    assert cli.owners_check.main(["--classify", "--", command]) == 0
    assert capsys.readouterr().out == "write\n"


def test_classify_answers_read_on_a_slack_dry_run(capsys):
    command = "workbench-slack post --channel C0123 --text hi"
    assert cli.owners_check.main(["--classify", "--", command]) == 0
    assert capsys.readouterr().out == "read\n"


def test_a_slack_post_passes_the_owner_boundary_unconfigured(tmp_path):
    # The boundary resolves a GitHub target for a GitHub write only; a Slack post
    # has none, and an unset github.owners must not refuse it.
    command = "workbench-slack post --channel C0123 --text hi --post"
    assert cli.owners_check.main(["--cwd", str(tmp_path), "--", command]) == 0


def test_a_slack_post_passes_the_owner_boundary_from_an_upstream_checkout(
        github_owners, tmp_path):
    github_owners({"work": ["otto-nation"]})
    repo = remote_repo(tmp_path / "r", "git@github.com:stranger/lib.git")
    command = "workbench-slack standup --channel C0123 --post"
    assert cli.owners_check.main(["--cwd", str(repo), "--", command]) == 0


def test_classify_does_not_load_owners(monkeypatch, capsys):
    monkeypatch.setattr(
        gh.owners.OwnerMap, "load",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("classify must not load owners")))
    assert cli.owners_check.main(["--classify", "--", "gh pr list"]) == 0
    assert capsys.readouterr().out == "read\n"


def test_unexpanded_repo_dir_is_refused_at_the_cli(github_owners, tmp_path, capsys):
    github_owners({"work": ["otto-nation"]})
    code = cli.owners_check.main(
        ["--cwd", str(tmp_path), "--", 'pr comments --finish --post --repo-dir "$R"'])
    assert code == cli.owners_check.REFUSED
    assert "does not expand" in capsys.readouterr().err


def test_the_shim_classifies_with_one_line_on_stdout():
    shim = str(REPO_ROOT / "ai" / "bin" / "owners-check")
    write = run_checked([shim, "--classify", "--", "gh issue close 3"],
                        env=dict(os.environ), check=False)
    read = run_checked([shim, "--classify", "--", "gh issue view 3"],
                       env=dict(os.environ), check=False)
    assert (write.returncode, write.stdout) == (0, "write\n")
    assert (read.returncode, read.stdout) == (0, "read\n")


def test_a_heredoc_body_referencing_another_group_is_refused(
        github_owners, tmp_path, capsys):
    github_owners({"work": ["otto-nation"], "personal": ["me"]})
    repo = remote_repo(tmp_path / "r", "git@github.com:otto-nation/svc.git")
    command = "gh issue comment 1 <<EOF\nsee me/lib#12\nEOF"
    code = cli.owners_check.main(["--cwd", str(repo), "--", command])
    assert code == cli.owners_check.REFUSED
    assert "me/lib#12" in capsys.readouterr().err


def test_the_same_heredoc_text_in_own_group_exits_zero(github_owners, tmp_path):
    github_owners({"work": ["otto-nation"]})
    repo = remote_repo(tmp_path / "r", "git@github.com:otto-nation/svc.git")
    command = "gh issue comment 1 <<EOF\nsee otto-nation/svc#12\nEOF"
    assert cli.owners_check.main(["--cwd", str(repo), "--", command]) == 0


def test_body_file_content_is_scanned(github_owners, tmp_path, capsys):
    github_owners({"work": ["otto-nation"], "personal": ["me"]})
    repo = remote_repo(tmp_path / "r", "git@github.com:otto-nation/svc.git")
    body = tmp_path / "body.md"
    body.write_text("see me/lib#12\n")
    code = cli.owners_check.main([
        "--cwd", str(repo), "--",
        f"gh issue comment 1 --body-file {body}",
    ])
    assert code == cli.owners_check.REFUSED
    assert "me/lib#12" in capsys.readouterr().err


def test_an_abbreviated_hook_flag_is_rejected(tmp_path, capsys):
    path = tmp_path / "COMMIT_EDITMSG"
    path.write_text("ok\n")
    with pytest.raises(SystemExit) as exc:
        cli.owners_check.main(["--mess", str(path), "--cwd", str(tmp_path)])
    assert exc.value.code == 2
    assert capsys.readouterr().err


def test_the_cross_ref_override_does_not_reach_check_command(
        github_owners, tmp_path, monkeypatch, capsys):
    github_owners({"work": ["otto-nation"], "personal": ["me"]})
    monkeypatch.setenv(gh.owners.ALLOW_CROSS_REF_ENV, "1")
    repo = remote_repo(tmp_path / "r", "git@github.com:otto-nation/svc.git")
    code = cli.owners_check.main([
        "--cwd", str(repo), "--",
        "gh issue comment 1 --body 'see me/lib#12'",
    ])
    assert code == cli.owners_check.REFUSED
    assert "me/lib#12" in capsys.readouterr().err


def _text_file(tmp_path, text):
    path = tmp_path / "text.md"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_text_refuses_a_cross_group_reference(github_owners, tmp_path, capsys):
    github_owners({"work": ["otto-nation"], "personal": ["me"]})
    repo = remote_repo(tmp_path / "r", "git@github.com:otto-nation/svc.git")
    code = cli.owners_check.main(
        ["--text", _text_file(tmp_path, "see me/lib#12"), "--cwd", str(repo)])
    assert code == cli.owners_check.REFUSED
    assert "me/lib#12" in capsys.readouterr().err


def test_text_allows_a_reference_in_the_checkouts_own_group(github_owners, tmp_path):
    github_owners({"work": ["otto-nation"], "personal": ["me"]})
    repo = remote_repo(tmp_path / "r", "git@github.com:otto-nation/svc.git")
    assert cli.owners_check.main(
        ["--text", _text_file(tmp_path, "see otto-nation/svc#12"), "--cwd", str(repo)]) == 0


def test_text_exits_three_when_the_file_cannot_be_read(github_owners, tmp_path, capsys):
    github_owners({"work": ["otto-nation"]})
    code = cli.owners_check.main(
        ["--text", str(tmp_path / "missing.md"), "--cwd", str(tmp_path)])
    assert code == cli.owners_check.CANNOT_RUN
    assert "missing.md" in capsys.readouterr().err


def test_text_without_cwd_is_a_usage_error_that_cannot_block(github_owners, tmp_path):
    with pytest.raises(SystemExit) as exc:
        cli.owners_check.main(["--text", _text_file(tmp_path, "x")])
    assert exc.value.code == cli.owners_check.CANNOT_RUN


def test_text_honours_the_cross_ref_override_with_a_warning(
        github_owners, tmp_path, monkeypatch, capsys):
    github_owners({"work": ["otto-nation"], "personal": ["me"]})
    repo = remote_repo(tmp_path / "r", "git@github.com:otto-nation/svc.git")
    monkeypatch.setenv(gh.owners.ALLOW_CROSS_REF_ENV, "1")
    code = cli.owners_check.main(
        ["--text", _text_file(tmp_path, "see me/lib#12"), "--cwd", str(repo)])
    assert code == 0
    assert capsys.readouterr().err


def test_a_help_request_after_cd_is_not_a_write(github_owners, tmp_path):
    github_owners({"work": ["otto-nation"]})
    repo = remote_repo(tmp_path / "r", "git@github.com:otto-nation/svc.git")
    command = f"cd {repo} && pr review --help | grep focus; git worktree list"
    assert cli.owners_check.main(["--cwd", str(repo), "--", command]) == 0


def test_a_help_word_taken_as_a_body_after_cd_is_still_refused(github_owners, tmp_path):
    github_owners({"work": ["otto-nation"]})
    repo = remote_repo(tmp_path / "r", "git@github.com:otto-nation/svc.git")
    command = f"cd {repo} && gh pr comment 1 --body --help"
    assert cli.owners_check.main(["--cwd", str(repo), "--", command]) == cli.owners_check.REFUSED
