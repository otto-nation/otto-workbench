/**
 * Single source of truth for global workbench Pi extension prefixes,
 * prefixed registration helpers, and shared-contract tool names.
 *
 * Imports nothing so every extension's sibling module (`detect.ts`, `wire.ts`,
 * `tool-calls.ts`, `runner.ts`) and every bats test can load it under plain
 * `node`. Never import this directly from an extension's `index.ts` — Pi loads
 * `index.ts` through its installed symlink in `~/.pi/agent/extensions/`, where
 * `../_shared` does not exist; re-export through the sibling module instead.
 */

/** Prefix for every slash command registered by a global workbench extension. */
export const WORKBENCH_COMMAND_PREFIX = "otto-" as const;

/** Prefix for every CLI flag registered by a global workbench extension. */
export const WORKBENCH_FLAG_PREFIX = "otto-" as const;

/** Prefix for every workbench-only tool registered by a global extension. */
export const WORKBENCH_TOOL_PREFIX = "otto_" as const;

const KEBAB_SLUG = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const SNAKE_SLUG = /^[a-z0-9]+(?:_[a-z0-9]+)*$/;

function buildPrefixedName(prefix: string, slug: string, pattern: RegExp, kind: string): string {
  if (!pattern.test(slug)) {
    throw new Error(`Invalid workbench ${kind} slug "${slug}": expected ${pattern}`);
  }
  if (slug.startsWith(prefix)) {
    throw new Error(`Workbench ${kind} slug "${slug}" must not repeat prefix "${prefix}"`);
  }
  return `${prefix}${slug}`;
}

/** Build a workbench-prefixed slash command name (e.g. `"handoff"` -> `"otto-handoff"`). */
export function workbenchCommand(slug: string): string {
  return buildPrefixedName(WORKBENCH_COMMAND_PREFIX, slug, KEBAB_SLUG, "command");
}

/** Build a workbench-prefixed CLI flag name (e.g. `"trace"` -> `"otto-trace"`). */
export function workbenchFlag(slug: string): string {
  return buildPrefixedName(WORKBENCH_FLAG_PREFIX, slug, KEBAB_SLUG, "flag");
}

/** Build a workbench-prefixed tool name (e.g. `"status"` -> `"otto_status"`). */
export function workbenchTool(slug: string): string {
  return buildPrefixedName(WORKBENCH_TOOL_PREFIX, slug, SNAKE_SLUG, "tool");
}

/** Register a workbench-owned slash command under `otto-<slug>` and return its full name. */
export function registerWorkbenchCommand<TOptions>(
  pi: { registerCommand: (name: string, options: TOptions) => void },
  slug: string,
  options: TOptions,
): string {
  const name = workbenchCommand(slug);
  pi.registerCommand(name, options);
  return name;
}

/** Register a workbench-owned CLI flag under `otto-<slug>` and return its full name. */
export function registerWorkbenchFlag<TOptions>(
  pi: { registerFlag: (name: string, options: TOptions) => void },
  slug: string,
  options: TOptions,
): string {
  const name = workbenchFlag(slug);
  pi.registerFlag(name, options);
  return name;
}

/** Register a workbench-only tool under `otto_<slug>` and return its full name. */
export function registerWorkbenchTool<TDef extends Record<string, unknown>>(
  pi: { registerTool: (def: never) => void },
  slug: string,
  definition: Omit<TDef, "name">,
): string {
  const name = workbenchTool(slug);
  pi.registerTool({ ...definition, name } as never);
  return name;
}

/** Shared-contract background job tool names (owned by `jobs`, read by guards). */
export const JOB_TOOLS = {
  start: "job_start",
  list: "job_list",
  output: "job_output",
  extend: "job_extend",
  kill: "job_kill",
} as const;

/** Shared-contract subagent tool name (owned by `subagent`, read by `model-router`). */
export const SUBAGENT_TOOL = "subagent" as const;
