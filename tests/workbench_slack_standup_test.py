"""workbench-slack standup: gather, render, then print or post — and never post a partial inventory."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import cli.slack_standup  # noqa: E402
import cli.standup  # noqa: E402
import cli.workbench_slack_standup  # noqa: E402
import slack.mrkdwn  # noqa: E402
from slack_support import TOKEN, empty_payload, sample_payload, slack_server  # noqa: E402,F401


@pytest.fixture
def standup(monkeypatch):
    """Standup with GitHub stubbed out: records what `gather` was asked and returns *payload*."""
    state = {"payload": sample_payload(), "asked": [], "error": None}

    def fake_gather(org, author, days):
        state["asked"].append((org, author, days))
        if state["error"] is not None:
            raise state["error"]
        return state["payload"]

    monkeypatch.setattr(cli.standup, "resolve_org", lambda _cwd, org: org or "acme")
    monkeypatch.setattr(cli.standup, "resolve_author", lambda: "me")
    monkeypatch.setattr(cli.standup, "gather", fake_gather)
    monkeypatch.setenv("SLACK_BOT_TOKEN", TOKEN)
    return state


def _run(argv, capsys):
    code = cli.workbench_slack_standup.main(argv)
    captured = capsys.readouterr()
    assert TOKEN not in captured.out
    assert TOKEN not in captured.err
    return int(code), captured.out, captured.err


def test_a_dry_run_prints_the_rendered_standup_and_sends_nothing(slack_server, standup, capsys):
    code, out, err = _run(["--channel", "C0123"], capsys)
    assert code == 0
    assert out == cli.slack_standup.render(standup["payload"]) + "\n"
    assert err == ""
    assert slack_server.requests == []


def test_post_sends_the_rendered_standup_to_the_channel(slack_server, standup, capsys):
    code, out, _ = _run(["--channel", "C0123", "--post"], capsys)
    assert (code, out) == (0, "")
    assert slack_server.requests == [{
        "auth": f"Bearer {TOKEN}",
        "body": {"channel": "C0123", "text": cli.slack_standup.render(standup["payload"])},
    }]


def test_org_and_days_reach_the_gatherer(slack_server, standup, capsys):
    _run(["--channel", "C0123", "--org", "other", "--days", "3"], capsys)
    assert standup["asked"] == [("other", "me", 3)]


def test_the_default_window_is_seven_days(slack_server, standup, capsys):
    _run(["--channel", "C0123"], capsys)
    assert standup["asked"] == [("acme", "me", 7)]


def test_a_github_failure_stops_before_anything_is_printed_or_posted(slack_server, standup, capsys):
    standup["error"] = cli.standup.FetchError("failed to search open PRs in acme")
    code, out, err = _run(["--channel", "C0123", "--post"], capsys)
    assert code == 69
    assert out == ""
    assert "failed to search open PRs in acme" in err
    assert slack_server.requests == []


def test_an_unresolvable_org_is_a_usage_error_and_gathers_nothing(slack_server, standup, monkeypatch, capsys):
    monkeypatch.setattr(cli.standup, "resolve_org", lambda _cwd, _org: None)
    code, out, err = _run(["--channel", "C0123", "--post"], capsys)
    assert code == 2
    assert out == ""
    assert "--org" in err
    assert standup["asked"] == []
    assert slack_server.requests == []


def test_an_empty_inventory_posts_the_fixed_line(slack_server, standup, capsys):
    standup["payload"] = empty_payload()
    code, _, _ = _run(["--channel", "C0123", "--post"], capsys)
    assert code == 0
    assert slack_server.requests[0]["body"]["text"] == "No open or landed PRs."


def test_a_standup_over_the_cap_is_refused_and_not_split(slack_server, standup, capsys):
    standup["payload"]["buckets"]["landed"][0]["title"] = "x" * slack.mrkdwn.MAX_LENGTH
    code, out, err = _run(["--channel", "C0123", "--post"], capsys)
    assert code == 2
    assert out == ""
    assert "workbench-slack standup:" in err
    assert slack_server.requests == []


def test_a_slack_refusal_is_reported_under_the_standup_command_name(slack_server, standup, capsys):
    slack_server.script = ("slack_error", "channel_not_found")
    code, _, err = _run(["--channel", "C0123", "--post"], capsys)
    assert code == 1
    assert err.startswith("workbench-slack standup:")
    assert "channel_not_found" in err


def test_post_without_a_token_fails_before_any_request(slack_server, standup, monkeypatch, capsys):
    monkeypatch.delenv("SLACK_BOT_TOKEN", raising=False)
    code, _, err = _run(["--channel", "C0123", "--post"], capsys)
    assert code == 1
    assert "SLACK_BOT_TOKEN" in err
    assert slack_server.requests == []


def test_a_channel_is_required(standup):
    with pytest.raises(SystemExit) as excinfo:
        cli.workbench_slack_standup.main(["--post"])
    assert excinfo.value.code == 2
