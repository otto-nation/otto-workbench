/**
 * Which tier a `workbench/auto` request goes to, kept apart from the extension.
 *
 * Imports nothing, so a test loads it under plain `node`: index.ts is loaded
 * only inside a Pi session, and a routing rule that quietly stopped matching
 * would read exactly like one with nothing to do.
 *
 * A session is in one of three phases:
 *
 *   standard  — where it starts: ordinary questions and small changes, on
 *               the standard tier
 *   planning  — deep, while the latest of a deep skill load and an
 *               implementation action is the skill. Deep is a poor long
 *               implementation loop, so the first implementation action
 *               leaves it
 *   building  — standard, while the latest is an implementation action
 *
 * A deep skill is a planning skill (brainstorming, writing-plans, migrate) or
 * an investigation skill (debugger, incident, systematic-debugging,
 * session-postmortem, postmortem), loaded via `/skill:name`, `read`, or a
 * read-only `bash` file viewer (detect.ts). Writing a plan, spec, or session
 * POSTMORTEM.md (via `write`, not `edit`) also enters `planning` and keeps it
 * there. The first successful edit or write outside those paths, a successful
 * mutating bash outside scratch and those paths, or an execution skill
 * (executing-plans, subagent-driven-development, test-driven-development,
 * finishing-a-development-branch) moves it to building. Loading a deep skill
 * again — a second feature, or an investigation after a fix — brings deep
 * back. The phase is router state: it follows the session tree, and when
 * compaction has removed both events from view the stored phase stands.
 *
 * A user turn that says "dig deeper" or "find the root cause" goes to deep
 * for that turn and its follow-ups, without changing the stored phase, so
 * the next user turn is not stuck there after compaction. Bare "investigate"
 * is not a trigger: it is common in skill bodies and in "don't investigate".
 *
 * Within a phase a tool follow-up stays on the model that answered and a
 * retry on the model that failed, which keeps the prompt cache and thinking
 * signatures valid; a phase change accepts one cache miss. Requests outside
 * the agent loop — compaction summaries, an extension's own model call — go
 * to light and carry no state, unless light cannot hold the conversation
 * (index.ts).
 *
 * Mutating bash is an injected predicate (detect.ts): this file stays
 * import-free. Scratch redirects (`> /tmp/...`) and writes into plans/specs
 * do not count, so a debugger's `pytest > /tmp/out.txt` stays on deep.
 */

/** Where the virtual model is listed. agent/harness_models.py spells the same two. */
export const ROUTER_PROVIDER = "workbench";
export const ROUTER_ID = "auto";

/** Skills whose load means the session is designing or investigating. */
export const DEEP_SKILLS: readonly string[] = [
  "brainstorming",
  "writing-plans",
  "migrate",
  "debugger",
  "incident",
  "systematic-debugging",
  "session-postmortem",
  "postmortem",
];

/** Skills whose load means implementation has started. */
export const EXECUTION_SKILLS: readonly string[] = [
  "executing-plans",
  "subagent-driven-development",
  "test-driven-development",
  "finishing-a-development-branch",
];

/** User-turn phrases that send this turn to deep without storing planning. */
const DEEP_PHRASES: readonly string[] = ["dig deeper", "find the root cause"];

/**
 * `convertToLlm` turns these into `role: "user"`. Matching a phrase in them
 * would re-trigger deep after compaction or a `!` command.
 */
const SYNTHETIC_USER_PREFIXES: readonly string[] = [
  "The conversation history before this point was compacted",
  "The following is a summary of a branch",
  "Ran `",
];

/** Tools whose successful result means a file was changed. */
const EDIT_TOOLS = new Set(["edit", "write"]);

export type Tier = "deep" | "standard" | "light";
export type Phase = "standard" | "planning" | "building";
export type RouteReason = "user" | "continuation" | "retry" | "direct";

export interface RouterState {
  phase: Phase;
}

const PHASE_TIER: Record<Phase, Tier> = {
  standard: "standard",
  planning: "deep",
  building: "standard",
};

/** The parts of a Pi message this module reads. */
interface Block {
  type?: string;
  text?: string;
  id?: string;
  name?: string;
  arguments?: Record<string, unknown>;
}

export interface RouteMessage {
  role: string;
  content?: string | readonly Block[];
  toolCallId?: string;
  isError?: boolean;
}

function blocks(message: RouteMessage): readonly Block[] {
  return typeof message.content === "string" ? [{ type: "text", text: message.content }] : (message.content ?? []);
}

function messageText(message: RouteMessage): string {
  if (typeof message.content === "string") return message.content;
  return blocks(message)
    .filter((block) => block.type === "text" || block.type === undefined)
    .map((block) => block.text ?? "")
    .join("\n");
}

function pathArgument(block: Block): string {
  const path = block.arguments?.path;
  return typeof path === "string" ? path : "";
}

