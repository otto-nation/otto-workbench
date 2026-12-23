import { readFileSync, realpathSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from "node:path";

/**
 * Which context files a read, edit or write reaches below the session's cwd,
 * kept apart from the extension.
 *
 * index.ts imports its result helpers from the Pi SDK as values, so only a Pi
 * session can load it. This file pulls in node builtins and nothing else, so a
 * test can run it under plain `node`.
 *
 * Pi loads context files from the cwd and its ancestors at startup. A file in a
 * subdirectory the session only reaches later is never seen; this finds it.
 */

/**
 * Context file names, in precedence order. Mirrors Pi core's
 * `loadContextFileFromDir` in `dist/core/resource-loader.js`.
 */
export const CONTEXT_FILENAMES = [
  "AGENTS.override.md",
  "AGENTS.md",
  "AGENTS.MD",
  "CLAUDE.md",
  "CLAUDE.MD",
] as const;

/** Per-file cap on injected context, in UTF-8 bytes. */
export const MAX_FILE_BYTES = 50 * 1024;

/** Cap across the files injected into one tool result, in UTF-8 bytes. */
export const MAX_TOTAL_BYTES = 100 * 1024;

/** Tag wrapping an injected file; eviction recognises results by it. */
export const SUBDIR_CONTEXT_TAG = "subdirectory-context";

/** Marker value for a context file the session touched directly. */
export const SELF_MARKER = "__self__";

export type SubdirContextFile = {
  canonicalPath: string;
  relPath: string;
  dirRelPath: string;
  content: string;
  truncatedBytes: number;
};

export type SubdirDiscovery = {
  files: SubdirContextFile[];
  selfMatchedCanonicalPath: string | null;
};

const EMPTY: SubdirDiscovery = { files: [], selfMatchedCanonicalPath: null };

/** RAWPATH as a tool would resolve it: `@` stripped, `~` expanded, relative to CWD. */
export function resolveTargetPath(rawPath: string, cwd: string): string | null {
  let p = rawPath.trim();
  if (p.startsWith("@")) p = p.slice(1);
  if (!p) return null;
  if (p === "~") p = homedir();
  else if (p.startsWith("~/")) p = join(homedir(), p.slice(2));
  return isAbsolute(p) ? resolve(p) : resolve(cwd, p);
}

/** Whether CHILD is strictly inside PARENT (both canonical). */
function strictlyInside(parent: string, child: string): boolean {
  const rel = relative(parent, child);
  return rel.length > 0 && rel !== ".." && !rel.startsWith(`..${sep}`) && !isAbsolute(rel);
}

function canonicalTarget(resolved: string): string | null {
  try {
    return realpathSync(resolved);
  } catch {
    // The file may not exist yet (a `write`); its directory must.
  }
  try {
    return join(realpathSync(dirname(resolved)), basename(resolved));
  } catch {
    return null;
  }
}

function isSkippedDir(relDir: string): boolean {
  return relDir.split(sep).some((part) => part === ".git" || part === "node_modules");
}

/** The canonical path of the first context file in DIR, or null. */
function contextFileIn(dir: string, canonicalCwd: string): string | null {
  for (const name of CONTEXT_FILENAMES) {
    try {
      const candidate = join(dir, name);
      if (!statSync(candidate).isFile()) continue;
      const canonical = realpathSync(candidate);
      return strictlyInside(canonicalCwd, dirname(canonical)) ? canonical : null;
    } catch {
      // Missing or unreadable: try the next name.
    }
  }
  return null;
}

/** Cut BUF to at most MAX bytes without splitting a UTF-8 character. */
function cutBytes(buf: Buffer, max: number): Buffer {
  if (buf.length <= max) return buf;
  let end = max;
  while (end > 0 && (buf[end]! & 0xc0) === 0x80) end--;
  return buf.subarray(0, end);
}

/**
 * The context files between RAWPATH and CWD that are not already loaded,
 * outermost first. Directories at or above CWD are Pi's startup load and are
 * never walked; a target outside CWD, by path or through a symlink, yields
 * nothing.
 *
 * When the target is itself a context file, `selfMatchedCanonicalPath` names it
 * so the caller marks it loaded without injecting its own body again.
 */
export function discoverSubdirContextFiles(
  rawPath: string,
  cwd: string,
  alreadyLoaded: ReadonlySet<string>,
): SubdirDiscovery {
  const resolved = resolveTargetPath(rawPath, cwd);
  if (!resolved) return EMPTY;
  let canonicalCwd: string;
  try {
    canonicalCwd = realpathSync(cwd);
  } catch {
    return EMPTY;
  }
  const target = canonicalTarget(resolved);
  if (!target || !strictlyInside(canonicalCwd, target)) return EMPTY;

  let selfMatched: string | null = null;
  const names = CONTEXT_FILENAMES as readonly string[];
  if (names.includes(basename(target)) || names.includes(basename(resolved))) {
    try {
      if (statSync(target).isFile()) selfMatched = target;
    } catch {
      // Not there yet: nothing to mark.
    }
  }

  const found: string[] = [];
  const seen = new Set<string>(alreadyLoaded);
  for (let dir = dirname(target); strictlyInside(canonicalCwd, dir); dir = dirname(dir)) {
    if (isSkippedDir(relative(canonicalCwd, dir))) continue;
    const file = contextFileIn(dir, canonicalCwd);
    if (!file) continue;
    if (file === target) {
      selfMatched = file;
      continue;
    }
    if (file === selfMatched || seen.has(file)) continue;
    seen.add(file);
    found.push(file);
  }
  found.reverse();

  const files: SubdirContextFile[] = [];
  let total = 0;
  for (const canonicalPath of found) {
    const remaining = MAX_TOTAL_BYTES - total;
    if (remaining <= 0) break;
    let text: string;
    try {
      text = readFileSync(canonicalPath, "utf-8");
    } catch {
      continue;
    }
    if (text.charCodeAt(0) === 0xfeff) text = text.slice(1);
    const full = Buffer.from(text, "utf-8");
    const kept = cutBytes(full, Math.min(MAX_FILE_BYTES, remaining));
    // Budget too small for even one character: defer the file to a later call.
    if (kept.length === 0 && full.length > 0) break;
    total += kept.length;
    files.push({
      canonicalPath,
      relPath: relative(canonicalCwd, canonicalPath).split(sep).join("/"),
      dirRelPath: relative(canonicalCwd, dirname(canonicalPath)).split(sep).join("/"),
      content: kept.toString("utf-8"),
      truncatedBytes: full.length - kept.length,
    });
  }
  return { files, selfMatchedCanonicalPath: selfMatched };
}

/** FILES as one text block, each wrapped in a `subdirectory-context` tag. */
export function formatSubdirContextBlock(files: readonly SubdirContextFile[]): string {
  return files
    .map((f) => {
      const note =
        f.truncatedBytes > 0
          ? `\n[truncated: ${f.truncatedBytes} bytes omitted; read ${f.relPath} for the rest]`
          : "";
      return (
        `<${SUBDIR_CONTEXT_TAG} path="${f.relPath}">\n` +
        `Instructions for files under ${f.dirRelPath}/. Follow these for this and subsequent work in that directory.\n\n` +
        `${f.content}${note}\n` +
        `</${SUBDIR_CONTEXT_TAG}>`
      );
    })
    .join("\n\n");
}

function textOf(content: unknown): string {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content
    .map((part) =>
      part && typeof part === "object" && (part as { type?: unknown }).type === "text"
        ? String((part as { text?: unknown }).text ?? "")
        : "",
    )
    .join("\n");
}

/**
 * Forget context files whose injecting tool result is no longer in MESSAGES
 * (pruned on resume, or summarised by compaction), so the next touch of that
 * directory injects them again. Files marked `__self__` stay: the model read
 * those directly.
 */
export function evictMissingFromMessages(
  loadedByPath: Map<string, string>,
  messages: readonly unknown[],
): void {
  const live = new Set<string>();
  for (const m of messages) {
    if (!m || typeof m !== "object") continue;
    const msg = m as { role?: unknown; toolCallId?: unknown; content?: unknown };
    if (msg.role !== "toolResult" || typeof msg.toolCallId !== "string") continue;
    if (textOf(msg.content).includes(`<${SUBDIR_CONTEXT_TAG} `)) live.add(msg.toolCallId);
  }
  for (const [path, toolCallId] of [...loadedByPath]) {
    if (toolCallId !== SELF_MARKER && !live.has(toolCallId)) loadedByPath.delete(path);
  }
}
