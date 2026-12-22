"""slack.post and slack.mrkdwn: one request per call, and every way it can end named."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import core.timeouts  # noqa: E402
import slack.mrkdwn  # noqa: E402
import slack.post  # noqa: E402
from slack_support import TOKEN, closed_port_url, slack_server  # noqa: E402,F401


def _post(text: str = "hello", **kwargs) -> slack.post.PostResult:
    return slack.post.post("C0123", text, TOKEN, **kwargs)


def test_an_accepted_message_is_ok_and_carries_the_token_channel_and_text(slack_server):
    result = _post("standup text")
    assert result.outcome == "ok"
    assert result.ok
    assert slack_server.requests == [
        {"auth": f"Bearer {TOKEN}", "body": {"channel": "C0123", "text": "standup text"}},
    ]


def test_slack_refusing_with_ok_false_keeps_its_error_string(slack_server):
    slack_server.script = ("slack_error", "channel_not_found")
    result = _post()
    assert result.outcome == "rejected"
    assert result.detail == "channel_not_found"
    assert not result.ok


def test_a_400_is_rejected_with_the_status(slack_server):
    slack_server.script = ("status", 400, {})
    result = _post()
    assert (result.outcome, result.detail) == ("rejected", "400")


def test_a_429_is_rate_limited_with_the_parsed_retry_after(slack_server):
    slack_server.script = ("status", 429, {"Retry-After": "30"})
    result = _post()
    assert result.outcome == "rate_limited"
    assert result.retry_after == 30


def test_a_429_without_a_usable_retry_after_has_none(slack_server):
    slack_server.script = ("status", 429, {"Retry-After": "soon"})
    assert _post().retry_after is None


def test_a_503_is_a_server_error(slack_server):
    slack_server.script = ("status", 503, {})
    result = _post()
    assert (result.outcome, result.detail) == ("server_error", "503")


def test_a_closed_port_is_unreachable_and_nothing_was_sent():
    result = _post(endpoint=closed_port_url())
    assert result.outcome == "unreachable"


def test_a_connection_closed_after_the_request_is_no_answer(slack_server):
    slack_server.script = ("close",)
    result = _post()
    assert result.outcome == "no_answer"
    assert len(slack_server.requests) == 1


def test_a_stalled_answer_is_no_answer(slack_server, monkeypatch):
    monkeypatch.setattr(core.timeouts, "NETWORK", 0.3)
    slack_server.script = ("sleep", 2)
    assert _post().outcome == "no_answer"


@pytest.mark.parametrize("body", [b"not json", b"[]", b"{}"])
def test_a_200_that_is_not_slacks_answer_is_no_answer(slack_server, body):
    slack_server.script = ("body", body)
    result = _post()
    assert (result.outcome, result.detail) == ("no_answer", "unreadable response")


def test_a_token_that_cannot_be_a_header_is_rejected_without_a_request(slack_server):
    bad = "xoxb-bad\nX-Injected: 1"
    result = slack.post.post("C0123", "hi", bad)
    assert (result.outcome, result.detail) == ("rejected", "token is not a valid header value")
    assert slack_server.requests == []
    assert "Injected" not in repr(result)


def test_an_empty_token_is_rejected_without_a_request(slack_server):
    assert slack.post.post("C0123", "hi", "").outcome == "rejected"
    assert slack_server.requests == []


def test_the_endpoint_argument_overrides_the_module_constant(slack_server, monkeypatch):
    monkeypatch.setattr(slack.post, "ENDPOINT", closed_port_url())
    assert _post(endpoint=slack_server.url).outcome == "ok"


def test_the_module_constant_is_read_when_the_call_is_made(slack_server):
    # The fixture patched ENDPOINT after import; a default bound at definition time
    # would still point at Slack and fail here.
    assert slack.post.ENDPOINT == slack_server.url
    assert _post().outcome == "ok"


@pytest.mark.parametrize("script", [
    ("ok",), ("slack_error", "invalid_auth"), ("status", 429, {"Retry-After": "5"}),
    ("status", 500, {}), ("close",), ("body", b"nope"),
])
def test_the_token_is_in_no_result_field_or_repr(slack_server, script):
    slack_server.script = script
    result = _post()
    assert TOKEN not in repr(result)
    assert TOKEN not in result.detail


def test_the_token_is_in_no_unreachable_result():
    result = _post(endpoint=closed_port_url())
    assert TOKEN not in repr(result)


def test_a_message_exactly_at_the_cap_is_within_it_and_one_past_is_not():
    assert slack.mrkdwn.within_cap("x" * slack.mrkdwn.MAX_LENGTH)
    assert not slack.mrkdwn.within_cap("x" * (slack.mrkdwn.MAX_LENGTH + 1))


def test_the_cap_is_forty_thousand_characters():
    assert slack.mrkdwn.MAX_LENGTH == 40_000
