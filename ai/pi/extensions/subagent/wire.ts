/**
 * Tool wiring for the workbench `subagent` Pi extension.
 *
 * Imports Pi SDK types only so bats suites drive the handlers under plain
 * `node`. `index.ts` supplies `makeSessionFile` (from `getAgentDir()`) and TUI
 * renderers.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { SUBAGENT_TOOL } from "../_shared/extension-names.ts";
import { type NamedToolDefinition, registerFallbackTools } from "../_shared/fallback-tools.ts";

export { SUBAGENT_TOOL };
import {
  MAX_CONCURRENCY,
  MAX_PARALLEL_TASKS,
  PER_TASK_OUTPUT_CAP,
  THINKING_LEVELS,
  type PiInvocation,
  type SubagentDetails,
  type SubagentMode,
  type TaskResult,
  type TaskSpec,
  emptyResult,
  formatUsageStats,
  isFailedResult,
  mapWithConcurrencyLimit,
  runTask,
  truncateOutput,
} from "./runner.ts";

export interface ModelRef {
  provider: string;
  id: string;
}

export interface SubagentInput {
  task?: string;
  label?: string;
  tools?: string[];
  model?: string;
  thinking?: string;
  systemPrompt?: string;
  cwd?: string;
  maxTurns?: number;
  maxCost?: number;
  tasks?: TaskSpec[];
  chain?: TaskSpec[];
}

export interface SubagentWireDeps {
  makeSessionFile?: () => string;
  getInvocation?: (args: string[]) => PiInvocation;
  stallTimeoutMs?: number;
  renderCall?: (args: SubagentInput, theme: unknown, context: unknown) => unknown;
  renderResult?: (result: unknown, options: unknown, theme: unknown, context: unknown) => unknown;
}

const THINKING_ENUM = ["off", "minimal", "low", "medium", "high", "xhigh", "max"];

const TASK_SPEC_SCHEMA = {
  type: "object",
  properties: {
    label: {
      type: "string",
      description: "Short human-readable summary of what this subagent is for (3-8 words).",
    },
    task: {
      type: "string",
      description:
        "Task prompt. Only the final assistant message returns to the parent context. In chain mode, use {previous} for the prior step's output.",
    },
    tools: {
      type: "array",
      items: { type: "string" },
      description: 'Tools to enable. Pass ["read","grep","find","ls"] for read-only exploration.',
    },
    model: {
      type: "string",
      description:
        "Workbench tier (`deep`, `standard`, `light`), a `provider/id`, or omit to inherit the session model.",
    },
    thinking: {
      type: "string",
      enum: THINKING_ENUM,
      description: "Thinking level: off, minimal, low, medium, high, xhigh, max.",
    },
    systemPrompt: {
      type: "string",
      description: "Additional system prompt appended to the subagent's default prompt.",
    },
    cwd: {
      type: "string",
      description: "Working directory for the subagent process. Defaults to the session cwd.",
    },
    maxTurns: {
      type: "number",
      description: "Optional cap on assistant turns. 0 disables.",
    },
    maxCost: {
      type: "number",
      description: "Optional cap on estimated USD cost. 0 disables.",
    },
  },
  required: ["task"],
};

export const SUBAGENT_PARAMETERS = {
  type: "object",
  properties: {
    task: {
      type: "string",
      description: "Task prompt for single-subagent mode.",
    },
    label: {
      type: "string",
      description: "Short label shown while the subagent runs.",
    },
    tools: {
      type: "array",
      items: { type: "string" },
      description: 'Tools to enable. Pass ["read","grep","find","ls"] for read-only exploration.',
    },
    model: {
      type: "string",
      description:
        "Workbench tier (`deep`, `standard`, `light`), a `provider/id`, or omit to inherit the session model.",
    },
    thinking: {
      type: "string",
      enum: THINKING_ENUM,
      description: "Thinking level: off, minimal, low, medium, high, xhigh, max.",
    },
    systemPrompt: {
      type: "string",
      description: "Additional system prompt appended to the subagent's default prompt.",
    },
    cwd: {
      type: "string",
      description: "Working directory for the subagent process. Defaults to the session cwd.",
    },
    maxTurns: {
      type: "number",
      description: "Optional cap on assistant turns. 0 disables.",
    },
    maxCost: {
      type: "number",
      description: "Optional cap on estimated USD cost. 0 disables.",
    },
    tasks: {
      type: "array",
      items: TASK_SPEC_SCHEMA,
      description: `Independent tasks to run in parallel (max ${MAX_PARALLEL_TASKS}, up to ${MAX_CONCURRENCY} concurrent).`,
    },
    chain: {
      type: "array",
      items: TASK_SPEC_SCHEMA,
      description: "Sequential steps; use {previous} in a task prompt to insert the prior step's output.",
    },
  },
};

function stripThinkingSuffix(model: string): string {
  const colon = model.lastIndexOf(":");
  if (colon <= 0) return model;
  const suffix = model.slice(colon + 1);
  return THINKING_LEVELS.has(suffix) ? model.slice(0, colon) : model;
}

/** Validate explicit `provider/id` targets against the session's available models before spawning. */
export function findUnavailableModels(
  models: readonly (string | undefined)[],
  available: readonly ModelRef[],
): string[] {
  if (available.length === 0) return [];
  const problems: string[] = [];
  const seen = new Set<string>();
  for (const raw of models) {
    const trimmed = raw?.trim();
    if (!trimmed) continue;
    const base = stripThinkingSuffix(trimmed);
    if (!base.includes("/")) {
      if (seen.has(base)) continue;
      seen.add(base);
      if (!available.some((m) => m.id === base)) {
        problems.push(`Model "${base}" is not available in this session.`);
      }
      continue;
    }
    const slash = base.indexOf("/");
    const provider = base.slice(0, slash);
    const id = base.slice(slash + 1);
    if (!provider || !id) {
      if (!seen.has(base)) {
        seen.add(base);
        problems.push(`Model "${base}" is not available in this session.`);
      }
      continue;
    }
    const key = `${provider}/${id}`;
    if (seen.has(key)) continue;
    seen.add(key);
    const found = available.some((m) => m.provider === provider && m.id === id);
    if (!found) {
      problems.push(`Model "${key}" is not available in this session.`);
    }
  }
  return problems;
}

