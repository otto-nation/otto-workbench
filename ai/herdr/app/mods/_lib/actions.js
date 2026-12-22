/**
 * Action table for PRs board detail buttons.
 */

import { prKey, terminalCommand } from './launch.js';

export const ACTION_IDS = [
  'review',
  'rerun',
  'force-review',
  'recover',
  'post-draft',
  'post-comment',
  'post-approve',
  'post-request-changes',
  'publish-comment',
  'publish-approve',
  'publish-request-changes',
  'dismiss',
  'cancel',
  'watch',
];

const LABELS = {
  review: 'Review',
  rerun: 'Re-run',
  'force-review': 'Force review',
  recover: 'Recover',
  'post-draft': 'Post draft',
  'post-comment': 'Post comment',
  'post-approve': 'Approve',
  'post-request-changes': 'Request changes',
  'publish-comment': 'Publish draft',
  'publish-approve': 'Approve',
  'publish-request-changes': 'Request changes',
  dismiss: 'Dismiss',
  cancel: 'Cancel',
  watch: 'Watch',
};

const POSTS = {
  'post-draft': { mode: 'post', event: null },
  'post-comment': { mode: 'post', event: 'comment' },
  'post-approve': { mode: 'post', event: 'approve' },
  'post-request-changes': { mode: 'post', event: 'request_changes' },
  'publish-comment': { mode: 'publish', event: 'comment' },
  'publish-approve': { mode: 'publish', event: 'approve' },
  'publish-request-changes': { mode: 'publish', event: 'request_changes' },
};

// The posts that change the PR's GitHub review decision. Derived from POSTS, not a second list.
export const CHANGES_REVIEW_DECISION = new Set(
  Object.keys(POSTS).filter((id) => POSTS[id].event === 'approve' || POSTS[id].event === 'request_changes'),
);

/**
 * How the board refreshes once `action` ends with `exitCode`: a full pull when a post changed the
 * review decision (only a status pull reads `reviewDecision`), else the cache-only listing read.
 */
export function refreshAfter(action, exitCode) {
  return { listingOnly: !(CHANGES_REVIEW_DECISION.has(action) && exitCode === 0) };
}

const FAILED = new Set(['partial', 'error']);
const APPROVE_POSTS = new Set(['post-approve', 'publish-approve']);
const INCOMPLETE_PARTIAL = 'Review incomplete — recover or re-run before posting';
const INCOMPLETE_ERROR = 'Review failed — recover or re-run before posting';
const INCOMPLETE_COVERAGE = 'Incomplete coverage — Approve withheld; re-run or force review';

const FEATURE = 'review-publish';
const FORCE_FEATURE = 'full-review';

// The actions that start a review run: they take the Focus text, and their run paints the board's
// pending lane. Every view reads this one set instead of naming the ids.
export const STARTS_REVIEW = new Set(['review', 'rerun', 'force-review']);

function confirmMessage(id, pr, sha) {
  switch (id) {
    case 'post-draft':
      return `Post draft on ${pr}? Puts the review of ${sha} on GitHub as a draft only you can see.`;
    case 'post-comment':
      return `Post comment on ${pr}? Publishes the review of ${sha} as a comment.`;
    case 'post-approve':
      return `Approve ${pr}? Publishes the review of ${sha} as an approval.`;
    case 'post-request-changes':
      return `Request changes on ${pr}? Publishes the review of ${sha} as a change request.`;
    case 'publish-comment':
      return `Publish draft on ${pr}? Publishes the draft of ${sha} as a comment.`;
    case 'publish-approve':
      return `Approve ${pr}? Publishes the draft of ${sha} as an approval.`;
    case 'publish-request-changes':
      return `Request changes on ${pr}? Publishes the draft of ${sha} as a change request.`;
    default:
      return '';
  }
}

// ceiling: one --focus text. Upgrade if operators need multiple areas.
export function prArgv(id, number, repoDir, { focus, expandFocus = false } = {}) {
  const n = String(number);
  const text = typeof focus === 'string' ? focus.trim() : '';
  const withFocus = (argv) => {
    if (!text || !STARTS_REVIEW.has(id)) return argv;
    return expandFocus ? [...argv, '--focus', text, '--expand-focus'] : [...argv, '--focus', text];
  };
  switch (id) {
    case 'review':
      return withFocus(['pr', 'review', '--no-post', '--pr', n, '--repo-dir', repoDir]);
    case 'rerun':
      return withFocus(['pr', 'review', '--no-post', '--force', '--pr', n, '--repo-dir', repoDir]);
    case 'force-review':
      return withFocus([
        'pr', 'review', '--no-post', '--force-superseded', '--full-review', '--pr', n, '--repo-dir', repoDir,
      ]);
    case 'recover':
      return ['pr', 'review', '--recover', '--pr', n, '--repo-dir', repoDir];
    case 'dismiss':
      return ['pr', 'review', '--dismiss', '--pr', n, '--repo-dir', repoDir];
    default: {
      const post = POSTS[id];
      if (!post) return null;
      if (post.mode === 'publish') {
        return ['pr', 'review', '--publish', post.event, '--pr', n, '--repo-dir', repoDir];
      }
      if (post.event) {
        return ['pr', 'review', '--post', '--publish', post.event, '--pr', n, '--repo-dir', repoDir];
      }
      return ['pr', 'review', '--post', '--pr', n, '--repo-dir', repoDir];
    }
  }
}

