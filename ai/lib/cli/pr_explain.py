"""`pr explain`: plain-English Before / After PR summary as JSON.

Exit codes, remote writes and examples are `CONTRACT` below.
"""

# doc-group: cli

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import agent.backend
import agent.phases
import config.workbench_config
import core.command_contract
import core.errors
import core.log
import core.proc
import core.report
import core.serde
import core.trail
import gh.client
import gh.pr_pages
import pr.context
import review.explain
from core.exit_codes import ExitCode
from core.phases import Phase
from core.tool_parser import EXIT_USAGE, ToolParser

SCRIPT = "pr explain"
SCHEMA_VERSION = 1


CONTRACT = core.command_contract.CommandContract(
    summary=(
        "Explain a pull request's before/after behavior in plain English (JSON). "
        "Requires --json and a PR target (--pr); --out FILE writes the document "
        "to FILE atomically instead of stdout. --repo-dir and --pr are global flags."
    ),
    groups=(
        core.command_contract.FlagGroup("Output", ("--json", "--out")),
    ),
    remote_effects=(),
    exits=(
        core.command_contract.ExitOutcome(
            ExitCode.OK, "the explanation printed, or written to --out"),
        core.command_contract.ExitOutcome(
            ExitCode.FAILURE,
            "GitHub metadata could not be read, explanation failed, or --out "
            "could not be written (prior --out contents are preserved)",
        ),
        core.command_contract.ExitOutcome(
            ExitCode.USAGE,
            "no --json, no PR target, or a blank --out path",
        ),
    ),
    examples=(
        core.command_contract.Example(
            "pr --pr 42 explain --json",
            "print a plain-English before/after summary for PR 42",
        ),
        core.command_contract.Example(
            "pr --repo-dir /path/to/wt --pr 42 explain --json --out /tmp/explain.json",
            "write the summary atomically to /tmp/explain.json",
        ),
    ),
    json_output=core.command_contract.JsonOutput(
        shape="schema 1: repo, number, head_sha, model, generated_at, tldr, before, after",
    ),
    notes=(
        "Writes nothing remotely and holds no repo lock. --repo-dir and --pr are "
        "global flags. Fail-closed: unusable model output exits non-zero and "
        "leaves --out untouched.",
    ),
)


def build_parser() -> ToolParser:
    """This command's parser; `pr` reads it for arity and `pr explain --help`."""
    parser = ToolParser(
        prog=SCRIPT,
        description="Explain a pull request's before/after behavior in plain English (JSON)",
    )
    parser.add_argument(
        "--json", action="store_true",
        help="Print the explanation as JSON",
    )
    parser.add_argument(
        "--out", metavar="FILE", default=None,
        help="Write the JSON to FILE atomically instead of printing it",
    )
    return parser


def _load_context(
    ctx: pr.context.ResolvedContext,
    wt: Path,
) -> review.explain.ExplainContext | None:
    """Fetch PR metadata and filtered diff from GitHub."""
    data = gh.client.pr_view(
        ctx.pr_number, "title", "body", "headRefOid", "changedFiles", "files",
        repo=ctx.repo, cwd=str(wt),
    )
    if not data or not data.get("headRefOid"):
        core.log.error(f"failed to fetch PR #{ctx.pr_number} from {ctx.repo}")
        return None
    found = gh.pr_pages.complete_pr_files(ctx.repo, ctx.pr_number, data)
    if not found.complete:
        core.log.error(
            f"failed to fetch all changed files for PR #{ctx.pr_number} from {ctx.repo}",
        )
        return None
    files = tuple(f["path"] for f in found.files)
    diff_res = gh.client.api(
        f"repos/{ctx.repo}/pulls/{ctx.pr_number}",
        headers={"Accept": "application/vnd.github.v3.diff"},
    )
    if not diff_res.ok:
        core.log.warn(core.proc.failure_message(
            "Failed to get diff from API — explanation will use an empty diff",
            diff_res,
        ))
        raw_diff = ""
    else:
        raw_diff = diff_res.stdout
    gen = review.explain.generated_paths(wt, files)
    filtered = review.explain.filter_and_cap_diff(raw_diff, gen)
    return review.explain.ExplainContext(
        repo=ctx.repo,
        number=ctx.pr_number,
        head_sha=data["headRefOid"],
        title=data.get("title") or "",
        body=data.get("body") or "",
        files=files,
        diff=filtered.diff,
        generated_count=filtered.generated_count,
        truncated=filtered.truncated,
    )


def _explain_models(cfg: config.workbench_config.WorkbenchConfig):
    chain = agent.phases.phase_chain(Phase.EXPLAIN, None, cfg)
    return {Phase.EXPLAIN: chain} if chain else {}


def cmd_explain(
    argv: list[str],
    ctx: pr.context.ResolvedContext,
    *,
    original_repo_dir: str | None = None,
    trail=None,
    **_kw,
) -> int:
    """Parse *argv* and emit or write the schema-1 PR explanation."""
    args = build_parser().parse_args(argv)
    if not args.json:
        core.log.error(f"{SCRIPT} needs --json")
        return EXIT_USAGE
    if args.out is not None and not args.out.strip():
        core.log.error(f"{SCRIPT} needs a non-empty --out path")
        return EXIT_USAGE
    if ctx.pr_number is None or not ctx.repo:
        core.log.error(f"{SCRIPT} needs a PR target (--pr)")
        return EXIT_USAGE
    wt = ctx.worktree_root
    if wt is None and original_repo_dir:
        wt = Path(original_repo_dir)
    if wt is None:
        core.log.error(f"{SCRIPT} needs a checkout")
        return ExitCode.FAILURE
    if trail is None:
        trail = core.trail.Trail.start(SCRIPT, {}, record=False)
    try:
        agent.phases.reject_removed_provider_env()
        cfg = config.workbench_config.load_config_or_default(wt)
        models = _explain_models(cfg)
        if not agent.backend.preflight(models, trail, str(wt)):
            return ExitCode.FAILURE
        explain_ctx = _load_context(ctx, wt)
        if explain_ctx is None:
            return ExitCode.FAILURE
        explained = review.explain.explain_pr(explain_ctx, cwd=wt, config=cfg)
    except (config.workbench_config.ConfigError, core.errors.OperatorError) as exc:
        core.log.error(str(exc))
        return ExitCode.FAILURE

    document = {
        "schema": SCHEMA_VERSION,
        "repo": explain_ctx.repo,
        "number": explain_ctx.number,
        "head_sha": explain_ctx.head_sha,
        "model": explained.model,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "tldr": explained.tldr,
        "before": list(explained.before),
        "after": list(explained.after),
    }
    if args.out is None:
        core.report.emit_json(document, compact=True)
        return 0
    try:
        core.serde.write_json(Path(args.out), document)
    except OSError as exc:
        core.log.error(
            f"{SCRIPT} could not write --out {args.out}: {exc.strerror or exc}",
        )
        return ExitCode.FAILURE
    return 0
