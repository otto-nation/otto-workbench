import type { ExtensionAPI, ExtensionContext, ModelRoute } from "@earendil-works/pi-coding-agent";
import {
  CLASSIFY_MAX_TOKENS,
  CLASSIFY_TIMEOUT_MS,
  ROUTER_ID,
  ROUTER_PROVIDER,
  type Phase,
  type RouteMessage,
  type RouterState,
  type SubagentCallInput,
  type Tier,
  type TierRef,
  type Tiers,
  type Turn0Verdict,
  UnresolvedModelError,
  bashReadSkills,
  buildHandoffSystemPrompt,
  buildHandoffUserPrompt,
  buildTurn0ClassifyContext,
  clearHandoffTarget,
  consumeHandoffTarget,
  decide,
  formatSpend,
  getHandoffMessages,
  isAutoModel,
  latestSuccessfulAssistant,
  loadPartialTiers,
  loadTiers,
  mutatingBashTest,
  parseHandoffArgs,
  parseTurn0Classification,
  planFileTest,
  resolveHandoffTarget,
  rewriteSubagentInput,
  sessionVendor,
  shouldClassifyTurn0,
  spendFromEntries,
  stashHandoffTarget,
  stripVendorGuidelines,
  subagentTierGuidelines,
  vendorOf,
} from "./detect.ts";
import {
  FALLBACK_ORDER,
  compileMarkers,
  isProviderFailure,
  modelKey,
  nextCandidate,
  tierOfModel,
  type FailoverMarkers,
} from "./failover.ts";
import { SubagentFailover, callModels, type SubagentResultDetails } from "./subagent-failover.ts";
import { loadFailover, type FailoverConfig } from "../_shared/tiers.ts";
import { injectThoughtSignatures } from "./thought.ts";

/**
 * Handlers for `model-router`, kept out of `index.ts` so tests load them under
 * plain `node` with SDK types erased while `index.ts` supplies Pi runtime value
 * imports.
 */

export interface HandoffLoader {
  signal: AbortSignal;
  onAbort?: () => void;
}

export interface ModelRouterDeps {
  loadTiers: () => Tiers;
  loadPartialTiers: () => ReturnType<typeof loadPartialTiers>;
  /** Backups and failover markers; read only once a request has failed. */
  loadFailover: () => FailoverConfig;
  planFileTest: (cwd: string) => (path: string) => boolean;
  mutatingBashTest: (isPlan: (path: string) => boolean) => (command: string) => boolean;
  bashReadSkills: (command: string) => readonly string[];
  convertToLlm: (messages: readonly unknown[]) => unknown[];
  serializeConversation: (messages: readonly unknown[]) => string;
  newLoader: (tui: unknown, theme: unknown, message: string) => HandoffLoader;
  uuid: () => string;
  classifyTimeoutMs: number;
}

