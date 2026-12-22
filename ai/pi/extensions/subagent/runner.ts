/**
 * Subprocess runner for the workbench `subagent` Pi extension.
 *
 * Imports Node built-ins only so bats suites can load and exercise it under
 * plain `node` without the Pi SDK. Each task runs as `pi --mode json -p` in
 * its own process group, giving it an isolated context window and clean
 * tree teardown on abort, stall, or budget exhaustion.
 */

import { spawn } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import { StringDecoder } from "node:string_decoder";
import { SUBAGENT_TOOL } from "../_shared/extension-names.ts";

export type SubagentMode = "single" | "parallel" | "chain";

export type ThinkingLevel = "off" | "minimal" | "low" | "medium" | "high" | "xhigh" | "max";

export type ChildStatus = "pending" | "running" | "completed" | "failed" | "aborted";

export const THINKING_LEVELS: ReadonlySet<string> = new Set([
  "off",
  "minimal",
  "low",
  "medium",
  "high",
  "xhigh",
  "max",
]);

export const MAX_PARALLEL_TASKS = 8;
export const MAX_CONCURRENCY = 4;
export const PER_TASK_OUTPUT_CAP = 50 * 1024;
export const DEFAULT_STALL_TIMEOUT_MS = 300_000;
const SIGKILL_GRACE_MS = 5_000;
const STDERR_CAP_BYTES = 32 * 1024;
const MAX_LINE_CHARS = 1024 * 1024;
const TRUNCATION_RESERVE = 256;

export interface UsageStats {
  input: number;
  output: number;
  cacheRead: number;
  cacheWrite: number;
  cost: number;
  contextTokens: number;
  turns: number;
}

export interface TaskSpec {
  task: string;
  label?: string;
  tools?: string[];
  model?: string;
  thinking?: string;
  systemPrompt?: string;
  cwd?: string;
  maxTurns?: number;
  maxCost?: number;
}

export interface TaskResult {
  task: string;
  label?: string;
  status: ChildStatus;
  exitCode: number | null;
  stderr: string;
  usage: UsageStats;
  model?: string;
  stopReason?: string;
  errorMessage?: string;
  sessionFile?: string;
  sessionId?: string;
  output: string;
  step?: number;
}

export interface SubagentDetails {
  mode: SubagentMode;
  results: TaskResult[];
  isError: boolean;
}

export interface PiInvocation {
  command: string;
  args: string[];
}

export interface RunTaskOptions {
  mode: SubagentMode;
  defaultCwd: string;
  defaultModel?: string;
  defaultProvider?: string;
  projectTrusted: boolean;
  sessionFile?: string;
  signal?: AbortSignal;
  step?: number;
  stallTimeoutMs?: number;
  onUpdate?: (result: TaskResult) => void;
  getInvocation?: (args: string[]) => PiInvocation;
}

export function emptyUsage(): UsageStats {
  return { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, cost: 0, contextTokens: 0, turns: 0 };
}

export function emptyResult(spec: TaskSpec, step?: number, sessionFile?: string): TaskResult {
  return {
    task: spec.task,
    ...(spec.label ? { label: spec.label } : {}),
    status: "pending",
    exitCode: null,
    stderr: "",
    usage: emptyUsage(),
    ...(sessionFile ? { sessionFile } : {}),
    output: "",
    ...(step !== undefined ? { step } : {}),
  };
}

export function isFailedResult(result: TaskResult): boolean {
  return (
    result.status === "failed" ||
    result.status === "aborted" ||
    result.stopReason === "error" ||
    Boolean(result.errorMessage) ||
    (result.exitCode !== null && result.exitCode !== 0)
  );
}

/**
 * Resolve how to spawn Pi. Prefers `PI_SUBAGENT_BIN` when set, otherwise the
 * currently running Pi entry script under `process.execPath` so children stay
 * on the same Pi release without going through a repo's mise shim.
 */
