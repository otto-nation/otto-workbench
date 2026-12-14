"""`pr review`'s mutually-exclusive mode flags, and what each one does.

The table and the handlers it names, in one importable module. They were
written inside `ai/bin/pr`, where `review`'s need — the one command declaration
an argv resolves rather than a constant — could not be stated anywhere a
library module could read it. `cli.registry` imports `need_for` from here for
exactly that reason.

`--post` and `--repair` call `review-post` and `review-rebuild` in this
process, through `core.publishing.call_entry_point` — the seam itself rather
than `cli.dispatch`, which wraps it. These two build their own argv and want
only the call, and reaching for the dispatcher would close a cycle:
`cli.registry` imports this module for the one need an argv resolves.

Both are direct `core.publishing.call_entry_point` calls. `--repair` does not
read the rebuild's stdout; the domain is synced from the file the rebuild
produced.

Handlers still take `bin_dir`. Nothing in this module spawns any more, but the
handlers share one signature and `summary` never needed it either; the parameter
is the mode-handler contract rather than a path any of them uses today.
"""

# doc-group: cli

import argparse
import copy
import json
import sys
from collections.abc import Sequence
from pathlib import Path

import cli.needs
from cli.needs import NONE as _NONE
from cli.needs import NO_LOCK, Need, ReviewMode
import core.log
import core.publishing
from core.serde import load_file as serde_load_file
from core.tool_parser import EXIT_USAGE
import pr.context
from pr.review_sync import sync_review_domain
from pr.state import PostedAs, PostEvent, PostTracking
from pr.target import display_repo
import review.listing
from review.paths import FILENAME_POST_SESSION, find_review_file, read_review_meta, review_file_path
import review.publish
from review.posting import PUBLISH_CHOICES, PUBLISH_VERDICT, ReviewEvent, write_post_tracking
from review.store import read_review
from review.summary import build_review_summary, json_summary


def post(argv: list[str], ctx: pr.context.ResolvedContext, *,
         bin_dir: Path, **_kw) -> int:
    """Post an existing review directly to GitHub via review-post."""
    pr_num = str(ctx.pr_number) if ctx.pr_number else None
    if not pr_num:
        core.log.error("Cannot determine PR number")
        return 1

    review_path = find_review_file(ctx.repo, pr_num)
    if not review_path:
        core.log.error(
            f"No review file found for {display_repo(ctx.repo, ctx.host)}#{pr_num}")
        core.log.dim("Run: pr review")
        return 1

    post_argv = ["--pr", pr_num, "--review-file", str(review_path)]
    # What this run is publishing for. The review file is found by PR number
    # while the run lock keys on the branch, so naming the branch is what lets
    # review-post tell this run's review from one written by a run the lock
    # never made contend with it.
    if ctx.branch:
        post_argv += ["--expect-ref", ctx.branch]
    post_argv += argv
    return core.publishing.call_entry_point("cli.review_post:main", post_argv)


def publish(argv: list[str], ctx: pr.context.ResolvedContext, *,
            bin_dir: Path, **_kw) -> int:
    """Publish the draft recorded for the latest review as EVENT."""
    parser = argparse.ArgumentParser(
        prog="pr review --publish", add_help=False, allow_abbrev=False,
    )
    parser.add_argument(
        "--publish", choices=PUBLISH_CHOICES, required=True,
    )
    known, _rest = parser.parse_known_args(list(argv))
    # An explicit event is typed here; `verdict` stays itself until the draft's
    # PR and stored review are read.
    requested = known.publish if known.publish == PUBLISH_VERDICT else ReviewEvent(known.publish)

    pr_num = str(ctx.pr_number) if ctx.pr_number else None
    if not pr_num:
        core.log.error("Cannot determine PR number")
        return 1

    review_path = find_review_file(ctx.repo, pr_num)
    if not review_path:
        core.log.error(
            f"No review file found for {display_repo(ctx.repo, ctx.host)}#{pr_num}")
        core.log.dim("Run: pr review")
        return 1

    outcome = review.publish.publish_draft(
        ctx.repo, pr_num, str(review_path), requested,
    )
    return 0 if outcome.ok else 1


def _sync_recorded_review(ctx: pr.context.ResolvedContext, pr_num: str,
                          review_path: Path) -> None:
    """Stamp the domain from a stored review; a stale directory is a no-op."""
    report = build_review_summary(ctx.repo, pr_num, str(review_path))
    if report is None:
        return
    sync_review_domain(ctx, report)


