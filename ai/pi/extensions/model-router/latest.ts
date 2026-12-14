// Resolves a model name ("opus", "grok", "opus-4.9", an exact id) to the newest
// matching model Pi serves. Pure and import-free so a test loads it under node.

export interface ModelRef {
  provider: string;
  id: string;
  rank?: number;
}

export class UnresolvedModelError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "UnresolvedModelError";
  }
}

interface Parsed {
  family: string;
  version: number[];
  dated: boolean;
  preview: boolean;
  variant: string;
}

interface Candidate {
  model: ModelRef;
  parsed: Parsed | undefined;
}

const VERSION = "\\d+(?:[-.]\\d+)*";
// ceiling: only a YYYYMMDD date suffix is recognised, so a 4-digit MMDD one such as grok-4-0709 parses as a version, upgrade if a provider lists an id with a 4-digit MMDD suffix.
const DATE_SUFFIX = /[-@]\d{8}$/;
const CLAUDE_FAMILY = new RegExp(`^(?:claude-)?(opus|sonnet|haiku|grok)(?:-(${VERSION}))?(?:-(.+))?$`);
const GEMINI_FAMILY = new RegExp(`^gemini-(${VERSION})-(flash|pro)(?:-(.+))?$`);
const FAMILY_NAME = new RegExp(`^(?:claude-)?(opus|sonnet|haiku|grok|gemini-flash|gemini-pro)(?:-(${VERSION}))?$`);

function toVersion(text: string): number[] {
  return text.split(/[-.]/).map(Number);
}

// Splits the text after the version into the preview flag and a variant label.
function readTail(tail: string | undefined): { preview: boolean; variant: string } {
  const tokens = (tail ?? "").split("-").filter((token) => token !== "");
  const preview = tokens.includes("preview");
  const variant = tokens.filter((token) => token !== "preview" && !/^\d+$/.test(token)).join("-");
  return { preview, variant };
}

function parseId(rawId: string): Parsed | undefined {
  const id = rawId.slice(rawId.lastIndexOf("/") + 1);
  const dated = DATE_SUFFIX.test(id);
  const body = id.replace(DATE_SUFFIX, "");

  const gemini = GEMINI_FAMILY.exec(body);
  if (gemini) {
    return { family: `gemini-${gemini[2]}`, version: toVersion(gemini[1]), dated, ...readTail(gemini[3]) };
  }

  const claude = CLAUDE_FAMILY.exec(body);
  if (claude && claude[2] !== undefined) {
    return { family: claude[1], version: toVersion(claude[2]), dated, ...readTail(claude[3]) };
  }
  return undefined;
}

function compareVersions(left: number[], right: number[]): number {
  const length = Math.max(left.length, right.length);
  for (let index = 0; index < length; index += 1) {
    const difference = (left[index] ?? 0) - (right[index] ?? 0);
    if (difference !== 0) return difference;
  }
  return 0;
}

function sameVersion(left: number[], right: number[]): boolean {
  return left.length === right.length && compareVersions(left, right) === 0;
}

// Orders better candidates first; zero means every key ties.
function compareCandidates(left: Candidate, right: Candidate): number {
  const a = left.parsed;
  const b = right.parsed;
  if (a && b) {
    const byVersion = compareVersions(b.version, a.version);
    if (byVersion !== 0) return byVersion;
    if (a.dated !== b.dated) return a.dated ? 1 : -1;
    if (a.preview !== b.preview) return a.preview ? 1 : -1;
    if ((a.variant === "") !== (b.variant === "")) return a.variant === "" ? -1 : 1;
  }
  const leftRank = left.model.rank ?? Infinity;
  const rightRank = right.model.rank ?? Infinity;
  if (leftRank === rightRank) return 0;
  return leftRank < rightRank ? -1 : 1;
}

function label(model: ModelRef): string {
  return `${model.provider}/${model.id}`;
}

// Keeps configured providers when any candidate uses one.
function preferConfigured(
  candidates: Candidate[],
  configured: readonly { provider: string; id: string }[],
): Candidate[] {
  const providers = new Set(configured.map((entry) => entry.provider));
  const preferred = candidates.filter((candidate) => providers.has(candidate.model.provider));
  return preferred.length > 0 ? preferred : candidates;
}

