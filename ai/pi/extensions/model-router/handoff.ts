import { workbenchCommand } from "../_shared/extension-names.ts";
import { TIERS, type PartialTiers, type Tier } from "../_shared/tiers.ts";
import { resolveNamedModel, type ModelRef } from "./latest.ts";
import { ROUTER_ID, ROUTER_PROVIDER, type Phase } from "./route.ts";

/**
 * Pure helpers for `/otto-handoff <target> [goal]`: argument parsing, target
 * resolution, compaction-aware branch extraction, prompt construction, and the
 * `globalThis` handoff target stash consumed by the replacement session's
 * `session_start`.
 */

export const HANDOFF_SLUG = "handoff" as const;
export const HANDOFF_COMMAND = workbenchCommand(HANDOFF_SLUG);
export const HANDOFF_STASH_KEY = Symbol.for("otto.modelRouter.handoffTarget");

export interface HandoffStash {
  previousSessionFile: string | undefined;
  provider: string;
  id: string;
  thinkingLevel?: string | null;
  initialPhase?: Phase;
}

export interface ResolvedHandoffTarget {
  provider: string;
  id: string;
  thinkingLevel?: string | null;
}

const TIER_SET = new Set<string>(TIERS);

export function parseHandoffArgs(args: string): { target: string; goal: string } | undefined {
  const trimmed = args.trim();
  if (!trimmed) return undefined;
  const match = /^(\S+)(?:\s+([\s\S]+))?$/.exec(trimmed);
  if (!match) return undefined;
  return { target: match[1], goal: (match[2] ?? "").trim() };
}

function splitProviderId(label: string): { provider: string; id: string } {
  const slash = label.indexOf("/");
  return { provider: label.slice(0, slash), id: label.slice(slash + 1) };
}

export function resolveHandoffTarget(
  target: string,
  tiers: PartialTiers,
  available: readonly ModelRef[],
  configured: readonly { provider: string; id: string }[],
): ResolvedHandoffTarget {
  const lower = target.toLowerCase();
  if (TIER_SET.has(lower)) {
    const tier = lower as Tier;
    const ref = tiers[tier];
    if (!ref) {
      throw new Error(`models.${tier} is not configured — set it in config.yml.`);
    }
    if (ref.provider) {
      return { provider: ref.provider, id: ref.id, thinkingLevel: ref.level };
    }
    const { provider, id } = splitProviderId(resolveNamedModel(ref.id, available, configured));
    return { provider, id, thinkingLevel: ref.level };
  }
  if (lower === ROUTER_ID) {
    return { provider: ROUTER_PROVIDER, id: ROUTER_ID };
  }
  return splitProviderId(resolveNamedModel(target, available, configured));
}

function entryToMessage(entry: unknown): unknown {
  if (entry === null || typeof entry !== "object") return undefined;
  const rec = entry as Record<string, unknown>;
  if (rec.type === "message") return rec.message;
  if (rec.type === "compaction") {
    return {
      role: "compactionSummary",
      summary: rec.summary,
      tokensBefore: rec.tokensBefore,
      timestamp: typeof rec.timestamp === "string" ? new Date(rec.timestamp).getTime() : Date.now(),
    };
  }
  return undefined;
}

/**
 * Extracts messages from BRANCH starting at the latest compaction entry (plus
 * entries from its `firstKeptEntryId` onward), matching Pi's handoff example.
 */
export function getHandoffMessages(branch: readonly unknown[]): unknown[] {
  let compactionIndex = -1;
  for (let i = branch.length - 1; i >= 0; i--) {
    const entry = branch[i];
    if (entry !== null && typeof entry === "object" && (entry as { type?: unknown }).type === "compaction") {
      compactionIndex = i;
      break;
    }
  }
  if (compactionIndex < 0) {
    return branch.map(entryToMessage).filter((m) => m !== undefined);
  }
  const compaction = branch[compactionIndex] as { firstKeptEntryId?: unknown };
  const firstKeptIndex = branch.findIndex(
    (entry) =>
      entry !== null && typeof entry === "object" && (entry as { id?: unknown }).id === compaction.firstKeptEntryId,
  );
  const compactedBranch = [
    compaction,
    ...(firstKeptIndex >= 0 ? branch.slice(firstKeptIndex, compactionIndex) : []),
    ...branch.slice(compactionIndex + 1),
  ];
  return compactedBranch.map(entryToMessage).filter((m) => m !== undefined);
}

export function buildHandoffSystemPrompt(hasGoal: boolean): string {
  const focus = hasGoal
    ? "3. Clearly states the next task based on the user's goal and keeps only the open context needed for that goal"
    : "3. Summarizes the current state and concrete next steps so the new thread can pick up directly";
  return [
    "You are a context transfer assistant. Given a conversation history, generate a focused prompt for a fresh session that:",
    "",
    "1. Summarizes key decisions made, approaches taken, and findings from the conversation",
    "2. Lists relevant files discussed or modified",
    focus,
    "4. Is self-contained — the new thread must proceed without access to the old conversation",
    "",
    "Output only the prompt itself, with no preamble.",
  ].join("\n");
}

export function buildHandoffUserPrompt(conversationText: string, goal: string): string {
  if (goal) {
    return `## Conversation History\n\n${conversationText}\n\n## User's Goal for New Thread\n\n${goal}`;
  }
  return `## Conversation History\n\n${conversationText}\n\n## Task\n\nSummarize the current state, decisions, files, and next steps for continuing in a new thread.`;
}

function globalStash(): Record<symbol, unknown> {
  return globalThis as unknown as Record<symbol, unknown>;
}

export function stashHandoffTarget(target: HandoffStash): void {
  globalStash()[HANDOFF_STASH_KEY] = target;
}

export function clearHandoffTarget(): void {
  delete globalStash()[HANDOFF_STASH_KEY];
}

/**
 * Consumes and deletes the stashed handoff target. Returns it only when
 * REASON is `"new"` and PREVIOUS_SESSION_FILE matches the stashed file; any
 * non-matching stash is deleted and ignored.
 */
export function consumeHandoffTarget(
  reason: string,
  previousSessionFile: string | undefined,
): HandoffStash | undefined {
  const stash = globalStash()[HANDOFF_STASH_KEY] as HandoffStash | undefined;
  delete globalStash()[HANDOFF_STASH_KEY];
  if (!stash) return undefined;
  if (reason !== "new" || previousSessionFile !== stash.previousSessionFile) return undefined;
  return stash;
}
