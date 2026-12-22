"""cli.slack_standup: the standup payload as Slack mrkdwn, built from rows the real producer makes."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "ai" / "lib"))

import cli.slack_standup  # noqa: E402
import cli.standup  # noqa: E402
from slack_support import empty_payload, raw_pr, sample_payload  # noqa: E402


def _payload_with(*pulls, owed="", repo="o/r") -> dict:
    payload = empty_payload()
    for pull in pulls:
        row = cli.standup.item_from_open(pull, repo, owed=owed)
        payload["buckets"][row["bucket"]].append(row)
    return payload


def test_a_full_payload_renders_to_exactly_this_text_in_bucket_order():
    assert cli.slack_standup.render(sample_payload()) == (
        "*Landed*\n"
        "\u2022 <https://github.com/o/r/pull/9|Done>\n"
        "\n"
        "*Ready for review*\n"
        "\u2022 <https://github.com/o/r/pull/1|Add widget> \u2014 +10/\u22122\n"
        "\n"
        "*CI failures*\n"
        "\u2022 <https://github.com/o/r/pull/2|Fix flake> \u2014 +3/\u22121 \u2014 Lint, Unit"
    )


def test_a_payload_with_no_pr_renders_the_fixed_line():
    assert cli.slack_standup.render(empty_payload()) == "No open or landed PRs."


def test_empty_buckets_leave_no_heading():
    text = cli.slack_standup.render(_payload_with(raw_pr()))
    assert "*Ready for review*" in text
    assert "Landed" not in text
    assert "CI failures" not in text


def test_every_bucket_has_a_heading_so_none_can_be_dropped_silently():
    payload = empty_payload()
    for name in cli.standup.BUCKETS:
        payload["buckets"][name].append({"url": f"https://x/{name}", "title": name})
    text = cli.slack_standup.render(payload)
    assert text.count("*") == 2 * len(cli.standup.BUCKETS)
    assert text.count("\u2022") == len(cli.standup.BUCKETS)


def test_each_failing_check_name_appears_exactly_once():
    pull = raw_pr(statusCheckRollup=[
        {"name": "Lint", "conclusion": "FAILURE"},
        {"name": "Unit", "conclusion": "FAILURE"},
        {"name": "Docs", "conclusion": "SUCCESS"},
    ])
    text = cli.slack_standup.render(_payload_with(pull))
    assert text.count("Lint") == 1
    assert text.count("Unit") == 1
    assert "Docs" not in text


def test_a_failing_check_on_a_draft_is_still_named():
    text = cli.slack_standup.render(_payload_with(
        raw_pr(isDraft=True, statusCheckRollup=[{"name": "Lint", "conclusion": "FAILURE"}])))
    assert "*Still draft (not ready)*" in text
    assert text.endswith("\u2014 Lint")


def test_conflicts_and_failures_are_in_the_blockers_copied_verbatim():
    text = cli.slack_standup.render(_payload_with(raw_pr(
        mergeable="CONFLICTING",
        statusCheckRollup=[{"name": "Lint", "conclusion": "FAILURE"}])))
    assert "*Conflicts and CI failures*" in text
    assert text.endswith("\u2014 conflicts, Lint")


def test_a_title_with_markup_characters_is_escaped_inside_the_link():
    text = cli.slack_standup.render(_payload_with(raw_pr(title="Fix <!here> & <b>x</b>")))
    assert "|Fix &lt;!here&gt; &amp; &lt;b&gt;x&lt;/b&gt;>" in text
    assert "<!here>" not in text


def test_a_landed_row_has_no_diff_suffix():
    payload = sample_payload()
    line = payload["buckets"]["landed"][0]
    assert line["additions"] is None
    assert cli.slack_standup.render(payload).split("\n")[1] == (
        "\u2022 <https://github.com/o/r/pull/9|Done>")


def test_a_row_with_additions_but_no_deletions_writes_only_the_additions():
    payload = _payload_with(raw_pr())
    payload["buckets"]["ready_for_review"][0]["deletions"] = None
    assert "\u2014 +10" in cli.slack_standup.render(payload)
    assert "\u2212" not in cli.slack_standup.render(payload)


def test_owed_approvers_and_commenters_are_appended_verbatim():
    pull = raw_pr(
        reviewDecision="APPROVED",
        latestReviews=[{"author": {"login": "alice"}, "state": "APPROVED"}],
        comments=[{"author": {"login": "bob"}}],
    )
    text = cli.slack_standup.render(_payload_with(pull, owed="1 unresolved thread"))
    assert "*Comments needing to be addressed*" in text
    assert "\u2014 1 unresolved thread \u2014 approved by alice \u2014 comments: bob" in text


@pytest.mark.parametrize("field", ["blockers", "owed", "approved_by", "commented_by"])
def test_row_text_fields_are_escaped(field):
    payload = _payload_with(raw_pr())
    payload["buckets"]["ready_for_review"][0][field] = "x <!channel> y"
    text = cli.slack_standup.render(payload)
    assert "&lt;!channel&gt;" in text
    assert "<!channel>" not in text
