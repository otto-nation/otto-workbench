import { realpathSync } from "node:fs";
import { homedir } from "node:os";
import { basename, dirname, isAbsolute, relative, resolve } from "node:path";
import { statements } from "../_shared/statements.ts";
import { tokenize, type Token } from "../_shared/tokenize.ts";
import { nearestExistingDir, workspaceFor } from "../_shared/workspace.ts";
import { ROUTER_ID, ROUTER_PROVIDER, skillDirFromPath } from "./route.ts";

export * from "./route.ts";
export {
  CLASSIFY_MAX_TOKENS,
  CLASSIFY_PROMPT_CAP,
  CLASSIFY_TIMEOUT_MS,
  buildTurn0ClassifyContext,
  parseTurn0Classification,
  shouldClassifyTurn0,
  type Turn0ClassifyGateInput,
  type Turn0Verdict,
} from "./classify.ts";
export {
  latestSuccessfulAssistant,
  sessionVendor,
  vendorOf,
  type AssistantModelRef,
  type Vendor,
} from "./vendor.ts";
export {
  HANDOFF_STASH_KEY,
  buildHandoffSystemPrompt,
  buildHandoffUserPrompt,
  clearHandoffTarget,
  consumeHandoffTarget,
  getHandoffMessages,
  parseHandoffArgs,
  resolveHandoffTarget,
  stashHandoffTarget,
  type HandoffStash,
  type ResolvedHandoffTarget,
} from "./handoff.ts";
export { UnresolvedModelError, type ModelRef } from "./latest.ts";
export { formatSpend, spendFromEntries } from "../_shared/spend.ts";
export { loadPartialTiers, loadTiers, parseTiers, type TierRef, type Tiers } from "../_shared/tiers.ts";
export {
  rewriteSubagentInput,
  stripVendorGuidelines,
  subagentTierGuidelines,
  type SubagentCallInput,
} from "./subagent.ts";

export function isAutoModel(model: { provider?: string; id?: string } | null | undefined): boolean {
  return model?.provider === ROUTER_PROVIDER && model?.id === ROUTER_ID;
}

/**
 * What the router reads from outside Pi: the tiers, where plans live, and
 * whether a bash command writes outside scratch and those plans.
 *
 * Node builtins and `_shared` only, so a test loads it under `node`. index.ts
 * imports from here rather than from `../_shared` itself, which would resolve
 * beside its installed symlink, where nothing is (see ../README.md).
 */

/**
 * A predicate telling a plan or spec from any other file, for tool paths
 * relative to CWD.
 *
 * Each path is asked about its own workspace, the way workspace-guard asks: a
 * session started from a bare-repo container has no work tree to resolve from,
 * and one planning for another repository writes into that repository's
 * workspace. `resolve-workspace` answers for any path under a container, its
 * workspace included. A path with no workspace (an ordinary clone, or no
 * repository) is not a plan. Verdicts are memoised per path, since the router
 * asks on every request and each answer spawns `resolve-workspace`.
 */
export function planFileTest(cwd: string): (path: string) => boolean {
  const verdicts = new Map<string, boolean>();
  return (path: string) => {
    const full = expandToolPath(path, cwd);
    let verdict = verdicts.get(full);
    if (verdict === undefined) {
      verdict = isPlanFile(full);
      verdicts.set(full, verdict);
    }
    return verdict;
  };
}

/**
 * Tool paths as Pi stores them: a leading `@` stripped, `~/` expanded against
 * HOME, then relative paths resolved from CWD. Matches Pi's resolveToCwd.
 */
function expandToolPath(path: string, cwd: string): string {
  let p = path.startsWith("@") ? path.slice(1) : path;
  if (p === "~" || p.startsWith("~/")) {
    p = resolve(envValue("HOME") ?? homedir(), p.slice(2));
  }
  return isAbsolute(p) ? p : resolve(cwd, p);
}

