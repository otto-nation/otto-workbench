import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

/**
 * Shared reader for the workbench model tiers (`models.deep`, `models.standard`,
 * `models.light`) from `lib/config_cli.py models`.
 *
 * Node built-ins only, so tests load this under plain `node`. Extensions import
 * it from their sibling `detect.ts`, never directly from `index.ts` (see
 * `ai/pi/extensions/README.md`).
 */

export type Tier = "deep" | "standard" | "light";

export const TIERS: readonly Tier[] = ["deep", "standard", "light"];

/** A tier whose model and provider are both known (required by workbench/auto). */
export interface TierRef {
  provider: string;
  id: string;
  level: string | null;
}

/** A tier as parsed from `config models`, where provider may be unset. */
export interface PartialTierRef {
  provider: string | null;
  id: string;
  level: string | null;
}

export type Tiers = Record<Tier, TierRef>;
export type PartialTiers = Partial<Record<Tier, PartialTierRef>>;

/** Each tier's backups in order (`models.backups.<tier>`), those that name a provider. */
export type Backups = Partial<Record<Tier, TierRef[]>>;

/**
 * The patterns `agent.failover` tells a provider-side error from any other
 * with, as source text. Compiled case-insensitively by `model-router/failover.ts`.
 */
export interface FailoverMarkerSources {
  non_trigger: string;
  quota: string;
  provider_error: string;
}

/** What failing over needs from `config models`; both parts absent when it cannot be read. */
export interface FailoverConfig {
  backups: Backups;
  markers: FailoverMarkerSources | undefined;
}

/** `lib/config_cli.py`, the single reader of config.yml, resolved from this file. */
const CONFIG_CLI = fileURLToPath(new URL("../../../../lib/config_cli.py", import.meta.url));

/** Formats REF as `provider/id` when provider is set, else bare `id`. */
export function formatTierTarget(ref: Pick<PartialTierRef, "provider" | "id">): string {
  return ref.provider ? `${ref.provider}/${ref.id}` : ref.id;
}

/**
 * Parses whichever tiers are present in `config models` output TEXT.
 *
 * Returns an empty object when TEXT is null, malformed, or declares no tiers:
 * callers such as subagent routing and session briefs degrade quietly on
 * machines without `models.*` configured.
 */
export function parsePartialTiers(text: string | null): PartialTiers {
  if (!text) return {};
  try {
    const raw = (JSON.parse(text) as { tiers?: Partial<Record<Tier, Partial<PartialTierRef>>> }).tiers;
    if (!raw || typeof raw !== "object") return {};
    const out: PartialTiers = {};
    for (const tier of TIERS) {
      const entry = raw[tier];
      if (!entry || typeof entry.id !== "string" || !entry.id) continue;
      const provider = typeof entry.provider === "string" && entry.provider ? entry.provider : null;
      const level = typeof entry.level === "string" && entry.level ? entry.level : null;
      out[tier] = { provider, id: entry.id, level };
    }
    return out;
  } catch {
    return {};
  }
}

/**
 * The backups and failover markers in `config models` output TEXT.
 *
 * Never throws: text that is null, malformed or older than the markers reads as
 * no failover, so a router on a machine that has not synced yet fails as it did.
 * A backup naming no provider is dropped, since the router looks a model up by
 * provider and id (sync refuses one under `models.session: auto`).
 */
export function parseFailover(text: string | null): FailoverConfig {
  const none: FailoverConfig = { backups: {}, markers: undefined };
  if (!text) return none;
  try {
    const raw = JSON.parse(text) as {
      backups?: Partial<Record<Tier, Partial<TierRef>[]>>;
      failover_markers?: Partial<FailoverMarkerSources>;
    };
    const backups: Backups = {};
    for (const tier of TIERS) {
      const entries = Array.isArray(raw.backups?.[tier]) ? raw.backups![tier]! : [];
      const refs = entries.flatMap((entry) =>
        typeof entry?.provider === "string" && entry.provider && typeof entry.id === "string" && entry.id
          ? [{ provider: entry.provider, id: entry.id, level: typeof entry.level === "string" && entry.level ? entry.level : null }]
          : [],
      );
      if (refs.length > 0) backups[tier] = refs;
    }
    const m = raw.failover_markers;
    const markers =
      m && typeof m.non_trigger === "string" && typeof m.quota === "string" && typeof m.provider_error === "string"
        ? { non_trigger: m.non_trigger, quota: m.quota, provider_error: m.provider_error }
        : undefined;
    return { backups, markers };
  } catch {
    return none;
  }
}

