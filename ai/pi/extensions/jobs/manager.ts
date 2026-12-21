/**
 * Process manager for the workbench `jobs` Pi extension.
 *
 * Imports Node built-ins only so bats suites drive it directly under plain
 * `node`. Each job runs `/bin/bash -c <command>` in its own POSIX process
 * group, redirecting combined stdout/stderr into a session-scoped temp log
 * file and sending SIGTERM before escalating to SIGKILL on timeout or kill.
 */

import { type ChildProcess, spawn } from "node:child_process";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";

export type JobState = "running" | "exited" | "killed" | "failed";

export const MS_PER_MINUTE = 60_000;
export const DEFAULT_TIMEOUT_MS = 30 * MS_PER_MINUTE;
export const DEFAULT_OUTPUT_BYTES = 16 * 1024;
export const COMPLETION_TAIL_BYTES = 8 * 1024;
export const MAX_CONCURRENT_JOBS = 16;
const SIGKILL_GRACE_MS = 5_000;
export const MAX_TIMER_MS = 2_147_483_647;

export interface JobRecord {
  id: string;
  label: string;
  command: string;
  cwd: string;
  state: JobState;
  exitCode: number | null;
  signal: NodeJS.Signals | null;
  startedAt: number;
  finishedAt: number | null;
  timeoutMs: number;
  deadlineAt: number | null;
  logFile: string;
  reason?: string;
}

export interface StartJobOptions {
  command: string;
  cwd: string;
  label?: string;
  timeoutMs?: number;
}

interface InternalJob {
  record: JobRecord;
  proc?: ChildProcess;
  timeoutTimer?: ReturnType<typeof setTimeout>;
  killTimer?: ReturnType<typeof setTimeout>;
  killedByManager: boolean;
}

export interface JobManagerOptions {
  onComplete?: (job: JobRecord) => void;
  sigkillGraceMs?: number;
}

function signalGroup(pid: number | undefined, signal: NodeJS.Signals): void {
  if (!pid) return;
  try {
    process.kill(-pid, signal);
  } catch {
    try {
      process.kill(pid, signal);
    } catch {
      // Process already exited.
    }
  }
}

function defaultLabel(command: string): string {
  const oneLine = command.replace(/\s+/g, " ").trim();
  return oneLine.length > 60 ? `${oneLine.slice(0, 57)}...` : oneLine;
}

function readTailSync(filePath: string, maxBytes: number): string {
  if (maxBytes <= 0) return "";
  let fd: number | undefined;
  try {
    fd = fs.openSync(filePath, "r");
    const size = fs.fstatSync(fd).size;
    if (size === 0) return "";
    const readLen = Math.min(size, maxBytes);
    const offset = size - readLen;
    const buf = Buffer.allocUnsafe(readLen);
    const bytesRead = fs.readSync(fd, buf, 0, readLen, offset);
    let text = buf.subarray(0, bytesRead).toString("utf8");
    if (offset > 0) {
      // Drop a leading replacement char if the tail offset split a multi-byte sequence.
      if (text.startsWith("\uFFFD")) text = text.slice(1);
      text = `[showing last ${bytesRead} of ${size} bytes]\n${text}`;
    }
    return text;
  } catch {
    return "";
  } finally {
    if (fd !== undefined) {
      try {
        fs.closeSync(fd);
      } catch {
        // Ignore close errors on teardown.
      }
    }
  }
}

export function formatDuration(ms: number): string {
  const secs = Math.max(0, Math.round(ms / 1000));
  if (secs < 60) return `${secs}s`;
  const mins = Math.floor(secs / 60);
  const rem = secs % 60;
  return rem === 0 ? `${mins}m` : `${mins}m ${rem}s`;
}

export function formatJobLine(job: JobRecord, now = Date.now()): string {
  const elapsed = formatDuration((job.finishedAt ?? now) - job.startedAt);
  let status: string = job.state;
  if (job.state === "exited") {
    status = `exited(${job.exitCode ?? "?"})`;
  } else if (job.state === "killed") {
    status = job.reason ? `killed (${job.reason})` : `killed(${job.signal ?? "SIGTERM"})`;
  } else if (job.state === "failed" && job.reason) {
    status = `failed (${job.reason})`;
  }
  return `${job.id} [${status}, ${elapsed}] ${job.label}`;
}

export class JobManager {
  private readonly jobs = new Map<string, InternalJob>();
  private readonly order: string[] = [];
  private readonly onComplete?: (job: JobRecord) => void;
  private readonly sigkillGraceMs: number;
  private tmpDir?: string;
  private nextId = 1;
  private disposed = false;
  private disposePromise?: Promise<void>;