function envValue(name: string): string | undefined {
  const value = process.env[name];
  return value ? value : undefined;
}

/** One state root, matching lib/roots.sh `_wb_root` for WORKBENCH_STATE_DIR. */
function stateDir(): string {
  const xdg = envValue("XDG_STATE_HOME");
  return (
    envValue("WORKBENCH_STATE_DIR") ??
    (xdg ? `${xdg}/workbench` : undefined) ??
    `${envValue("HOME") ?? ""}/.local/state/workbench`
  );
}

/** `$STATE/sessions/<id>/POSTMORTEM.md` — a planning artifact, not code. */
function isSessionPostmortem(full: string): boolean {
  const roots = [stateDir(), canonical(stateDir())];
  return [full, canonical(full)].some((path) => {
    if (basename(path) !== "POSTMORTEM.md") return false;
    const sessions = dirname(dirname(path));
    if (basename(sessions) !== "sessions") return false;
    return roots.includes(dirname(sessions));
  });
}

function isPlanFile(full: string): boolean {
  if (isSessionPostmortem(full)) return true;
  const workspace = workspaceFor(nearestExistingDir(full));
  if (!workspace) return false;
  // Both spellings of each side: macOS reports /var as /private/var to anything
  // that canonicalises, and a tool path may arrive either way.
  const roots = ["plans", "specs"].flatMap((dir) => {
    const root = resolve(workspace, dir);
    return [root, canonical(root)];
  });
  return [full, canonical(full)].some((candidate) =>
    roots.some((root) => candidate === root || candidate.startsWith(root + "/")),
  );
}

/** PATH with symlinks resolved through its nearest existing ancestor. */
function canonical(path: string): string {
  const base = nearestExistingDir(path + "/.");
  try {
    return resolve(realpathSync(base), relative(base, path));
  } catch {
    return path;
  }
}

/** Destinations that discard, so a redirect naming one writes nothing. */
const NULL_SINKS = new Set(["/dev/null", "/dev/stdout", "/dev/stderr"]);

/** Scratch destinations a redirect may target without leaving planning. */
export const SCRATCH_PREFIXES = ["/tmp/", "/private/tmp/", "/var/folders/"];

/** Redirect operators that name a destination file. */
const WRITING_REDIRECTS = new Set([">", ">>", ">|", "&>", "&>>"]);

/** `git` subcommands that apply a patch to the worktree. */
const GIT_APPLY = new Set(["apply", "am"]);

const GIT_VALUE_FLAGS = new Set([
  "-c", "-C", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env",
]);

function commandName(word: string): string {
  return word.split("/").pop() ?? word;
}

function isScratchPath(path: string): boolean {
  if (NULL_SINKS.has(path)) return true;
  if (!path.startsWith("/")) return false;
  return SCRATCH_PREFIXES.some((prefix) => path === prefix.slice(0, -1) || path.startsWith(prefix));
}

/** Redirect operators, including reads, so their fd digits and targets are not command words. */
const REDIRECT_OPS = new Set([">>", "&>>", "&>", ">|", ">", "<<<", "<<", "<"]);

const GROUPING = new Set(["(", "{"]);

const GIT_DRY_RUN_FLAGS = new Set(["--dry-run", "--check", "--stat", "--numstat", "--summary", "--help"]);

function isFdDigit(tok: Token): boolean {
  return !tok.operator && !tok.quoted && /^[0-9]+$/.test(tok.value);
}

function writeTargets(tokens: readonly Token[]): string[] {
  const targets: string[] = [];
  for (let i = 0; i < tokens.length; i++) {
    const tok = tokens[i];
    if (!tok.operator || !WRITING_REDIRECTS.has(tok.value)) continue;
    const next = tokens[i + 1];
    if (!next || next.operator) continue;
    targets.push(next.value);
  }
  return targets;
}

