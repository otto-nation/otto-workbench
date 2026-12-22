/**
 * The foreground-`pr` / standalone-`review` predicate, kept apart from the
 * extension that uses it.
 *
 * index.ts imports `isToolCallEventType` from the Pi SDK as a value, so it can
 * only be loaded inside a Pi session. This file imports only ../_shared, which
 * imports nothing itself, so tests/pi_extensions_pr_background.bats can run it
 * under plain `node`.
 *
 * Interactive Pi sessions that have `job_start` must not run `pr` or standalone
 * `review` in foreground bash: those commands block steering and questions for
 * seconds to over an hour. Help lookups (`-h`, `--help`, `--tool-schema`) stay
 * in bash. A finite `job_start` `timeout_minutes` on the same programs is
 * coerced to 0 so a queued review or pre-push hook is never killed mid-flight.
 *
 * Claude Code gets the same foreground rule from ai/claude/bin/claude-bash-guard;
 * that hook does not run under Pi. The two enforce one rule written down in
 * general.md § Waiting on Background Work.
 *
 * Re-exports `shouldAdviseJobStart` for index.ts, which must not import
 * ../_shared itself: Pi loads the entry point by its installed symlink path,
 * where ../_shared does not resolve. See ../README.md § What does not go here.
 */

import { statements } from "../_shared/statements.ts";
import { tokenize } from "../_shared/tokenize.ts";

export { JOB_TOOLS } from "../_shared/extension-names.ts";
export { shouldAdviseJobStart } from "../_shared/wait-guidance.ts";

/** Programs matched on the last path segment of a statement's invoked command. */
export const PR_PROGRAMS = ["pr", "review"] as const;

/** `otto-queue` subcommands that wait for a slot and must not be killed by a job_start cap. */
export const QUEUE_WAIT_SUBCOMMANDS = ["run", "wait"] as const;

/** Unquoted tokens that exempt a statement from the foreground block. */
export const HELP_FLAGS = ["-h", "--help", "--tool-schema"] as const;

/** The last path segment of a token, so `ai/bin/pr` reads as `pr`. */
function basename(token: string): string {
  return token.slice(token.lastIndexOf("/") + 1);
}

function isEnvAssignment(token: { quoted: boolean; value: string }): boolean {
  return !token.quoted && /^[A-Za-z_][A-Za-z0-9_]*=/.test(token.value);
}

function isListed(list: readonly string[], value: string): boolean {
  return list.includes(value);
}

/**
 * The program a statement runs if it is a non-exempt `pr` or `review`, else
 * null. Leading unquoted `VAR=value` assignments are skipped. A statement whose
 * unquoted tokens before `--` include a help flag is exempt.
 */
function statementProgram(statement: string): string | null {
  const words = tokenize(statement).filter((t) => !t.operator);
  let i = 0;
  while (i < words.length && isEnvAssignment(words[i])) {
    i++;
  }
  if (i >= words.length) return null;
  const prog = basename(words[i].value);
  if (!isListed(PR_PROGRAMS, prog)) return null;
  for (const w of words.slice(i + 1)) {
    if (!w.quoted && w.value === "--") break;
    if (!w.quoted && isListed(HELP_FLAGS, w.value)) return null;
  }
  return prog;
}

/**
 * The first non-exempt `pr`, `review`, or waiting `otto-queue` (`run`/`wait`/
 * `submit --follow`) a command would run, or null.
 *
 * Walks each statement so `pr --help && pr create` still matches: the help
 * statement is exempt, the create is not. Quoted `--help` and `-- --help` do
 * not exempt. Heredoc bodies are not statements.
 */
export function foregroundPrProgram(command: string): string | null {
  for (const statement of statements(command)) {
    const prog = statementProgram(statement) ?? statementQueueWait(statement);
    if (prog !== null) return prog;
  }
  return null;
}

/** The `job_start` input fields this guard reads and may rewrite. */
export interface JobStartTimeoutInput {
  command: string;
  timeout_minutes?: number | null;
}

/** What a later `tool_result` note needs after a timeout coercion. */
export interface TimeoutCoercion {
  program: string;
  previous: number | null | undefined;
}

