"""workbench-slack post: dry run by default, one request with --post, and an exit code per outcome."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import cli.workbench_slack_post  # noqa: E402
import core.timeouts  # noqa: E402
import slack.mrkdwn  # noqa: E402
import slack.post  # noqa: E402
from slack_support import TOKEN, closed_port_url, slack_server  # noqa: E402,F401


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", TOKEN)


def _run(argv, capsys):
    """(exit code, stdout, stderr), failing if the token reached either stream."""
    code = cli.workbench_slack_post.main(argv)
    captured = capsys.readouterr()
    assert TOKEN not in captured.out
    assert TOKEN not in captured.err
    return int(code), captured.out, captured.err


def test_a_dry_run_with_text_prints_it_and_sends_nothing(slack_server, token, capsys):
    code, out, err = _run(["--channel", "C0123", "--text", "hello *world*"], capsys)
    assert (code, out, err) == (0, "hello *world*\n", "")
    assert slack_server.requests == []


def test_a_dry_run_with_a_file_prints_its_text_and_sends_nothing(slack_server, token, tmp_path, capsys):
    message = tmp_path / "message.txt"
    message.write_text("from a file", encoding="utf-8")
    code, out, _ = _run(["--channel", "C0123", "--file", str(message)], capsys)
    assert (code, out) == (0, "from a file\n")
    assert slack_server.requests == []


def test_a_dry_run_needs_no_token(slack_server, monkeypatch, capsys):
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    code, out, _ = _run(["--channel", "C0123", "--text", "hi"], capsys)
    assert (code, out) == (0, "hi\n")


def test_post_sends_one_request_and_prints_nothing(slack_server, token, capsys):
    code, out, err = _run(["--channel", "C0123", "--text", "ship it", "--post"], capsys)
    assert (code, out, err) == (0, "", "")
    assert slack_server.requests == [
        {"auth": f"Bearer {TOKEN}", "body": {"channel": "C0123", "text": "ship it"}},
    ]


def test_post_reads_the_message_from_a_file(slack_server, token, tmp_path, capsys):
    message = tmp_path / "message.txt"
    message.write_text("file message", encoding="utf-8")
    code, _, _ = _run(["--channel", "C0123", "--file", str(message), "--post"], capsys)
    assert code == 0
    assert slack_server.requests[0]["body"]["text"] == "file message"


def test_a_message_exactly_at_the_cap_is_posted(slack_server, token, capsys):
    text = "x" * slack.mrkdwn.MAX_LENGTH
    code, _, _ = _run(["--channel", "C0123", "--text", text, "--post"], capsys)
    assert code == 0
    assert len(slack_server.requests) == 1


@pytest.mark.parametrize("value", [None, ""])
def test_post_without_a_token_fails_naming_it_and_sends_nothing(slack_server, monkeypatch, capsys, value):
    if value is None:
        monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    else:
        monkeypatch.setenv("SLACK_BOT_TOKEN", value)
    code, out, err = _run(["--channel", "C0123", "--text", "hi", "--post"], capsys)
    assert code == 1
    assert out == ""
    assert "SLACK_BOT_TOKEN" in err
    assert slack_server.requests == []


@pytest.mark.parametrize("text", ["", "   \n  "])
def test_an_empty_message_is_a_usage_error_and_sends_nothing(slack_server, token, capsys, text):
    code, _, err = _run(["--channel", "C0123", "--text", text, "--post"], capsys)
    assert code == 2
    assert "empty" in err
    assert slack_server.requests == []


def test_an_empty_file_is_a_usage_error(slack_server, token, tmp_path, capsys):
    empty = tmp_path / "empty.txt"
    empty.write_text("", encoding="utf-8")
    code, _, err = _run(["--channel", "C0123", "--file", str(empty), "--post"], capsys)
    assert code == 2
    assert "empty" in err
    assert slack_server.requests == []


def test_a_missing_file_is_a_usage_error(slack_server, token, tmp_path, capsys):
    code, _, err = _run(["--channel", "C0123", "--file", str(tmp_path / "nope.txt"), "--post"], capsys)
    assert code == 2
    assert "cannot read" in err
    assert slack_server.requests == []


def test_a_message_over_the_cap_is_refused_not_split(slack_server, token, capsys):
    text = "x" * (slack.mrkdwn.MAX_LENGTH + 1)
    code, _, err = _run(["--channel", "C0123", "--text", text, "--post"], capsys)
    assert code == 2
    assert str(slack.mrkdwn.MAX_LENGTH) in err
    assert slack_server.requests == []


def test_a_message_over_the_cap_is_refused_in_a_dry_run_too(slack_server, token, capsys):
    text = "x" * (slack.mrkdwn.MAX_LENGTH + 1)
    code, out, _ = _run(["--channel", "C0123", "--text", text], capsys)
    assert (code, out) == (2, "")


def test_slack_refusing_the_message_exits_1_with_its_error(slack_server, token, capsys):
    slack_server.script = ("slack_error", "channel_not_found")
    code, _, err = _run(["--channel", "C0123", "--text", "hi", "--post"], capsys)
    assert code == 1
    assert "channel_not_found" in err
    assert "nothing was posted" in err


def test_a_lost_answer_exits_1_and_says_the_message_may_have_landed(slack_server, token, capsys):
    slack_server.script = ("close",)
    code, _, err = _run(["--channel", "C0123", "--text", "hi", "--post"], capsys)
    assert code == 1
    assert "may have been posted" in err
    assert len(slack_server.requests) == 1


def test_a_stalled_answer_exits_1_and_is_not_retried(slack_server, token, monkeypatch, capsys):
    monkeypatch.setattr(core.timeouts, "NETWORK", 0.3)
    slack_server.script = ("sleep", 2)
    code, _, err = _run(["--channel", "C0123", "--text", "hi", "--post"], capsys)
    assert code == 1
    assert "may have been posted" in err
    assert len(slack_server.requests) == 1


def test_a_rate_limit_exits_75_naming_retry_after(slack_server, token, capsys):
    slack_server.script = ("status", 429, {"Retry-After": "30"})
    code, _, err = _run(["--channel", "C0123", "--text", "hi", "--post"], capsys)
    assert code == 75
    assert "Retry-After 30s" in err


def test_a_server_error_exits_69(slack_server, token, capsys):
    slack_server.script = ("status", 503, {})
    code, _, err = _run(["--channel", "C0123", "--text", "hi", "--post"], capsys)
    assert code == 69
    assert "nothing was posted" in err


def test_an_unreachable_slack_exits_69(token, monkeypatch, capsys):
    monkeypatch.setattr(slack.post, "ENDPOINT", closed_port_url())
    code, _, err = _run(["--channel", "C0123", "--text", "hi", "--post"], capsys)
    assert code == 69
    assert "nothing was posted" in err


def test_a_token_that_cannot_be_a_header_exits_1_without_echoing_it(slack_server, monkeypatch, capsys):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-bad token with spaces")
    code, _, err = _run(["--channel", "C0123", "--text", "hi", "--post"], capsys)
    assert code == 1
    assert "bad token" not in err
    assert slack_server.requests == []


@pytest.mark.parametrize("argv", [
    ["--text", "hi"],
    ["--channel", "C0123"],
    ["--channel", "C0123", "--text", "a", "--file", "b"],
])
def test_missing_or_conflicting_arguments_are_a_usage_error(argv, capsys):
    with pytest.raises(SystemExit) as excinfo:
        cli.workbench_slack_post.main(argv)
    assert excinfo.value.code == 2
