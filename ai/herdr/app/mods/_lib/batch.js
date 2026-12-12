/**
 * `pr batch status --full --offline` JSON (`cli.pr_batch_views.cmd_status`).
 *
 * Document: {schema_version, active, run_dir, run, live, stages?}. Items live at run.items.
 * `stages` (asked for with --stages) is item key -> step -> {name, index, total}.
 * Identity is item.key ("owner/name#N"); state is item.status (ItemStatus), shown
 * as live[key].status when `live` has the item (what the queue says; a schema-3
 * run's recorded statuses never leave pending/queued).
 * item.pr in this document is the int; the non-full report puts the key string
 * on item.pr.
 * No run: CLI prints "pr batch: no batch runs yet" (not JSON).
 */

import { hcBatchArgv } from './launch.js';

// ItemStatus values a batch is still working a PR in (ai/lib/batch/model.py).
export const BUSY_STATES = ['queued', 'waiting_admission', 'running'];

export const STEP_ORDER = ['rebase', 'ci', 'comments', 'review'];

// Underscores as spaces: a status or finding reason as words.
export const words = (s) => String(s ?? '').replace(/_/g, ' ');
// The Start form's label per step (STEP_ORDER keys).
export const STEP_LABEL = Object.freeze({ rebase: 'Rebase conflicting PRs', ci: 'Fix CI', comments: 'Answer comments', review: 'Self-review' });
// Steps --with-ai accepts: every step but review (pr batch refuses review there).
export const AI_STEPS = Object.freeze(STEP_ORDER.filter((s) => s !== 'review'));
// batch.model.RunStatus / StepStatus as status kinds and labels, in enum order (parity test).
export const RUN_STATUS = Object.freeze({ running: ['running','running'], waiting: ['running','waiting'], done: ['pass','finished'], cancelled: ['fail','cancelled'], interrupted: ['fail','interrupted'] });
export const STEP_STATUS = Object.freeze({ pending: ['none','pending'], running: ['running','running'], done: ['pass','done'], skipped: ['none','skipped'], needs_decision: ['warn','needs decision'], failed: ['fail','failed'], interrupted: ['warn','interrupted'] });
const badgeOf = (table, v) => { const e = table[v]; return { kind: 'status', status: e ? e[0] : 'none', text: e ? e[1] : words(v) }; };
export const runStatus = (s) => badgeOf(RUN_STATUS, s);
export const stepStatus = (s) => badgeOf(STEP_STATUS, s);

export function listArgv() {
  return ['--schema-version', '2', 'batch', 'status', '--list'];
}

// `stages` asks for the stage each running step is in; it reads the trail, so a caller
// passes it only for a run that is active.
export function statusArgv(runId, { stages = false } = {}) {
  return ['--schema-version', '2', 'batch', 'status', ...(runId ? [runId] : []), '--full', ...(stages ? ['--stages'] : []), '--offline'];
}

// "Triage 2/4": the stage a running step announces.
export const stageText = (stage) => (stage ? `${stage.name} ${stage.index}/${stage.total}` : '');

export function reportArgv(runId) {
  return ['--schema-version', '2', 'batch', 'report', '--format', 'json', '--offline', runId];
}

export function logTailArgv(path, n = 200) {
  return ['tail', '-n', String(n), path];
}

// `otto-log show` prints and exits, and herdr cannot keep a terminal whose program has
// finished ("no running terminal"), so the trail is shown by a shell that then stays: the
// terminal lives until the reader closes it. The id is a positional, never spliced into the script.
export const TRAIL_SCRIPT = 'otto-log show "$1"; printf "\\n"; exec "${SHELL:-/bin/sh}"';

// `otto-log show` argv for a herdr terminal on the run's machine, or null when
// there is no trail id. trailRoot is an invocation id, not a path.
export function trailArgv(run) {
  const id = String(run?.trailRoot ?? '').trim();
  if (!id) return null;
  const repo = run.repo || (Array.isArray(run.repos) && run.repos[0]) || '';
  return hcBatchArgv({
    repo,
    cwd: run.cwd || run.runDir || '.',
    on: run.on,
    argv: ['sh', '-c', TRAIL_SCRIPT, 'sh', id],
  });
}