export function getPiInvocation(args: string[]): PiInvocation {
  const override = process.env.PI_SUBAGENT_BIN?.trim();
  if (override) return { command: override, args };

  const currentScript = process.argv[1];
  const isBunVirtual =
    currentScript !== undefined &&
    (currentScript.startsWith("/$bunfs/root/") || /^[A-Za-z]:[\\/]~BUN[\\/]root[\\/]/.test(currentScript));
  if (currentScript && !isBunVirtual && fs.existsSync(currentScript)) {
    return { command: process.execPath, args: [currentScript, ...args] };
  }

  const execName = path.basename(process.execPath).toLowerCase();
  if (!/^(node|bun)(\.exe)?$/.test(execName)) {
    return { command: process.execPath, args };
  }
  return { command: "pi", args };
}

export interface BuildArgsOptions {
  defaultModel?: string;
  defaultProvider?: string;
  projectTrusted: boolean;
  sessionFile?: string;
  promptFile?: string;
}

/** Build the `pi --mode json -p` argument list for one subagent task. */
export function buildPiArgs(spec: TaskSpec, opts: BuildArgsOptions): string[] {
  const args: string[] = ["--mode", "json", "-p"];
  if (opts.sessionFile) {
    args.push("--session", opts.sessionFile);
  } else {
    args.push("--no-session");
  }
  args.push(opts.projectTrusted ? "--approve" : "--no-approve");

  const requestedModel = spec.model?.trim();
  if (requestedModel) {
    args.push("--model", requestedModel);
  } else if (opts.defaultProvider && opts.defaultModel) {
    args.push("--model", `${opts.defaultProvider}/${opts.defaultModel}`);
  } else if (opts.defaultModel) {
    args.push("--model", opts.defaultModel);
  }

  if (spec.thinking?.trim()) {
    args.push("--thinking", spec.thinking.trim());
  }

  if (spec.tools !== undefined) {
    if (spec.tools.length === 0) {
      args.push("--no-tools");
    } else {
      args.push("--tools", spec.tools.join(","));
    }
  } else {
    // Default subagents keep normal tools while preventing accidental recursive forks.
    args.push("--exclude-tools", SUBAGENT_TOOL);
  }

  if (opts.promptFile) {
    args.push("--append-system-prompt", opts.promptFile);
  }

  args.push("--", spec.task);
  return args;
}

export function buildSystemPrompt(mode: SubagentMode, extra?: string): string {
  const base =
    `You are running as an isolated Pi subagent (${mode} mode). ` +
    "Only your final assistant message returns to the parent agent — intermediate tool calls and reads stay in this process. " +
    "Conclude with a clear, self-contained summary naming exact file paths, symbols, commands, and results.";
  const trimmed = extra?.trim();
  return trimmed ? `${base}\n\n${trimmed}` : base;
}

