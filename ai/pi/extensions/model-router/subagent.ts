import {
  TIERS,
  formatTierTarget,
  type PartialTiers,
  type Tier,
} from "../_shared/tiers.ts";
import { HANDOFF_COMMAND } from "./handoff.ts";
import { resolveNamedModel, UnresolvedModelError, type ModelRef } from "./latest.ts";

/**
 * Rewrite Pi `subagent` model arguments onto the workbench tiers, and the
 * prompt guidelines that used to name grok / gemini / opus as if they were
 * the tiers.
 *
 * Imports `_shared/tiers`, `./handoff.ts` (which pulls `./route.ts`) and
 * `./latest.ts`, all plain TS, so a test loads it under plain `node`.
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
 * Workbench and Superpowers tier words. These are never a user-named vendor
 * shortcut: "do a deep review" must still resolve to `models.deep`.
 */
const TIER_WORDS = new Set([
  "deep",
  "standard",
  "light",
  "capable",
  "most capable",
  "mid-tier",
  "cheap",
  "cheapest",
  "fast",
]);

/**
 * Slash-free names the vendor `subagent` tool treats as shortcuts, plus the
 * workbench and Superpowers tier words. Anything containing `/` is a
 * `provider/id` and is left alone. Versioned family ids (opus-5.6, grok-4.7)
 * match by prefix in `aliasTier` so the table does not have to list each cut.
 */
const ALIAS_TIER: Record<string, Tier> = {
  deep: "deep",
  capable: "deep",
  "most capable": "deep",
  opus: "deep",
  standard: "standard",
  "mid-tier": "standard",
  sonnet: "standard",
  grok: "standard",
  light: "light",
  cheap: "light",
  cheapest: "light",
  fast: "light",
  haiku: "light",
  gemini: "light",
  "gemini-flash": "light",
};

function aliasTier(name: string): Tier | undefined {
  const key = name.toLowerCase();
  const exact = ALIAS_TIER[key];
  if (exact) return exact;
  if (/^(claude-)?opus(\b|-)/.test(key) || key.startsWith("claude-opus")) return "deep";
  if (/^(claude-)?sonnet(\b|-)/.test(key) || key.startsWith("claude-sonnet")) return "standard";
  if (/^grok(\b|-)/.test(key)) return "standard";
  if (/^(claude-)?haiku(\b|-)/.test(key) || key.startsWith("claude-haiku")) return "light";
  // Flash variants are the cheap shortcut. A bare Gemini id (gemini-4-neon) is
  // not Flash and must not be rewritten onto models.light.
  if (/^gemini(-[\w.]+)*-flash$/.test(key)) return "light";
  return undefined;
}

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

/**
 * Whether this turn asks to use TOKEN as a vendor shortcut. Hyphens stay part
 * of the token so `gemini-cli` is not `gemini`. A leading `claude-` is dropped,
 * and `-`, `.` and whitespace inside the token are interchangeable, so
 * `claude-opus-5-5` matches "use opus 5.5". An optional article may follow the
 * verb ("run an opus subagent", "using the opus"), and "<token> subagent" counts
 * as a request. Incidental or negated mentions ("opus was too slow", "don't use
 * an opus") do not count.
 */
export function userNamedModel(prompt: string, token: string): boolean {
  const parts = token
    .trim()
    .replace(/^claude-/i, "")
    .split(/[-.\s]+/)
    .filter(Boolean);
  if (parts.length === 0) return false;
  // The prompt may spell the id with a `claude` prefix and a trailing version
  // ("claude-opus-5-5", "opus 5.5") whatever form the token took.
  const t = `(?:claude[-.\\s]+)?${parts.map(escapeRegExp).join("[-.\\s]+")}(?:[-.\\s]+\\d+(?:[-.]\\d+)*)?`;
  const article = "(?:(?:a|an|the)\\s+)?";
  // The trailing boundary is a lookahead so "<token> subagent" and "<token> was"
  // can still consume the whitespace that follows the token.
  const word = `(^|[^A-Za-z0-9_-])${t}(?=[^A-Za-z0-9_-]|$)`;
  if (!new RegExp(word, "i").test(prompt)) return false;
  if (new RegExp(`\\b(don'?t|do not|never|not)\\s+(use\\s+)?${article}${t}\\b`, "i").test(prompt)) return false;
  if (new RegExp(`${word}\\s+was\\b`, "i").test(prompt)) return false;
  return (
    new RegExp(`\\b(use|using|run(?:ning)?|pass(?:ing)?|on|with)\\s+${article}${t}\\b`, "i").test(prompt) ||
    new RegExp(`${word}\\s+(for|subagent)\\b`, "i").test(prompt)
  );
}

