/**
 * GET /api/explain and POST /api/explain: reads the deterministic cache file under reviews_root
 * through readReview/readTextFile, reports whether an explain terminal is live, and launches
 * `pr explain --json --out FILE` via `hc run --bg` behind explainButtonState.
 */
import { readReview } from '../../app/mods/_lib/board_data.js';
import { explainTerminalFor, getArgv, lsArgv, terminalsOf } from '../../app/mods/_lib/busy.js';
import { hcRunArgv, parseRunReply } from '../../app/mods/_lib/launch.js';
import {
  explainArgv, explainButtonState, explainCachePath, explainErrorMessage,
  lastOutputLine, parseExplainResult,
} from '../../app/mods/_lib/pr_explain.js';

const keyOf = (pr) => `${pr.on ?? ''}\u0000${pr.repoSlug}#${pr.number}`;

const timer = {
  after(ms, fn) {
    const t = setTimeout(fn, ms);
    return { cancel: () => clearTimeout(t) };
  },
};

export function createExplain({ board, exec, readTextFile, maxUnreadable = 5 }) {
  const starting = new Set();
  const active = new Map();
  const lastError = new Map();

  async function readExitLine(id) {
    try {
      const tail = await exec('hc', ['read', id, '--lines', '5'], {});
      if (tail.code === 0) return lastOutputLine(tail.stdout);
    } catch { /* exit code alone reports the failure */ }
    return '';
  }

  async function checkActive(pr) {
    const key = keyOf(pr);
    const rec = active.get(key);
    if (rec) {
      const id = rec.id;
      let justSettledOk = false;
      let entry = null;
      try {
        const ran = await exec('hc', getArgv(id), {});
        if (ran.code === 0) {
          try { entry = terminalsOf([JSON.parse(ran.stdout)])[0]; } catch { entry = null; }
        }
      } catch {
        entry = null;
      }
      if (entry == null) {
        rec.unreadable += 1;
        if (rec.unreadable < maxUnreadable) return { terminal: id, justSettledOk: false };
        active.delete(key);
        lastError.set(key, explainErrorMessage({
          exitCode: null,
          lastLine: await readExitLine(id),
        }));
        return { terminal: null, justSettledOk: false };
      }
      rec.unreadable = 0;
      if (entry.state === 'live') return { terminal: id, justSettledOk: false };
      active.delete(key);
      if (entry.exitCode !== 0) {
        lastError.set(key, explainErrorMessage({
          exitCode: entry.exitCode ?? null,
          lastLine: await readExitLine(id),
        }));
      } else {
        lastError.delete(key);
        justSettledOk = true;
      }
      return { terminal: null, justSettledOk };
    }
    try {
      const ran = await exec('hc', lsArgv(), {});
      if (ran.code !== 0) return { terminal: null, justSettledOk: false };
      let list;
      try { list = terminalsOf(JSON.parse(ran.stdout || '[]')); } catch {
        return { terminal: null, justSettledOk: false };
      }
      const detailed = [];
      for (const t of list) {
        const g = await exec('hc', getArgv(t.id), {});
        if (g.code !== 0) continue;
        try {
          const one = terminalsOf([JSON.parse(g.stdout)])[0];
          if (one) detailed.push(one);
        } catch { /* skip a malformed hc get payload */ }
      }
      const found = explainTerminalFor(detailed, pr.repoSlug, pr.number, pr.on ?? null);
      if (found) active.set(key, { id: found, unreadable: 0 });
      return { terminal: found ?? null, justSettledOk: false };
    } catch {
      return { terminal: null, justSettledOk: false };
    }
  }

  async function read(pr) {
    const key = keyOf(pr);
    const { terminal: runningTerminal, justSettledOk } = await checkActive(pr);
    const running = Boolean(runningTerminal) || starting.has(key);
    const root = board.reviewsRootFor(pr.on ?? null);
    const path = explainCachePath(root, pr.repoSlug, pr.number);
    let doc = null;
    let error = lastError.get(key) ?? null;
    if (path) {
      const res = await readReview(readTextFile, path, pr.on ?? null, null, { timer });
      if (!res.ok) {
        error = error ?? explainErrorMessage(res.error);
      } else if (res.text != null) {
        const parsed = parseExplainResult(res.text);
        if (parsed.ok) doc = parsed.doc;
        else error = error ?? explainErrorMessage(parsed.error);
      } else if (justSettledOk) {
        error = error ?? 'Explaining PR produced no result.';
      }
    }
    if (running) {
      lastError.delete(key);
      error = null;
    }
    return {
      ok: true,
      doc,
      running,
      terminal: runningTerminal,
      error,
    };
  }

  async function start(pr) {
    const key = keyOf(pr);
    if (starting.has(key)) {
      return { status: 409, body: { error: 'refused', reason: 'Already generating' } };
    }
    try {
      starting.add(key);
      lastError.delete(key);
      const { terminal } = await checkActive(pr);
      const running = Boolean(terminal);
      const btn = explainButtonState({
        features: pr.features ?? [], repoDir: pr.cwd ?? null, running, hasDoc: false,
      });
      if (!btn.enabled) {
        return { status: 409, body: { error: 'refused', reason: btn.reason ?? 'Already generating' } };
      }
      const out = explainCachePath(board.reviewsRootFor(pr.on ?? null), pr.repoSlug, pr.number);
      if (!out) {
        return { status: 409, body: { error: 'refused', reason: 'Reviews folder is not known yet' } };
      }
      const argv = hcRunArgv({
        repo: pr.repoSlug, number: pr.number, action: 'explain',
        cwd: pr.cwd, on: pr.on ?? null,
        argv: explainArgv(pr.number, pr.cwd, out),
      });
      const res = parseRunReply(await exec('hc', argv, {}));
      if (!res.ok) return { status: 502, body: { error: 'failed', reason: explainErrorMessage(res.error) } };
      active.set(key, { id: res.terminal, unreadable: 0 });
      return { status: 202, body: { ok: true, terminal: res.terminal } };
    } catch (err) {
      return { status: 502, body: { error: 'failed', reason: String(err?.message ?? err) } };
    } finally {
      starting.delete(key);
    }
  }

  return { read, start };
}
