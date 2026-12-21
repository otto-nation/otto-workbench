/**
 * Runtime fallback tool registration for global workbench Pi extensions.
 *
 * Pi runs `detectExtensionConflicts()` right after all extension factories
 * return and exits 1 on any duplicate tool name. Calling `pi.registerTool()`
 * inside `session_start` avoids load-time conflicts while running after every
 * project-local extension (Pi loads `.pi/extensions/` before user extensions
 * and dispatches `session_start` in load order).
 *
 * All-or-nothing group semantics: when a cohesive tool set (such as `jobs`)
 * shares state behind one manager, any existing tool name in the group means
 * another extension already owns that capability, so the whole group yields
 * rather than registering half a tool set against an empty manager.
 */

export interface FallbackToolTarget {
  getAllTools?: () => ReadonlyArray<{ name: string }>;
  registerTool: (tool: never) => void;
}

export interface NamedToolDefinition {
  name: string;
  [key: string]: unknown;
}

export interface FallbackRegistrationResult {
  readonly registered: boolean;
  readonly conflicts: readonly string[];
}

/**
 * Register `tools` on `pi` unless any tool name in the group is already
 * registered in the session. Call from a `session_start` handler after
 * project-local extensions have run.
 */
export function registerFallbackTools(
  pi: FallbackToolTarget,
  tools: readonly NamedToolDefinition[],
): FallbackRegistrationResult {
  const existing = new Set((pi.getAllTools?.() ?? []).map((t) => t.name));
  const conflicts = tools.map((t) => t.name).filter((name) => existing.has(name));
  if (conflicts.length > 0) {
    return { registered: false, conflicts };
  }
  for (const tool of tools) {
    pi.registerTool(tool as never);
  }
  return { registered: true, conflicts: [] };
}
