/**
 * Loads a subdirectory's AGENTS.md (or CLAUDE.md) the first time the session
 * reads, edits or writes a file under it.
 *
 * Pi loads context files from the cwd and its ancestors at startup, so a file
 * in a subdirectory reached later is never seen. This appends it to the tool
 * result that reached the directory, where the model reads it with the file.
 * Nothing in the system prompt or message history is rewritten, so the prompt
 * cache is untouched.
 *
 * `loadedByPath` records which tool result carried each file. The `context`
 * handler drops entries whose result has left the transcript (resume pruning,
 * compaction), so the file is injected again on the next touch.
 *
 * The discovery lives in ./detect.ts so it can be tested without the SDK.
 */

import {
  isEditToolResult,
  isReadToolResult,
  isWriteToolResult,
  type ExtensionAPI,
} from "@earendil-works/pi-coding-agent";
import {
  SELF_MARKER,
  discoverSubdirContextFiles,
  evictMissingFromMessages,
  formatSubdirContextBlock,
} from "./detect.ts";

export default function (pi: ExtensionAPI) {
  // Canonical context file path -> id of the tool result that carried it.
  const loadedByPath = new Map<string, string>();
  const reset = () => {
    loadedByPath.clear();
  };

  pi.on("session_start", reset);
  pi.on("session_compact", reset);
  pi.on("session_tree", reset);
  pi.on("session_shutdown", reset);

  pi.on("context", async (event) => {
    try {
      evictMissingFromMessages(loadedByPath, event.messages);
    } catch {
      // Eviction is best effort; a stale entry only delays a re-injection.
    }
    return undefined;
  });

  pi.on("tool_result", async (event, ctx) => {
    try {
      if (event.isError || event.parentToolCallId) return undefined;
      if (!(isReadToolResult(event) || isEditToolResult(event) || isWriteToolResult(event))) {
        return undefined;
      }
      const rawPath = event.input?.path;
      if (typeof rawPath !== "string" || !rawPath.trim()) return undefined;

      const { files, selfMatchedCanonicalPath } = discoverSubdirContextFiles(
        rawPath,
        ctx.cwd,
        new Set(loadedByPath.keys()),
      );
      if (selfMatchedCanonicalPath) loadedByPath.set(selfMatchedCanonicalPath, SELF_MARKER);
      if (files.length === 0) return undefined;

      // Recorded before returning so a parallel call cannot inject it twice.
      for (const f of files) loadedByPath.set(f.canonicalPath, event.toolCallId);
      return {
        content: [...event.content, { type: "text" as const, text: formatSubdirContextBlock(files) }],
        ...(event.structuredContent !== undefined
          ? { structuredContent: event.structuredContent }
          : {}),
      };
    } catch {
      return undefined;
    }
  });
}