function findInvalidSpecs(specs: readonly unknown[]): string[] {
  const problems: string[] = [];
  specs.forEach((spec, i) => {
    const ok =
      spec !== null &&
      typeof spec === "object" &&
      !Array.isArray(spec) &&
      typeof (spec as { task?: unknown }).task === "string" &&
      (spec as { task: string }).task.trim().length > 0;
    if (!ok) problems.push(`Entry ${i + 1} is invalid: each entry must be an object with a non-empty string "task".`);
  });
  return problems;
}

function findInvalidThinking(specs: readonly TaskSpec[]): string[] {
  const problems: string[] = [];
  for (const spec of specs) {
    const level = spec.thinking?.trim();
    if (level && !THINKING_LEVELS.has(level)) {
      problems.push(`Invalid thinking level "${level}". Expected one of: ${THINKING_ENUM.join(", ")}.`);
    }
  }
  return problems;
}

function sessionNote(result: TaskResult): string {
  if (!result.sessionFile) return "";
  const id = result.sessionId ? ` (id: ${result.sessionId})` : "";
  return `\n\nSubagent session: ${result.sessionFile}${id}`;
}

function formatSingleText(result: TaskResult): string {
  if (isFailedResult(result)) {
    const reason = result.errorMessage || result.stderr.trim().slice(-500) || `exit code ${result.exitCode ?? "unknown"}`;
    const partial = result.output.trim() ? `\n\nPartial output:\n${truncateOutput(result.output, PER_TASK_OUTPUT_CAP)}` : "";
    return `Subagent failed: ${reason}${partial}${sessionNote(result)}`;
  }
  const body = result.output.trim() ? truncateOutput(result.output, PER_TASK_OUTPUT_CAP) : "(no output)";
  return `${body}${sessionNote(result)}`;
}

