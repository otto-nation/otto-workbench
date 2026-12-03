/**
 * Refuses a bash `timeout` that is in the wrong unit, and strips one that
 * would SIGKILL a git write or a test run part-way.
 *
 * Pi's bash tool takes `timeout` in seconds and, when it fires, SIGKILLs the
 * command's whole process group at once. Two habits met that badly: agents
 * passed milliseconds (`15000` — four hours, so no bound at all), and they put
 * 10–30 second bounds on git and test commands, which the kill then cut off
 * mid-write, stranding `packed-refs.lock` and `index.lock`. A hard block on the
 * short-writer case costs a full parallel batch; stripping the field and
 * letting the call run does not. The rule is in general.md § Waiting on
 * Background Work; the predicate and the evidence are in ./detect.ts.
 *
 * Installed globally by ai/pi/steps.sh, alongside sleep-guard and
 * test-pipe-guard: it needs no environment and is not specific to any repo.
 */

import {
  isToolCallEventType,
  type ExtensionAPI,
} from "@earendil-works/pi-coding-agent";
import {
  DROP_ENTRY_TYPE,
  applyTimeoutGuard,
  stripLogLine,
} from "./detect.ts";

export default function (pi: ExtensionAPI) {
  pi.on("tool_call", async (event, ctx) => {
    if (!isToolCallEventType("bash", event)) return;

    const action = applyTimeoutGuard(event.input);
    if (action.kind === "pass") return;
    if (action.kind === "block") {
      // terminate is left off, matching the other guards: the agent should
      // carry on with a rewritten call, not lose the turn to the refusal.
      return { block: true, reason: action.reason };
    }

    const line = stripLogLine(action.writer, action.dropped);
    if (ctx.mode !== "tui") {
      console.error(line);
    }
    try {
      if (ctx.mode === "tui") {
        ctx.ui.notify(line, "info");
      }
      pi.appendEntry(DROP_ENTRY_TYPE, {
        writer: action.writer,
        timeout: action.dropped,
        command: event.input.command,
      });
    } catch {
      // A log failure must not fail-safe into blocking the call the strip
      // exists to let through.
    }
  });
}
