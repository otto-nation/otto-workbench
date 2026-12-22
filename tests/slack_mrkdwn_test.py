"""slack.mrkdwn: the escaping and link helpers that keep PR text from becoming Slack markup."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import slack.mrkdwn  # noqa: E402


def test_each_markup_character_is_escaped_to_its_entity():
    assert slack.mrkdwn.escape("a & b < c > d") == "a &amp; b &lt; c &gt; d"


def test_an_ampersand_is_escaped_first_so_an_entity_is_not_double_escaped_into_markup():
    assert slack.mrkdwn.escape("&lt;") == "&amp;lt;"


def test_a_channel_mention_comes_out_inert():
    assert slack.mrkdwn.escape("<!here> <@U123> <#C1|general>") == (
        "&lt;!here&gt; &lt;@U123&gt; &lt;#C1|general&gt;")


def test_plain_text_is_unchanged():
    assert slack.mrkdwn.escape("Fix the flaky test (#12)") == "Fix the flaky test (#12)"


def test_a_link_pairs_the_url_with_an_escaped_label():
    assert slack.mrkdwn.link("https://github.com/o/r/pull/1", "Fix <b> & more") == (
        "<https://github.com/o/r/pull/1|Fix &lt;b&gt; &amp; more>")


def test_a_label_holding_a_closing_angle_cannot_end_the_link_early():
    link = slack.mrkdwn.link("https://x/1", "a>b")
    assert link == "<https://x/1|a&gt;b>"
    assert link.count(">") == 1


def test_a_label_holding_a_newline_is_flattened_to_one_line():
    assert slack.mrkdwn.link("https://x/1", "line one\n  line two\t!") == "<https://x/1|line one line two !>"


def test_a_heading_is_bold():
    assert slack.mrkdwn.heading("CI failures") == "*CI failures*"