function isObj(v) {
  return v != null && typeof v === 'object' && !Array.isArray(v);
}

function badJson(message) {
  return { ok: false, error: { kind: 'bad-json', message } };
}

export function parseRunList(doc) {
  if (!isObj(doc) || !Array.isArray(doc.runs)) {
    return badJson('expected object with runs array');
  }
  const runs = [];
  for (const raw of doc.runs) {
    if (!isObj(raw) || typeof raw.id !== 'string') continue;
    runs.push({
      id: raw.id,
      runDir: raw.run_dir ?? null,
      startedAt: raw.started_at ?? null,
      status: raw.status ?? null,
      active: Boolean(raw.active),
      items: typeof raw.items === 'number' ? raw.items : 0,
      repos: Array.isArray(raw.repos) ? raw.repos : [],
      error: typeof raw.error === 'string' ? raw.error : null,
    });
  }
  return { ok: true, runs };
}

function stepRec(s) {
  return {
    status: s.status ?? null,
    exitCode: s.exit_code ?? null,
    logPath: s.log_path ?? null,
    startedAt: s.started_at ?? null,
    endedAt: s.ended_at ?? null,
  };
}

// `live` is the document's `live[item key].steps`: what the queue says each step is
// doing, which the recorded status (pending for a whole schema-3 run) does not.
// `stages` is the document's `stages[item key]`: step -> {name, index, total}, present only
// when `pr` was asked for it and the step has an open stage.
function itemSteps(arr, live, stages) {
  const out = Object.fromEntries(STEP_ORDER.map((n) => [n, null]));
  if (!Array.isArray(arr)) return out;
  for (const s of arr) {
    if (!isObj(s) || typeof s.step !== 'string') continue;
    out[s.step] = { ...stepRec(s), stage: stageRec(stages?.[s.step]) };
    if (typeof live?.[s.step] === 'string') out[s.step].status = live[s.step];
  }
  return out;
}

function stageRec(raw) {
  if (!isObj(raw) || typeof raw.name !== 'string') return null;
  return { name: raw.name, index: raw.index ?? null, total: raw.total ?? null };
}

function findingRec(f) {
  return {
    reason: f.reason ?? null,
    step: f.step ?? null,
    detail: f.detail ?? null,
    files: Array.isArray(f.files) ? f.files : [],
    logPath: f.log_path ?? null,
    jobs: Array.isArray(f.data?.jobs) ? f.data.jobs : [],
  };
}

function commandRec(c) {
  return {
    argv: Array.isArray(c.argv) ? c.argv : [],
    why: c.why ?? '',
    action: c.action ?? null,
    push: Boolean(c.push),
    filesIssue: Boolean(c.files_issue),
  };
}

export function parseSessions(doc) {
  if (!isObj(doc) || !Array.isArray(doc.sessions)) {
    return badJson('expected object with sessions array');
  }
  const sessions = new Map();
  for (const raw of doc.sessions) {
    if (!isObj(raw) || typeof raw.pr !== 'string') continue;
    sessions.set(raw.pr.toLowerCase(), {
      worktree: raw.worktree ?? null,
      notes: Array.isArray(raw.notes) ? raw.notes : [],
      commands: Array.isArray(raw.commands) ? raw.commands.filter(isObj).map(commandRec) : [],
    });
  }
  return { ok: true, sessions };
}

export const ACTION_LABEL = Object.freeze({
  ci: STEP_LABEL.ci,
  comments: STEP_LABEL.comments,
  rebase: 'Resolve conflicts',
  rebase_generated: 'Rebuild generated files',
  review: 'Fix review findings',
  closeout: 'Close out comments',
  push: 'Push',
  // legacy: persisted reports from before the action was removed
  undo_rebase: 'Undo rebase',
  switch_branch: 'Switch branch',
  file_threads_issue: 'File issue for threads',
  file_review_issue: 'File issues for findings',
});

export function actionLabel(cmd) {
  return ACTION_LABEL[cmd?.action] ?? 'Run';
}

export function writesGitHub(cmd) {
  if (cmd?.push) return true;
  return Array.isArray(cmd?.argv) && cmd.argv.includes('--post');
}

