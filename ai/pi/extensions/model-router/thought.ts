/**
 * Vertex Gemini 4 rejects a request whose active-turn functionCall parts have
 * no thoughtSignature. Pi's transformMessages keeps a thoughtSignature only
 * when provider, API and model ID all match, so a same-vendor cross-ID replay
 * between two Gemini 4 models omits the field.
 *
 * Google documents `skip_thought_signature_validator` as the last-resort
 * marker for imported functionCall parts. Live Vertex (2026-12-04) accepts
 * the raw string on gemini-4-neon and still 400s without it. Gemini 3 on
 * Vertex rejected the same marker as invalid JSON, so this injects only for
 * major version >= 4.
 *
 * Native signatures and parallel siblings stay untouched: Gemini 4 only
 * requires a signature on the first functionCall of each model step.
 *
 * ceiling: Pi's google-shared convertMessages omits thoughtSignature on
 * cross-model functionCall parts (same-vendor cross-ID Gemini 4 replay), and
 * Vertex Gemini 4 400s without one (earendil-works/pi#12420). Upgrade when a
 * live unsigned cross-ID Gemini 4 tool replay through @earendil-works/pi-ai
 * completeSimple no longer 400s, or when convertMessages itself attaches a
 * signature for that handoff.
 */

export const SKIP_THOUGHT_SIGNATURE = "skip_thought_signature_validator";

export function geminiMajorVersion(modelId: string): number | undefined {
  const match = modelId.toLowerCase().match(/gemini(?:-live)?-(\d+)/);
  if (!match) return undefined;
  return Number.parseInt(match[1], 10);
}

interface Part {
  functionCall?: unknown;
  thoughtSignature?: unknown;
  [key: string]: unknown;
}

interface Content {
  role?: unknown;
  parts?: unknown;
  [key: string]: unknown;
}

interface Payload {
  model?: unknown;
  contents?: unknown;
  [key: string]: unknown;
}

function isPart(value: unknown): value is Part {
  return value !== null && typeof value === "object";
}

function firstFunctionCallIndex(parts: readonly unknown[]): number {
  return parts.findIndex((part) => isPart(part) && part.functionCall != null);
}

/**
 * Return a copy of PAYLOAD with the skip sentinel on each unsigned first
 * functionCall of a Gemini 4+ model step, or undefined when nothing changes.
 */
export function injectThoughtSignatures(payload: unknown): unknown {
  if (payload === null || typeof payload !== "object") return undefined;
  const body = payload as Payload;
  if (typeof body.model !== "string") return undefined;
  const major = geminiMajorVersion(body.model);
  if (major === undefined || major < 4) return undefined;
  if (!Array.isArray(body.contents)) return undefined;

  let changed = false;
  const contents = body.contents.map((content) => {
    if (content === null || typeof content !== "object") return content;
    const block = content as Content;
    if (block.role !== "model" || !Array.isArray(block.parts)) return content;
    const idx = firstFunctionCallIndex(block.parts);
    if (idx < 0) return content;
    const first = block.parts[idx];
    if (!isPart(first) || first.thoughtSignature) return content;
    changed = true;
    const parts = block.parts.slice();
    parts[idx] = { ...first, thoughtSignature: SKIP_THOUGHT_SIGNATURE };
    return { ...block, parts };
  });
  if (!changed) return undefined;
  return { ...body, contents };
}
