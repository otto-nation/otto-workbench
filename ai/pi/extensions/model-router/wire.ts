import type { ExtensionAPI, ExtensionContext, ModelRoute } from "@earendil-works/pi-coding-agent";
import {
  ROUTER_ID,
  ROUTER_PROVIDER,
  type Phase,
  type RouteMessage,
  type RouterState,
  type SubagentCallInput,
  type Tier,
  type TierRef,
  type Tiers,
  UnresolvedModelError,
  decide,
  formatSpend,
  isAutoModel,
  loadPartialTiers,
  loadTiers,
  mutatingBashTest,
  planFileTest,
  rewriteSubagentInput,
  sessionVendor,
  spendFromEntries,
  stripVendorGuidelines,
  subagentTierGuidelines,
  vendorOf,
} from "./detect.ts";
import { injectThoughtSignatures } from "./thought.ts";

/**
 * Handlers for `model-router`, kept out of `index.ts` so tests load them under
 * plain `node` with SDK types erased while `index.ts` supplies Pi runtime value
 * imports.
 */

export interface ModelRouterDeps {
  loadTiers: () => Tiers;
  loadPartialTiers: () => ReturnType<typeof loadPartialTiers>;
  planFileTest: (cwd: string) => (path: string) => boolean;
  mutatingBashTest: (isPlan: (path: string) => boolean) => (command: string) => boolean;
}

const DEFAULT_DEPS: ModelRouterDeps = {
  loadTiers,
  loadPartialTiers,
  planFileTest,
  mutatingBashTest,
};

const FALLBACK_ORDER: Record<Tier, readonly Tier[]> = {
  deep: ["deep", "standard", "light"],
  light: ["light", "standard", "deep"],
  standard: ["standard", "deep", "light"],
};

const TIER_NAMES: readonly Tier[] = ["deep", "standard", "light"];

/** Whether a window of CANDIDATE tokens is known to be smaller than one of HOLDER. */
function narrower(candidate: number | undefined, holder: number | undefined): boolean {
  return Boolean(candidate && holder && candidate < holder);
}

function applySpend(ctx: ExtensionContext): void {
  if (!ctx.ui?.setStatus) return;
  if (!isAutoModel(ctx.model)) {
    ctx.ui.setStatus("spend", undefined);
    return;
  }
  const session = ctx.sessionManager as {
    getBranch?: () => unknown[];
    getEntries?: () => unknown[];
  };
  const entries = session.getEntries?.() ?? session.getBranch?.() ?? [];
  ctx.ui.setStatus("spend", formatSpend(spendFromEntries(entries)) || "$0.00");
}

function distinctTierVendors(readPartialTiers: ModelRouterDeps["loadPartialTiers"]): string[] {
  let partial: ReturnType<ModelRouterDeps["loadPartialTiers"]>;
  try {
    partial = readPartialTiers();
  } catch {
    return [];
  }
  const vendors: string[] = [];
  for (const tier of TIER_NAMES) {
    const ref = partial[tier];
    if (!ref) continue;
    const vendor = vendorOf({ provider: ref.provider ?? undefined, id: ref.id });
    if (vendor && !vendors.includes(vendor)) vendors.push(vendor);
  }
  return vendors;
}

function findTierModel(ctx: ExtensionContext, tier: Tier, ref: TierRef) {
  const model = ctx.modelRegistry.find(ref.provider, ref.id);
  if (!model) {
    throw new Error(
      `models.${tier} is ${ref.provider}/${ref.id}, which pi does not list — ` +
        `set it to a model \`pi --list-models\` shows`,
    );
  }
  return model;
}