/**
 * The three tiers, parsed strictly from `config models` output TEXT.
 *
 * Throws, naming the key to fix, for a tier that is unset or names no provider:
 * Pi ends a request whose route throws with that message, which is where the
 * operator is looking. Sync refuses the same config, so this is reached only
 * when config.yml changed after the last sync.
 */
export function parseTiers(text: string): Tiers {
  const tiers = (JSON.parse(text) as { tiers?: Partial<Record<Tier, TierRef>> }).tiers ?? {};
  const missing = TIERS.filter((tier) => !tiers[tier]?.provider);
  if (missing.length > 0) {
    throw new Error(
      `workbench/auto routes between all three tiers, and each must name its provider — ` +
        `set ${missing.map((tier) => `models.${tier}`).join(", ")} in config.yml (e.g. anthropic/claude-opus-5-5)`,
    );
  }
  return tiers as Tiers;
}

/** What a failed `config models` said, without colour or node's command echo. */
function failureLine(error: unknown): string {
  const stderr = String((error as { stderr?: unknown }).stderr ?? "");
  const said = stderr.replace(/\x1b\[[0-9;]*m/g, "").split("\n").map((line) => line.trim()).filter(Boolean);
  return said.at(-1)?.replace(/^✗\s*/, "") ?? (error instanceof Error ? error.message : String(error));
}

/** Runs `config_cli.py models` once, returning stdout or throwing on failure. */
export function readModelsJson(timeoutMs?: number): string {
  return execFileSync("python3", [CONFIG_CLI, "models"], {
    encoding: "utf8",
    stdio: ["ignore", "pipe", "pipe"],
    env: { ...process.env, NO_COLOR: "1" },
    ...(timeoutMs !== undefined ? { timeout: timeoutMs } : {}),
  });
}

/** Runs `config_cli.py models` once, returning null when it cannot run. */
export function readTiersText(timeoutMs = 10_000): string | null {
  try {
    return readModelsJson(timeoutMs);
  } catch {
    return null;
  }
}

let cachedStrict: Tiers | Error | undefined;

/**
 * The machine-wide tiers, asked of `config models` once per process.
 *
 * A failure is cached as well as a success, so a broken config costs one
 * Python start rather than one per request, and is thrown as the line
 * `config models` printed rather than as node's wrapper around it.
 *
 * ceiling: read once, so a tier changed in config.yml reaches a running session
 * only after /reload or a new session. Upgrade to re-reading on the config
 * file's mtime if mid-session tier changes become something operators do.
 */
export function loadTiers(): Tiers {
  if (cachedStrict === undefined) {
    try {
      cachedStrict = parseTiers(readModelsJson());
    } catch (error) {
      cachedStrict = new Error(`workbench/auto could not read the tiers: ${failureLine(error)}`);
    }
  }
  if (cachedStrict instanceof Error) throw cachedStrict;
  return cachedStrict;
}

let cachedPartial: PartialTiers | undefined;

/**
 * Whichever machine-wide tiers are configured, asked once per process.
 *
 * Never throws: returns an empty object when `config models` cannot run or
 * names no tiers, so subagent tier routing stays a no-op on unconfigured
 * machines.
 *
 * A read that could not run (timeout under load, a failed Python start) is not
 * cached: caching it would make `/otto-handoff deep` report "models.deep is not
 * configured" for the rest of the process. Only a read that ran is kept.
 *
 * ceiling: a successful read is kept for the process, matching loadTiers().
 * Upgrade to re-reading on config.yml's mtime together with loadTiers() if
 * mid-session tier changes become something operators do.
 */
export function loadPartialTiers(): PartialTiers {
  if (cachedPartial !== undefined) return cachedPartial;
  const text = readTiersText();
  const parsed = parsePartialTiers(text);
  if (text !== null) cachedPartial = parsed;
  return parsed;
}

let cachedFailover: FailoverConfig | undefined;

/**
 * The backups and failover markers, asked of `config models` once per process,
 * and only when a request has failed: a session that never fails never pays the
 * Python start. Never throws.
 *
 * ceiling: read once, with the same trigger as loadTiers(), and a second Python
 * start rather than a shared read because loadTiers() caches a parse, not the
 * text. Upgrade to one cached read if the extra start is ever measured.
 */
export function loadFailover(): FailoverConfig {
  if (cachedFailover !== undefined) return cachedFailover;
  const text = readTiersText();
  const parsed = parseFailover(text);
  // A read that could not run is retried on the next failure, not kept.
  if (text !== null) cachedFailover = parsed;
  return parsed;
}
