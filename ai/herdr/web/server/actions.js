/**
 * POST /api/action: start a `pr review` run or post from the page, as the herdr-app mod's detail
 * buttons do. The request names a PR, an action id, and optional focus text; the argv, checkout and
 * machine come from the board's own record through _lib/actions.js (the one rule for what is
 * offered and why not). Focus is trimmed and attached only for review/rerun/force-review. The run starts in a
 * labelled background terminal through `hc run --bg`, exactly as the mod launches it.
 *
 * Writes to GitHub (post, approve, request changes) need `confirmed: true`; without it the reply
 * is 409 `confirm_required` with the sentence the page shows. A refusal carries the rule's reason.
 */
import { ACTION_IDS, actionsFor } from '../../app/mods/_lib/actions.js';
import { ownRun } from '../../app/mods/_lib/history.js';
import { hcRunArgv, parseRunReply } from '../../app/mods/_lib/launch.js';

// cancel and watch drive a herdr terminal, which a browser has no pane for.
export const WEB_ACTIONS = Object.freeze(ACTION_IDS.filter((id) => id !== 'cancel' && id !== 'watch'));

const keyOf = (repo, number) => `${repo}#${number}`;

export function createActions({ board, exec }) {
  // One launch per PR at a time: a second click before the first run exists would start a second run.
  const starting = new Set();

  async function run({ repo, number, id, confirmed = false, focus } = {}) {
    if (typeof id !== 'string' || !WEB_ACTIONS.includes(id)) return { status: 400, body: { error: 'bad_request' } };
    const pr = board.findPr(repo, number);
    if (!pr) return { status: 404, body: { error: 'not_found' } };
    const key = keyOf(repo, number);
    const action = actionsFor({
      repo, number, repoDir: pr.cwd ?? null, run: ownRun((pr.reviewRuns ?? []).map((r) => r.run)),
      headMoved: Boolean(pr.hasNewChangesSinceReview), batchBusy: Boolean(pr.busy) || starting.has(key),
      live: pr.reviewTerminal ?? null, features: pr.features ?? [], own: Boolean(pr.isMine), lock: pr.lock ?? null,
      focus: typeof focus === 'string' ? focus : '',
    }).find((a) => a.id === id);
    // An own PR is not offered approve or request changes, so the rule has no row for it.
    if (!action) return { status: 409, body: { error: 'refused', reason: 'Not offered on your own PR' } };
    if (!action.enabled) return { status: 409, body: { error: 'refused', reason: action.reason } };
    if (action.confirm && confirmed !== true) {
      return { status: 409, body: { error: 'confirm_required', message: action.confirm.message } };
    }
    starting.add(key);
    try {
      const argv = hcRunArgv({ repo, number, action: id, cwd: pr.cwd, on: pr.on ?? null, argv: action.argv });
      const res = parseRunReply(await exec('hc', argv, {}));
      if (!res.ok) return { status: 502, body: { error: 'failed', reason: res.error.message } };
      // The card moves lane (queued, then running) as soon as the run exists, not at the next pull.
      board.refresh({ listingOnly: true });
      return { status: 202, body: { ok: true, terminal: res.terminal } };
    } catch (err) {
      return { status: 502, body: { error: 'failed', reason: String(err?.message ?? err) } };
    } finally {
      starting.delete(key);
    }
  }

  return { run };
}