const DEFAULT_DEPS: ModelRouterDeps = {
  loadTiers,
  loadPartialTiers,
  loadFailover,
  planFileTest,
  mutatingBashTest,
  bashReadSkills,
  convertToLlm: (messages) => [...messages],
  serializeConversation: () => "",
  newLoader: () => ({ signal: new AbortController().signal }),
  uuid: () => "handoff",
  classifyTimeoutMs: CLASSIFY_TIMEOUT_MS,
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
  let reverting = false;
  interface PendingOffer {
    phase: Phase;
    tier: Tier;
    targetProvider: string;
    targetId: string;
    targetVendor: string;
    pinnedVendor: string;
  }
  let pendingOffer: PendingOffer | undefined;
  let pendingOfferHandoff: { tier: Tier; phase: Phase } | undefined;
  let seededPhase: Phase | undefined;
  const declinedOffers = new Set<string>();
  // The models that failed with a provider error since the last prompt, as
  // `provider/id`. route() skips them, so every model is tried at most once a
  // turn and a failover cannot loop. Cleared on a new prompt, a session start
  // and a completed turn — never in route(), which a continuation after a
  // failover re-enters on the same turn.
  const tried = new Set<string>();
  const subagentFailover = new SubagentFailover();
  let compiledFor: FailoverConfig["markers"];
  let compiled: FailoverMarkers | undefined;
  const providerFailed = (message: string | undefined): boolean => {
    if (!message) return false;
    const { markers } = deps.loadFailover();
    if (markers !== compiledFor) {
      compiledFor = markers;
      compiled = compileMarkers(markers);
    }
    return isProviderFailure(message, compiled);
  };
  const servableIn = (ctx: ExtensionContext) => (ref: TierRef): boolean => {
    const registry = ctx.modelRegistry as {
      getAvailable?: () => readonly { provider: string; id: string }[];
      find: (provider: string, id: string) => unknown;
    };
    if (typeof registry.getAvailable === "function") {
      return registry.getAvailable().some((model) => model.provider === ref.provider && model.id === ref.id);
    }
    return Boolean(registry.find(ref.provider, ref.id));
  };

  pi.on("session_start", async (event, ctx) => {
    tried.clear();
    const stashed = consumeHandoffTarget(event.reason, event.previousSessionFile);
    seededPhase = stashed?.initialPhase;
    if (stashed) {
      const model = ctx.modelRegistry?.find(stashed.provider, stashed.id);
      if (model) {
        await pi.setModel(model);
        if (stashed.thinkingLevel) pi.setThinkingLevel(stashed.thinkingLevel as never);
      }
    }
    applySpend(ctx);
    if (!isAutoModel(ctx.model)) return;
    const vendors = distinctTierVendors(deps.loadPartialTiers);
    if (vendors.length > 1) {
      ctx.ui?.notify?.(
        `workbench/auto: tiers span ${vendors.join(", ")}; this session routes only within the vendor of its first reply — /otto-handoff <tier> crosses vendors.`,
        "info",
      );
    }
  });
  pi.on("model_select", async (event, ctx) => {
    applySpend(ctx);
    if (reverting) {
      reverting = false;
      return;
    }
    if (event.source === "restore" || !event.model) return;
    const branch = ctx.sessionManager?.getBranch?.() ?? [];
    const pinned = sessionVendor(branch);
    if (pinned === undefined) return;
    const target = vendorOf(event.model);
    if (target === undefined || target === pinned) return;
    const previous = event.previousModel;
    const previousVendor = previous ? vendorOf(previous) : undefined;
    let revertTarget = previous && (previousVendor === pinned || previousVendor === undefined) ? previous : undefined;
    if (!revertTarget) {
      const latest = latestSuccessfulAssistant(branch);
      revertTarget = latest ? ctx.modelRegistry?.find(latest.provider, latest.id) : undefined;
    }
    if (revertTarget) {
      reverting = true;
      try {
        await pi.setModel(revertTarget);
      } finally {
        reverting = false;
      }
    }
    ctx.ui?.notify?.(
      `Cannot switch vendors mid-conversation (${pinned} → ${target}) — run /otto-handoff ${event.model.provider}/${event.model.id} for a fresh session, or ask for a subagent.`,
      "warning",
    );
  });
  pi.on("agent_end", (_event, ctx) => applySpend(ctx));
  // turn_end, not message_end: Pi emits message_end before it appends the
  // assistant entry, so getEntries() would still be one message behind.
  pi.on("turn_end", (event, ctx) => {
    if ((event as { outcome?: string }).outcome === "completed") tried.clear();
    applySpend(ctx);
  });
  pi.on("agent_settled", (_event, ctx) => {
    if (!pendingOffer) return;
    if (ctx.mode !== "tui" || ctx.hasPendingMessages()) return;
    const offer = pendingOffer;
    pendingOffer = undefined;
    const key = `${offer.phase}:${offer.tier}`;
    if (declinedOffers.has(key)) return;
    void ctx.ui
      .confirm(
        `Hand off to ${offer.tier}?`,
        `${offer.phase} wants models.${offer.tier} (${offer.targetProvider}/${offer.targetId}), on ${offer.targetVendor}; this conversation is on ${offer.pinnedVendor}. Open a fresh session there with a summary?`,
      )
      .then((accepted) => {
        if (!accepted) {
          declinedOffers.add(key);
          return;
        }
        if (!ctx.isIdle()) {
          ctx.ui.notify("Handoff skipped: a turn started.", "info");
          return;
        }
        pendingOfferHandoff = { tier: offer.tier, phase: offer.phase };
        pi.sendUserMessage(`/otto-handoff ${offer.tier}`, { expandPromptTemplates: true });
      })
      .catch(() => {
        // UI dismissed or unavailable; leave unanswered rather than failing settlement.
      });
  });

  pi.on("before_provider_request", (event) => injectThoughtSignatures(event.payload));

  // The vendor subagent tool names grok / gemini / opus in its schema and
  // <rules>. Replace those bullets with the live models.* targets, and rewrite
  // a dispatched alias onto the matching tier unless the user named it.
  let lastUserPrompt = "";
  pi.on("before_agent_start", (event) => {
    pendingOfferHandoff = undefined;
    tried.clear();
    if (event.messageType === "user") subagentFailover.reset();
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
    const input = event.input as SubagentCallInput;
    const asked = callModels(input);
    const partial = deps.loadPartialTiers();
    try {
      rewriteSubagentInput(input, lastUserPrompt, partial, ctx.modelRegistry.getAvailable());
    } catch (error) {
      if (error instanceof UnresolvedModelError) return { block: true, reason: error.message };
      throw error;
    }
    subagentFailover.record(event.toolCallId, asked, input, partial);
  });
  // A subagent that failed on a provider error is told, in its result, which
  // backup to run again on. The tool is another extension's and cannot be
  // re-run from here, so the parent model follows the note.
  pi.on("tool_result", (event, ctx) => {
    if (event.toolName !== "subagent" || !subagentFailover.has(event.toolCallId)) return;
    const { backups, markers } = deps.loadFailover();
    const text = event.content
      .flatMap((block) => (block.type === "text" ? [block.text] : []))
      .join("\n");
    const note = subagentFailover.directive(
      event.toolCallId,
      event.details as SubagentResultDetails | undefined,
      event.isError,
      text,
      compileMarkers(markers),
      deps.loadPartialTiers(),
      backups,
      servableIn(ctx),
    );
    if (!note) return;
    ctx.ui?.notify?.(`workbench/auto: a subagent failed on a provider error; ${note.split("\n")[0]}`, "warning");
    return { content: [...event.content, { type: "text" as const, text: note }] };
  });

  // A failure Pi will not retry (Vertex's "Quota exceeded", a 404, xAI's bare
  // "currently at capacity") ends the run with an error response. When another
  // model in the failed one's chain can answer, drop that response from the
  // context and continue: route() then picks the next model, which it can
  // because the failed one is in `tried`.
  pi.on("agent_before_settle", (event, ctx) => {
    if (event.outcome !== "error" || !isAutoModel(ctx.model)) return;
    const entries = event.context?.contextEntries ?? [];
    const last = entries.findLast((entry) => (entry.messages?.length ?? 0) > 0);
    const source = last?.sourceEntry as
      | { id?: string; type?: string; message?: { role?: string; stopReason?: string; errorMessage?: string; provider?: string; model?: string } }
      | undefined;
    const message = source?.message;
    if (!source?.id || source.type !== "message" || message?.role !== "assistant" || message.stopReason !== "error") return;
    if (!message.provider || !message.model || !providerFailed(message.errorMessage)) return;
    const failed = modelKey({ provider: message.provider, id: message.model });
    tried.add(failed);
    let next;
    try {
      const tiers = deps.loadTiers();
      const { backups } = deps.loadFailover();
      const tier = tierOfModel(failed, tiers, backups);
      if (!tier) return;
      next = nextCandidate({
        tier,
        tiers,
        backups,
        pinned: sessionVendor(ctx.sessionManager?.getBranch?.() ?? []),
        tried,
        servable: servableIn(ctx),
      });
    } catch {
      return;
    }
    if (!next) {
      ctx.ui?.notify?.(`workbench/auto: ${failed} failed with a provider error and no backup is left.`, "warning");
      return;
    }
    ctx.ui?.notify?.(`workbench/auto: ${failed} failed with a provider error; continuing on ${modelKey(next.ref)}.`, "warning");
    return {
      entries: [...event.entries, { type: "context_edit" as const, targetId: source.id, replacement: null }],
      continue: true,
    };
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
        `staying on ${chosenLabel} (${pinned}) — /otto-handoff ${desiredTier} crosses vendors.`,
      "info",
    );
  };

  /**
   * Defense-in-depth fallback: turn-0 classification must never block session
   * start when `models.light` is unavailable or times out, so non-abort
   * failures warn and degrade to `standard`. User aborts still propagate.
   */
  const classifyTurn0 = async (
    ctx: ExtensionContext,
    lightRef: TierRef,
    prompt: string,
    requestSignal?: AbortSignal,
  ): Promise<Turn0Verdict | undefined> => {
    const lightModel = ctx.modelRegistry.find(lightRef.provider, lightRef.id);
    if (!lightModel) {
      ctx.ui?.notify?.(
        `workbench/auto: models.light (${lightRef.provider}/${lightRef.id}) is not listed; starting on standard.`,
        "warning",
      );
      return undefined;
    }
    const timeoutSignal = AbortSignal.timeout(deps.classifyTimeoutMs);
    const signal = requestSignal ? AbortSignal.any([requestSignal, timeoutSignal]) : timeoutSignal;
    try {
      const reply = await ctx.modelRegistry.complete(
        lightModel,
        buildTurn0ClassifyContext(prompt, Date.now()),
        { maxTokens: CLASSIFY_MAX_TOKENS, cacheRetention: "none", sessionId: deps.uuid(), signal },
      );
      if (requestSignal?.aborted) {
        throw new Error("Turn-0 routing cancelled");
      }
      if (reply.stopReason === "aborted") {
        ctx.ui?.notify?.(
          "workbench/auto: turn-0 routing classifier timed out; starting on standard.",
          "warning",
        );
        return undefined;
      }
      if (reply.stopReason === "error") {
        ctx.ui?.notify?.(
          `workbench/auto: turn-0 routing classifier failed (${reply.errorMessage || "error"}); starting on standard.`,
          "warning",
        );
        return undefined;
      }
      const text = reply.content
        .filter((block): block is { type: "text"; text: string } => block.type === "text")
        .map((block) => block.text)
        .join("\n");
      const verdict = parseTurn0Classification(text);
      if (!verdict) {
        ctx.ui?.notify?.(
          `workbench/auto: turn-0 routing classifier returned an unrecognized verdict (reply: ${JSON.stringify(text.slice(0, 80))}); starting on standard.`,
          "warning",
        );
      }
      return verdict;
    } catch (error) {
      if (requestSignal?.aborted) throw error;
      const reason = error instanceof Error ? error.message : String(error);
      ctx.ui?.notify?.(
        `workbench/auto: turn-0 routing classifier failed (${reason}); starting on standard.`,
        "warning",
      );
      return undefined;
    }
  };

  pi.registerVirtualModel<RouterState>({
    provider: ROUTER_PROVIDER,
    id: ROUTER_ID,
    name: "Auto (workbench tiers)",
    // The selected level applies to a tier whose model names none of its own.
    // The same vocabulary as a tier's `:level` (core.phases.Thinking).
    thinkingLevels: ["off", "minimal", "low", "medium", "high", "xhigh", "max"],
    async route(request, ctx): Promise<ModelRoute<RouterState>> {
      let phaseSeed: Phase | undefined;
      if (seededPhase !== undefined && request.state === undefined && request.reason !== "direct") {
        phaseSeed = seededPhase;
        seededPhase = undefined;
      }
      const effectiveInputState = request.state ?? (phaseSeed ? { phase: phaseSeed } : undefined);
      if (request.reason === "retry" && request.failed) {
        const failedMessage = (request.failed.message as { errorMessage?: string } | undefined)?.errorMessage;
        if (providerFailed(failedMessage)) tried.add(modelKey(request.failed.model));
      }
      const decision = decide({
        reason: request.reason,
        state: effectiveInputState,
        messages: request.messages as readonly RouteMessage[],
        hasPrevious: request.previous !== undefined,
        hasFailed: request.failed !== undefined,
        isPlanFile: isPlanFileIn(ctx.cwd),
        isMutatingBash: isMutatingBashIn(ctx.cwd),
        bashReadSkills: deps.bashReadSkills,
        ignoreDeepPhrases: phaseSeed !== undefined,
      });
      const branch = ctx.sessionManager?.getBranch?.();
      const pinned = sessionVendor(
        Array.isArray(branch) && branch.length > 0 ? branch : request.messages,
      );

      let kept =
        decision.keep === "failed"
          ? request.failed
          : decision.keep === "previous"
            ? request.previous
            : undefined;
      if (decision.keep === "failed" && kept && pinned !== undefined && vendorOf(kept.model) !== pinned) {
        kept = undefined;
      }
      // A model that failed this turn is not kept; if nothing else can answer, it is.
      const triedKept = kept && tried.has(modelKey(kept.model)) ? kept : undefined;
      if (triedKept) kept = undefined;
      if (kept) {
        return {
          model: kept.model,
          thinkingLevel: kept.thinkingLevel ?? request.thinkingLevel,
          state: decision.state ?? (phaseSeed ? { phase: phaseSeed } : undefined),
        };
      }

      const tiers = deps.loadTiers();
      let decisionTier: Tier = decision.tier;
      let decisionState: RouterState | undefined =
        decision.state ?? (phaseSeed ? { phase: phaseSeed } : undefined);

      const promptToClassify = shouldClassifyTurn0({
        reason: request.reason,
        pinned,
        hasState: effectiveInputState !== undefined,
        decidedTier: decisionTier,
        deepVendor: vendorOf(tiers.deep),
        standardVendor: vendorOf(tiers.standard),
        messages: request.messages as readonly RouteMessage[],
      });
      if (promptToClassify !== undefined && typeof ctx.modelRegistry.complete === "function") {
        const verdict = await classifyTurn0(ctx, tiers.light, promptToClassify, request.signal);
        if (verdict === "planning") {
          decisionTier = "deep";
          decisionState = { phase: "planning" };
        }
      }

      const desiredRef = tiers[decisionTier];
      const desiredVendor = vendorOf(desiredRef);
      const effectivePhase: Phase = decisionState?.phase ?? request.state?.phase ?? "standard";

      let chosenTier: Tier = decisionTier;
      let chosenRef: TierRef = desiredRef;

      if (pinned !== undefined && desiredVendor !== pinned) {
        const recordOffer = () => {
          if (request.reason === "direct" || desiredVendor === undefined) return;
          pendingOffer = {
            phase: effectivePhase,
            tier: decisionTier,
            targetProvider: desiredRef.provider,
            targetId: desiredRef.id,
            targetVendor: desiredVendor,
            pinnedVendor: pinned,
          };
        };
        const match = FALLBACK_ORDER[decisionTier].find((candidate) => vendorOf(tiers[candidate]) === pinned);
        if (!match) {
          const pinnedNext = request.previous && tried.has(modelKey(request.previous.model))
            ? nextCandidate({
                tier: decisionTier,
                tiers,
                backups: deps.loadFailover().backups,
                pinned,
                tried,
                servable: servableIn(ctx),
              })
            : undefined;
          if (pinnedNext) {
            recordOffer();
            ctx.ui?.notify?.(
              `workbench/auto: ${[...tried].join(", ")} failed with a provider error; continuing on ${modelKey(pinnedNext.ref)}.`,
              "warning",
            );
            chosenTier = pinnedNext.tier;
            chosenRef = pinnedNext.ref;
          } else if (request.previous) {
            recordOffer();
            if (request.reason !== "direct") {
              notifySubstitution(
                ctx,
                effectivePhase,
                decisionTier,
                desiredRef,
                desiredVendor,
                `${request.previous.model.provider}/${request.previous.model.id}`,
                pinned,
              );
            }
            return {
              model: request.previous.model,
              thinkingLevel: request.previous.thinkingLevel ?? request.thinkingLevel,
              state: request.reason === "direct" ? undefined : decisionState,
            };
          } else {
            throw new Error(
              `workbench/auto: this conversation is on ${pinned}, and no models.* tier is — ` +
                `run /otto-handoff ${decisionTier} to continue on another vendor.`,
            );
          }
        } else {
          chosenTier = match;
          chosenRef = tiers[match];
          recordOffer();
          if (request.reason !== "direct") {
            notifySubstitution(
              ctx,
              effectivePhase,
              decisionTier,
              desiredRef,
              desiredVendor,
              `models.${chosenTier} (${chosenRef.provider}/${chosenRef.id})`,
              pinned,
            );
          }
        }
      } else if (request.reason !== "direct") {
        pendingOffer = undefined;
      }

      if (tried.has(modelKey(chosenRef))) {
        const next = nextCandidate({
          tier: chosenTier,
          tiers,
          backups: deps.loadFailover().backups,
          pinned,
          tried,
          servable: servableIn(ctx),
        });
        if (next) {
          ctx.ui?.notify?.(
            `workbench/auto: ${[...tried].join(", ")} failed with a provider error; continuing on ${modelKey(next.ref)}.`,
            "warning",
          );
          chosenTier = next.tier;
          chosenRef = next.ref;
        } else if (triedKept) {
          return {
            model: triedKept.model,
            thinkingLevel: triedKept.thinkingLevel ?? request.thinkingLevel,
            state: decisionState,
          };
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
        state: decisionState,
      };
    },
  });

  type SummaryOutcome =
    | { status: "cancelled" }
    | { status: "failed"; reason: string }
    | { status: "ok"; text: string };

  pi.registerCommand("otto-handoff", {
    description: "Continue in a fresh session on another model or tier",
    handler: async (args, ctx) => {
      if (ctx.mode !== "tui") {
        ctx.ui.notify("handoff requires interactive mode", "error");
        return;
      }
      if (!ctx.model) {
        ctx.ui.notify("No model selected", "error");
        return;
      }
      const parsed = parseHandoffArgs(args);
      if (!parsed) {
        pendingOfferHandoff = undefined;
        ctx.ui.notify("Usage: /otto-handoff <tier|model> [goal]", "error");
        return;
      }
      const offerHandoff = pendingOfferHandoff;
      pendingOfferHandoff = undefined;
      const targetLower = parsed.target.toLowerCase();
      let autoHandoffPhase: Phase | undefined;
      if (
        offerHandoff &&
        targetLower === offerHandoff.tier &&
        !parsed.goal &&
        isAutoModel(ctx.model)
      ) {
        if (offerHandoff.tier === "deep") {
          autoHandoffPhase = "planning";
        } else if (offerHandoff.tier === "standard") {
          autoHandoffPhase = offerHandoff.phase === "building" ? "building" : "standard";
        }
      }
      await ctx.waitForIdle();
      const tiers = deps.loadPartialTiers();
      const configured = TIER_NAMES.flatMap((tier) => {
        const ref = tiers[tier];
        return ref?.provider ? [{ provider: ref.provider, id: ref.id }] : [];
      });
      let resolved;
      try {
        resolved = resolveHandoffTarget(parsed.target, tiers, ctx.modelRegistry.getAvailable(), configured);
      } catch (error) {
        ctx.ui.notify(error instanceof Error ? error.message : String(error), "error");
        return;
      }
      const targetModel = ctx.modelRegistry.find(resolved.provider, resolved.id);
      if (!targetModel) {
        ctx.ui.notify(
          `${resolved.provider}/${resolved.id} is not listed by Pi — run \`pi --list-models\` to see available models.`,
          "error",
        );
        return;
      }
      const branch = ctx.sessionManager.getBranch();
      if (sessionVendor(branch) === undefined) {
        await pi.setModel(targetModel);
        if (resolved.thinkingLevel) pi.setThinkingLevel(resolved.thinkingLevel as never);
        if (parsed.goal) ctx.ui.setEditorText(parsed.goal);
        ctx.ui.notify(`Switched to ${targetModel.provider}/${targetModel.id}.`, "info");
        return;
      }
      let summaryModel = ctx.model;
      if (isAutoModel(ctx.model)) {
        const latest = latestSuccessfulAssistant(branch);
        summaryModel = (latest && ctx.modelRegistry.find(latest.provider, latest.id)) || ctx.model;
      }
      const conversationText = deps.serializeConversation(deps.convertToLlm(getHandoffMessages(branch)));
      const outcome = await ctx.ui.custom<SummaryOutcome>((tui, theme, _kb, done) => {
        const loader = deps.newLoader(tui, theme, "Generating handoff summary...");
        loader.onAbort = () => done({ status: "cancelled" });
        const userMessage = {
          role: "user" as const,
          content: [{ type: "text" as const, text: buildHandoffUserPrompt(conversationText, parsed.goal) }],
          timestamp: Date.now(),
        };
        ctx.modelRegistry
          .complete(
            summaryModel!,
            { systemPrompt: buildHandoffSystemPrompt(Boolean(parsed.goal)), messages: [userMessage] },
            { signal: loader.signal, cacheRetention: "none", sessionId: deps.uuid() },
          )
          .then((response) => {
            if (response.stopReason === "aborted") {
              done({ status: "cancelled" });
              return;
            }
            if (response.stopReason === "error") {
              done({ status: "failed", reason: response.errorMessage || "error" });
              return;
            }
            const text = response.content
              .filter((block): block is { type: "text"; text: string } => block.type === "text")
              .map((block) => block.text)
              .join("\n");
            done({ status: "ok", text });
          })
          .catch((error: unknown) => {
            done({ status: "failed", reason: error instanceof Error ? error.message : String(error) });
          });
        return loader;
      });
      if (outcome.status === "cancelled") {
        ctx.ui.notify("Handoff cancelled.", "info");
        return;
      }
      let prompt = "";
      if (outcome.status === "failed") {
        ctx.ui.notify(
          `Summary failed (${outcome.reason}) — opening a fresh session with the goal only.`,
          "warning",
        );
        prompt = parsed.goal;
      } else {
        prompt = outcome.text;
      }
      const currentFile = ctx.sessionManager.getSessionFile();
      const autoModel = autoHandoffPhase ? ctx.modelRegistry.find(ROUTER_PROVIDER, ROUTER_ID) : undefined;
      if (autoModel && autoHandoffPhase) {
        stashHandoffTarget({
          previousSessionFile: currentFile,
          provider: autoModel.provider,
          id: autoModel.id,
          initialPhase: autoHandoffPhase,
        });
      } else {
        stashHandoffTarget({
          previousSessionFile: currentFile,
          provider: targetModel.provider,
          id: targetModel.id,
          thinkingLevel: resolved.thinkingLevel,
        });
      }
      const readyLabel =
        autoModel && autoHandoffPhase
          ? `${ROUTER_PROVIDER}/${ROUTER_ID} (${autoHandoffPhase} → ${targetModel.provider}/${targetModel.id})`
          : `${targetModel.provider}/${targetModel.id}`;
      const created = await ctx.newSession({
        parentSession: currentFile,
        withSession: async (rctx) => {
          if (prompt) rctx.ui.setEditorText(prompt);
          rctx.ui.notify(`Handoff ready on ${readyLabel}. Review and press Enter.`, "info");
        },
      });
      if (created.cancelled) clearHandoffTarget();
    },
  });
}