function commandArgument(block: Block): string {
  const command = block.arguments?.command;
  return typeof command === "string" ? command : "";
}

export function skillDirFromPath(path: string): string | undefined {
  const parts = path.split("/");
  return parts.at(-1) === "SKILL.md" ? parts.at(-2) : undefined;
}

function knownPhase(phase: unknown): Phase {
  if (phase === "planning" || phase === "building" || phase === "standard") return phase;
  return "standard";
}

function successfulToolCallIds(messages: readonly RouteMessage[]): Set<string> {
  const ids = new Set<string>();
  for (const message of messages) {
    if (message.role === "toolResult" && !message.isError && message.toolCallId) {
      ids.add(message.toolCallId);
    }
  }
  return ids;
}

function loadsNamedSkill(
  message: RouteMessage,
  names: readonly string[],
  succeeded: ReadonlySet<string>,
  bashReadSkills?: (command: string) => readonly string[],
): boolean {
  if (message.role === "user") {
    const name = /^<skill name="([^"]+)"/.exec(messageText(message))?.[1];
    return name !== undefined && names.includes(name);
  }
  return blocks(message).some((block) => {
    if (block.type !== "toolCall") return false;
    if (block.name === "read") {
      return names.includes(skillDirFromPath(pathArgument(block)) ?? "");
    }
    if (block.name === "bash" && bashReadSkills && block.id && succeeded.has(block.id)) {
      return bashReadSkills(commandArgument(block)).some((skill) => names.includes(skill));
    }
    return false;
  });
}

/**
 * Where a deep skill last loaded, -1 for nowhere: expanded from
 * `/skill:name`, which Pi sends as a user message opening `<skill name="…"`,
 * read by the model via `read`, or read via a successful read-only `bash`
 * command naming its SKILL.md.
 */
export function lastDeepSkillAt(
  messages: readonly RouteMessage[],
  bashReadSkills?: (command: string) => readonly string[],
): number {
  const succeeded = bashReadSkills ? successfulToolCallIds(messages) : new Set<string>();
  return messages.findLastIndex((message) => loadsNamedSkill(message, DEEP_SKILLS, succeeded, bashReadSkills));
}

export function lastExecutionSkillAt(
  messages: readonly RouteMessage[],
  bashReadSkills?: (command: string) => readonly string[],
): number {
  const succeeded = bashReadSkills ? successfulToolCallIds(messages) : new Set<string>();
  return messages.findLastIndex((message) => loadsNamedSkill(message, EXECUTION_SKILLS, succeeded, bashReadSkills));
}

/**
 * Where a `write` (new file or full rewrite, not `edit`) last succeeded on a
 * plan, spec, or session postmortem file, -1 for nowhere. Scored at the
 * assistant message holding the tool call so a parallel source-file edit in the
 * same turn (scored at its later toolResult) still wins the tie into building.
 */
export function lastPlanWriteAt(
  messages: readonly RouteMessage[],
  isPlanFile: (path: string) => boolean,
): number {
  const succeeded = successfulToolCallIds(messages);
  return messages.findLastIndex((message) => {
    if (message.role !== "assistant") return false;
    return blocks(message).some(
      (block) =>
        block.type === "toolCall" &&
        block.name === "write" &&
        block.id !== undefined &&
        succeeded.has(block.id) &&
        isPlanFile(pathArgument(block)),
    );
  });
}

/**
 * Where an edit or write last succeeded on a file that is not a plan or a
 * spec, -1 for nowhere. The path is on the tool call and the outcome on its
 * result, so the two are joined by call id; a call with no successful result
 * changed nothing.
 */
export function lastEditOutsidePlansAt(
  messages: readonly RouteMessage[],
  isPlanFile: (path: string) => boolean,
): number {
  const edits = new Map<string, string>();
  for (const message of messages) {
    for (const block of blocks(message)) {
      if (block.type === "toolCall" && block.id && EDIT_TOOLS.has(block.name ?? "")) {
        edits.set(block.id, pathArgument(block));
      }
    }
  }
  return messages.findLastIndex((message) => {
    if (message.role !== "toolResult" || message.isError || !message.toolCallId) return false;
    const path = edits.get(message.toolCallId);
    return path !== undefined && !isPlanFile(path);
  });
}

/**
 * Where a mutating bash last succeeded, -1 for nowhere. Same call-id join as
 * edits; the predicate is injected so this file stays import-free.
 */
export function lastMutatingBashAt(
  messages: readonly RouteMessage[],
  isMutatingBash: (command: string) => boolean,
): number {
  const commands = new Map<string, string>();
  for (const message of messages) {
    for (const block of blocks(message)) {
      if (block.type === "toolCall" && block.name === "bash" && block.id) {
        commands.set(block.id, commandArgument(block));
      }
    }
  }
  return messages.findLastIndex((message) => {
    if (message.role !== "toolResult" || message.isError || !message.toolCallId) return false;
    const command = commands.get(message.toolCallId);
    return command !== undefined && isMutatingBash(command);
  });
}