// `lives` is the document's `live`: item key -> {status, steps} as the queue reads them.
// A document without it (an older `pr`) shows what the run recorded.
function parseItem(raw, lives, stages) {
  const live = isObj(lives) && isObj(lives[raw.key]) ? lives[raw.key] : null;
  const itemStages = isObj(stages) && isObj(stages[raw.key]) ? stages[raw.key] : null;
  return {
    key: raw.key ?? null,
    repo: raw.repo ?? null,
    pr: raw.pr ?? null,
    branch: raw.branch ?? null,
    status: live?.status ?? raw.status ?? null,
    worktree: raw.worktree ?? null,
    waitReason: raw.wait_reason ?? null,
    headMoved: Boolean(raw.head_moved),
    steps: itemSteps(raw.steps, live?.steps, itemStages),
    findings: Array.isArray(raw.findings) ? raw.findings.filter(isObj).map(findingRec) : [],
  };
}

export function parseRunDoc(doc) {
  if (!isObj(doc) || !isObj(doc.run)) {
    return badJson('expected object with run');
  }
  const raw = doc.run;
  return {
    ok: true,
    run: {
      id: raw.id ?? null,
      status: raw.status ?? null,
      active: Boolean(doc.active),
      runDir: doc.run_dir ?? null,
      trailRoot: raw.trail_root ?? null,
      steps: Array.isArray(raw.steps) ? raw.steps : STEP_ORDER,
      startedAt: raw.started_at ?? null,
      schemaVersion: doc.schema_version ?? null,
    },
    items: Array.isArray(raw.items) ? raw.items.filter(isObj).map((i) => parseItem(i, doc.live, doc.stages)) : [],
  };
}

const ITEM_ATTENTION = new Set(['awaiting_decision', 'needs_session', 'ready_to_publish']);

export function stateChanged(paths, runDir) {
  const dir = String(runDir ?? '').replace(/\/+$/, '');
  if (dir === '') return false;
  const state = `${dir}/state.json`;
  for (const p of paths ?? []) {
    const n = String(p).replace(/\/+$/, '');
    if (n === dir || n === state) return true;
  }
  return false;
}

export function laneOf(item) {
  const status = item?.status;
  if (status === 'running') return 'running';
  if (status === 'queued' || status === 'waiting_admission') return 'waiting';
  if (ITEM_ATTENTION.has(status)) return 'attention';
  if (status === 'done') {
    return Array.isArray(item.findings) && item.findings.length > 0 ? 'attention' : 'done';
  }
  return 'closed';
}

export function shortKey(key, repos) {
  if (key == null) return '';
  if (Array.isArray(repos) && repos.length === 1 && key.startsWith(`${repos[0]}#`)) {
    return `#${key.slice(repos[0].length + 1)}`;
  }
  return key;
}

export function cardState(item) {
  if (item == null || laneOf(item) === 'closed') return null;
  for (const step of STEP_ORDER) {
    if (item.steps?.[step]?.status === 'failed') {
      return { text: `${step} failed`, tone: 'failed' };
    }
  }
  if (laneOf(item) === 'attention') return { text: 'needs you', tone: 'attention' };
  if (item.status === 'running') {
    const running = STEP_ORDER.find((s) => item.steps?.[s]?.status === 'running');
    const stage = running ? stageText(item.steps[running].stage) : '';
    return { text: running ? `running ${running}${stage ? ` · ${stage}` : ''}` : 'running', tone: 'busy' };
  }
  if (laneOf(item) === 'waiting') return { text: 'queued', tone: 'busy' };
  if (item.status === 'done') return { text: 'done', tone: 'done' };
  return null;
}

export function durationText(startedAt, endedAt, nowMs) {
  if (!startedAt) return '';
  const start = Date.parse(startedAt);
  if (Number.isNaN(start)) return '';
  let end;
  if (endedAt == null || endedAt === '') {
    end = nowMs;
  } else {
    end = Date.parse(endedAt);
    if (Number.isNaN(end)) return '';
  }
  const seconds = Math.max(0, Math.round((end - start) / 1000));
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}