  constructor(opts: JobManagerOptions = {}) {
    this.onComplete = opts.onComplete;
    this.sigkillGraceMs = opts.sigkillGraceMs ?? SIGKILL_GRACE_MS;
  }

  private ensureTmpDir(): string {
    if (!this.tmpDir) {
      this.tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "pi-jobs-"));
    }
    return this.tmpDir;
  }

  private snapshot(entry: InternalJob): JobRecord {
    return { ...entry.record };
  }

  private clearTimers(entry: InternalJob): void {
    if (entry.timeoutTimer) {
      clearTimeout(entry.timeoutTimer);
      entry.timeoutTimer = undefined;
    }
    if (entry.killTimer) {
      clearTimeout(entry.killTimer);
      entry.killTimer = undefined;
    }
  }

  private armTimeout(entry: InternalJob): void {
    if (entry.timeoutTimer) {
      clearTimeout(entry.timeoutTimer);
      entry.timeoutTimer = undefined;
    }
    const { deadlineAt } = entry.record;
    if (deadlineAt === null || entry.record.state !== "running") return;
    const delay = Math.max(0, deadlineAt - Date.now());
    entry.timeoutTimer = setTimeout(() => {
      const mins = Math.round((entry.record.timeoutMs / MS_PER_MINUTE) * 10) / 10;
      const desc = mins >= 1 ? `${mins} min` : `${Math.max(1, Math.round(entry.record.timeoutMs / 1000))}s`;
      this.terminate(entry, `timed out after ${desc}`);
    }, delay);
    entry.timeoutTimer.unref();
  }

  private terminate(entry: InternalJob, reason: string): void {
    if (entry.record.state !== "running" || entry.killedByManager) return;
    entry.killedByManager = true;
    entry.record.reason = reason;
    if (entry.timeoutTimer) {
      clearTimeout(entry.timeoutTimer);
      entry.timeoutTimer = undefined;
    }
    const pid = entry.proc?.pid;
    signalGroup(pid, "SIGTERM");
    entry.killTimer = setTimeout(() => {
      if (entry.record.state === "running") {
        signalGroup(pid, "SIGKILL");
      }
    }, this.sigkillGraceMs);
    entry.killTimer.unref();
  }

  private finish(entry: InternalJob, state: JobState, exitCode: number | null, signal: NodeJS.Signals | null, reason?: string): void {
    if (entry.record.state !== "running") return;
    this.clearTimers(entry);
    entry.record.state = state;
    entry.record.exitCode = exitCode;
    entry.record.signal = signal;
    entry.record.finishedAt = Date.now();
    if (reason && !entry.record.reason) entry.record.reason = reason;
    if (!this.disposed) {
      this.onComplete?.(this.snapshot(entry));
    }
  }

  start(opts: StartJobOptions): JobRecord {
    if (this.disposed) throw new Error("Job manager has been disposed.");
    const command = opts.command?.trim();
    if (!command) throw new Error("command must not be empty.");
    if (this.runningCount() >= MAX_CONCURRENT_JOBS) {
      throw new Error(`Too many running background jobs (max ${MAX_CONCURRENT_JOBS}).`);
    }

    if (opts.timeoutMs !== undefined) {
      if (!Number.isFinite(opts.timeoutMs) || opts.timeoutMs < 0) {
        throw new Error("timeout must be a finite, non-negative number of minutes.");
      }
      if (opts.timeoutMs > MAX_TIMER_MS) {
        throw new Error(`timeout too large (max ${Math.floor(MAX_TIMER_MS / MS_PER_MINUTE)} minutes).`);
      }
    }
    let cwdStat: fs.Stats;
    try {
      cwdStat = fs.statSync(opts.cwd);
    } catch {
      throw new Error(`cwd does not exist: ${opts.cwd}`);
    }
    if (!cwdStat.isDirectory()) throw new Error(`cwd is not a directory: ${opts.cwd}`);

    const id = `job-${this.nextId++}`;
    const timeoutMs = opts.timeoutMs === undefined ? DEFAULT_TIMEOUT_MS : opts.timeoutMs;
    const now = Date.now();
    const logFile = path.join(this.ensureTmpDir(), `${id}.log`);
    const record: JobRecord = {
      id,
      label: opts.label?.trim() || defaultLabel(command),
      command,
      cwd: opts.cwd,
      state: "running",
      exitCode: null,
      signal: null,
      startedAt: now,
      finishedAt: null,
      timeoutMs,
      deadlineAt: timeoutMs > 0 ? now + timeoutMs : null,
      logFile,
    };

    let fd: number | undefined;
    let proc: ChildProcess;
    try {
      fd = fs.openSync(logFile, "w", 0o600);
      proc = spawn("/bin/bash", ["-c", command], {
        cwd: opts.cwd,
        shell: false,
        detached: process.platform !== "win32",
        stdio: ["ignore", fd, fd],
      });
    } catch (error) {
      if (fd !== undefined) {
        try {
          fs.closeSync(fd);
        } catch {
          // Ignore close error.
        }
      }
      throw error;
    }
    // The child inherited the fd; close the parent's copy right away.
    fs.closeSync(fd);

    const entry: InternalJob = { record, proc, killedByManager: false };
    this.jobs.set(id, entry);
    this.order.push(id);

    proc.on("error", (error) => {
      this.finish(entry, "failed", null, null, error.message);
    });

    proc.on("close", (code, signal) => {
      const state: JobState = entry.killedByManager || signal !== null ? "killed" : "exited";
      this.finish(entry, state, code, signal);
    });

    this.armTimeout(entry);
    return this.snapshot(entry);
  }

  get(id: string): JobRecord | undefined {
    const entry = this.jobs.get(id);
    return entry ? this.snapshot(entry) : undefined;
  }

  list(): JobRecord[] {
    return this.order
      .map((id) => this.jobs.get(id))
      .filter((entry): entry is InternalJob => entry !== undefined)
      .map((entry) => this.snapshot(entry));
  }

  runningCount(): number {
    let count = 0;
    for (const entry of this.jobs.values()) {
      if (entry.record.state === "running") count += 1;
    }
    return count;
  }

  output(id: string, maxBytes = DEFAULT_OUTPUT_BYTES): string {
    const entry = this.jobs.get(id);
    if (!entry) return "";
    return readTailSync(entry.record.logFile, maxBytes);
  }

  extend(id: string, addMs: number): JobRecord | undefined {
    const entry = this.jobs.get(id);
    if (!entry || entry.record.state !== "running") return undefined;
    if (entry.record.timeoutMs <= 0 || entry.record.deadlineAt === null) {
      return this.snapshot(entry);
    }
    if (!Number.isFinite(addMs) || addMs < 0) {
      throw new Error("minutes must be a finite, non-negative number.");
    }
    const extra = addMs;
    if (entry.record.deadlineAt + extra - Date.now() > MAX_TIMER_MS) {
      throw new Error(`extension too large (remaining limit may not exceed ${Math.floor(MAX_TIMER_MS / MS_PER_MINUTE)} minutes).`);
    }
    entry.record.timeoutMs += extra;
    entry.record.deadlineAt += extra;
    this.armTimeout(entry);
    return this.snapshot(entry);
  }

  kill(id: string, reason = "killed by agent"): boolean {
    const entry = this.jobs.get(id);
    if (!entry || entry.record.state !== "running") return false;
    this.terminate(entry, reason);
    return true;
  }

  private async waitForExit(entries: InternalJob[], ms: number): Promise<void> {
    const end = Date.now() + ms;
    while (Date.now() < end && entries.some((e) => e.record.state === "running")) {
      await new Promise((r) => setTimeout(r, 10));
    }
  }

  dispose(): Promise<void> {
    this.disposed = true;
    this.disposePromise ??= this.doDispose();
    return this.disposePromise;
  }

  private async doDispose(): Promise<void> {
    const running = [...this.jobs.values()].filter((e) => e.record.state === "running");
    for (const entry of running) {
      this.clearTimers(entry);
      signalGroup(entry.proc?.pid, "SIGTERM");
    }
    await this.waitForExit(running, this.sigkillGraceMs);
    const stuck = running.filter((e) => e.record.state === "running");
    for (const entry of stuck) signalGroup(entry.proc?.pid, "SIGKILL");
    await this.waitForExit(stuck, 500);
    for (const entry of running) {
      this.clearTimers(entry);
      if (entry.record.state === "running") {
        entry.record.state = "killed";
        entry.record.finishedAt = Date.now();
      }
    }
    this.jobs.clear();
    this.order.length = 0;
    if (this.tmpDir) {
      fs.rmSync(this.tmpDir, { recursive: true, force: true });
      this.tmpDir = undefined;
    }
  }
}
