/**
 * The Plans panel's model: the plans and specs in every registered repository's workspace, from
 * `plans list --all --json`. Pure. Python owns every fact — the frontmatter (status, branch,
 * spec, pr), what is derived from the file (title, date, task counts, mtime), the worktree that
 * holds a branch, whether a plan's spec exists, which plans link a spec, and what is wrong with a
 * document (ai/lib/workspace/listing.py). This only loads, pairs a plan with its spec, words,
 * groups and orders them.
 */

import { invoke, readJson } from './board_data.js';
import { durationText } from './sessions.js';

export const PLANS_SCHEMA = 1;
export const OUTDATED_TEXT = 'Update this machine to list plans (otto-workbench sync)';

// The branch values that name no branch: a draft has none yet, a note-only document never will.
const NO_BRANCH = Object.freeze(['not-created', 'n/a']);

// Invalid documents lead (they need a fix), then the work still open, then the finished.
const RANK = Object.freeze({ 'in-progress': 1, approved: 2, draft: 3, parked: 4, shipped: 5, superseded: 6 });
const INVALID_RANK = 0;
const FINISHED = Object.freeze(['shipped', 'superseded']);

export function listArgv() {
  return ['list', '--all', '--json'];
}

export function parseList(value) {
  const ok = value != null && typeof value === 'object' && value.schema === PLANS_SCHEMA
    && Array.isArray(value.docs) && Array.isArray(value.errors);
  return ok ? { ok: true, doc: value } : { ok: false, error: { kind: 'outdated', message: OUTDATED_TEXT } };
}

// A machine without `plans` has not synced since this landed: say so, not "command not found".
export async function loadPlans(exec, ctx) {
  const ran = await invoke(exec, ctx, 'plans', listArgv());
  if (!ran.ok) {
    return ran.error?.kind === 'missing-tool'
      ? { ok: false, error: { kind: 'outdated', message: OUTDATED_TEXT } }
      : ran;
  }
  const parsed = readJson(ran.stdout);
  if (!parsed.ok) return parsed;
  return parseList(parsed.value);
}

function hasBranch(doc) {
  return typeof doc?.branch === 'string' && doc.branch !== '' && !NO_BRANCH.includes(doc.branch);
}

// Plans, each with the spec it names when that file is listed; then the specs no plan links.
export function itemsOf(docs) {
  const list = docs ?? [];
  const specs = new Map(list.filter((d) => d.kind === 'spec').map((d) => [`${d.repo}/${d.name}`, d]));
  const paired = new Set();
  // A spec attaches to the first plan naming it; any other plan shows without it.
  const plans = list.filter((d) => d.kind === 'plan').map((plan) => {
    const key = `${plan.repo}/${plan.spec}`;
    const spec = paired.has(key) ? null : (specs.get(key) ?? null);
    if (spec) paired.add(key);
    return { plan, spec };
  });
  const alone = [...specs.entries()].filter(([key]) => !paired.has(key)).map(([, spec]) => ({ plan: null, spec }));
  return [...plans, ...alone];
}

// Why the session cannot open, or null. A session runs in the checkout that holds the branch.
export function sessionBlock(primary) {
  if (!hasBranch(primary)) {
    return primary?.branch === 'n/a' ? 'this document has no branch' : 'set a branch in the frontmatter';
  }
  return primary.worktree ? null : `no worktree holds ${primary.branch}`;
}

// A plan that names a spec the workspace does not hold is valid but points nowhere; say so, since
// the row would otherwise just lack an Open spec button with nothing explaining why.
function missingSpecOf(item) {
  const plan = item.plan;
  return plan?.spec_exists === false ? [`${plan.name}: spec ${plan.spec} is not in the workspace`] : [];
}

function problemsOf(item) {
  return [item.plan, item.spec].filter(Boolean)
    .flatMap((d) => (d.problems ?? []).map((p) => `${d.name}: ${p.message}`))
    .concat(missingSpecOf(item));
}

function progressText(plan) {
  const total = plan?.tasks?.total ?? 0;
  return total > 0 ? `${plan.tasks.done} of ${total} tasks` : '';
}

