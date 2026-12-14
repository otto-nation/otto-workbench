/**
 * Plain-English Before / After PR explanation helpers. Pure: argv, deterministic cache path under
 * reviewsRoot, schema-1 validation, fresh/stale view state, button gating, markdown rendering, and
 * error text. Both herdr and web board consume this module.
 *
 * ceiling: text-only Before/After summary in v1; add structured diagram parsing and rendering once
 * text-only summaries prove insufficient for multi-service or state-machine PRs.
 */

import { shortSha } from './pr_link.js';
export { lastOutputLine } from './focus_expand.js';

export const PR_EXPLAIN_FEATURE = 'pr-explain';
const OUTDATED_MESSAGE = 'Update pr on this machine to explain PRs (otto-workbench sync)';
const REPO_RE = /^([A-Za-z0-9-]+)\/(?!\.\.?$)([A-Za-z0-9_.-]+)$/;
const MAX_BULLETS = 5;

function textOf(value) {
  return typeof value === 'string' ? value : '';
}

export function explainArgv(number, repoDir, out) {
  return [
    'pr', '--repo-dir', repoDir, '--pr', String(number),
    'explain', '--json', '--out', out,
  ];
}

// One directory per PR directly under reviewsRoot (matching focus-<id>/focus.json): readable by
// readReview/readTextFile on local and remote hosts, ignored by pr board's review listing, and
// reaped automatically by gc_reviews once stale.
export function explainCachePath(reviewsRoot, repoSlug, number) {
  const root = textOf(reviewsRoot).replace(/\/+$/, '');
  const m = REPO_RE.exec(textOf(repoSlug));
  const okNumber = typeof number === 'number'
    || (typeof number === 'string' && /^[0-9]+$/.test(number));
  const n = okNumber ? Number(number) : NaN;
  if (!root.startsWith('/') || !m || !Number.isInteger(n) || n <= 0) return null;
  return `${root}/explain-${m[1]}--${m[2]}-${n}/explain.json`;
}

function validBullets(value) {
  if (!Array.isArray(value) || value.length < 1 || value.length > MAX_BULLETS) return null;
  const out = [];
  for (const item of value) {
    if (typeof item !== 'string' || !item.trim()) return null;
    out.push(item.trim());
  }
  return out;
}

export function parseExplainResult(stdout) {
  let value;
  try {
    value = JSON.parse(stdout ?? '');
  } catch (err) {
    return { ok: false, error: { kind: 'bad-json', message: String(err?.message ?? err) } };
  }
  if (value == null || typeof value !== 'object' || value.schema !== 1) {
    return { ok: false, error: { kind: 'bad-json', message: 'unexpected schema' } };
  }
  const tldr = textOf(value.tldr).trim();
  const before = validBullets(value.before);
  const after = validBullets(value.after);
  if (!tldr || !before || !after) {
    return { ok: false, error: { kind: 'bad-json', message: 'incomplete explanation' } };
  }
  return {
    ok: true,
    doc: {
      schema: 1,
      repo: textOf(value.repo),
      number: Number.isInteger(value.number) ? value.number : null,
      head_sha: textOf(value.head_sha),
      model: textOf(value.model),
      generated_at: textOf(value.generated_at),
      tldr,
      before,
      after,
    },
  };
}

export function explainViewState({ doc = null, headSha = '' } = {}) {
  if (!doc) return { kind: 'empty', doc: null, staleNote: null };
  const current = textOf(headSha);
  const covered = textOf(doc.head_sha);
  if (current && covered && current !== covered) {
    return {
      kind: 'stale',
      doc,
      staleNote: `Head moved since this explanation (${shortSha(covered)} → ${shortSha(current)}) — regenerate`,
    };
  }
  return { kind: 'fresh', doc, staleNote: null };
}

export function explainButtonState({
  features = [], repoDir = null, running = false, hasDoc = false,
} = {}) {
  const label = hasDoc ? 'Regenerate' : 'Generate';
  if (!(features ?? []).includes(PR_EXPLAIN_FEATURE)) {
    return { enabled: false, label, reason: OUTDATED_MESSAGE };
  }
  if (!repoDir) {
    return { enabled: false, label, reason: 'No checkout for this repo' };
  }
  if (running) {
    return { enabled: false, label, reason: null };
  }
  return { enabled: true, label, reason: null };
}

export function renderExplainMarkdown(doc) {
  if (!doc) return '';
  const before = (doc.before ?? []).map((b) => `- ${b}`).join('\n');
  const after = (doc.after ?? []).map((a) => `- ${a}`).join('\n');
  return `${doc.tldr}\n\n**Before**\n\n${before}\n\n**After**\n\n${after}`;
}

export function explainErrorMessage(error) {
  const kind = error?.kind;
  const msg = textOf(error?.message);
  const last = textOf(error?.lastLine).trim();
  if (kind === 'outdated' || /invalid choice: ['"]explain['"]/i.test(`${msg}\n${last}`)) {
    return `${OUTDATED_MESSAGE}.`;
  }
  if (error != null && 'exitCode' in error) {
    const why = error.exitCode == null ? 'ended unexpectedly' : `failed (exit ${error.exitCode})`;
    return last ? `Explaining PR ${why}: ${last}` : `Explaining PR ${why}.`;
  }
  return msg || 'Could not explain PR.';
}
