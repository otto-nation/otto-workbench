/**
 * Click-local pending lanes for the PR board. Python still owns resting lanes;
 * this map paints the next lane until `pr board` confirms.
 */

import { STARTS_REVIEW } from './actions.js';

export function overlayKey(pr) {
  return `${pr.repoSlug}#${pr.number}`;
}

export function applyOverlay(prs, overlay) {
  return (prs ?? []).map((p) => {
    const entry = overlay?.[overlayKey(p)];
    if (!entry) return p;
    const next = { ...p };
    if (entry.pendingLane) next.pendingLane = { ...entry.pendingLane };
    if (Object.hasOwn(entry, 'reviewing')) next.reviewing = entry.reviewing;
    return next;
  });
}

// review/rerun/force-review: exit 0 is unposted-ready; any other code or a missing code is fail.
export function overlayActionForExit(action, exitCode) {
  if (!STARTS_REVIEW.has(action)) return null;
  return exitCode === 0 ? 'finishUnposted' : 'fail';
}

export function overlayAfter({ overlay, action, pr, tab: _tab }) {
  const key = overlayKey(pr);
  if (action === 'fail') {
    delete overlay[key];
    return overlay;
  }
  if (action === 'start') {
    overlay[key] = {
      pendingLane: { team: 'in-progress', mine: 'in-review' },
      reviewing: true,
    };
    return overlay;
  }
  if (action === 'finishUnposted') {
    overlay[key] = {
      pendingLane: { team: 'review-ready' },
      reviewing: false,
    };
    return overlay;
  }
  return overlay;
}

// Resting `pr.lanes[board]`, or live reviewing when the row is a store PR.
// A painted row carries `pendingLane` (store PRs never do); ignore its overlaid
// `reviewing` so start+applyOverlay cannot match `_reviewing` lanes and self-drop.
function documentLane(pr, board) {
  const l = pr.lanes ?? {};
  if ((pr.reviewing || pr.queue?.state === 'running') && !pr.pendingLane) return l[`${board}_reviewing`];
  return l[board];
}

export function reconcileOverlay(overlay, prs) {
  const byKey = new Map((prs ?? []).map((p) => [overlayKey(p), p]));
  for (const key of Object.keys(overlay ?? {})) {
    const pr = byKey.get(key);
    const pending = overlay[key]?.pendingLane ?? {};
    const boards = Object.keys(pending);
    if (!pr || !boards.length) {
      delete overlay[key];
      continue;
    }
    if (boards.every((board) => documentLane(pr, board) === pending[board])) {
      delete overlay[key];
    }
  }
  return overlay;
}
