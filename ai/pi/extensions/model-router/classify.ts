import { freeformUserPrompt, type RouteMessage, type RouteReason, type Tier } from "./route.ts";
import type { Vendor } from "./vendor.ts";

/**
 * Pure turn-0 intent classification helpers for `workbench/auto`.
 *
 * When `models.deep` and `models.standard` belong to different vendors, the
 * first completed assistant reply pins the session's vendor. A natural-language
 * opening prompt without `/skill:<deep>` or `DEEP_PHRASES` would otherwise
 * default to `standard`, locking the pin onto `standard`'s vendor before the
 * model can even load a planning skill. Classifying that opening prompt on
 * `models.light` before turn 1 runs lets planning sessions form their pin on
 * `deep`'s vendor from the first reply.
 *
 * Imports only `./route.ts` and type-only `./vendor.ts`, so tests load it
 * directly under plain `node`.
 */

export const CLASSIFY_TIMEOUT_MS = 3000;
export const CLASSIFY_MAX_TOKENS = 16;
export const CLASSIFY_PROMPT_CAP = 4000;

export type Turn0Verdict = "planning" | "standard";

export interface Turn0ClassifyGateInput {
  reason: RouteReason;
  pinned: Vendor | undefined;
  hasState: boolean;
  decidedTier: Tier;
  deepVendor: Vendor | undefined;
  standardVendor: Vendor | undefined;
  messages: readonly RouteMessage[];
}

/**
 * Returns the opening free-form user prompt to classify on turn 0, or
 * `undefined` when classification should be skipped (not turn 0, already pinned
 * or stateful, already routed to `deep`, single-vendor deep/standard, or
 * opening with an explicit `/skill:<name>` expansion).
 */
export function shouldClassifyTurn0(input: Turn0ClassifyGateInput): string | undefined {
  if (input.reason !== "user") return undefined;
  if (input.pinned !== undefined || input.hasState) return undefined;
  if (input.decidedTier !== "standard") return undefined;
  if (!input.deepVendor || !input.standardVendor || input.deepVendor === input.standardVendor) {
    return undefined;
  }
  return freeformUserPrompt(input.messages);
}

const SYSTEM_PROMPT = [
  "You classify a software-engineering session's opening user prompt into one of two routing phases: `planning` or `standard`.",
  "",
  "Reply `planning` when the user is starting:",
  "- Designing, architecting, brainstorming, or planning a new feature, system change, or cross-cutting refactor (including requests like \"we need to support X\", \"how should we design Y\", or \"is X the right move?\")",
  "- Diagnosing or debugging a bug, unexpected behavior, production incident, root-cause investigation, or postmortem",
  "- Planning a dependency upgrade or framework migration",
  "- Open-ended technical research or trade-off analysis before deciding what to build",
  "",
  "Reply `standard` when the user is asking for:",
  "- A direct, well-specified small edit, typo fix, or rename",
  "- An operational workflow (fixing CI failures on listed PRs, addressing PR review comments, rebasing/updating branches, standup, running commands, looking up a fact, or reading a file)",
  "- A simple question or quick explanation",
  "",
  "Output ONLY the single word `planning` or `standard` with no other text.",
].join("\n");

export function buildTurn0ClassifyContext(prompt: string, timestamp: number) {
  const clipped = prompt.slice(0, CLASSIFY_PROMPT_CAP);
  return {
    systemPrompt: SYSTEM_PROMPT,
    messages: [
      {
        role: "user" as const,
        content: [{ type: "text" as const, text: clipped }],
        timestamp,
      },
    ],
  };
}

/**
 * Strict boundary parser for the classifier reply. Returns `"planning"`,
 * `"standard"`, or `undefined` when the output is empty or unrecognized.
 */
export function parseTurn0Classification(text: string): Turn0Verdict | undefined {
  const cleaned = text.trim().replace(/^[`"'*_\s]+|[`"'*_.\s!]+$/g, "").toLowerCase();
  if (cleaned === "planning") return "planning";
  if (cleaned === "standard") return "standard";
  return undefined;
}