/** Command words: grouping, `VAR=val`, redirect ops, fd digits, and redirect targets skipped. */
function commandWords(tokens: readonly Token[]): string[] {
  const words: string[] = [];
  let i = 0;
  while (i < tokens.length) {
    const tok = tokens[i];
    if (tok.operator && GROUPING.has(tok.value)) {
      i++;
      continue;
    }
    if (!tok.operator && !tok.quoted && /^[A-Za-z_][A-Za-z0-9_]*=/.test(tok.value)) {
      i++;
      continue;
    }
    break;
  }
  while (i < tokens.length) {
    const tok = tokens[i];
    if (isFdDigit(tok) && tokens[i + 1]?.operator && REDIRECT_OPS.has(tokens[i + 1].value)) {
      i++;
      continue;
    }
    if (tok.operator && REDIRECT_OPS.has(tok.value)) {
      i++;
      if (tokens[i]?.operator && tokens[i].value === "&") i++;
      if (tokens[i] && !tokens[i].operator) i++;
      continue;
    }
    if (!tok.operator) words.push(tok.value);
    i++;
  }
  return words;
}

function gitSubcommand(words: readonly string[]): string | undefined {
  if (commandName(words[0] ?? "") !== "git") return undefined;
  let i = 1;
  while (i < words.length && words[i].startsWith("-")) {
    i += GIT_VALUE_FLAGS.has(words[i]) ? 2 : 1;
  }
  return words[i];
}

function sedInPlaceMutates(words: readonly string[], isPlan: (path: string) => boolean): boolean {
  let i = 1;
  let inplace = false;
  let hasScriptFlag = false;
  const operands: string[] = [];
  while (i < words.length) {
    const w = words[i];
    if (w === "--") {
      operands.push(...words.slice(i + 1));
      break;
    }
    if (w === "--in-place" || w.startsWith("--in-place=")) {
      inplace = true;
      i++;
      continue;
    }
    if (w.startsWith("-i") && !w.startsWith("--")) {
      inplace = true;
      if (w === "-i") {
        const next = words[i + 1];
        if (next !== undefined && !next.startsWith("-") && (next === "" || next.startsWith("."))) {
          i += 2;
          continue;
        }
      }
      i++;
      continue;
    }
    if (w === "-e" || w === "-f") {
      hasScriptFlag = true;
      i += 2;
      continue;
    }
    if ((w.startsWith("-e") || w.startsWith("-f")) && w.length > 2 && !w.startsWith("--")) {
      hasScriptFlag = true;
      i++;
      continue;
    }
    if (w.startsWith("-") && w !== "-") {
      i++;
      continue;
    }
    operands.push(w);
    i++;
  }
  if (!inplace) return false;
  // A lone positional is the file (`sed -i src/app.py`); otherwise the first is the script.
  const files = hasScriptFlag || operands.length <= 1 ? operands : operands.slice(1);
  return files.some((word) => !isScratchPath(word) && !isPlan(word));
}

function statementMutates(statement: string, isPlan: (path: string) => boolean): boolean {
  const tokens = tokenize(statement);
  if (writeTargets(tokens).some((path) => !isScratchPath(path) && !isPlan(path))) return true;
  const words = commandWords(tokens);
  const head = commandName(words[0] ?? "");
  if (head === "sed") return sedInPlaceMutates(words, isPlan);
  if (head === "git") {
    if (!GIT_APPLY.has(gitSubcommand(words) ?? "")) return false;
    return !words.some((word) => GIT_DRY_RUN_FLAGS.has(word));
  }
  if (head === "patch") return true;
  if (head === "tee") {
    return words.slice(1).some((word) => !word.startsWith("-") && !isScratchPath(word) && !isPlan(word));
  }
  return false;
}

/**
 * A predicate telling a bash command that writes the worktree from one that
 * does not: `sed -i`, `git apply`/`am`, `patch`, `tee` to a real file, or a
 * redirect out of scratch and plans. `git fetch` is not one.
 */
