"""`pr focus`: expand terse review-focus text with the deep model, as JSON.

Exit codes, remote writes and examples are `CONTRACT` below.
"""

# doc-group: cli

from __future__ import annotations

from pathlib import Path

import agent.backend
import agent.phases
import config.workbench_config
import core.command_contract
import core.errors
import core.log
import core.report
import core.serde
import core.trail
import gh.client
import gh.pr_pages
import pr.context
import review.collect
import review.focus
import review.focus_expand
from core.exit_codes import ExitCode
from core.phases import Phase
from core.tool_parser import EXIT_USAGE, ToolParser

SCRIPT = "pr focus"
SCHEMA_VERSION = 1


CONTRACT = core.command_contract.CommandContract(
    summary=(
        "Expand a terse review focus into a thorough prompt (JSON). "
        "Requires --json and one --focus / --focus-file; --out FILE writes the "
        "document to FILE instead of stdout. "
        "--repo-dir and --pr are global flags."
    ),
    groups=(
        core.command_contract.FlagGroup("Steering", ("--focus", "--focus-file")),
        core.command_contract.FlagGroup("Output", ("--json", "--out")),
    ),
    remote_effects=(),
    exits=(
        core.command_contract.ExitOutcome(
            ExitCode.OK, "the expanded focus printed, or written to --out"),
        core.command_contract.ExitOutcome(
            ExitCode.FAILURE,
            "GitHub or git metadata could not be read, expansion failed, or "
            "--out could not be written (nothing is left at --out)",
        ),
        core.command_contract.ExitOutcome(
            ExitCode.USAGE,
            "no --json, not exactly one --focus / --focus-file, a blank "
            "--out, or the focus text is empty, oversized or unreadable",
        ),
    ),
    examples=(
        core.command_contract.Example(
            "pr --pr 42 focus --focus 'auth races' --json",
            "expand against PR 42's title, body, and changed files",
        ),
        core.command_contract.Example(
            "pr focus --focus-file notes.md --json",
            "expand against the current branch's local change",
        ),
    ),
    json_output=core.command_contract.JsonOutput(
        shape="schema 1: focus, model",
    ),
    notes=(
        "Writes nothing remotely. --repo-dir and --pr are global flags. "
        "stdout is {schema, focus, model}; with --out that document goes to "
        "FILE (a sibling temp file, then an atomic replace) and stdout stays "
        "empty. Fail-closed: unusable model output is an error, not the raw "
        "text, and a failed run writes nothing to FILE.",
    ),
)


def build_parser() -> ToolParser:
    """This command's parser; `pr` reads it for arity and for `pr focus --help`."""
    parser = ToolParser(
        prog=SCRIPT,
        description="Expand a terse review focus into a thorough prompt (JSON)",
    )
    review.focus.add_focus_args(parser, carry_forward=False)
    parser.add_argument(
        "--json", action="store_true",
        help="Print the expanded focus as JSON",
    )
    parser.add_argument(
        "--out", metavar="FILE", default=None,
        help="Write the JSON to FILE atomically instead of printing it",
    )
    return parser


def _load_context(
    ctx: pr.context.ResolvedContext,
    wt: Path | None,
) -> review.focus_expand.FocusContext | None:
    """PR title/body/files from GitHub, or the local branch when there is no PR."""
    if ctx.pr_number is not None and ctx.repo:
        data = gh.client.pr_view(
            ctx.pr_number, "title", "body", "changedFiles", "files", repo=ctx.repo,
            cwd=str(wt) if wt is not None else None,
        )
        if not data:
            core.log.error(
                f"failed to fetch PR #{ctx.pr_number} from {ctx.repo}",
            )
            return None
        found = gh.pr_pages.complete_pr_files(ctx.repo, ctx.pr_number, data)
        if not found.complete:
            core.log.error(
                f"failed to fetch all changed files for PR #{ctx.pr_number} from {ctx.repo}",
            )
            return None
        files = tuple(f["path"] for f in found.files)
        return review.focus_expand.FocusContext(
            title=data.get("title") or "",
            body=data.get("body") or "",
            files=files,
        )
    if wt is None:
        core.log.error(f"{SCRIPT} needs a checkout")
        return None
    meta = review.collect.fetch_branch_metadata(str(wt), ctx.base or None)
    return review.focus_expand.FocusContext.from_pr_metadata(meta)


def _focus_models(cfg: config.workbench_config.WorkbenchConfig):
    chain = agent.phases.phase_chain(Phase.FOCUS, None, cfg)
    return {Phase.FOCUS: chain} if chain else {}


def cmd_focus(
    argv: list[str],
    ctx: pr.context.ResolvedContext,
    *,
    original_repo_dir: str | None = None,
    trail=None,
    **_kw,
) -> int:
    """Parse *argv* and emit the expanded focus for *ctx*."""
    args = build_parser().parse_args(argv)
    if not args.json:
        core.log.error(f"{SCRIPT} needs --json")
        return EXIT_USAGE
    # Before any work: a blank path would otherwise surface only at the write,
    # after the model call has been paid for.
    if args.out is not None and not args.out.strip():
        core.log.error(f"{SCRIPT} needs a non-empty --out path")
        return EXIT_USAGE
    try:
        texts = review.focus.operator_texts(args)
        if len(texts) != 1:
            core.log.error(f"{SCRIPT} needs exactly one --focus or --focus-file")
            return EXIT_USAGE
        review.focus.operator_areas(texts)
    except review.focus.FocusInputError as exc:
        core.log.error(str(exc))
        return EXIT_USAGE
    wt = ctx.worktree_root
    if wt is None and ctx.pr_number is not None and original_repo_dir:
        wt = Path(original_repo_dir)
    if wt is None:
        core.log.error(f"{SCRIPT} needs a checkout")
        return ExitCode.FAILURE
    if trail is None:
        trail = core.trail.Trail.start(SCRIPT, {}, record=False)
    try:
        agent.phases.reject_removed_provider_env()
        cfg = config.workbench_config.load_config_or_default(wt)
        models = _focus_models(cfg)
        if not agent.backend.preflight(models, trail, str(wt)):
            return ExitCode.FAILURE
        focus_ctx = _load_context(ctx, wt)
        if focus_ctx is None:
            return ExitCode.FAILURE
        expanded = review.focus_expand.expand_focus_text(
            texts[0], focus_ctx,
            cwd=wt, repo=ctx.repo or None,
            pr=str(ctx.pr_number) if ctx.pr_number is not None else None,
            config=cfg,
            trail=trail,
        )
    except review.focus_expand.FocusExpandError as exc:
        if exc.artifact is not None:
            core.log.dim(f"full output: {exc.artifact}")
        core.log.error(str(exc))
        return ExitCode.FAILURE
    except (config.workbench_config.ConfigError, core.errors.OperatorError) as exc:
        core.log.error(str(exc))
        return ExitCode.FAILURE
    document = {
        "schema": SCHEMA_VERSION,
        "focus": expanded.text,
        "model": expanded.model,
    }
    if args.out is None:
        core.report.emit_json(document, compact=True)
        return 0
    try:
        core.serde.write_json(Path(args.out), document)
    except OSError as exc:
        core.log.error(f"{SCRIPT} could not write --out {args.out}: {exc.strerror or exc}")
        return ExitCode.FAILURE
    return 0
