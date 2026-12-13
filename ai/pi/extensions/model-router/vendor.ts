import { ROUTER_PROVIDER } from "./route.ts";

/**
 * Single owner of model-to-vendor classification for Pi sessions.
 *
 * Imports only ROUTER_PROVIDER from ./route.ts so tests load it directly under
 * plain `node`. Provider-first classification keeps multi-vendor hosts like
 * `google-vertex` accurate by letting the model ID decide there while still
 * recognising single-vendor providers directly.
 */

export type Vendor = string;

export interface AssistantModelRef {
  provider: string;
  id: string;
}

const ANTHROPIC_PROVIDERS = new Set(["anthropic", "google-vertex-claude"]);
const OPENAI_PROVIDERS = new Set(["openai", "openai-codex", "azure-openai"]);

const CLAUDE_ID = /(?:^|\/|\.)claude-/;
const GEMINI_ID = /(?:^|\/)gemini-/;
const GROK_ID = /(?:^|\/)grok-/;
const GPT_ID = /(?:^|\/)gpt-/;

export function vendorOf(model: { provider?: string; id: string }): Vendor | undefined {
  const provider = (model.provider ?? "").toLowerCase();
  if (provider === ROUTER_PROVIDER) return undefined;
  const id = model.id.toLowerCase();

  if (ANTHROPIC_PROVIDERS.has(provider) || CLAUDE_ID.test(id)) return "anthropic";
  if (provider === "google" || GEMINI_ID.test(id)) return "google";
  if (provider === "xai" || GROK_ID.test(id)) return "xai";
  if (OPENAI_PROVIDERS.has(provider) || GPT_ID.test(id)) return "openai";
  return `${provider}/${id}`;
}

function unwrapMessage(entry: unknown): Record<string, unknown> | undefined {
  if (entry === null || typeof entry !== "object") return undefined;
  const record = entry as Record<string, unknown>;
  if (typeof record.role === "string") return record;
  if (record.message !== null && typeof record.message === "object") {
    const inner = record.message as Record<string, unknown>;
    if (typeof inner.role === "string") return inner;
  }
  return undefined;
}

/**
 * Provider and model id of the latest assistant turn in ENTRIES that completed
 * without error or abort, or undefined when the branch has none. Accepts both
 * raw `Message[]` (`ModelRouteRequest.messages`) and `SessionEntry[]`
 * (`sessionManager.getBranch()`).
 */
function successfulAssistantAt(entries: readonly unknown[], index: number): AssistantModelRef | undefined {
  const msg = unwrapMessage(entries[index]);
  if (!msg || msg.role !== "assistant") return undefined;
  if (msg.stopReason === "error" || msg.stopReason === "aborted") return undefined;
  if (typeof msg.provider !== "string" || !msg.provider) return undefined;
  if (typeof msg.model !== "string" || !msg.model) return undefined;
  if (vendorOf({ provider: msg.provider, id: msg.model }) === undefined) return undefined;
  return { provider: msg.provider, id: msg.model };
}

export function latestSuccessfulAssistant(entries: readonly unknown[]): AssistantModelRef | undefined {
  for (let i = entries.length - 1; i >= 0; i--) {
    const found = successfulAssistantAt(entries, i);
    if (found) return found;
  }
  return undefined;
}

function firstSuccessfulAssistant(entries: readonly unknown[]): AssistantModelRef | undefined {
  for (let i = 0; i < entries.length; i++) {
    const found = successfulAssistantAt(entries, i);
    if (found) return found;
  }
  return undefined;
}

/**
 * Vendor of the first completed assistant reply in ENTRIES, or undefined on an
 * empty / turn-0 branch. Skipping error and aborted turns ensures a refusal
 * from a wrong vendor cannot pin the session to the refusing vendor.
 */
export function sessionVendor(entries: readonly unknown[]): Vendor | undefined {
  const first = firstSuccessfulAssistant(entries);
  return first ? vendorOf(first) : undefined;
}