function statementQueueWait(statement: string): string | null {
  const words = tokenize(statement).filter((t) => !t.operator);
  let i = 0;
  while (i < words.length && isEnvAssignment(words[i])) {
    i++;
  }
  if (i >= words.length) return null;
  if (basename(words[i].value) !== "otto-queue") return null;
  let sub: string | null = null;
  let follow = false;
  for (const w of words.slice(i + 1)) {
    if (!w.quoted && w.value === "--") break;
    if (!w.quoted && w.value === "--follow") follow = true;
    if (!w.quoted && isListed(HELP_FLAGS, w.value)) return null;
    if (sub === null && !w.value.startsWith("-")) sub = w.value;
  }
  if (sub === "submit" && follow) return "otto-queue";
  return sub !== null && isListed(QUEUE_WAIT_SUBCOMMANDS, sub) ? "otto-queue" : null;
}

/**
 * The first non-exempt `pr`, `review`, or waiting `otto-queue` (`run`/`wait`)
 * command that must run unbounded in `job_start`, or null.
 */
export function unboundedJobProgram(command: string): string | null {
  for (const statement of statements(command)) {
    const prog = statementProgram(statement) ?? statementQueueWait(statement);
    if (prog !== null) return prog;
  }
  return null;
}

/**
 * Coerce a `job_start` of `pr`, `review`, or waiting `otto-queue` (`run`/`wait`)
 * to `timeout_minutes: 0`.
 *
 * Mutates *input* in place when a finite or omitted timeout would otherwise
 * bound the job (Pi's default is 30 minutes). Already-zero and non-matching
 * commands are left alone.
 */
export function coercePrJobTimeout(input: JobStartTimeoutInput): TimeoutCoercion | null {
  const program = unboundedJobProgram(input.command);
  if (program === null || input.timeout_minutes === 0) return null;
  const previous = input.timeout_minutes;
  input.timeout_minutes = 0;
  return { program, previous };
}

/**
 * The prompt guideline injected into Pi's `bash` tool rules via
 * `before_agent_start` when `job_start` is the alternative.
 */
export const PR_BACKGROUND_GUIDELINE =
  "Run `pr`, `review` and waiting `otto-queue` commands (`run`, `wait`, `submit --follow`) via `job_start` with `timeout_minutes: 0`, never in foreground `bash` — foreground calls block steering and questions. Only `-h`, `--help`, and `--tool-schema` stay in `bash`.";

/**
 * Append `PR_BACKGROUND_GUIDELINE` to `toolGuidelines.bash` once, without
 * mutating any existing array in place.
 */
export function addPrBackgroundGuideline(toolGuidelines: Record<string, string[]>): void {
  const existing = toolGuidelines.bash ?? [];
  if (existing.includes(PR_BACKGROUND_GUIDELINE)) return;
  toolGuidelines.bash = [...existing, PR_BACKGROUND_GUIDELINE];
}

/** Block reason returned when a foreground pr/review command is refused. */
export function prBlockReason(program: string): string {
  return (
    `Do not run \`${program}\` in foreground bash — it blocks steering and questions. ` +
    `Use job_start with timeout_minutes: 0 instead (only -h, --help, and --tool-schema stay in bash). ` +
    `See general.md § Waiting on Background Work.`
  );
}

/**
 * One-line note appended to a `tool_result` when its `job_start` timeout was
 * coerced, so the model sees the correction in-context and stops repeating a
 * finite bound on later calls in the same session.
 */
export function coerceNote(program: string, previous: number | null | undefined): string {
  const was = previous == null ? "unset/default 30" : previous;
  return (
    `[pr-background-guard: set job_start timeout_minutes=0 (was ${was}) ` +
    `for \`${program}\`; pass timeout_minutes: 0 directly]`
  );
}

export interface ToolResultContentPart {
  type: string;
  text?: string;
  [key: string]: unknown;
}

/**
 * Build a `tool_result` patch that appends `coerceNote` without mutating
 * *content* or dropping *structuredContent* (Pi drops `structuredContent` when
 * a handler returns `content` alone).
 *
 * Generic over the caller's part and structured types so index.ts stays
 * assignable to Pi's `ToolResultEventResult` without this file importing the SDK.
 */
export function appendCoerceNoteToResult<
  TPart extends ToolResultContentPart,
  TStructured,
>(
  content: readonly TPart[] | undefined,
  structuredContent: TStructured | undefined,
  program: string,
  previous: number | null | undefined,
): { content: (TPart | { type: "text"; text: string })[]; structuredContent?: TStructured } {
  const parts = Array.isArray(content) ? content : [];
  const next = [...parts, { type: "text" as const, text: coerceNote(program, previous) }];
  return structuredContent === undefined
    ? { content: next }
    : { content: next, structuredContent };
}
