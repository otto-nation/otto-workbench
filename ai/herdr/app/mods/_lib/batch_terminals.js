/**
 * Launching `pr batch run` into per-repo `hc` terminals and following each terminal until its run
 * says it started. The herdr-app mod and the web board share this: a view keeps its form, its
 * timer (it calls `tracker.look` every WATCH_MS until that stops asking to) and its drawing, and
 * never builds a batch argv, keeps terminal bookkeeping or reads a launched terminal's output.
 *
 * Every function takes `exec` (the host's `(cmd, args, opts) => {code, stdout, stderr}`).
 */

import { getArgv, terminalsOf } from './busy.js';
import { groupByRepo, launchOutcome, runArgv } from './batch_launch.js';
import { hcBatchArgv, parseRunReply } from './launch.js';

// How often a launched terminal is looked at until its run starts or the terminal ends, and how
// much of its output is read: run_started follows one item_queued line per PR, so it stays well
// inside this many lines.
export const WATCH_MS = 3000;
export const READ_LINES = '400';
// Consecutive looks at a terminal hc could not answer for (about a minute) before giving up on it.
export const MAX_UNREADABLE = 20;

export const NOTHING_TO_START = 'nothing to start: the PR is already running or has no checkout';

/** The key of a launched terminal: its machine and repo. */
export function termKey(on, repo) {
  return `${on ?? ''}\0${repo}`;
}

/** The key of a run: its machine and id. */
export function runKey(on, id) {
  return `${on ?? ''}\0${id}`;
}

/**
 * Start one `pr batch run` per machine+repo group of `prs` (board PRs already chosen and not
 * already running), each in its own `hc` terminal. `form` is the Start form `{steps, withAi,
 * autoPublish, rebaseBehind}` and `phaseModels` the `--phase-model` flag argv.
 *
 * `onStarted({tk, terminal, repo, keys})` runs as each terminal starts, before the next group is
 * tried, so a caller's bookkeeping never lags the launch. Resolves to `{errors}`: a group hc
 * refused is `repo: reason`, and nothing runnable is one line of its own; the other groups still start.
 */
export async function startBatches({ exec, prs, form, phaseModels = [], onStarted }) {
  const errors = [];
  const { groups } = groupByRepo(prs);
  if (!groups.length) errors.push(NOTHING_TO_START);
  for (const g of groups) {
    try {
      const argv = ['pr', ...runArgv({
        checkout: g.cwd,
        keys: g.keys,
        ...form,
        phaseModels,
      })];
      const res = parseRunReply(await exec('hc', hcBatchArgv({
        repo: g.repo, cwd: g.cwd, on: g.on, argv,
      }), {}));
      if (res.ok) onStarted({ tk: termKey(g.on, g.repo), terminal: res.terminal, repo: g.repo, keys: g.keys });
      else errors.push(`${g.repo}: ${res.error?.message ?? 'hc failed'}`);
    } catch (err) {
      errors.push(String(err?.message ?? err));
    }
  }
  return { errors };
}

/**
 * What hc says of a terminal now: `{output, state}`, each null when hc could not answer (a failed
 * read or lookup is looked at again, never read as an ended terminal).
 */
async function readTerminal(exec, terminal) {
  let output = null;
  let state = null;
  try {
    const read = await exec('hc', ['read', terminal, '--lines', READ_LINES], {});
    if (read.code === 0) output = read.stdout;
    const got = await exec('hc', getArgv(terminal), {});
    if (got.code === 0) state = terminalsOf([JSON.parse(got.stdout)])[0]?.state ?? null;
  } catch {
    output = state = null;
  }
  return { output, state };
}

/**
 * Terminal bookkeeping for launched batches. `terminals` maps termKey to the terminal's address
 * (kept so the page can offer it); `pending` holds a launched terminal whose run has not said it
 * started yet, per machine+repo — its PRs stay selected until it does, and come back with the
 * reason when the terminal ends first.
 */
export function createLaunchTracker() {
  const terminals = new Map();
  const pending = new Map();

  function isPending(key) {
    return [...pending.values()].some((p) => p.keys.includes(key));
  }

  function add({ tk, terminal, repo, keys }) {
    terminals.set(tk, terminal);
    pending.set(tk, { terminal, repo, keys });
  }

  function terminalFor(on, repo) {
    return terminals.get(termKey(on, repo)) ?? null;
  }

  /**
   * One look at the pending terminal `tk`. Resolves to null when it is no longer pending;
   * `{again: true}` when the caller should look once more after WATCH_MS; otherwise the verdict
   * `{again: false, started, keys, note}`: started says the run exists and owns `keys` (the
   * terminal leaves `pending`), else `note` says why it did not.
   */
  async function look(exec, tk) {
    const p = pending.get(tk);
    if (!p) return null;
    const { output, state } = await readTerminal(exec, p.terminal);
    if (output == null || state == null) {
      p.unreadable = (p.unreadable ?? 0) + 1;
      if (p.unreadable < MAX_UNREADABLE) return { again: true };
      pending.delete(tk);
      return {
        again: false, started: false, keys: p.keys,
        note: `${p.repo}: could not read its terminal ${p.terminal}; check it before starting again`,
      };
    }
    p.unreadable = 0;
    const outcome = launchOutcome(output);
    if (!outcome.started && state === 'live') return { again: true };
    pending.delete(tk);
    if (outcome.started) return { again: false, started: true, keys: p.keys, note: null };
    return {
      again: false, started: false, keys: p.keys,
      note: `${p.repo}: ${outcome.error || 'the batch ended before it started'}`,
    };
  }

  return { terminals, pending, isPending, add, terminalFor, look };
}
