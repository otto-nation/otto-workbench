import {
  TIERS,
  formatTierTarget,
  type PartialTiers,
  type Tier,
} from "../_shared/tiers.ts";

/**
 * Rewrite Pi `subagent` model arguments onto the workbench tiers, and the
 * prompt guidelines that used to name grok / gemini / opus as if they were
 * the tiers.
 *
 * Imports `_shared/tiers` only, so a test loads it under plain `node`.
 */

/** One task or chain step on the subagent tool. */
export interface SubagentTaskInput {
  model?: string;
}

/** The subagent tool's arguments, as `tool_call` sees them. */
export interface SubagentCallInput {
  model?: string;
  tasks?: SubagentTaskInput[];
  chain?: SubagentTaskInput[];
}

/**
 * Slash-free names the vendor `subagent` tool treats as shortcuts, plus the
 * workbench and Superpowers tier words. Anything containing `/` is a
 * `provider/id` and is left alone.
 */
const ALIAS_TIER: Record<string, Tier> = {
  deep: "deep",
  capable: "deep",
  "most capable": "deep",
  opus: "deep",
  "opus-5": "deep",
  "opus-5.5": "deep",
  "opus-5-5": "deep",
  "claude-opus-5": "deep",
  "claude-opus-5-5": "deep",
  standard: "standard",
  "mid-tier": "standard",
  sonnet: "standard",
  grok: "standard",
  "grok-4.6": "standard",
  light: "light",
  cheap: "light",
  cheapest: "light",
  fast: "light",
  haiku: "light",
  gemini: "light",
  "gemini-flash": "light",
  "gemini-3.8-flash": "light",
  "gemini-3.7-flash": "light",
};

const TIER_USE: Record<Tier, string> = {
  deep:
    "work where a wrong first move is expensive — planning a large refactor or " +
    "cross-cutting change, choosing an architecture, reviewing a risky diff, " +
    "subtle correctness or concurrency analysis.",
  standard:
    "the default for most subagents — long agentic loops, multi-step tool use, " +
    "anything that is neither bulk extraction nor a high-stakes design call.",
  light:
    "volume or rote work you should not grind through yourself — reading a pile of " +
    "PR / review comments, digesting CI or test-failure logs, grepping a large tree, " +
    "extracting structure from a long document. One stated question, not a multi-step " +
    "agentic loop.",
};

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Whether PROMPT names TOKEN as its own word, case-insensitive. */
export function userNamedModel(prompt: string, token: string): boolean {
  const trimmed = token.trim();
  if (!trimmed) return false;
  return new RegExp(`(^|[^A-Za-z0-9_])${escapeRegExp(trimmed)}([^A-Za-z0-9_]|$)`, "i").test(prompt);
}

/**
 * The model string to spawn, or `undefined` to inherit the session.
 *
 * A `provider/id` is returned unchanged. A slash-free alias becomes that
 * alias's workbench tier, unless the user named the alias on this turn, or
 * the tier is unset — then inherit, so a missing `models.deep` cannot leak
 * the vendor opus shortcut.
 */
export function resolveSubagentModel(
  requested: string | undefined,
  userPrompt: string,
  tiers: PartialTiers,
): string | undefined {
  const trimmed = requested?.trim() ?? "";
  if (!trimmed) return undefined;
  if (trimmed.includes("/")) return trimmed;
  const tier = ALIAS_TIER[trimmed.toLowerCase()];
  if (!tier) return trimmed;
  if (userNamedModel(userPrompt, trimmed)) return trimmed;
  const ref = tiers[tier];
  return ref ? formatTierTarget(ref) : undefined;
}

function rewriteField(target: SubagentTaskInput, userPrompt: string, tiers: PartialTiers): void {
  if (typeof target.model !== "string") return;
  const next = resolveSubagentModel(target.model, userPrompt, tiers);
  if (next === undefined) {
    delete target.model;
    return;
  }
  target.model = next;
}

/** Mutates INPUT's `model` fields in place. */
export function rewriteSubagentInput(
  input: SubagentCallInput,
  userPrompt: string,
  tiers: PartialTiers,
): void {
  rewriteField(input, userPrompt, tiers);
  for (const task of input.tasks ?? []) rewriteField(task, userPrompt, tiers);
  for (const step of input.chain ?? []) rewriteField(step, userPrompt, tiers);
}

/**
 * Vendor `subagent` routing bullets, which name grok / gemini / opus as if
 * they were the workbench tiers. Workbench bullets and the pin-to-parent
 * notice are kept.
 */
export function isVendorSubagentGuideline(text: string): boolean {
  if (/workbench tier|models\.deep|Do not pass opus|pins subagents to the parent model/i.test(text)) {
    return false;
  }
  return /\b(opus|grok|gemini)\b/i.test(text);
}

export function stripVendorGuidelines(guidelines: readonly string[]): string[] {
  return guidelines.filter((text) => !isVendorSubagentGuideline(text));
}

/** Prompt bullets that name the live `models.*` targets as `deep` / `standard` / `light`. */
export function subagentTierGuidelines(tiers: PartialTiers): string[] {
  const rows = TIERS.flatMap((tier) => {
    const ref = tiers[tier];
    if (!ref) return [];
    return [`  ${tier} — ${TIER_USE[tier]} Currently \`models.${tier}\` (${formatTierTarget(ref)}).`];
  });
  if (rows.length === 0) return [];
  return [
    "When a skill names a model tier instead of a model (cheap / fast / haiku, " +
      "standard / mid-tier / sonnet, most capable / deep), pass the workbench tier " +
      "(`deep`, `standard`, `light`) as `model` on the subagent tool. The workbench " +
      "resolves those names to `models.*` in config.yml. Do not pass opus, grok, gemini, " +
      "or any other hardcoded model name: those aliases are rewritten to the matching " +
      "tier unless the user named that model on this turn. A `provider/id` the user " +
      "named outright is passed through. Omit `model` to inherit the session model, " +
      "and omit it when the session is a local model (oss-120b) so children stay on " +
      "that server.\n" +
      rows.join("\n"),
    "Prefer standard for most subagents. light is volume/rote; deep is judgement. " +
      "Anything that edits files, runs tests, or is more than one stated question " +
      "is an agentic loop: use standard, even where the skill says cheap. " +
      "light only for a single read-and-answer with no edits. " +
      "Pass `model` explicitly as a tier name for every such dispatch.",
  ];
}