def repair(argv: list[str], ctx: pr.context.ResolvedContext, *,
           bin_dir: Path, **_kw) -> int:
    """Repair broken review artifacts via summary or rebuild."""
    pr_num = str(ctx.pr_number) if ctx.pr_number else None
    if not pr_num:
        core.log.error("Cannot determine PR number")
        return 1

    review_path = find_review_file(ctx.repo, pr_num)
    # A directory with review.md but no review.json is stale: the store
    # answers None, the same as a missing review. Rebuild rather than
    # returning 0 with nothing written.
    if review_path and read_review(review_path) is not None:
        _sync_recorded_review(ctx, pr_num, review_path)
        return 0

    if review_path:
        core.log.info(f"{review_path} predates review.json — rebuilding...")
    else:
        core.log.info("No review file found, trying rebuild...")
    review_dir = (
        review_path.parent if review_path
        else review_file_path(ctx.repo, pr_num).parent
    )
    if not review_dir.is_dir():
        core.log.error(f"No review directory found: {review_dir}")
        return 1

    rc = core.publishing.call_entry_point(
        "cli.review_rebuild:main",
        ["--review-dir", str(review_dir), "--pr", pr_num] + list(argv),
    )
    if rc != 0:
        return rc

    # The rebuild writes review.json, meta.json and the rendered review.md
    # through the store, and says nothing on stdout. This used to
    # capture its output and grep it for a `REVIEW_SUMMARY:` marker — a
    # protocol whose only writer was `review`, so on this path it
    # parsed a string nothing emitted and silently updated nothing. The
    # domain is synced from the file the rebuild just wrote instead, which is
    # the same thing `repair` does above when a review file already exists.
    review_path = find_review_file(ctx.repo, pr_num)
    if review_path:
        _sync_recorded_review(ctx, pr_num, review_path)
    return 0


def summary(argv: list[str], ctx: pr.context.ResolvedContext, **_kw) -> int:
    """Output JSON summary of an existing review."""
    pr_num = str(ctx.pr_number) if ctx.pr_number else None
    if not pr_num:
        core.log.error("Cannot determine PR number")
        return 1

    review_path = find_review_file(ctx.repo, pr_num)
    if not review_path:
        core.log.error(
            f"No review file found for {display_repo(ctx.repo, ctx.host)}#{pr_num}")
        return 1

    print(json_summary(ctx.repo, pr_num, str(review_path)))
    return 0


def dismiss(argv: list[str], ctx: pr.context.ResolvedContext, **_kw) -> int:
    """Record the PR's latest review run as dismissed: answered, and not posted.

    Local only. Dismissing is the operator deciding this run will not be
    published; GitHub has nothing to hear about it. Refused for a run already
    posted, since dismiss means "not posting this run", not "undo a post".
    """
    pr_num = str(ctx.pr_number) if ctx.pr_number else None
    if not pr_num:
        core.log.error("Cannot determine PR number")
        return 1
    review_path = find_review_file(ctx.repo, pr_num)
    if not review_path:
        core.log.error(
            f"No review file found for {display_repo(ctx.repo, ctx.host)}#{pr_num}")
        return 1
    existing = serde_load_file(PostTracking, review_path.parent / FILENAME_POST_SESSION)
    if existing and existing.status == PostEvent.DISMISSED.value:
        core.log.info("This review run is already dismissed")
        return 0
    if existing and existing.pending:
        core.log.error(
            "A draft of this run is on GitHub; dismiss applies to an unposted run")
        return 1
    if existing:
        core.log.error(f"This review run was already posted ({existing.status}); "
                       "dismiss applies to an unposted run")
        return 1
    meta = read_review_meta(review_path.parent)
    write_post_tracking(str(review_path), PostTracking(
        posted_as=PostedAs.NOTHING.value, status=PostEvent.DISMISSED.value,
        review_sha=meta.head_sha,
    ))
    core.log.info(f"Dismissed the review of {display_repo(ctx.repo, ctx.host)}#{pr_num}")
    return 0


def listing(argv: list[str], _ctx: pr.context.ResolvedContext, *,
            schema_version: int | None = None, **_kw) -> int:
    """List every review in the user's state root.

    The contract other repos read review state through — see
    `ai/lib/review/listing.py` for what a row carries and why it is a query
    rather than a path they derive.

    Two audiences, told apart by the handshake. With `--schema-version` this is
    a consumer, and the versioned document goes to stdout. Without it this is a
    person, and the table goes to stderr with stdout left empty — so a consumer
    that forgets the handshake gets a parse failure from an empty stream rather
    than a table it half-understands.

    The context is unresolved and the parameter is named for it: `--list`
    declares `ContextDepth.NONE`, so there is no repo, branch, or target here
    and nothing in this function may look for one.
    """
    if_changed = _if_changed_from_argv(argv)
    if if_changed is not None and schema_version is None:
        core.log.error("--if-changed needs --schema-version")
        return EXIT_USAGE
    if schema_version is None:
        print("\n".join(review.listing.render_table(review.listing.rows())),
              file=sys.stderr)
        return 0
    json.dump(review.listing.document(schema_version, if_changed), sys.stdout,
              indent=2)
    print()
    return 0


