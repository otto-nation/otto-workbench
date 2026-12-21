/**
 * Tool and lifecycle wiring for the workbench `jobs` Pi extension.
 *
 * Imports Pi SDK types only so bats suites drive it under plain `node`.
 * Registers `job_start`, `job_list`, `job_output`, `job_extend`, and `job_kill`
 * inside `session_start` via `_shared/fallback-tools.ts` when no project-local
 * extension already registered any of them, without registering a `/jobs`
 * command (avoiding command-name collision) and touching UI status only after
 * this extension itself has started at least one job.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { JOB_TOOLS } from "../_shared/extension-names.ts";
import { type NamedToolDefinition, registerFallbackTools } from "../_shared/fallback-tools.ts";
import {
  COMPLETION_TAIL_BYTES,
  DEFAULT_OUTPUT_BYTES,
  DEFAULT_TIMEOUT_MS,
  JobManager,
  type JobRecord,
  MS_PER_MINUTE,
  formatDuration,
  formatJobLine,
} from "./manager.ts";

export { JOB_TOOLS };

const ALL_JOB_TOOLS = new Set<string>(Object.values(JOB_TOOLS));
const STATUS_KEY = "workbench-jobs";
const MAX_AUTO_WAKES = 20;

const ONE_SHOT_REFUSAL =
  "Background jobs are unavailable in one-shot sessions (the process exits when the turn ends) — run the command in foreground bash instead.";

const REPEAT_LIST_REFUSAL =
  "Listing jobs again while nothing has changed is a poll. A background job messages you when it finishes — wait for the completion notice instead.";

function repeatOutputRefusal(id: string): string {
  return `Reading output again is a poll. A background job messages you when it finishes — wait for ${id}'s completion notice instead.`;
}

function toolOk(text: string, details: Record<string, unknown> = {}) {
  return { content: [{ type: "text" as const, text }], details };
}

function toolError(text: string, details: Record<string, unknown> = {}) {
  return { content: [{ type: "text" as const, text }], details, isError: true };
}

function listingKey(jobs: readonly JobRecord[]): string {
  return jobs.map((j) => `${j.id}:${j.state}:${j.exitCode ?? ""}`).join("|");
}

function toMinutes(ms: number): string {
  const mins = ms / MS_PER_MINUTE;
  return Number.isInteger(mins) ? String(mins) : mins.toFixed(1);
}

function formatCompletionMessage(job: JobRecord, tail: string): string {
  const elapsed = formatDuration((job.finishedAt ?? Date.now()) - job.startedAt);
  let outcome: string;
  if (job.state === "exited") {
    outcome = job.exitCode === 0 ? "succeeded (exit code 0)" : `FAILED (exit code ${job.exitCode ?? "?"})`;
  } else if (job.state === "killed") {
    outcome = job.reason ? `killed (${job.reason})` : `killed (${job.signal ?? "SIGTERM"})`;
  } else {
    outcome = job.reason ? `failed (${job.reason})` : "failed";
  }
  const body = tail.trim() ? tail : "(no output)";
  return `Background job ${job.id} (${job.label}) ${outcome} in ${elapsed}.\n\n${body}`;
}

export interface JobsWireDeps {
  sigkillGraceMs?: number;
  maxAutoWakes?: number;
}

export function wire(pi: ExtensionAPI, deps: JobsWireDeps = {}): void {
  let oneShot = false;
  let shutDown = false;
  let owned = false;
  let touchedStatus = false;
  let autoWakes = 0;
  let lastListing: string | undefined;
  const readWhileRunning = new Set<string>();
  const maxAutoWakes = deps.maxAutoWakes ?? MAX_AUTO_WAKES;
  let liveCtx: {
    hasUI?: boolean;
    ui?: {
      setStatus?: (key: string, value: string | undefined) => void;
      notify?: (message: string, level?: string) => void;
    };
  } | undefined;

  const updateStatus = () => {
    if (!touchedStatus || !liveCtx?.hasUI) return;
    const running = manager.runningCount();
    liveCtx.ui?.setStatus?.(STATUS_KEY, running > 0 ? `jobs: ${running} running` : undefined);
  };

  const manager = new JobManager({
    sigkillGraceMs: deps.sigkillGraceMs,
    onComplete(job) {
      readWhileRunning.delete(job.id);
      lastListing = undefined;
      if (shutDown) return;
      updateStatus();
      const tail = manager.output(job.id, COMPLETION_TAIL_BYTES);
      const triggerTurn = autoWakes < maxAutoWakes;
      if (triggerTurn) autoWakes += 1;
      let content = formatCompletionMessage(job, tail);
      if (!triggerTurn) {
        const notice = `Auto-wake budget exhausted (${maxAutoWakes}); this completion will not start a new turn until the user sends a prompt.`;
        content += `\n\n${notice}`;
        liveCtx?.ui?.notify?.(notice, "warning");
      }
      try {
        pi.sendMessage(
          {
            customType: "workbench-job-complete",
            content,
            display: true,
            details: { job },
          },
          { triggerTurn, deliverAs: "followUp" },
        );
      } catch (error) {
        if (!shutDown) {
          liveCtx?.ui?.notify?.(
            `Failed to deliver completion of ${job.id}: ${error instanceof Error ? error.message : String(error)}`,
            "warning",
          );
        }
      }
    },
  });

  const jobToolDefs: NamedToolDefinition[] = [
    {
      name: JOB_TOOLS.start,
      label: "Start Background Job",
      executionMode: "sequential",
      description:
        "Run a long-running command in the background without blocking. Returns immediately with a job id; " +
        "you are messaged automatically when it finishes with the exit code and output tail. " +
        "Do not poll with sleep loops. Default time limit is 30 min; pass timeout_minutes: 0 to disable.",
      promptSnippet: "Run long commands in the background and receive a message on completion",
      promptGuidelines: [
        "Use `job_start` for long commands (test suites, builds, `pr`, `review`). Completion arrives automatically — never poll with `sleep` or repeat `job_output`/`job_list`.",
        "Set `label` to a short description shown while the job runs.",
        "Default time limit is 30 min; pass `timeout_minutes: 0` for commands that must not be killed by a timeout.",
      ],
      parameters: {
        type: "object",
        properties: {
          command: { type: "string", description: "Shell command to run (supports pipes and &&)." },
          label: { type: "string", description: "Short human-readable summary of the job." },
          cwd: { type: "string", description: "Working directory. Defaults to session cwd." },
          timeout_minutes: {
            type: "number",
            description: "Kill the job if it runs longer than this (default 30). Pass 0 to disable.",
          },
        },
        required: ["command"],
      },
      async execute(
        _id: string,
        params: { command: string; label?: string; cwd?: string; timeout_minutes?: number },
        _signal: AbortSignal | undefined,
        _onUpdate: unknown,
        ctx: { cwd: string; hasUI?: boolean; ui?: { setStatus?: (key: string, value: string | undefined) => void } },
      ) {
        if (oneShot) return toolError(ONE_SHOT_REFUSAL);
        liveCtx = ctx;
        try {
          const job = manager.start({
            command: params.command,
            cwd: params.cwd ?? ctx.cwd,
            label: params.label,
            timeoutMs:
              params.timeout_minutes === undefined
                ? DEFAULT_TIMEOUT_MS
                : params.timeout_minutes * MS_PER_MINUTE,
          });
          touchedStatus = true;
          lastListing = undefined;
          updateStatus();
          const limit =
            job.timeoutMs > 0
              ? `Time limit: ${toMinutes(job.timeoutMs)} min (SIGTERM then SIGKILL).`
              : "No time limit.";
          return toolOk(
            `Started ${job.id}: ${job.label}\n${limit}\nA completion message will arrive automatically when it finishes.`,
            { job },
          );
        } catch (error) {
          return toolError(error instanceof Error ? error.message : String(error));
        }
      },
    },
    {
      name: JOB_TOOLS.list,
      label: "List Background Jobs",
      description:
        "List background jobs and their state. Calling again while a job is running and nothing has changed is refused as a poll.",
      parameters: { type: "object", properties: {} },
      async execute() {
        const jobs = manager.list();
        if (jobs.length === 0) return toolOk("No background jobs.");
        const key = listingKey(jobs);
        const anyRunning = jobs.some((j) => j.state === "running");
        if (anyRunning && key === lastListing) return toolError(REPEAT_LIST_REFUSAL);
        lastListing = anyRunning ? key : undefined;
        const running = jobs.filter((j) => j.state === "running").length;
        return toolOk(`${jobs.length} job(s), ${running} running:\n${jobs.map((j) => formatJobLine(j)).join("\n")}`, {
          jobs,
        });
      },
    },
    {
      name: JOB_TOOLS.output,
      label: "Read Job Output",
      description:
        "Read the output tail of a background job. A finished job can be read any number of times; a running job can be read once (a repeat read is refused as a poll).",
      parameters: {
        type: "object",
        properties: {
          id: { type: "string", description: "Job id from job_start or job_list." },
          max_bytes: {
            type: "number",
            description: `Maximum tail bytes to return (default ${DEFAULT_OUTPUT_BYTES}).`,
          },
        },
        required: ["id"],
      },
      async execute(_id: string, params: { id: string; max_bytes?: number }) {
        const job = manager.get(params.id);
        if (!job) return toolError(`No such job: ${params.id}`);
        if (job.state === "running") {
          if (readWhileRunning.has(job.id)) return toolError(repeatOutputRefusal(job.id));
          readWhileRunning.add(job.id);
        }
        const out = manager.output(params.id, params.max_bytes ?? DEFAULT_OUTPUT_BYTES);
        return toolOk(`${formatJobLine(job)}\n\n${out || "(no output yet)"}`, { job });
      },
    },
    {
      name: JOB_TOOLS.extend,
      label: "Extend Job Deadline",
      description: "Add extra minutes to a running background job's time limit.",
      parameters: {
        type: "object",
        properties: {
          id: { type: "string", description: "Job id from job_start or job_list." },
          minutes: { type: "number", description: "Extra minutes to add to the job's limit." },
        },
        required: ["id", "minutes"],
      },
      async execute(_id: string, params: { id: string; minutes: number }) {
        const job = manager.get(params.id);
        if (!job) return toolError(`No such job: ${params.id}`);
        if (job.state !== "running") return toolError(`${params.id} is already ${job.state}.`);
        let updated: JobRecord | undefined;
        try {
          updated = manager.extend(params.id, params.minutes * MS_PER_MINUTE);
        } catch (error) {
          return toolError(error instanceof Error ? error.message : String(error));
        }
        if (!updated) return toolError(`Could not extend ${params.id}.`);
        if (updated.timeoutMs <= 0) return toolOk(`${params.id} has no time limit — nothing to extend.`, { job: updated });
        return toolOk(`Extended ${params.id} by ${params.minutes} min. New limit: ${toMinutes(updated.timeoutMs)} min.`, {
          job: updated,
        });
      },
    },
    {
      name: JOB_TOOLS.kill,
      label: "Kill Background Job",
      description: "Stop a running background job and its process group (SIGTERM then SIGKILL).",
      parameters: {
        type: "object",
        properties: {
          id: { type: "string", description: "Job id from job_start or job_list." },
        },
        required: ["id"],
      },
      async execute(_id: string, params: { id: string }) {
        const job = manager.get(params.id);
        if (!job) return toolError(`No such job: ${params.id}`);
        if (job.state !== "running") return toolOk(`${params.id} is already ${job.state}.`, { job });
        manager.kill(params.id);
        return toolOk(`Killing ${params.id}: ${job.label}`, { job });
      },
    },
  ];

  pi.on("session_start", (_event, ctx) => {
    shutDown = false;
    liveCtx = ctx;
    oneShot = ctx.mode === "json" || ctx.mode === "print";
    if (oneShot) {
      if (owned && typeof pi.getActiveTools === "function" && typeof pi.setActiveTools === "function") {
        const active = pi.getActiveTools();
        if (active.some((name) => ALL_JOB_TOOLS.has(name))) {
          pi.setActiveTools(active.filter((name) => !ALL_JOB_TOOLS.has(name)));
        }
      }
      return;
    }
    if (!owned) {
      owned = registerFallbackTools(pi, jobToolDefs).registered;
    }
  });

  pi.on("input", () => {
    // A fresh user prompt resets poll latches and the auto-wake budget.
    autoWakes = 0;
    lastListing = undefined;
    readWhileRunning.clear();
  });

  pi.on("session_shutdown", async () => {
    shutDown = true;
    readWhileRunning.clear();
    lastListing = undefined;
    await manager.dispose();
    if (touchedStatus && liveCtx?.hasUI) {
      liveCtx.ui?.setStatus?.(STATUS_KEY, undefined);
    }
    touchedStatus = false;
    liveCtx = undefined;
  });
}