export function wire(pi: ExtensionAPI, overrides?: Partial<ModelRouterDeps>): void {
  const deps: ModelRouterDeps = { ...DEFAULT_DEPS, ...overrides };
  const notifiedSubstitutions = new Set<string>();

  pi.on("session_start", (_event, ctx) => {
    applySpend(ctx);
    if (!isAutoModel(ctx.model)) return;
    const vendors = distinctTierVendors(deps.loadPartialTiers);
    if (vendors.length > 1) {
      ctx.ui?.notify?.(
        `workbench/auto: tiers span ${vendors.join(", ")}; this session routes only within the vendor of its first reply — /handoff <tier> crosses vendors.`,
        "info",
      );
    }
  });
  pi.on("model_select", (_event, ctx) => applySpend(ctx));
  pi.on("agent_end", (_event, ctx) => applySpend(ctx));
  // turn_end, not message_end: Pi emits message_end before it appends the
  // assistant entry, so getEntries() would still be one message behind.
  pi.on("turn_end", (_event, ctx) => applySpend(ctx));

  pi.on("before_provider_request", (event) => injectThoughtSignatures(event.payload));

  // The vendor subagent tool names grok / gemini / opus in its schema and
  // <rules>. Replace those bullets with the live models.* targets, and rewrite
  // a dispatched alias onto the matching tier unless the user named it.
  let lastUserPrompt = "";
  pi.on("before_agent_start", (event) => {
    lastUserPrompt = event.messageType === "user" ? (event.prompt ?? "") : "";
    const extra = subagentTierGuidelines(deps.loadPartialTiers());
    if (extra.length === 0) return;
    const opts = event.systemPromptOptions;
    if (opts.promptGuidelines) {
      opts.promptGuidelines = stripVendorGuidelines(opts.promptGuidelines);
    }
    const current = opts.toolGuidelines?.subagent;
    if (current) {
      opts.toolGuidelines = { ...opts.toolGuidelines, subagent: [...stripVendorGuidelines(current), ...extra] };
    } else {
      opts.promptGuidelines = [...(opts.promptGuidelines ?? []), ...extra];
    }
  });
  pi.on("tool_call", (event, ctx) => {
    if (event.toolName !== "subagent") return;
    try {
      rewriteSubagentInput(
        event.input as SubagentCallInput,
        lastUserPrompt,
        deps.loadPartialTiers(),
        ctx.modelRegistry.getAvailable(),
      );
    } catch (error) {
      if (error instanceof UnresolvedModelError) return { block: true, reason: error.message };
      throw error;
    }
  });

  // One predicate per working directory: resolving the workspace spawns git and
  // resolve-workspace, and a session asks on every request.
  const planTests = new Map<string, (path: string) => boolean>();
  const isPlanFileIn = (cwd: string) => {
    let test = planTests.get(cwd);
    if (!test) {
      test = deps.planFileTest(cwd);
      planTests.set(cwd, test);
    }
    return test;
  };
  const mutatingTests = new Map<string, (command: string) => boolean>();
  const isMutatingBashIn = (cwd: string) => {
    let test = mutatingTests.get(cwd);
    if (!test) {
      test = deps.mutatingBashTest(isPlanFileIn(cwd));
      mutatingTests.set(cwd, test);
    }
    return test;
  };

  const notifySubstitution = (
    ctx: ExtensionContext,
    phase: Phase,
    desiredTier: Tier,
    desiredRef: TierRef,
    desiredVendor: string | undefined,
    chosenLabel: string,
    pinned: string,
  ) => {
    const key = `${phase}:${pinned}`;
    if (notifiedSubstitutions.has(key)) return;
    notifiedSubstitutions.add(key);
    ctx.ui?.notify?.(
      `workbench/auto: ${phase} wants models.${desiredTier} (${desiredRef.provider}/${desiredRef.id}, ${desiredVendor}); ` +
        `staying on ${chosenLabel} (${pinned}) — /handoff ${desiredTier} crosses vendors.`,
      "info",
    );
  };

  pi.registerVirtualModel<RouterState>({
    provider: ROUTER_PROVIDER,
    id: ROUTER_ID,
    name: "Auto (workbench tiers)",
    // The selected level applies to a tier whose model names none of its own.
    // The same vocabulary as a tier's `:level` (core.phases.Thinking).
    thinkingLevels: ["off", "minimal", "low", "medium", "high", "xhigh", "max"],
    route(request, ctx): ModelRoute<RouterState> {
      const decision = decide({
        reason: request.reason,
        state: request.state,
        messages: request.messages as readonly RouteMessage[],
        hasPrevious: request.previous !== undefined,
        hasFailed: request.failed !== undefined,
        isPlanFile: isPlanFileIn(ctx.cwd),
        isMutatingBash: isMutatingBashIn(ctx.cwd),
      });
      const pinned = sessionVendor(request.messages);

      let kept =
        decision.keep === "failed"
          ? request.failed
          : decision.keep === "previous"
            ? request.previous
            : undefined;
      if (decision.keep === "failed" && kept && pinned !== undefined && vendorOf(kept.model) !== pinned) {
        kept = undefined;
      }
      if (kept) {
        return {
          model: kept.model,
          thinkingLevel: kept.thinkingLevel ?? request.thinkingLevel,
          state: decision.state,
        };
      }

      const tiers = deps.loadTiers();
      const desiredRef = tiers[decision.tier];
      const desiredVendor = vendorOf(desiredRef);
      const effectivePhase: Phase = decision.state?.phase ?? request.state?.phase ?? "standard";

      let chosenTier: Tier = decision.tier;
      let chosenRef: TierRef = desiredRef;

      if (pinned !== undefined && desiredVendor !== pinned) {
        const match = FALLBACK_ORDER[decision.tier].find((candidate) => vendorOf(tiers[candidate]) === pinned);
        if (!match) {
          if (request.previous) {
            if (request.reason !== "direct") {
              notifySubstitution(
                ctx,
                effectivePhase,
                decision.tier,
                desiredRef,
                desiredVendor,
                `${request.previous.model.provider}/${request.previous.model.id}`,
                pinned,
              );
            }
            return {
              model: request.previous.model,
              thinkingLevel: request.previous.thinkingLevel ?? request.thinkingLevel,
              state: request.reason === "direct" ? undefined : decision.state,
            };
          }
          throw new Error(
            `workbench/auto: this conversation is on ${pinned}, and no models.* tier is — ` +
              `run /handoff ${decision.tier} to continue on another vendor.`,
          );
        }
        chosenTier = match;
        chosenRef = tiers[match];
        if (request.reason !== "direct") {
          notifySubstitution(
            ctx,
            effectivePhase,
            decision.tier,
            desiredRef,
            desiredVendor,
            `models.${chosenTier} (${chosenRef.provider}/${chosenRef.id})`,
            pinned,
          );
        }
      }

      const model = findTierModel(ctx, chosenTier, chosenRef);
      // A compaction summary is sent the whole conversation. Light takes it only
      // when its window is no smaller than the model holding the conversation;
      // otherwise that model, which fits it by construction, does the summary.
      const holder = request.previous;
      if (request.reason === "direct" && holder && narrower(model.contextWindow, holder.model.contextWindow)) {
        return { model: holder.model, thinkingLevel: holder.thinkingLevel ?? request.thinkingLevel };
      }
      // The level is one of Thinking's values: sync refuses any other.
      return {
        model,
        thinkingLevel: (chosenRef.level ?? request.thinkingLevel) as ModelRoute["thinkingLevel"],
        state: decision.state,
      };
    },
  });
}
