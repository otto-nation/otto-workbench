import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

// /clear mirrors Claude Code: drop the conversation and start a fresh session.
export default function (pi: ExtensionAPI) {
  pi.registerCommand("clear", {
    description: "Start a new session with an empty context (like /new)",
    handler: async (_args, ctx) => {
      const result = await ctx.newSession();
      if (!result.cancelled && ctx.hasUI) ctx.ui.notify("✓ New session started", "info");
    },
  });
}