function formatPrs(pr) {
  if (pr == null || pr === '') return null;
  const parts = String(pr).split(',').map((s) => s.trim()).filter(Boolean);
  return parts.length > 0 ? parts.map((p) => `#${p}`).join(', ') : null;
}

export function rowModel(item, nowMs) {
  const primary = item.plan ?? item.spec;
  const status = primary.status ?? null;
  const updatedMs = Number(primary.mtime) * 1000;
  const known = Number.isFinite(updatedMs) && updatedMs > 0;
  const specStatus = item.plan && item.spec ? (item.spec.status ?? null) : null;
  return {
    key: `${primary.repo}:${primary.kind}:${primary.name}`,
    repo: primary.repo,
    kind: item.plan ? 'plan' : 'spec',
    title: primary.title || primary.name,
    status,
    // Shown only when the spec is at a different stage than its plan.
    specStatus: specStatus != null && specStatus !== status ? specStatus : null,
    finished: FINISHED.includes(status),
    progress: progressText(item.plan),
    branch: hasBranch(primary) ? primary.branch : null,
    pr: formatPrs(primary.pr),
    date: primary.date ?? '',
    updated: known ? `updated ${durationText((nowMs - updatedMs) / 1000)} ago` : '',
    problems: problemsOf(item),
    sessionBlock: sessionBlock(primary),
    worktree: primary.worktree ?? null,
    planPath: item.plan?.path ?? null,
    specPath: item.spec?.path ?? null,
    updatedMs: known ? updatedMs : 0,
  };
}

function rankOf(row) {
  return RANK[row.status] ?? INVALID_RANK;
}

function byPriority(a, b) {
  return (rankOf(a) - rankOf(b)) || (b.updatedMs - a.updatedMs);
}

/**
 * The repositories with their rows, in order. Finished rows are left out unless `showFinished`;
 * `finished` counts what that hides, so the toggle can say so beside it.
 */
export function groupsOf(docs, { showFinished = false } = {}, nowMs = Date.now()) {
  const byRepo = new Map();
  let finished = 0;
  const queue = itemsOf(docs);
  while (queue.length > 0) {
    const item = queue.shift();
    const row = rowModel(item, nowMs);
    if (row.finished && !showFinished) {
      finished += 1;
      // The hidden plan took its spec with it; a spec still open stays visible on its own.
      if (item.plan && item.spec && !FINISHED.includes(item.spec.status)) queue.push({ plan: null, spec: item.spec });
      continue;
    }
    if (!byRepo.has(row.repo)) byRepo.set(row.repo, []);
    byRepo.get(row.repo).push(row);
  }
  const groups = [...byRepo.entries()].map(([key, rows]) => ({ key, rows: rows.sort(byPriority) }));
  return { groups: groups.sort((a, b) => byPriority(a.rows[0], b.rows[0])), finished };
}

export function plansPage({ result, showFinished }, nowMs) {
  const empty = { error: null, groups: [], finished: 0, errors: [] };
  if (result == null) return { ...empty, status: 'loading' };
  if (!result.ok) return { ...empty, status: 'error', error: result.error?.message ?? 'failed' };
  const { groups, finished } = groupsOf(result.doc.docs, { showFinished }, nowMs);
  const errors = result.doc.errors.map((e) => `${e.path}: ${e.message}`);
  return { ...empty, status: 'ready', groups, finished, errors };
}

// What an Open session result says beside the row: nothing for a started session, and a plain
// sentence when an already-open one was brought forward, since the documents were not attached to it.
export const FOCUSED_TEXT = 'Brought forward the open session — the documents are not attached to it';

export function sessionNote(res) {
  if (!res.ok) return { kind: 'fail', message: res.message };
  return res.opened === 'started' ? null : { kind: 'info', message: FOCUSED_TEXT };
}

// What an Open plan / Open spec result says beside the row: nothing when the pager was started,
// brought forward, or a click is already being handled; the reason when it failed.
export function docNote(res) {
  return res.ok ? null : { kind: 'fail', message: res.message };
}