function numberOrZero(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

function extractCost(usage: Record<string, unknown>): number {
  const cost = usage.cost;
  if (typeof cost === "number" && Number.isFinite(cost)) return cost;
  if (cost && typeof cost === "object") {
    return numberOrZero((cost as Record<string, unknown>).total);
  }
  return 0;
}

function extractAssistantText(content: unknown): string {
  if (!Array.isArray(content)) return "";
  const parts: string[] = [];
  for (const block of content) {
    if (block && typeof block === "object" && (block as { type?: unknown }).type === "text") {
      const text = (block as { text?: unknown }).text;
      if (typeof text === "string") parts.push(text);
    }
  }
  return parts.join("\n");
}

function extractMessageModel(message: Record<string, unknown>): string | undefined {
  if (typeof message.responseModel === "string" && message.responseModel) return message.responseModel;
  const provider = typeof message.provider === "string" ? message.provider : "";
  const model = typeof message.model === "string" ? message.model : "";
  if (provider && model && !model.includes("/")) return `${provider}/${model}`;
  return model || undefined;
}

function applyAssistantMessage(message: Record<string, unknown>, result: TaskResult, countUsage: boolean): void {
  const text = extractAssistantText(message.content);
  if (text) result.output = text;
  const model = extractMessageModel(message);
  if (model) result.model = model;
  if (typeof message.stopReason === "string" && message.stopReason) result.stopReason = message.stopReason;
  if (typeof message.errorMessage === "string" && message.errorMessage) result.errorMessage = message.errorMessage;
  if (!countUsage) return;

  result.usage.turns += 1;
  const usage = message.usage;
  if (!usage || typeof usage !== "object") return;
  const u = usage as Record<string, unknown>;
  const input = numberOrZero(u.input);
  const output = numberOrZero(u.output);
  const cacheRead = numberOrZero(u.cacheRead);
  const cacheWrite = numberOrZero(u.cacheWrite);
  result.usage.input += input;
  result.usage.output += output;
  result.usage.cacheRead += cacheRead;
  result.usage.cacheWrite += cacheWrite;
  result.usage.cost += extractCost(u);
  const context = input + output + cacheRead + cacheWrite;
  if (context > 0) result.usage.contextTokens = context;
}

/** Update RESULT from one `--mode json` stdout line. Non-JSON lines are ignored. */
export function parseJsonlEvent(line: string, result: TaskResult): void {
  const trimmed = line.trim();
  if (!trimmed || !trimmed.startsWith("{")) return;
  let parsed: unknown;
  try {
    parsed = JSON.parse(trimmed);
  } catch {
    return;
  }
  if (!parsed || typeof parsed !== "object") return;
  const event = parsed as Record<string, unknown>;

  if (event.type === "session" && typeof event.id === "string" && event.id) {
    result.sessionId = event.id;
    return;
  }
  if (event.type === "message_end" && event.message && typeof event.message === "object") {
    const message = event.message as Record<string, unknown>;
    if (message.role === "assistant") applyAssistantMessage(message, result, true);
    return;
  }
  if (event.type === "agent_end" && Array.isArray(event.messages)) {
    for (let i = event.messages.length - 1; i >= 0; i--) {
      const msg = event.messages[i];
      if (msg && typeof msg === "object" && (msg as Record<string, unknown>).role === "assistant") {
        // Fallback for final text/error without double-counting usage already summed in message_end.
        applyAssistantMessage(msg as Record<string, unknown>, result, result.usage.turns === 0);
        break;
      }
    }
  }
}

export function truncateOutput(text: string, maxBytes = PER_TASK_OUTPUT_CAP): string {
  const buf = Buffer.from(text, "utf8");
  if (buf.length <= maxBytes) return text;
  const sliceLen = Math.max(0, maxBytes - TRUNCATION_RESERVE);
  let cut = buf.subarray(0, sliceLen).toString("utf8");
  // Drop a trailing replacement char if we split a multi-byte UTF-8 sequence.
  if (cut.endsWith("\uFFFD")) cut = cut.slice(0, -1);
  return `${cut}\n\n[output truncated to ${maxBytes} bytes; full transcript is in the subagent session file]`;
}

export function formatUsageStats(usage: UsageStats, model?: string): string {
  const parts: string[] = [];
  if (usage.turns > 0) parts.push(`${usage.turns} turn${usage.turns === 1 ? "" : "s"}`);
  if (usage.cost > 0) parts.push(`$${usage.cost < 0.01 ? usage.cost.toFixed(4) : usage.cost.toFixed(2)}`);
  if (model) parts.push(model);
  return parts.join(" · ");
}

function resolveCap(explicit: number | undefined, envKey: string): number | undefined {
  if (explicit !== undefined) return explicit > 0 ? explicit : undefined;
  const raw = process.env[envKey]?.trim();
  if (!raw) return undefined;
  const parsed = Number(raw);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : undefined;
}

function resolveStallTimeoutMs(explicit: number | undefined): number {
  if (explicit !== undefined) return Math.max(0, explicit);
  const raw = process.env.PI_SUBAGENT_STALL_TIMEOUT_MS?.trim();
  if (raw) {
    const parsed = Number(raw);
    if (Number.isFinite(parsed) && parsed >= 0) return parsed;
  }
  return DEFAULT_STALL_TIMEOUT_MS;
}

function signalProcessGroup(pid: number | undefined, signal: NodeJS.Signals): void {
  if (!pid) return;
  try {
    process.kill(-pid, signal);
  } catch {
    try {
      process.kill(pid, signal);
    } catch {
      // Already exited.
    }
  }
}

export async function runTask(spec: TaskSpec, opts: RunTaskOptions): Promise<TaskResult> {
  const result = emptyResult(spec, opts.step, opts.sessionFile);
  if (opts.signal?.aborted) {
    result.status = "aborted";
    result.errorMessage = "Subagent was aborted before starting";
    return result;
  }

  let tmpDir: string | undefined;
  let promptFile: string | undefined;
  try {
    const promptText = buildSystemPrompt(opts.mode, spec.systemPrompt);
    tmpDir = await fs.promises.mkdtemp(path.join(os.tmpdir(), "pi-subagent-"));
    promptFile = path.join(tmpDir, "system-prompt.md");
    await fs.promises.writeFile(promptFile, promptText, { encoding: "utf8", mode: 0o600 });

    const piArgs = buildPiArgs(spec, {
      defaultModel: opts.defaultModel,
      defaultProvider: opts.defaultProvider,
      projectTrusted: opts.projectTrusted,
      sessionFile: opts.sessionFile,
      promptFile,
    });
    const invocation = (opts.getInvocation ?? getPiInvocation)(piArgs);
    const stallTimeoutMs = resolveStallTimeoutMs(opts.stallTimeoutMs);
    const maxTurns = resolveCap(spec.maxTurns, "PI_SUBAGENT_MAX_TURNS");
    const maxCost = resolveCap(spec.maxCost, "PI_SUBAGENT_MAX_COST");

    result.status = "running";
    opts.onUpdate?.({ ...result, usage: { ...result.usage } });

    await new Promise<void>((resolve) => {
      let finished = false;
      let stdoutBuf = "";
      let droppingLine = false;
      const stdoutDecoder = new StringDecoder("utf8");
      const stderrDecoder = new StringDecoder("utf8");
      let stallTimer: ReturnType<typeof setTimeout> | undefined;
      let killTimer: ReturnType<typeof setTimeout> | undefined;
      let proc: ReturnType<typeof spawn> | undefined;
      let stopReasonOverride: { status: ChildStatus; errorMessage: string } | undefined;

      const clearTimers = () => {
        if (stallTimer) clearTimeout(stallTimer);
        if (killTimer) clearTimeout(killTimer);
        stallTimer = undefined;
        killTimer = undefined;
      };

      const terminate = (status: ChildStatus, errorMessage: string) => {
        if (finished || stopReasonOverride) return;
        stopReasonOverride = { status, errorMessage };
        clearTimers();
        signalProcessGroup(proc?.pid, "SIGTERM");
        killTimer = setTimeout(() => {
          if (!finished) signalProcessGroup(proc?.pid, "SIGKILL");
        }, SIGKILL_GRACE_MS);
        killTimer.unref();
      };

      const armStallTimer = () => {
        if (stallTimer) clearTimeout(stallTimer);
        if (stallTimeoutMs <= 0 || finished) return;
        const secs = Math.round(stallTimeoutMs / 1000);
        stallTimer = setTimeout(() => {
          terminate("failed", `Subagent produced no output for ${secs}s`);
        }, stallTimeoutMs);
        stallTimer.unref();
      };

      const onAbort = () => terminate("aborted", "Subagent aborted");

      const done = () => {
        if (finished) return;
        finished = true;
        clearTimers();
        opts.signal?.removeEventListener("abort", onAbort);
        resolve();
      };

      const checkCaps = () => {
        if (result.stopReason === "stop") return;
        if (
          maxTurns !== undefined &&
          (result.usage.turns > maxTurns || (result.usage.turns >= maxTurns && result.stopReason === "toolUse"))
        ) {
          terminate("failed", `Subagent reached maxTurns limit (${maxTurns})`);
        } else if (maxCost !== undefined && result.usage.cost >= maxCost) {
          terminate("failed", `Subagent reached maxCost limit ($${maxCost})`);
        }
      };

      try {
        proc = spawn(invocation.command, invocation.args, {
          cwd: spec.cwd ?? opts.defaultCwd,
          shell: false,
          detached: process.platform !== "win32",
          stdio: ["ignore", "pipe", "pipe"],
        });
      } catch (error) {
        result.status = "failed";
        result.errorMessage = error instanceof Error ? error.message : String(error);
        done();
        return;
      }

      if (opts.signal) {
        if (opts.signal.aborted) {
          onAbort();
        } else {
          opts.signal.addEventListener("abort", onAbort, { once: true });
        }
      }

      armStallTimer();

      const feedStdout = (text: string) => {
        const parts = text.split("\n");
        for (let i = 0; i < parts.length; i++) {
          if (!droppingLine) {
            stdoutBuf += parts[i];
            if (stdoutBuf.length > MAX_LINE_CHARS) {
              stdoutBuf = "";
              droppingLine = true;
            }
          }
          if (i < parts.length - 1) {
            if (!droppingLine && stdoutBuf) {
              parseJsonlEvent(stdoutBuf, result);
              checkCaps();
            }
            stdoutBuf = "";
            droppingLine = false;
          }
        }
      };

      const appendStderr = (text: string) => {
        if (!text) return;
        const buf = Buffer.from(result.stderr + text, "utf8");
        if (buf.length <= STDERR_CAP_BYTES) {
          result.stderr = buf.toString("utf8");
          return;
        }
        let start = buf.length - STDERR_CAP_BYTES;
        while (start < buf.length && (buf[start] & 0xc0) === 0x80) start++;
        result.stderr = buf.subarray(start).toString("utf8");
      };

      proc.stdout?.on("data", (chunk: Buffer) => {
        armStallTimer();
        feedStdout(stdoutDecoder.write(chunk));
        opts.onUpdate?.({ ...result, usage: { ...result.usage } });
      });

      proc.stderr?.on("data", (chunk: Buffer) => {
        armStallTimer();
        appendStderr(stderrDecoder.write(chunk));
      });

      proc.on("error", (error) => {
        result.status = "failed";
        result.errorMessage = error.message;
        done();
      });

      proc.on("close", (code) => {
        feedStdout(stdoutDecoder.end());
        appendStderr(stderrDecoder.end());
        if (stdoutBuf.trim() && !droppingLine) {
          parseJsonlEvent(stdoutBuf, result);
        }
        result.output = truncateOutput(result.output, PER_TASK_OUTPUT_CAP);
        result.exitCode = code;
        if (stopReasonOverride) {
          result.status = stopReasonOverride.status;
          result.errorMessage = stopReasonOverride.errorMessage;
        } else if (code === 0 && result.stopReason !== "error" && !result.errorMessage) {
          result.status = "completed";
        } else {
          result.status = "failed";
          if (!result.errorMessage) {
            const tail = result.stderr.trim().slice(-500);
            result.errorMessage = tail || `Subagent exited with code ${code ?? "unknown"}`;
          }
        }
        done();
      });
    });

    return result;
  } finally {
    if (tmpDir) {
      await fs.promises.rm(tmpDir, { recursive: true, force: true }).catch(() => {});
    }
  }
}

/** Run ITEMS through FN with at most LIMIT concurrent in-flight calls, preserving order. */
export async function mapWithConcurrencyLimit<T, R>(
  items: readonly T[],
  limit: number,
  fn: (item: T, index: number) => Promise<R>,
): Promise<R[]> {
  const cap = Math.max(1, Math.min(limit, items.length || 1));
  const results = new Array<R>(items.length);
  let nextIndex = 0;

  const worker = async () => {
    while (nextIndex < items.length) {
      const i = nextIndex++;
      results[i] = await fn(items[i], i);
    }
  };

  await Promise.all(Array.from({ length: cap }, worker));
  return results;
}