def _if_changed_from_argv(argv: Sequence[str]) -> str | None:
    """The stamp after `--if-changed`, or None when the flag is absent.

    argparse rather than a scan, so a bare `--if-changed` is a usage error
    instead of an empty stamp that silently reads as "changed".
    """
    parser = argparse.ArgumentParser(prog="pr review --list", add_help=False,
                                     allow_abbrev=False)
    parser.add_argument("--if-changed")
    known, _rest = parser.parse_known_args(list(argv))
    return known.if_changed


# The one mode table. `cli.registry` resolves `review`'s need through it,
# `cmd_review` routes through it, and the two MCP schema helpers derive the
# versioned invocations from it — none of them restates the set of flags.
MODES: dict[str, ReviewMode] = {
    "--post":    ReviewMode(
        post,
        help="Post the existing review to GitHub as a draft (a PENDING review "
             "only you can see); with --publish, post it published"),
    "--publish": ReviewMode(
        publish,
        choices=PUBLISH_CHOICES,
        modifies="--post",
        help="Publish on GitHub as EVENT, or as the event the review's verdict maps to "
             "(`verdict`; a comment on your own PR): with --post, post the existing review "
             "published; alone, publish the draft recorded for the latest review "
             "(refused when none is pending or the PR head moved since it was posted)"),
    "--repair":  ReviewMode(repair, help="Repair broken review artifacts via summary or rebuild"),
    "--summary": ReviewMode(summary, help="Print a JSON summary of an existing review"),
    "--dismiss": ReviewMode(dismiss, help="Record the latest review as dismissed, posting nothing"),
    "--recover": ReviewMode(
        help="Finish a review whose agents failed, at the commit it started from"),
    "--list":    ReviewMode(listing,
                            need=Need(_NONE, update=False, locks=NO_LOCK),
                            schema_versions=review.listing.SCHEMA_VERSIONS,
                            help="List every review in the user's state root"),
}


def reference_parser(base: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """`pr review`'s parser as a reader should see it: *base* plus the modes.

    `review_entry.build_parser` is the `review` binary's parser. Under `pr
    review` every flag in MODES is a mode routed here before that parser runs,
    so `--post` posts an existing review rather than the one being run, and
    `--repair`, `--summary` and `--list` exist only here. The mode's own help
    therefore replaces the binary's for each of them.

    A deep copy, because argparse's `parents=` shares action objects and the
    conflict resolution that replaces `--post` would strip the option string
    off the binary's own parser.
    """
    parser = copy.deepcopy(base)
    parser.prog = "pr review"
    # Each argument group checks conflicts against its own copy of the
    # setting, taken when the group was made, so the parser's alone is not
    # enough.
    for container in (parser, *parser._action_groups):
        container.conflict_handler = "resolve"
    for flag, mode in MODES.items():
        if mode.modifies:
            suffix = (
                f" — a mode, or a modifier of {mode.modifies}; "
                "excludes the other mode flags"
            )
        else:
            suffix = " — a mode; excludes the other mode flags"
        help_text = f"{mode.help}{suffix}"
        if mode.choices:
            parser.add_argument(
                flag, choices=mode.choices, metavar="EVENT", help=help_text,
            )
        else:
            parser.add_argument(flag, action="store_true", help=help_text)
    parser.add_argument(
        "--if-changed", metavar="stamp",
        help="With --list --schema-version: answer {\"unchanged\": true} when no "
             "review changed since the document carrying this stamp",
    )
    return parser


def flags_given(argv: Sequence[str]) -> list[str]:
    """The mode flags in *argv*, in table order."""
    return cli.needs.review_modes(argv, MODES)


def need_for(argv: Sequence[str]) -> Need:
    """`review`'s need, which its mode flag decides."""
    return cli.needs.review_need(argv, MODES)


def flags_prose() -> str:
    """The mode flags as an English list, for the exclusivity error."""
    flags = list(MODES)
    if len(flags) == 1:
        text = flags[0]
    else:
        text = f"{', '.join(flags[:-1])}, and {flags[-1]}"
    if "--publish" in MODES:
        text += "; --publish also modifies --post"
    return text
