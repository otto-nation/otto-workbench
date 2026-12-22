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
      const result = await ctx.newSession();
      if (!result.cancelled && ctx.hasUI) ctx.ui.notify("✓ New session started", "info");
    },
  });
}
