import { TIERS, formatTierTarget, type Backups, type PartialTiers, type Tier, type TierRef } from "../_shared/tiers.ts";
import { isProviderFailure, modelKey, type FailoverMarkers } from "./failover.ts";
import type { SubagentCallInput } from "./subagent.ts";

/**
 * Which backup a failed `subagent` dispatch should be re-run on, as a note
 * appended to its result.
 *
 * Imports `_shared/tiers`, `./failover` and types only, so a test loads it
 * under plain `node`. The tool is another extension's: a result handler cannot
 * run it again, so the parent model is told the exact `provider/id` to pass and
 * is left to follow it. Subagents are separate processes, so a backup may be on
 * another vendor than the conversation.
 */

/** A dispatch that went out on a tier's model: which tier, and how far down its chain the model sits. */
export interface TaskRecord {
  tier: Tier;
  /** 0 for the tier's primary, n for its nth backup. */
  index: number;
}

/** One model-bearing slot of a call: the single call, or a parallel task or chain step, in order. */
export function callModels(input: SubagentCallInput): (string | undefined)[] {
  if (input.tasks) return input.tasks.map((task) => task.model);
  if (input.chain) return input.chain.map((step) => step.model);
  return [input.model];
}

/** What the part of a `tool_result` this reads carries, as the vendor tool reports it. */
export interface SubagentResultDetails {
  results?: {
    exitCode?: number;
    stopReason?: string;
    errorMessage?: string;
    stderr?: string;
  }[];
}

/** The last of a long stderr, where the provider's reason is. */
const STDERR_TAIL = 2000;

function failureText(result: NonNullable<SubagentResultDetails["results"]>[number]): string | undefined {
  const failed =
    result.stopReason === "error" || Boolean(result.errorMessage) || (typeof result.exitCode === "number" && result.exitCode > 0);
  if (!failed) return undefined;
  return [result.errorMessage, result.stderr?.slice(-STDERR_TAIL)].filter(Boolean).join("\n") || undefined;
}

export class SubagentFailover {
  private readonly calls = new Map<string, (TaskRecord | undefined)[]>();
  /** Backups a directive named and the parent may re-dispatch, by `provider/id`. */
  private readonly pending = new Map<string, TaskRecord>();

  /** Whether CALL_ID went out with a slot on a tier's model, so its result may need a note. */
  has(callId: string): boolean {
    return this.calls.has(callId);
  }

  /** Forget the backups recommended so far: a new prompt is a new decision. */
  reset(): void {
    this.pending.clear();
    this.calls.clear();
  }

  /**
   * Remember which of CALL_ID's slots went out on a tier's model.
   *
   * BEFORE is each slot's model as the model asked for it and INPUT holds it
   * after `rewriteSubagentInput`: a slot that was rewritten onto a tier target
   * is that tier's primary, and one that is a recommended backup carries on from
   * where that backup sits. An explicit `provider/id` nothing recommended gets none.
   */
  record(callId: string, before: readonly (string | undefined)[], input: SubagentCallInput, tiers: PartialTiers): void {
    const records = callModels(input).map((target, i): TaskRecord | undefined => {
      if (target === undefined) return undefined;
      const tier = before[i] !== target ? TIERS.find((t) => tiers[t] && formatTierTarget(tiers[t]!) === target) : undefined;
      if (tier) return { tier, index: 0 };
      return this.pending.get(target);
    });
    if (records.some((r) => r !== undefined)) this.calls.set(callId, records);
  }

  /**
   * The note to append to CALL_ID's result, or undefined when nothing failed in
   * a way a backup answers.
   *
   * RESULTS is what the tool reported (`details`), IS_ERROR whether it called
   * the whole call an error, CONTENT_TEXT the text it returned. SERVABLE says
   * whether Pi lists a backup; one it does not is passed over.
   */
  directive(
    callId: string,
    details: SubagentResultDetails | undefined,
    isError: boolean,
    contentText: string,
    markers: FailoverMarkers | undefined,
    tiers: PartialTiers,
    backups: Backups,
    servable: (ref: TierRef) => boolean,
  ): string | undefined {
    const records = this.calls.get(callId);
    if (!records) return undefined;
    this.calls.delete(callId);
    const results = details?.results ?? [];
    const lines: string[] = [];
    records.forEach((record, i) => {
      if (!record) return;
      const reason = results.length === 0 ? this.preSpawn(record, isError, contentText, tiers, backups) : this.failed(results[i], markers);
      if (!reason) return;
      const next = this.nextBackup(record, backups, servable);
      if (!next) return;
      this.pending.set(modelKey(next.ref), { tier: record.tier, index: next.index });
      const where = `models.backups.${record.tier}[${next.index - 1}]`;
      lines.push(
        `Task ${i + 1} on models.${record.tier} failed: ${reason}. ` +
          `Run it again with model "${modelKey(next.ref)}" (${where}).`,
      );
    });
    return lines.length > 0 ? lines.join("\n") : undefined;
  }

  private failed(
    result: NonNullable<SubagentResultDetails["results"]>[number] | undefined,
    markers: FailoverMarkers | undefined,
  ): string | undefined {
    const text = result ? failureText(result) : undefined;
    return isProviderFailure(text, markers) ? "the provider reported an error a backup model can answer" : undefined;
  }

  /** A call refused before anything ran names the model it could not run; that slot's model is the one. */
  private preSpawn(
    record: TaskRecord,
    isError: boolean,
    contentText: string,
    tiers: PartialTiers,
    backups: Backups,
  ): string | undefined {
    if (!isError) return undefined;
    const primary = tiers[record.tier];
    const target = record.index === 0 ? primary && formatTierTarget(primary) : backups[record.tier]?.[record.index - 1] && modelKey(backups[record.tier]![record.index - 1]);
    return target && contentText.includes(target) ? "the model is not available here" : undefined;
  }

  private nextBackup(
    record: TaskRecord,
    backups: Backups,
    servable: (ref: TierRef) => boolean,
  ): { ref: TierRef; index: number } | undefined {
    const chain = backups[record.tier] ?? [];
    for (let index = record.index + 1; index <= chain.length; index++) {
      if (servable(chain[index - 1])) return { ref: chain[index - 1], index };
    }
    return undefined;
  }
}
