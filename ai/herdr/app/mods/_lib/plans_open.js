/**
 * Open a plan or spec from the Plans panel, and start (or bring forward) the session on its branch.
 *
 * A document opens in a pager (`less -R`) as a tab labelled `otto.doc=<path>`: a second click
 * brings that tab forward instead of starting another. A session is the branch's target session
 * (`_lib/run_session.js` `openSession`, kind `target`) in the worktree the lister found, with the
 * plan and spec attached; an already-open session is brought forward without them. The document's
 * machine is `on` (null: this computer). Pure over deps
 * {exec, run, panes, spaces, terminals, sleep}; never rejects.
 */

import { hcDocArgv, keepStarted, notShownText, parseRunReply, LABEL_DOC } from './launch.js';
import { focusSteps, liveAddress, openSession } from './run_session.js';

export function pagerArgv(path) {
  return ['less', '-R', '--', path];
}

export function findDocArgv(path) {
  return ['ls', '--json', '--label', `${LABEL_DOC}=${path}`];
}

function failed(message) {
  return { ok: false, message: String(message ?? 'failed') };
}

// Documents being opened: lookup-then-start is not atomic, so a second click while one is pending
// would start a second pager on the same file. Keyed by machine and path.
const opening = new Set();

export async function openDoc(deps, path, on) {
  const key = `${on ?? ''}:${path}`;
  if (opening.has(key)) return { ok: true, opened: 'pending' };
  opening.add(key);
  try {
    return await openDocOnce(deps, path, on);
  } finally {
    opening.delete(key);
  }
}

async function openDocOnce(deps, path, on) {
  const { exec, run, panes, spaces } = deps;
  let ls;
  try {
    ls = await exec('hc', findDocArgv(path), {});
  } catch (err) {
    return failed(`could not look for an open document: ${err?.message ?? err}`);
  }
  // Refuse rather than start a second pager when the lookup fails.
  if (ls.code !== 0) return failed(`could not look for an open document: ${ls.stderr || `exit ${ls.code}`}`);
  const address = liveAddress(ls.stdout, on ?? null);
  if (address) {
    for (const [cmd, args] of focusSteps(address, panes(), spaces())) run(cmd, args);
    return { ok: true, opened: 'focused' };
  }
  let res;
  try {
    res = parseRunReply(await exec('hc', hcDocArgv({ argv: pagerArgv(path), path, on: on ?? null }), {}));
  } catch (err) {
    res = { ok: false, error: { message: String(err?.message ?? err) } };
  }
  if (!res.ok) return failed(res.error.message);
  if (!(await keepStarted(deps, res.terminal))) return failed(notShownText(res.terminal));
  return { ok: true, opened: 'started' };
}

// The row's session, with its plan and spec attached. The row says why it cannot (`sessionBlock`).
export async function openPlanSession(deps, row) {
  if (row.sessionBlock != null) return failed(row.sessionBlock);
  const attach = [row.planPath, row.specPath].filter((p) => p != null);
  return openSession(deps, 'target', {
    on: row.on ?? null, cwd: row.worktree, branch: row.branch, repo: row.repo, features: null, attach,
  });
}