function unknownReason(run, repoDir) {
  if (run === undefined) return 'Review state unknown';
  if (!repoDir) return 'No checkout for this repo';
  return null;
}

function headMovedReason(pending) {
  return pending ? 'Head moved since the draft — re-run' : 'Head moved since the review — re-run';
}

// Caption when posts (or Approve) are hidden because HEAD moved or the review is incomplete;
// null otherwise. The bar still draws Re-run (and Recover on partial/error).
// Reads disabled POST reasons from actionsFor so prReason stays the only gate.
export function actionBarWarn(actions) {
  const warned = new Set([
    headMovedReason(false),
    headMovedReason(true),
    INCOMPLETE_ERROR,
    INCOMPLETE_PARTIAL,
    INCOMPLETE_COVERAGE,
  ]);
  const post = (actions ?? []).find((a) => POSTS[a.id] && !a.enabled && warned.has(a.reason));
  return post?.reason ?? null;
}

/**
 * Why no `pr` action may start on a PR right now, or null. The one ordered rule every
 * `pr`-starting control reads (actionsFor, pr_fixes.js fixesFor, batch_launch.js batchReason):
 * a launch starting, then a batch item or live review terminal, then the document's lock label.
 */
export function blockReason({ starting = false, busy = false, live = null, lock = null } = {}) {
  if (starting) return 'A batch is starting';
  if (busy || live != null) return 'A review or batch is running on this PR';
  if (lock) return lock;
  return null;
}

function prReason(id, { run, repoDir, headMoved, batchBusy, live, lock, features, starting }) {
  const unknown = unknownReason(run, repoDir);
  if (unknown) return unknown;
  const block = blockReason({ starting, busy: batchBusy, live, lock });
  if (block) return block;
  // Force review runs whatever the prior review says: only the gates above and the feature stop it.
  if (id === 'force-review') {
    return (features ?? []).includes(FORCE_FEATURE) ? null : 'Update pr on this machine to force a review';
  }
  if (id === 'review') {
    return run === null ? null : 'Already reviewed — use Re-run';
  }
  if (!run) return 'Not reviewed yet';
  const failed = FAILED.has(run.status);
  const coverageGaps = (run.coverage_gaps ?? 0) > 0;
  const posted = run.post != null;
  const pending = run.post?.event === 'pending';
  if (id === 'recover') return failed ? null : 'Last run completed';
  const post = POSTS[id];
  if (post) {
    if (!(features ?? []).includes(FEATURE)) {
      return 'Update pr on this machine to post (otto-workbench sync)';
    }
    if (post.mode === 'post') {
      if (pending) return 'Draft already on GitHub — publish it';
      if (posted) return 'Already posted';
      if (headMoved) return headMovedReason(false);
      if (failed) return run.status === 'error' ? INCOMPLETE_ERROR : INCOMPLETE_PARTIAL;
      if (coverageGaps && APPROVE_POSTS.has(id)) return INCOMPLETE_COVERAGE;
      return null;
    }
    if (!pending) return 'No draft on GitHub';
    if (headMoved) return headMovedReason(true);
    if (coverageGaps && APPROVE_POSTS.has(id)) return INCOMPLETE_COVERAGE;
    return null;
  }
  if (id === 'dismiss') {
    if (pending) return 'Draft already on GitHub';
    if (posted) return 'Already posted';
  }
  return null;
}

function terminalReason(id, { batchBusy, live, finished }) {
  if (id === 'cancel') {
    if (live != null) return null;
    return batchBusy ? 'Started by pr batch' : 'Nothing running';
  }
  return (live ?? finished) ? null : 'No terminal';
}

// GitHub refuses a review's approval or change request on one's own PR, so an own PR is not offered them.
const NOT_ON_OWN = /-(approve|request-changes)$/;

export function actionsFor(ctx) {
  const { repo, number, repoDir, run, live, finished, own = false } = ctx;
  return ACTION_IDS.filter((id) => !(own && NOT_ON_OWN.test(id))).map((id) => {
    const isPr = id !== 'cancel' && id !== 'watch';
    const reason = isPr ? prReason(id, ctx) : terminalReason(id, ctx);
    const action = { id, label: LABELS[id], enabled: reason == null, reason };
    if (isPr) action.argv = prArgv(id, number, repoDir, { focus: ctx.focus, expandFocus: ctx.expandFocus });
    if (id === 'cancel' && live != null) {
      action.command = terminalCommand('terminal.kill', live);
    }
    if (id === 'watch' && (live ?? finished)) {
      action.show = live ?? finished;
    }
    const post = POSTS[id];
    if (post && run?.head_sha) {
      const sha = String(run.head_sha).slice(0, 7);
      const pr = prKey(repo, number);
      action.confirm = { pr, event: post.event, sha, message: confirmMessage(id, pr, sha) };
    }
    return action;
  });
}