/**
 * The latest non-synthetic user prompt text, or `undefined` when none is
 * present or when it opens with an expanded `<skill name="...">` command
 * (whose skill name `loadsNamedSkill` already routes).
 */
export function freeformUserPrompt(messages: readonly RouteMessage[]): string | undefined {
  const text = latestUserText(messages)?.trim();
  if (text === undefined || /^<skill name="[^"]+"/.test(text)) return undefined;
  return text || undefined;
}

/** Raw text of the latest non-synthetic user message, or `undefined`. */
function latestUserText(messages: readonly RouteMessage[]): string | undefined {
  for (let i = messages.length - 1; i >= 0; i--) {
    if (messages[i].role !== "user") continue;
    const text = messageText(messages[i]);
    if (SYNTHETIC_USER_PREFIXES.some((prefix) => text.trim().startsWith(prefix))) continue;
    return text;
  }
  return undefined;
}

function lastUserPrompt(messages: readonly RouteMessage[]): string {
  const text = latestUserText(messages);
  if (text === undefined) return "";
  return text.replace(/^<skill name="[^"]+"[^>]*>[\s\S]*?<\/skill>/, "").trim();
}

function matchesDeepPhrase(messages: readonly RouteMessage[]): boolean {
  const text = lastUserPrompt(messages).toLowerCase();
  return DEEP_PHRASES.some((phrase) => text.includes(phrase));
}

/**
 * The phase MESSAGES put the session in: whichever of a deep skill and an
 * implementation action came last, else PHASE when neither is in view. When
 * both land on the same message, the action wins so a parallel read of
 * debugger and TDD cannot stay on deep. A plan write enters planning only
 * from a phase other than building; a deep skill re-enters from anywhere.
 *
 * ceiling: scans every message on every request. It is an in-memory pass over
 * objects Pi already holds, and plan verdicts are memoised per path
 * (detect.ts). Upgrade to scanning from an offset kept in RouterState if a
 * routed request is ever measured spending noticeable time here.
 */
export function nextPhase(
  phase: Phase,
  messages: readonly RouteMessage[],
  isPlanFile: (path: string) => boolean,
  isMutatingBash: (command: string) => boolean,
  bashReadSkills?: (command: string) => readonly string[],
): Phase {
  const enter = Math.max(
    lastDeepSkillAt(messages, bashReadSkills),
    phase === "building" ? -1 : lastPlanWriteAt(messages, isPlanFile),
  );
  const exit = Math.max(
    lastEditOutsidePlansAt(messages, isPlanFile),
    lastMutatingBashAt(messages, isMutatingBash),
    lastExecutionSkillAt(messages, bashReadSkills),
  );
  if (exit !== -1 && exit >= enter) return "building";
  if (enter > exit) return "planning";
  return phase;
}

export interface Decision {
  /** The tier to route to, unless `keep` says to reuse a model already answering. */
  tier: Tier;
  /** Reuse the model behind `previous` or `failed` instead of the tier's. */
  keep?: "previous" | "failed";
  /** New router state, when the phase changed; undefined keeps the current one. */
  state?: RouterState;
}

export interface RouteInput {
  reason: RouteReason;
  state?: RouterState;
  messages: readonly RouteMessage[];
  hasPrevious: boolean;
  hasFailed: boolean;
  isPlanFile: (path: string) => boolean;
  /** Whether a bash command writes outside scratch and plans. Optional for callers that never pass bash. */
  isMutatingBash?: (command: string) => boolean;
  /** Skill names read via read-only bash commands. Optional for callers that never pass bash. */
  bashReadSkills?: (command: string) => readonly string[];
  /** Skip the deep-phrase override, e.g. for a seeded handoff summary. */
  ignoreDeepPhrases?: boolean;
}

/** Where one request goes. */
export function decide(input: RouteInput): Decision {
  if (input.reason === "direct") return { tier: "light" };
  const current = knownPhase(input.state?.phase);
  const phase = nextPhase(
    current,
    input.messages,
    input.isPlanFile,
    input.isMutatingBash ?? (() => false),
    input.bashReadSkills,
  );
  let tier: Tier = PHASE_TIER[phase];
  if (input.reason === "user" && !input.ignoreDeepPhrases && phase !== "planning" && matchesDeepPhrase(input.messages)) {
    tier = "deep";
  }
  if (phase !== current) return { tier, state: { phase } };
  if (input.reason === "retry" && input.hasFailed) return { tier, keep: "failed" };
  if (input.reason === "continuation" && input.hasPrevious) return { tier, keep: "previous" };
  return { tier };
}
