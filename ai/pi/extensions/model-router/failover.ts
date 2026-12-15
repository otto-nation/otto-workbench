import { TIERS, type Backups, type FailoverMarkerSources, type Tier, type TierRef, type Tiers } from "../_shared/tiers.ts";
import { vendorOf } from "./vendor.ts";

/**
 * Which failures send `workbench/auto` to a tier's backup model, and which
 * backup comes next.
 *
 * Imports `_shared/tiers` and `./vendor` only, so a test loads it under plain
 * `node`. The patterns are not spelled here: `config models` prints the ones
 * `agent.failover` classifies the Python pipeline's errors with, and this file
 * compiles them, so a message cannot be a provider failure to one reader and
 * not to the other.
 */

/** Where a failed request goes next within a tier set: the tier itself, then the rest in this order. */
export const FALLBACK_ORDER: Record<Tier, readonly Tier[]> = {
  deep: ["deep", "standard", "light"],
  light: ["light", "standard", "deep"],
  standard: ["standard", "deep", "light"],
};

export interface FailoverMarkers {
  nonTrigger: RegExp;
  quota: RegExp;
  providerError: RegExp;
}

/** SOURCES compiled case-insensitively, or undefined when absent or not a regex this runtime reads. */
export function compileMarkers(sources: FailoverMarkerSources | undefined): FailoverMarkers | undefined {
  if (!sources) return undefined;
  try {
    return {
      nonTrigger: new RegExp(sources.non_trigger, "i"),
      quota: new RegExp(sources.quota, "i"),
      providerError: new RegExp(sources.provider_error, "i"),
    };
  } catch {
    return undefined;
  }
}

/**
 * Whether MESSAGE is a provider-side failure a backup could answer: quota,
 * overload, a 5xx, or a model the provider does not serve.
 *
 * The same order as `agent.failover.classify`: a message that is also a
 * non-trigger (a 403, a prompt that is too long, a timeout) is not one. No
 * markers or no message is not one either: nothing says the provider is at fault.
 */
export function isProviderFailure(message: string | undefined, markers: FailoverMarkers | undefined): boolean {
  if (!message || !markers) return false;
  if (markers.nonTrigger.test(message)) return false;
  return markers.quota.test(message) || markers.providerError.test(message);
}

/** `provider/id`, the key a tried set and a directive both name a model by. */
export function modelKey(model: { provider: string; id: string }): string {
  return `${model.provider}/${model.id}`;
}

/** TIER's primary followed by its backups, in the order a run tries them. */
export function tierChain(tier: Tier, tiers: Tiers, backups: Backups): TierRef[] {
  return [tiers[tier], ...(backups[tier] ?? [])];
}

/** The tier whose chain holds KEY, primaries first, or undefined for a model no tier names. */
export function tierOfModel(key: string, tiers: Tiers, backups: Backups): Tier | undefined {
  return (
    TIERS.find((tier) => modelKey(tiers[tier]) === key) ??
    TIERS.find((tier) => (backups[tier] ?? []).some((ref) => modelKey(ref) === key))
  );
}

export interface CandidateQuery {
  /** The tier the request wants; its chain is tried first, then the other tiers' in FALLBACK_ORDER. */
  tier: Tier;
  tiers: Tiers;
  backups: Backups;
  /** The vendor the conversation is pinned to, or undefined before a first reply: any vendor then. */
  pinned: string | undefined;
  /** Models that failed this turn, as `modelKey`s. */
  tried: ReadonlySet<string>;
  /** Whether Pi can run the model; a backup it cannot list or has no credentials for is passed over. */
  servable: (ref: TierRef) => boolean;
}

/**
 * The first model that can answer in place of the ones that failed this turn,
 * with the tier it stands for; undefined when none is left.
 *
 * A conversation never crosses vendors, so a model on another vendor than
 * `pinned` is skipped, a backup as much as a tier. Every model is tried at most
 * once a turn, which is what bounds the failovers a turn can make.
 */
export function nextCandidate(query: CandidateQuery): { tier: Tier; ref: TierRef } | undefined {
  for (const tier of FALLBACK_ORDER[query.tier]) {
    for (const ref of tierChain(tier, query.tiers, query.backups)) {
      if (query.tried.has(modelKey(ref))) continue;
      if (query.pinned !== undefined && vendorOf(ref) !== query.pinned) continue;
      if (!query.servable(ref)) continue;
      return { tier, ref };
    }
  }
  return undefined;
}
