/** On-demand PR author description, LRU-cached per (on, repo, number), with explicit refresh. */
import { loadDescription } from '../../app/mods/_lib/board_data.js';

export const DESCRIPTION_CACHE_MAX = 20;

export function createDescription({ exec, max = DESCRIPTION_CACHE_MAX }) {
  const byKey = new Map();
  const inflight = new Set();
  const keyOf = (pr) => `${pr.on ?? ''}\u0000${pr.repoSlug}#${pr.number}`;
  const ctxOf = (pr) => ({ cwd: pr.cwd ?? null, on: pr.on ?? null });
  const touch = (key, value) => { byKey.delete(key); byKey.set(key, value); };

  async function description(pr, { force = false } = {}) {
    const key = keyOf(pr);
    if (!force && byKey.has(key)) {
      const hit = byKey.get(key);
      touch(key, hit);
      return hit;
    }
    const pending = loadDescription(exec, ctxOf(pr), pr.repoSlug, pr.number);
    inflight.add(key);
    touch(key, pending);
    while (byKey.size > max) {
      let evicted = false;
      for (const oldest of byKey.keys()) {
        if (inflight.has(oldest)) continue;
        byKey.delete(oldest);
        evicted = true;
        break;
      }
      if (!evicted) break;
    }
    try {
      const result = await pending;
      if (!result.ok && byKey.get(key) === pending) byKey.delete(key);
      return result;
    } finally {
      inflight.delete(key);
    }
  }

  return { description };
}
