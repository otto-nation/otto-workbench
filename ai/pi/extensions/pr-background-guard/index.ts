/**
 * Refuses foreground `pr` / standalone `review` / waiting `otto-queue` in interactive Pi sessions,
 * and coerces `job_start` timeouts on those programs to 0.
 *
 * Foreground bash calls of `pr`, `review` and waiting `otto-queue` (`run`, `wait`, `submit --follow`) block steering and questions for
 * seconds to over an hour. Interactive sessions that have `job_start` must
 * run them there with `timeout_minutes: 0`; a finite bound risks killing a
 * queued review or pre-push hook mid-flight. Help lookups stay in bash.
 * One-shot json/print sessions and tool-restricted sessions without
 * `job_start` are left alone — `shouldAdviseJobStart` is the gate, shared
 * with sleep-guard and background-guard.
 *
 * Claude Code gets the same foreground rule from ai/claude/bin/claude-bash-guard;
 * that hook does not run under Pi. The two enforce one rule written down in
 * general.md § Waiting on Background Work.
 *
 * Installed globally by ai/pi/steps.sh, alongside the other guards: it needs
 * no environment and is not specific to any repo.
 *
 * The predicate lives in ./detect.ts so it can be tested without the SDK — see
 * that file's header. What stays here is only the wiring.
 */

import {
  isToolCallEventType,
  type ExtensionAPI,
} from "@earendil-works/pi-coding-agent";
import {
  JOB_TOOLS,
  addPrBackgroundGuideline,
  appendCoerceNoteToResult,
  coercePrJobTimeout,
  foregroundPrProgram,
  prBlockReason,
  shouldAdviseJobStart,
  type JobStartTimeoutInput,
  type TimeoutCoercion,
} from "./detect.ts";

export default function (pi: ExtensionAPI) {
  const coerced = new Map<string, TimeoutCoercion>();

  pi.on("session_start", async () => {
    coerced.clear();
  });

  pi.on("agent_end", async () => {
    coerced.clear();
  });

  pi.on("before_agent_start", async (event, ctx) => {
    if (!shouldAdviseJobStart(pi.getActiveTools(), ctx.mode)) return;
    addPrBackgroundGuideline(event.systemPromptOptions.toolGuidelines);
  });

  pi.on("tool_call", async (event, ctx) => {
    if (isToolCallEventType("bash", event)) {
      if (!shouldAdviseJobStart(pi.getActiveTools(), ctx.mode)) return;
      const prog = foregroundPrProgram(event.input.command);
      if (prog === null) return;
      // terminate is left off, matching the other guards: the agent should
      // carry on with a rewritten call, not lose the turn to the refusal.
      return { block: true, reason: prBlockReason(prog) };
    }

    if (isToolCallEventType<typeof JOB_TOOLS.start, JobStartTimeoutInput>(JOB_TOOLS.start, event)) {
      const info = coercePrJobTimeout(event.input);
      if (info !== null) coerced.set(event.toolCallId, info);
    }
  });

  pi.on("tool_result", async (event) => {
    const info = coerced.get(event.toolCallId);
    if (!info) return;
    coerced.delete(event.toolCallId);
    return appendCoerceNoteToResult(
      event.content,
      event.structuredContent,
      info.program,
      info.previous,
    );
  });
}
