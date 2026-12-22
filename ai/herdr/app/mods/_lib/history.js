/**
 * Review-history view model for the PRs board detail window.
 * Pure values; one import (the board host's name). Field names match listing.py (`ReviewRun`).
 */

import { OWN_HOST } from './scope.js';

const POST_BY_EVENT = {
  pending: { label: 'draft on GitHub — only you can see it', status: 'warn' },
  comment: { label: 'published as comment', status: 'none' },
  approve: { label: 'approved', status: 'pass' },
  requested_changes: { label: 'changes requested', status: 'warn' },
  dismissed: { label: 'dismissed', status: 'none' },
};

const UNPOSTED = { label: 'unposted', status: 'none' };
const POSTED = { label: 'posted', status: 'none' };

const HEALTH_STATUS = { Partial: 'warn', Error: 'fail', 'Incomplete coverage': 'warn' };

// GitHub review states `my_review_state` can hold (ai/lib/board/reviews.py my_review_state).
const REVIEW_STATE_WORDS = {
  APPROVED: 'approved',
  CHANGES_REQUESTED: 'changes requested',
  COMMENTED: 'commented',
};

const FINDING_PARTS = [
  ['must_fix', 'must-fix'],
  ['should_fix', 'should-fix'],
  ['nit', 'nit'],
  ['idiom', 'idiom'],
];

// What a PR with no local runs shows. A review state with no runs means the review happened on
// GitHub or another machine; an unknown state is named without guessing at its words.
export function emptyHistoryText(myReviewState) {
  if (!myReviewState) return 'No reviews yet';
  const words = REVIEW_STATE_WORDS[myReviewState];
  const base = 'Reviewed on GitHub or another machine';
  return words ? `${base} (${words})` : base;
}

// The live run has stamp ""; identity is its reviewed_at (or started_at), never empty. A run read on
// a named machine (scope.js mergeStates `machine`) is keyed under that machine, so the same stamp, or two
// live runs, on two machines never share a key; the board's own host (machine null) keeps the bare key.
export function runKey(run) {
  const stamp = run?.stamp ?? '';
  const at = run?.reviewed_at || run?.started_at;
  const base = stamp !== '' ? stamp : (at ? `live@${at}` : 'live');
  const machine = run?.machine ?? '';
  return machine === '' ? base : `${machine}:${base}`;
}

// The machine a run's review file lives on: its tag from scope.js mergeStates, which is the `on` the board
// reads that machine with (null: the board's own host). Never the card's primary machine, and a run with
// no tag is the board's own host, not a guess at another.
export const runMachine = (run) => run?.machine || null;

// The run read on `machine` with this stamp, or null. Both halves must match: two machines can hold the
// same stamp, or a live run with stamp "", and the one asked for is never swapped for the other's. A
// machine given as "" is the board's own host.
export function runAt(runs, machine, stamp) {
  const on = machine == null || machine === '' ? null : machine;
  const want = stamp ?? '';
  return (runs ?? []).find((r) => r != null && runMachine(r) === on && (r.stamp ?? '') === want) ?? null;
}

// The run a card's actions work on: the latest one read on the card's own machine. Runs merged in from
// another machine (scope.js mergeStates marks them `elsewhere`) have no review file there to post or
// recover, and must not make a PR that was never reviewed here read as reviewed. Null when none.
export function ownRun(runs) {
  return (runs ?? []).find((r) => r != null && !r.elsewhere) ?? null;
}

// Open sentinel is null. load is true when this click opens a run (cache skip is the view's).
export function toggleOpen(currentKey, key) {
  if (currentKey === key) return { open: null, load: false };
  return { open: key, load: true };
}

// Non-review tabs hide the stack; History from those panes opens it. Toggle only on review.
export function toggleHistory(tab, historyOpen) {
  if (tab !== 'review') return { tab: 'review', historyOpen: true };
  return { tab, historyOpen: !historyOpen };
}

export function relativeTime(iso, nowMs) {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return '';
  const delta = nowMs - t;
  if (!(delta >= 60_000)) return 'just now';
  const min = Math.floor(delta / 60_000);
  if (min < 60) return `${min}m ago`;
  const hr = Math.floor(delta / 3_600_000);
  if (hr < 24) return `${hr}h ago`;
  return `${Math.floor(delta / 86_400_000)}d ago`;
}

