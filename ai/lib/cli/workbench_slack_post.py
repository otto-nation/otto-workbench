"""``workbench-slack post`` — post a message to a Slack channel.

```
workbench-slack post --channel C0123 (--text TEXT | --file PATH) [--post]
```

The text is sent as written: the caller owns its `mrkdwn`. Without `--post` it prints the
text and makes no request. With `--post` it reads `SLACK_BOT_TOKEN` and makes one request.
A message over Slack's length cap is refused rather than split. See `cli.workbench_slack`
for setup and the exit table.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import slack.mrkdwn
import slack.post
from core.exit_codes import ExitCode

SCRIPT = "workbench-slack post"
TOKEN_ENV = "SLACK_BOT_TOKEN"

# The exit each non-ok outcome maps to. no_answer is FAILURE, not UNAVAILABLE: the
# request went out and the message may have landed, and UNAVAILABLE ("nothing ran")
# or TEMPFAIL ("retry later") would invite a re-run that posts twice.
_EXITS = {
    slack.post.Outcome.REJECTED: ExitCode.FAILURE,
    slack.post.Outcome.NO_ANSWER: ExitCode.FAILURE,
    slack.post.Outcome.RATE_LIMITED: ExitCode.TEMPFAIL,
    slack.post.Outcome.SERVER_ERROR: ExitCode.UNAVAILABLE,
    slack.post.Outcome.UNREACHABLE: ExitCode.UNAVAILABLE,
}


def build_parser() -> argparse.ArgumentParser:
    """The `workbench-slack post` parser, for `main` and prose-ref validation."""
    parser = argparse.ArgumentParser(
        prog=SCRIPT,
        description="Post a message to a Slack channel. A dry run unless --post is given.",
    )
    parser.add_argument("--channel", required=True, help="the channel ID to post to, e.g. C0123456789")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--text", help="the message, in Slack mrkdwn")
    source.add_argument("--file", help="a file holding the message, in Slack mrkdwn")
    parser.add_argument("--post", action="store_true",
                        help="send it (default: print the message and send nothing)")
    return parser


def message_text(args: argparse.Namespace) -> str | None:
    """The message from `--text` or `--file`; None when the file cannot be read."""
    if args.text is not None:
        return args.text
    try:
        return Path(args.file).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"{SCRIPT}: cannot read {args.file}: {type(exc).__name__}", file=sys.stderr)
        return None


def send(channel: str, text: str, script: str = SCRIPT) -> int:
    """Post *text* to *channel* with the token from the environment and return the exit status."""
    token = os.environ.get(TOKEN_ENV, "")
    if not token:
        print(f"{script}: {TOKEN_ENV} is not set; --post needs a Slack bot token", file=sys.stderr)
        return ExitCode.FAILURE
    result = slack.post.post(channel, text, token)
    if result.ok:
        return ExitCode.OK
    print(f"{script}: {_failure_line(result)}", file=sys.stderr)
    return _EXITS[result.outcome]


def _failure_line(result: slack.post.PostResult) -> str:
    detail = f" ({result.detail})" if result.detail else ""
    if result.outcome is slack.post.Outcome.RATE_LIMITED:
        wait = f"Retry-After {result.retry_after}s" if result.retry_after is not None else "no Retry-After given"
        return f"Slack rate-limited the request, {wait}; nothing was posted"
    if result.outcome is slack.post.Outcome.NO_ANSWER:
        return (f"the request was sent and no readable answer came back{detail}; the message may "
                "have been posted, so check the channel before running this again")
    if result.outcome is slack.post.Outcome.REJECTED:
        return f"Slack refused the message{detail}; nothing was posted"
    return f"Slack could not be reached or failed{detail}; nothing was posted"


def publish(channel: str, text: str, post: bool, script: str = SCRIPT) -> int:
    """Refuse a message over Slack's cap, else print it (a dry run) or send it, and return the exit status.

    The one path every `workbench-slack` command ends in, so the cap, the dry run and the
    outcome-to-exit mapping cannot differ between commands. *script* names the command in messages.
    """
    if not slack.mrkdwn.within_cap(text):
        print(f"{script}: the message is {len(text)} characters; Slack keeps at most "
              f"{slack.mrkdwn.MAX_LENGTH}", file=sys.stderr)
        return ExitCode.USAGE
    if not post:
        print(text)
        return ExitCode.OK
    return send(channel, text, script)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    text = message_text(args)
    if text is None:
        return ExitCode.USAGE
    if not text.strip():
        print(f"{SCRIPT}: the message is empty", file=sys.stderr)
        return ExitCode.USAGE
    return publish(args.channel, text, args.post)