function formatMultiText(mode: "parallel" | "chain", results: readonly TaskResult[]): string {
  const kind = mode === "chain" ? "Step" : "Task";
  const blocks = results.map((result, idx) => {
    const title = result.label ? `${kind} ${idx + 1}: ${result.label}` : `${kind} ${idx + 1}`;
    const stats = formatUsageStats(result.usage, result.model);
    const header = stats ? `### ${title} [${result.status}] (${stats})` : `### ${title} [${result.status}]`;
    return `${header}\n\n${formatSingleText(result)}`;
  });
  return blocks.join("\n\n---\n\n");
}

function toolResult(text: string, details: SubagentDetails, isError: boolean) {
  return {
    content: [{ type: "text" as const, text }],
    details,
    ...(isError ? { isError: true } : {}),
  };
}

export function wire(pi: ExtensionAPI, deps: SubagentWireDeps = {}): void {
  const toolDef: NamedToolDefinition = {
    name: SUBAGENT_TOOL,
    label: "Subagent",
    description:
      "Delegate tasks to isolated pi subprocesses, each with its own context window. " +
      `Modes: task (single), tasks (parallel, max ${MAX_PARALLEL_TASKS}), chain (sequential with {previous} placeholder).`,
    promptSnippet:
      "Offload exploration and parallel work to isolated subagents; only their final summary returns to the primary context",
    promptGuidelines: [
      "Use subagent whenever a task would generate many tool calls or large file reads that would bloat the primary context. Only the subagent's final assistant message returns.",
      "Set `label` on every task so parallel runs are easy to tell apart while running.",
      "Use `chain` when each step depends on the prior output, with `{previous}` in the next step's task prompt.",
      'Pass `tools: ["read","grep","find","ls"]` to restrict a subagent to read-only access.',
    ],
    parameters: SUBAGENT_PARAMETERS,

    async execute(
      _toolCallId: string,
      params: SubagentInput,
      signal: AbortSignal | undefined,
      onUpdate: ((update: { content: { type: "text"; text: string }[]; details: SubagentDetails }) => void) | undefined,
      ctx: {
        cwd: string;
        model?: { id?: string; provider?: string };
        modelRegistry?: { getAvailable?: () => ModelRef[] };
        isProjectTrusted?: () => boolean;
      },
    ) {
      const hasSingle = typeof params.task === "string" && params.task.trim().length > 0;
      const hasParallel = Array.isArray(params.tasks) && params.tasks.length > 0;
      const hasChain = Array.isArray(params.chain) && params.chain.length > 0;
      const modeCount = Number(hasSingle) + Number(hasParallel) + Number(hasChain);

      if (modeCount !== 1) {
        return toolResult(
          'Provide exactly one mode: "task" (single), "tasks" (parallel), or "chain".',
          { mode: "single", results: [], isError: true },
          true,
        );
      }

      const mode: SubagentMode = hasSingle ? "single" : hasParallel ? "parallel" : "chain";
      const specs: TaskSpec[] = hasSingle
        ? [
            {
              task: params.task!,
              label: params.label,
              tools: params.tools,
              model: params.model,
              thinking: params.thinking,
              systemPrompt: params.systemPrompt,
              cwd: params.cwd,
              maxTurns: params.maxTurns,
              maxCost: params.maxCost,
            },
          ]
        : hasParallel
          ? params.tasks!
          : params.chain!;

      if (mode === "parallel" && specs.length > MAX_PARALLEL_TASKS) {
        return toolResult(
          `Parallel mode accepts at most ${MAX_PARALLEL_TASKS} tasks (got ${specs.length}).`,
          { mode, results: [], isError: true },
          true,
        );
      }

      const specErrors = findInvalidSpecs(specs);
      if (specErrors.length > 0) {
        return toolResult(specErrors.join("\n"), { mode, results: [], isError: true }, true);
      }

      const thinkingErrors = findInvalidThinking(specs);
      if (thinkingErrors.length > 0) {
        return toolResult(thinkingErrors.join("\n"), { mode, results: [], isError: true }, true);
      }

      const available = ctx.modelRegistry?.getAvailable?.() ?? [];
      const modelErrors = findUnavailableModels(
        specs.map((s) => s.model),
        available,
      );
      if (modelErrors.length > 0) {
        return toolResult(modelErrors.join("\n"), { mode, results: [], isError: true }, true);
      }

      const defaultCwd = ctx.cwd;
      const defaultModel = ctx.model?.id;
      const defaultProvider = ctx.model?.provider;
      const projectTrusted = typeof ctx.isProjectTrusted === "function" ? ctx.isProjectTrusted() : false;

      if (mode === "single") {
        const sessionFile = deps.makeSessionFile?.();
        const result = await runTask(specs[0], {
          mode,
          defaultCwd,
          defaultModel,
          defaultProvider,
          projectTrusted,
          sessionFile,
          signal,
          stallTimeoutMs: deps.stallTimeoutMs,
          getInvocation: deps.getInvocation,
          onUpdate: (live) => {
            onUpdate?.({
              content: [{ type: "text", text: live.output || `Running ${live.label ?? SUBAGENT_TOOL}…` }],
              details: { mode, results: [live], isError: false },
            });
          },
        });
        const failed = isFailedResult(result);
        return toolResult(formatSingleText(result), { mode, results: [result], isError: failed }, failed);
      }

      if (mode === "parallel") {
        const liveResults = specs.map((spec, idx) => emptyResult(spec, idx + 1));
        const emitParallel = () => {
          const done = liveResults.filter((r) => r.status === "completed" || r.status === "failed" || r.status === "aborted").length;
          onUpdate?.({
            content: [{ type: "text", text: `Parallel subagents: ${done}/${liveResults.length} finished` }],
            details: { mode, results: liveResults.map((r) => ({ ...r, usage: { ...r.usage } })), isError: false },
          });
        };

        const results = await mapWithConcurrencyLimit(specs, MAX_CONCURRENCY, async (spec, idx) => {
          const sessionFile = deps.makeSessionFile?.();
          const final = await runTask(spec, {
            mode,
            defaultCwd,
            defaultModel,
            defaultProvider,
            projectTrusted,
            sessionFile,
            signal,
            step: idx + 1,
            stallTimeoutMs: deps.stallTimeoutMs,
            getInvocation: deps.getInvocation,
            onUpdate: (live) => {
              liveResults[idx] = live;
              emitParallel();
            },
          });
          liveResults[idx] = final;
          emitParallel();
          return final;
        });

        const anyFailed = results.some(isFailedResult);
        const allFailed = results.every(isFailedResult);
        return toolResult(formatMultiText("parallel", results), { mode, results, isError: anyFailed }, allFailed);
      }

      // Chain mode: sequential execution with `{previous}` substitution.
      const results: TaskResult[] = [];
      let previousOutput = "";
      for (let idx = 0; idx < specs.length; idx++) {
        const raw = specs[idx];
        const substituted: TaskSpec = {
          ...raw,
          task: raw.task.replaceAll("{previous}", previousOutput),
        };
        const sessionFile = deps.makeSessionFile?.();
        const result = await runTask(substituted, {
          mode,
          defaultCwd,
          defaultModel,
          defaultProvider,
          projectTrusted,
          sessionFile,
          signal,
          step: idx + 1,
          stallTimeoutMs: deps.stallTimeoutMs,
          getInvocation: deps.getInvocation,
          onUpdate: (live) => {
            onUpdate?.({
              content: [{ type: "text", text: `Chain step ${idx + 1}/${specs.length}: ${live.label ?? live.status}` }],
              details: { mode, results: [...results, live], isError: false },
            });
          },
        });
        results.push(result);
        if (isFailedResult(result)) {
          return toolResult(
            `Chain stopped at step ${idx + 1} of ${specs.length}.\n\n${formatMultiText("chain", results)}`,
            { mode, results, isError: true },
            true,
          );
        }
        previousOutput = truncateOutput(result.output, PER_TASK_OUTPUT_CAP);
      }

      return toolResult(formatMultiText("chain", results), { mode, results, isError: false }, false);
    },
  };

  if (deps.renderCall) toolDef.renderCall = deps.renderCall;
  if (deps.renderResult) toolDef.renderResult = deps.renderResult;

  let registered = false;
  pi.on("session_start", () => {
    if (registered) return;
    registered = registerFallbackTools(pi, [toolDef]).registered;
  });
}
