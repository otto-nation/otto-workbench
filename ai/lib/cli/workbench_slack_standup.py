"""``workbench-slack standup`` — post the standup inventory of your PRs to a Slack channel.

```
workbench-slack standup [--org ORG] [--days N] --channel C0123 [--post]
```

Gathers what `standup` gathers (`cli.standup.gather`: your open PRs in one org, bucketed, plus
what merged in the last `--days`), renders it as Slack mrkdwn (`cli.slack_standup`), and prints
it, or with `--post` posts it. The default org is the owner of the current directory's repo.
A GitHub failure while gathering stops the command before anything is rendered, printed or
posted: a partial inventory is never sent as a complete one. See `cli.workbench_slack` for
setup and the exit table; this command adds exit 69 for that GitHub failure.
"""

# doc-group: cli

from __future__ import annotations

import argparse
import sys

import cli.slack_standup
import cli.standup
import cli.workbench_slack_post
from core.exit_codes import ExitCode

SCRIPT = "workbench-slack standup"


def build_parser() -> argparse.ArgumentParser:
    """The `workbench-slack standup` parser, for `main` and prose-ref validation."""
    parser = argparse.ArgumentParser(
        prog=SCRIPT,
        description="Post your PR standup to a Slack channel. A dry run unless --post is given.",
    )
    parser.add_argument("--channel", required=True, help="the channel ID to post to, e.g. C0123456789")
    parser.add_argument("--org", help="GitHub org (default: owner of the current directory's repo)")
    parser.add_argument("--days", type=int, default=7, help="merged-since window in days (default: 7)")
    parser.add_argument("--post", action="store_true",
                        help="send it (default: print the message and send nothing)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    org = cli.standup.resolve_org(None, args.org)
    if not org:
        print(f"{SCRIPT}: could not resolve a GitHub org from the current directory; pass --org",
              file=sys.stderr)
        return ExitCode.USAGE
    try:
        payload = cli.standup.gather(org, cli.standup.resolve_author(), args.days)
    except cli.standup.FetchError as exc:
        print(f"{SCRIPT}: {exc}", file=sys.stderr)
        return ExitCode.UNAVAILABLE
    return cli.workbench_slack_post.publish(
        args.channel, cli.slack_standup.render(payload), args.post, SCRIPT)