export function mutatingBashTest(isPlan: (path: string) => boolean): (command: string) => boolean {
  return (command) => statements(command).some((statement) => statementMutates(statement, isPlan));
}

/** Read-only file viewers whose file operands count as loading a skill when naming `<skill>/SKILL.md`. */
const SKILL_READ_COMMANDS = new Set(["cat", "head", "tail", "sed", "bat", "less", "more", "nl"]);

const READER_VALUE_FLAGS: Readonly<Record<string, ReadonlySet<string>>> = {
  head: new Set(["-n", "-c"]),
  tail: new Set(["-n", "-c"]),
  bat: new Set(["-r", "--line-range", "-l", "--language", "--theme", "--style", "--color", "--pager", "--tabs"]),
  nl: new Set(["-b", "-d", "-f", "-h", "-i", "-l", "-n", "-s", "-v", "-w"]),
  less: new Set(["-p", "-P", "-x", "-j", "-z"]),
  more: new Set(["-p", "-n"]),
};

function readRedirectTargets(tokens: readonly Token[]): string[] {
  const targets: string[] = [];
  for (let i = 0; i < tokens.length; i++) {
    const tok = tokens[i];
    if (!tok.operator || tok.value !== "<") continue;
    const next = tokens[i + 1];
    if (!next || next.operator) continue;
    targets.push(next.value);
  }
  return targets;
}

function sedReadOperands(words: readonly string[]): string[] | undefined {
  let i = 1;
  let hasScriptFlag = false;
  const operands: string[] = [];
  while (i < words.length) {
    const w = words[i];
    if (w === "--") {
      operands.push(...words.slice(i + 1));
      break;
    }
    if (w === "--in-place" || w.startsWith("--in-place=") || (w.startsWith("-i") && !w.startsWith("--"))) {
      return undefined;
    }
    if (w === "-e" || w === "-f") {
      hasScriptFlag = true;
      i += 2;
      continue;
    }
    if ((w.startsWith("-e") || w.startsWith("-f")) && w.length > 2 && !w.startsWith("--")) {
      hasScriptFlag = true;
      i++;
      continue;
    }
    if (w.startsWith("-") && w !== "-") {
      i++;
      continue;
    }
    operands.push(w);
    i++;
  }
  return hasScriptFlag ? operands : operands.slice(1);
}

function readerFileOperands(head: string, words: readonly string[]): string[] | undefined {
  if (head === "sed") return sedReadOperands(words);
  const valueFlags = READER_VALUE_FLAGS[head];
  const operands: string[] = [];
  let i = 1;
  while (i < words.length) {
    const w = words[i];
    if (w === "--") {
      operands.push(...words.slice(i + 1));
      break;
    }
    if (valueFlags?.has(w)) {
      i += 2;
      continue;
    }
    if (w.startsWith("-") && w !== "-") {
      i++;
      continue;
    }
    operands.push(w);
    i++;
  }
  return operands;
}

function statementSkillReads(statement: string): string[] {
  const tokens = tokenize(statement);
  const words = commandWords(tokens);
  const head = commandName(words[0] ?? "");
  if (!SKILL_READ_COMMANDS.has(head)) return [];
  const operands = readerFileOperands(head, words);
  if (operands === undefined) return [];
  const candidates = [...operands, ...readRedirectTargets(tokens)];
  const skills: string[] = [];
  for (const candidate of candidates) {
    const skill = skillDirFromPath(candidate);
    if (skill && !skills.includes(skill)) skills.push(skill);
  }
  return skills;
}

/**
 * Skill names whose `SKILL.md` is read by a read-only file viewer in COMMAND
 * (`cat`, `head`, `tail`, `sed` without `-i`, `bat`, `less`, `more`, `nl`).
 */
export function bashReadSkills(command: string): string[] {
  const skills: string[] = [];
  for (const statement of statements(command)) {
    for (const skill of statementSkillReads(statement)) {
      if (!skills.includes(skill)) skills.push(skill);
    }
  }
  return skills;
}