export function formatTokens(n) {
  if (n == null || Number.isNaN(Number(n))) return '';
  const v = Number(n);
  const abs = Math.abs(v);
  if (abs >= 1e6) return `${Number((v / 1e6).toFixed(1))}M`;
  if (abs >= 1000) return `${Number((v / 1000).toFixed(1))}k`;
  return String(v);
}

function findingsText(run) {
  if (run.structured === false) return 'details not recorded';
  const findings = run.findings ?? {};
  // The ledger counts a declined finding as open, so the count stays and says which are declined.
  const declined = run.declined ?? {};
  const parts = FINDING_PARTS.filter(([k]) => (findings[k] ?? 0) > 0).map(([k, label]) => {
    const open = findings[k];
    const gone = Math.min(declined[k] ?? 0, open);
    if (!(gone > 0)) return `${open} ${label}`;
    return gone === open ? `${open} ${label} (declined)` : `${open} ${label} (${gone} declined)`;
  });
  return parts.length ? parts.join(' · ') : 'no findings';
}

function costText(run) {
  if (run.structured === false) return '';
  const usd = Number(run.cost_usd);
  if (Number.isNaN(usd)) return '';
  const tokens = (run.input_tokens ?? 0) + (run.output_tokens ?? 0);
  return `$${usd.toFixed(2)} · ${formatTokens(tokens)} tok`;
}

function postOf(run) {
  if (run.post == null) return { ...UNPOSTED };
  return { ...(POST_BY_EVENT[run.post.event] ?? POSTED) };
}

function healthOf(run) {
  if (run.status === 'partial') return 'Partial';
  if (run.status === 'error') return 'Error';
  if (run.structured !== false && (run.coverage_gaps ?? 0) > 0) return 'Incomplete coverage';
  return 'ok';
}

// The card shown with History off: the latest row on any machine. A run from another machine carries
// its machine tag (`machine`), and reading it opens it there; only `ownRun` feeds what launches or acts.
export function primaryRun(rows) {
  return rows?.[0] ?? null;
}

// History off is the latest card; History on is the stack.
export function listRows(rows, historyOpen) {
  const list = rows ?? [];
  if (historyOpen) return list;
  const first = primaryRun(list);
  return first ? [first] : [];
}

// Keep a reading pick only while that key is still a row; otherwise leave the list.
export function readingKeyOf(rows, currentKey) {
  if (currentKey != null && (rows ?? []).some((r) => r.key === currentKey)) return currentKey;
  return null;
}

// `here` names the board's own host for a run tagged `machine: null` that is not on the card's primary
// machine: the mod uses the default, the web board passes its `name`.
export function historyRows(runs, nowMs, here = OWN_HOST) {
  const list = [...(runs ?? [])].sort((a, b) => {
    const ta = Date.parse(a.reviewed_at);
    const tb = Date.parse(b.reviewed_at);
    if (!Number.isNaN(ta) && !Number.isNaN(tb)) return tb - ta;
    return String(b.stamp ?? '').localeCompare(String(a.stamp ?? ''));
  });
  return list.map((run) => {
    const structured = run.structured !== false;
    const sha = structured && run.head_sha ? String(run.head_sha).slice(0, 7) : '';
    const health = healthOf(run);
    const verdict = structured ? (run.verdict ?? '') : '';
    return {
      stamp: run.stamp ?? '',
      key: runKey(run),
      // The machine's name on a run read somewhere other than the card's primary machine; '' otherwise.
      machine: run.elsewhere ? String(run.machine ?? here) : '',
      when: relativeTime(run.reviewed_at, nowMs) || run.stamp || '',
      verdict,
      verdictLabel: verdict || (structured && health !== 'ok' ? 'No verdict' : 'review'),
      findingsText: findingsText(run),
      costText: costText(run),
      modelsText: structured ? (run.models ?? '') : '',
      shortSha: sha,
      post: postOf(run),
      health,
      healthStatus: HEALTH_STATUS[health] ?? null,
      structured,
      reviewFile: run.review_file ?? '',
    };
  });
}
