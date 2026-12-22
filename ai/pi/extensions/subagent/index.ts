/**
 * `subagent`: delegate isolated tasks to `pi --mode json -p` subprocesses in
 * every Pi session on this machine.
 *
 * When a repository ships its own project-local `subagent` tool, Pi loads
 * project extensions before user extensions and dispatches `session_start` in
 * load order. Registering inside `session_start` through
 * `_shared/fallback-tools.ts` avoids Pi's load-time tool conflict error and
 * yields cleanly whenever `subagent` is already registered.
 */

import * as crypto from "node:crypto";
import * as fs from "node:fs";
import * as path from "node:path";
import { type ExtensionAPI, getAgentDir } from "@earendil-works/pi-coding-agent";
import { Text } from "@earendil-works/pi-tui";
import { type SubagentDetails, formatUsageStats, isFailedResult } from "./runner.ts";
import { SUBAGENT_TOOL, type SubagentInput, wire } from "./wire.ts";

// Retaining subagent-*.jsonl under ~/.pi/agent/sessions/ is deliberate: it matches Pi's main
// session transcripts so truncated outputs and postmortems can inspect them. Flat naming
// (no per-cwd subdirectory) keeps them out of pi-sessions / discover_sessions.
function makeSessionFile(): string {
  const sessionsDir = path.join(getAgentDir(), "sessions");
  fs.mkdirSync(sessionsDir, { recursive: true });
  const id = crypto.randomBytes(6).toString("hex");
  return path.join(sessionsDir, `subagent-${Date.now()}-${id}.jsonl`);
}

function summarizeCall(args: SubagentInput): string {
  if (args.tasks?.length) {
    const labels = args.tasks.map((t, i) => t.label || `task ${i + 1}`).join(", ");
    return `subagent parallel (${args.tasks.length}): ${labels}`;
  }
  if (args.chain?.length) {
    const labels = args.chain.map((t, i) => t.label || `step ${i + 1}`).join(" → ");
    return `subagent chain (${args.chain.length}): ${labels}`;
  }
  const head = args.label || (args.task ?? "").split("\n")[0].slice(0, 70);
  const model = args.model ? ` [${args.model}]` : "";
  return `subagent${model}: ${head}`;
}

export default function (pi: ExtensionAPI) {
  wire(pi, {
    makeSessionFile,
    renderCall(args, theme: any) {
      return new Text(theme.fg("accent", summarizeCall(args)), 0, 0);
    },
    renderResult(result: any, _options: any, theme: any) {
      const details = result?.details as SubagentDetails | undefined;
      if (!details?.results?.length) {
        const text = result?.content?.[0]?.text ?? "";
        return new Text(theme.fg(result?.isError ? "error" : "dim", text), 0, 0);
      }
      const lines = details.results.map((r, idx) => {
        const icon = isFailedResult(r) ? theme.fg("error", "✗") : r.status === "completed" ? theme.fg("success", "✓") : theme.fg("warning", "…");
        const label = r.label || (details.mode === "single" ? SUBAGENT_TOOL : `#${idx + 1}`);
        const stats = formatUsageStats(r.usage, r.model);
        const tail = stats ? theme.fg("dim", ` (${stats})`) : "";
        return `${icon} ${label}${tail}`;
      });
      return new Text(lines.join("\n"), 0, 0);
    },
  });
}
