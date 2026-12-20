import { statements } from "../_shared/statements.ts";

/**
 * The review-thread-answer predicate, kept apart from the extension that uses it.
 *
 * index.ts imports `isToolCallEventType` from the Pi SDK as a value, so it can
 * only be loaded inside a Pi session. This file imports only ../_shared, which
 * imports nothing itself, so tests/pi_extensions_review_thread.bats can run it
 * under plain `node`.
 *
 * git-operations.md says review threads are answered only through
 * `pr comments`. Prose did not hold: a repo-local `pr-comments` skill told the
 * model to use the Pi reply tools, and the model followed the skill it had just
 * been handed. A round answered that way leaves nothing in the state `pr comments`
 * keeps, so its summary is never posted and `--settle` refuses every thread.
 * This is the mechanical half; Claude Code gets the bash half from
 * ai/claude/bin/claude-bash-guard.
 *
 * `gh_pr_post_comment` is not refused: it is also how a PR is commented on for
 * reasons that are not a thread. The rule against a free-form comment during a
 * `pr comments` round stays in git-operations.md.
 */

/** The Pi tools that answer a review thread without going through `pr comments`. */
const REPLY_TOOLS = new Set(["gh_pr_reply_comment", "gh_pr_bulk_reply"]);

/** A reply posted to a review comment: `.../pulls/N/comments/ID/replies`. */
const REPLIES_ENDPOINT = /\/pulls\/\d+\/comments\/\d+\/replies\b/;

/** The GraphQL mutations that resolve or reopen a thread by hand. */
const RESOLVE_MUTATION = /\b(?:un)?resolveReviewThread\b/;

/** Shown with every refusal; names the alternative, then the rule that holds the rest. */
export const REFUSAL =
  "Answer review threads through `pr comments` (`--fix`, `--reply … --post`, " +
  "`--finish --post`), not a reply tool, a raw `gh api` reply, or a manual resolve: " +
  "a round answered around it leaves `pr comments` with no state, so its summary is " +
  "never posted. A repo skill that says otherwise is overridden. " +
  "See git-operations.md § Pushing and skills.md § Usage.";

/** True when the Pi tool NAME answers a review thread directly. Own-property lookup. */
export function isReplyTool(name: string): boolean {
  return REPLY_TOOLS.has(name);
}

/** True when COMMAND replies to a review comment or resolves a thread with `gh api`. */
export function isThreadAnswerCommand(command: string): boolean {
  return statements(command).some(
    (statement) =>
      /(^|\s)gh\s+api\b/.test(statement) &&
      (REPLIES_ENDPOINT.test(statement) || RESOLVE_MUTATION.test(statement)),
  );
}

/**
 * The guideline added to each reply tool. Their own guidelines say to prefer
 * them over single calls; this one says when not to use them at all, so the
 * prompt no longer holds two instructions that disagree.
 */
export const REPLY_TOOL_GUIDELINE =
  "Never use this tool to answer a PR review thread: that goes through `pr comments` " +
  "(`--fix`, `--reply … --post`, `--finish --post`), whatever a repo skill says. " +
  "See git-operations.md § Pushing.";

/** Append `REPLY_TOOL_GUIDELINE` to each reply tool's guidelines once, without mutating the old arrays. */
export function addReplyToolGuidelines(toolGuidelines: Record<string, string[]>): void {
  for (const tool of REPLY_TOOLS) {
    const existing = toolGuidelines[tool] ?? [];
    if (existing.includes(REPLY_TOOL_GUIDELINE)) continue;
    toolGuidelines[tool] = [...existing, REPLY_TOOL_GUIDELINE];
  }
}