/** Tier entries with a provider, as the resolver's `configured` preference list. */
function configuredRefsFrom(tiers: PartialTiers): ModelRef[] {
  return TIERS.flatMap((tier) => {
    const ref = tiers[tier];
    return ref?.provider ? [{ provider: ref.provider, id: ref.id }] : [];
  });
}

/**
 * The model string to spawn, or `undefined` to inherit the session.
 *
 * A `provider/id` is returned unchanged. A slash-free alias becomes that
 * alias's workbench tier, unless the user named the alias on this turn, or
 * the tier is unset — then inherit, so a missing `models.deep` cannot leak
 * the vendor opus shortcut.
 *
 * With AVAILABLE given, a model the user named resolves to the newest matching
 * `provider/id` Pi serves, and throws `UnresolvedModelError` when none does. A
 * bare non-alias id the user did not necessarily name is resolved the same way
 * but stays as written when nothing matches.
 */
export function resolveSubagentModel(
  requested: string | undefined,
  userPrompt: string,
  tiers: PartialTiers,
  available?: readonly ModelRef[],
): string | undefined {
  const trimmed = requested?.trim() ?? "";
  if (!trimmed) return undefined;
  if (trimmed.includes("/")) return trimmed;
  const key = trimmed.toLowerCase();
  const tier = aliasTier(trimmed);
  if (!tier) {
    if (!available || TIER_WORDS.has(key)) return trimmed;
    try {
      return resolveNamedModel(trimmed, available, configuredRefsFrom(tiers));
    } catch (error) {
      if (error instanceof UnresolvedModelError) return trimmed;
      throw error;
    }
  }
  if (!TIER_WORDS.has(key) && userNamedModel(userPrompt, trimmed)) {
    return available ? resolveNamedModel(trimmed, available, configuredRefsFrom(tiers)) : trimmed;
  }
  const ref = tiers[tier];
  return ref ? formatTierTarget(ref) : undefined;
}

function rewriteField(
  target: SubagentTaskInput,
  userPrompt: string,
  tiers: PartialTiers,
  available?: readonly ModelRef[],
): void {
  if (typeof target.model !== "string") return;
  const next = resolveSubagentModel(target.model, userPrompt, tiers, available);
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
  available?: readonly ModelRef[],
): void {
  rewriteField(input, userPrompt, tiers, available);
  for (const task of input.tasks ?? []) rewriteField(task, userPrompt, tiers, available);
  for (const step of input.chain ?? []) rewriteField(step, userPrompt, tiers, available);
}

/**
 * Vendor `subagent` routing bullets, which name grok / gemini / opus as if
 * they were the workbench tiers. Workbench bullets and the pin-to-parent
 * notice are kept.
 */
export function isVendorSubagentGuideline(text: string): boolean {
  if (
    /workbench tier|models\.deep|Do not pass opus|pins subagents to the parent model|in-thread switch to another vendor/i.test(
      text,
    ) ||
    text.toLowerCase().includes(`/${HANDOFF_COMMAND}`)
  ) {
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
      "tier unless the user named that model on this turn. A model the user named " +
      "on this turn goes in bare (a family such as `opus`, a version such as `opus-5.5`, or an id): " +
      "the workbench resolves it to the newest model Pi serves for an unversioned family, " +
      "or exactly the named version otherwise, and blocks the call with a reason when nothing " +
      "matches. A `provider/id` is passed through unchanged. When the user named no model, " +
      "prefer the tier names. Omit `model` to inherit the session model, " +
      "and omit it when the session is a local model (oss-120b) so children stay on " +
      "that server.\n" +
      rows.join("\n"),
    "Prefer standard for most subagents. light is volume/rote; deep is judgement. " +
      "Anything that edits files, runs tests, or is more than one stated question " +
      "is an agentic loop: use standard, even where the skill says cheap. " +
      "light only for a single read-and-answer with no edits. " +
      "Pass `model` explicitly as a tier name for every such dispatch.",
    "When the user asks for a different model mid-conversation (\"use opus to review\", " +
      "\"use neon to investigate\", \"use grok for implementation\"), dispatch that work " +
      "through `subagent`. Never expect, or try, an in-thread switch to another vendor.",
    "When the user wants a multi-turn conversation on another vendor, point them to " +
      `\`/${HANDOFF_COMMAND} <tier|model> [goal]\`.`,
  ];
}