function pickBest(name: string, candidates: Candidate[]): string {
  const sorted = [...candidates].sort(compareCandidates);
  const top = sorted.filter((candidate) => compareCandidates(sorted[0], candidate) === 0);
  const labels = [...new Set(top.map((candidate) => label(candidate.model)))];
  if (labels.length > 1) {
    const providers = [...new Set(top.map((candidate) => candidate.model.provider))];
    const between =
      providers.length > 1 ? `providers ${providers.join(", ")}: ${labels.join(", ")}` : `ids ${labels.join(", ")}`;
    throw new UnresolvedModelError(`"${name}" is ambiguous between ${between}. Pass provider/id.`);
  }
  return labels[0];
}

// What the model can do when a name it was given resolves to nothing.
const UNRESOLVED_HINT = "Pass a provider/id from `pi --list-models`, or omit `model`.";

// Matches NAME as a whole hyphen-delimited token of the model id's last path
// segment: `neon` matches `gemini-4-neon` and `google/gemini-4-neon`, not `eon`.
function matchesNicknameToken(rawId: string, lowerName: string): boolean {
  const id = rawId.slice(rawId.lastIndexOf("/") + 1).toLowerCase();
  return `-${id}-`.includes(`-${lowerName}-`);
}

// A name with no known family ("gemini", "neon") matches a hyphen-delimited
// token of a served model id. Configured models are searched first; if none
// match, all served candidates are searched.
function resolveConfiguredFamily(
  name: string,
  candidates: Candidate[],
  configured: readonly { provider: string; id: string }[],
): string {
  const lower = name.toLowerCase();
  const served = new Set(candidates.map((candidate) => label(candidate.model)));
  const configuredMatches = [
    ...new Set(
      configured
        .filter((entry) => matchesNicknameToken(entry.id, lower) && served.has(`${entry.provider}/${entry.id}`))
        .map((entry) => `${entry.provider}/${entry.id}`),
    ),
  ];
  if (configuredMatches.length === 1) return configuredMatches[0];
  if (configuredMatches.length > 1) {
    throw new UnresolvedModelError(
      `"${name}" matches several configured models: ${configuredMatches.join(", ")}. ${UNRESOLVED_HINT}`,
    );
  }

  const servedMatches = [
    ...new Set(
      candidates
        .filter((candidate) => matchesNicknameToken(candidate.model.id, lower))
        .map((candidate) => label(candidate.model)),
    ),
  ];
  if (servedMatches.length === 1) return servedMatches[0];
  if (servedMatches.length > 1) {
    throw new UnresolvedModelError(
      `"${name}" matches several available models: ${servedMatches.join(", ")}. ${UNRESOLVED_HINT}`,
    );
  }
  throw new UnresolvedModelError(`No available model matches "${name}". ${UNRESOLVED_HINT}`);
}

export function resolveNamedModel(
  name: string,
  available: readonly ModelRef[],
  configured: readonly { provider: string; id: string }[],
): string {
  const seen = new Set<string>();
  const candidates: Candidate[] = [];
  for (const model of available) {
    if (seen.has(label(model))) continue;
    seen.add(label(model));
    candidates.push({ model, parsed: parseId(model.id) });
  }
  if (candidates.length === 0) {
    throw new UnresolvedModelError(`No models are available to resolve "${name}". ${UNRESOLVED_HINT}`);
  }

  // Names are matched case-insensitively; the result keeps the registry's casing.
  const lower = name.toLowerCase();
  const exact = candidates.filter(
    (candidate) => candidate.model.id.toLowerCase() === lower || label(candidate.model).toLowerCase() === lower,
  );
  if (exact.length > 0) return pickBest(name, preferConfigured(exact, configured));

  const family = FAMILY_NAME.exec(lower);
  if (!family) return resolveConfiguredFamily(name, candidates, configured);
  const wanted = family[2] === undefined ? undefined : toVersion(family[2]);
  const matches = candidates.filter(
    (candidate) =>
      candidate.parsed !== undefined &&
      candidate.parsed.family === family[1] &&
      (wanted === undefined || sameVersion(candidate.parsed.version, wanted)),
  );
  if (matches.length === 0) {
    throw new UnresolvedModelError(`No available model matches "${name}". ${UNRESOLVED_HINT}`);
  }
  return pickBest(name, preferConfigured(matches, configured));
}
