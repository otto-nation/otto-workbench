/**
 * Refuses the ways of answering a PR review thread that bypass `pr comments`:
 * the `gh_pr_reply_comment` and `gh_pr_bulk_reply` tools, a raw `gh api` reply
 * to a review comment, and a hand `resolveReviewThread`. Also adds a guideline
 * to the reply tools' own, which tell the model to prefer them.
 *
 * Applies in every session mode: the rule has no one-shot exception.
 * Workbench automation is unaffected — `pr comments` posts from Python through
 * gh.client, and its agents are never given these tools (see
 * ai/lib/agent/backend_pi.py).
 *
 * The predicate lives in ./detect.ts so it can be tested without the SDK.
 * What stays here is only the wiring.
 */

import {
  isToolCallEventType,
  type ExtensionAPI,
} from "@earendil-works/pi-coding-agent";
import {
  JOB_TOOLS,
  REFUSAL,
  addReplyToolGuidelines,
  isReplyTool,
  isThreadAnswerCommand,
} from "./detect.ts";

export default function (pi: ExtensionAPI) {
  pi.on("before_agent_start", async (event) => {
    addReplyToolGuidelines(event.systemPromptOptions.toolGuidelines);
  });

  pi.on("tool_call", async (event) => {
    // job_start runs a shell command like bash does, so a raw reply cannot go through it either.
    const command = isToolCallEventType("bash", event)
      ? event.input.command
      : event.toolName === JOB_TOOLS.start
        ? String((event.input as { command?: unknown }).command ?? "")
        : null;
    const refused = command !== null ? isThreadAnswerCommand(command) : isReplyTool(event.toolName);
    if (!refused) return;
    // terminate is left off, as in the other guards: the agent carries on with
    // `pr comments` instead of losing the turn.
    return { block: true, reason: REFUSAL };
  });
}
