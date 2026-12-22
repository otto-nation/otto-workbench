/**
 * Wiring for the `clear-command` Pi extension: registers `/otto-clear`, which
 * starts a fresh session with an empty context, as Claude Code's `/clear` does.
 * Imports Pi SDK types only so bats suites drive it under plain `node`.
 */

import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { registerWorkbenchCommand } from "../_shared/extension-names.ts";

export function wire(pi: ExtensionAPI): void {
  registerWorkbenchCommand(pi, "clear", {
    description: "Start a new session with an empty context (like /new)",
    handler: async (_args: string, ctx: any) => {
      // The command ctx is stale once the session is replaced; post-switch
      // work must use the ctx handed to withSession.
      await ctx.newSession({
        withSession: async (next: any) => {
          if (next.hasUI) next.ui.notify("✓ New session started", "info");
        },
      });
    },
  });
}
