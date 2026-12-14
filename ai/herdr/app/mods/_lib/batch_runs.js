/**
 * The `pr batch` runs on every machine a board reads: the run list, each wanted run's document, which
 * run owns a PR, the run a view pinned, and cancelling one. The herdr-app mod and the web board share
 * this; a view keeps its timers, its folder watch, its panels and its drawing, and asks the store
 * for the rest.
 *
 * `cx` below is the view's scheduler: `{spawn(fn(cx)), notify()}`, the host context in the mod.
 */

import { invoke, readJson } from './board_data.js';
import {
  listArgv, statusArgv, parseRunList, parseRunDoc,
} from './batch.js';
import { cancelArgv, runProgress } from './batch_launch.js';

function k(on) {
  return String(on ?? '');
}

function itemIn(doc, want) {
  return doc?.items?.find((i) => String(i.key ?? '').toLowerCase() === want) ?? null;
}

function newest(a, b) {
  return String(b ?? '').localeCompare(String(a ?? ''));
}

/** Run `pr` with `argv` on `ctx`, parse its JSON with `parse`: the parse result, or the failure. */
export async function prParse(exec, ctx, argv, parse) {
  const ran = await invoke(exec, ctx, 'pr', argv);
  if (!ran.ok) return ran;
  const body = readJson(ran.stdout);
  return body.ok ? parse(body.value) : body;
}

/**
 * `machinesOf()` lists the targets `{on, cwd}` to read; `onPulled(cx, machine)` runs after a pull
 * lands its runs and documents (a view starts its watches and dependent loads there).
 *
 * `shared` (_lib/runs_shared.js) lets several views keep one machine map: each view's store joins
 * it, a pull reads every joined view's targets and pins, and `onPulled` runs for every joined view
 * with that view's own `acx` rather than the puller's.
 */
export function createRunStore({ exec, machinesOf, onPulled = () => {}, shared = null, acx = null }) {
  const machines = shared?.machines ?? new Map();
  const store = {
    machines,
    // The run a view pinned: {on, id}, or null.
    pinned: null,

    targets() {
      const wanted = new Map();
      for (const t of machinesOf() ?? []) {
        const key = k(t?.on);
        if (!wanted.has(key)) wanted.set(key, { on: t.on ?? null, cwd: t.cwd });
      }
      return wanted;
    },

    // Forgets a machine that left the targets, and a pin on one. Returns the targets still wanted.
    // A shared map keeps a machine any joined view still reads.
    prune() {
      const wanted = store.targets();
      const kept = shared ? shared.targets() : wanted;
      for (const key of [...machines.keys()]) {
        if (!kept.has(key)) machines.delete(key);
      }
      if (store.pinned && !wanted.has(k(store.pinned.on))) store.pinned = null;
      return wanted;
    },

    // Pull one machine now, or once more when it finishes if one is already in flight.
    refreshOne(cx, key, ctx) {
      let m = machines.get(key);
      if (!m) {
        machines.set(key, m = {
          ctx, runs: [], docs: new Map(), error: null, inflight: false, again: false, loaded: false,
        });
      }
      if (m.inflight) { m.again = true; return; }
      m.inflight = true;
      cx.spawn(async (cx) => {
        try { await store.pullOne(cx, key, m); }
        finally {
          m.inflight = false;
          m.loaded = true;
          m.pulledAt = Date.now();
          if (machines.get(key) !== m) return;
          cx.notify();
          shared?.changed();
          if (m.again) { m.again = false; store.refreshOne(cx, key, m.ctx); }
        }
      });
    },

    // The runs worth a document: every active one, one per repo, and the pinned one.
    wantedIds(m) {
      const ids = new Set();
      const seen = new Set();
      for (const r of m.runs) {
        if (r.active) ids.add(r.id);
        for (const slug of r.repos ?? []) {
          if (seen.has(slug)) continue;
          seen.add(slug);
          ids.add(r.id);
        }
      }
      for (const pin of shared ? shared.pins() : [store.pinned]) {
        if (pin && k(pin.on) === k(m.ctx.on)) ids.add(pin.id);
      }
      return ids;
    },

    async pullOne(cx, key, m) {
      const parsed = await prParse(exec, m.ctx, listArgv(), parseRunList);
      if (machines.get(key) !== m) return;
      if (!parsed.ok) { m.error = { message: parsed.error.message }; return; }
      m.runs = parsed.runs.map((r) => ({ ...r, on: m.ctx.on }));
      const next = new Map();
      let err = null;
      await Promise.all([...store.wantedIds(m)].map(async (id) => {
        // Stages cost a trail read, so only an active run asks. An older `pr` rejects the
        // flag; that read is retried plain, so the run still shows without stages.
        const active = m.runs.some((r) => r.id === id && r.active);
        let doc = await prParse(exec, m.ctx, statusArgv(id, { stages: active }), parseRunDoc);
        if (!doc.ok && active) doc = await prParse(exec, m.ctx, statusArgv(id), parseRunDoc);
        if (doc.ok) { next.set(id, doc); return; }
        err = { message: doc.error.message };
        if (m.docs.has(id)) next.set(id, m.docs.get(id));
      }));
      if (machines.get(key) !== m) return;
      m.docs = next;
      m.error = err;
      if (shared) shared.pulled(m);
      else onPulled(cx, m);
    },

    // The context a call for machine `on` runs in: the pulled machine's, else a bare one.
    ctxOf(on) {
      return machines.get(k(on))?.ctx ?? { on, cwd: null };
    },

    docFor(slug, number) {
      const want = `${slug}#${number}`.toLowerCase();
      const hits = [];
      for (const m of machines.values()) {
        for (const [id, doc] of m.docs) {
          const item = itemIn(doc, want);
          if (!item) continue;
          const run = m.runs.find((r) => r.id === id) ?? {
            id, on: m.ctx.on, active: Boolean(doc.run?.active), startedAt: doc.run?.startedAt ?? null,
          };
          hits.push({ on: m.ctx.on, run, doc, item });
        }
      }
      if (!hits.length) return null;
      const pin = store.pinned;
      if (pin) {
        const hit = hits.find((h) => k(h.on) === k(pin.on) && h.run.id === pin.id);
        if (hit) return hit;
      }
      const active = hits.filter((h) => h.run.active);
      const pool = active.length ? active : hits;
      pool.sort((a, b) => newest(a.run.startedAt, b.run.startedAt));
      return pool[0];
    },

    itemFor(slug, number) { return store.docFor(slug, number)?.item ?? null; },

    ownerOf(key) {
      if (!key) return null;
      const i = String(key).lastIndexOf('#');
      return i < 1 ? null : store.docFor(key.slice(0, i), key.slice(i + 1));
    },

    allRuns() {
      const out = [];
      for (const m of machines.values()) out.push(...m.runs);
      out.sort((a, b) => newest(a.startedAt, b.startedAt));
      return out;
    },

    activeRuns() {
      const out = [];
      for (const m of machines.values()) {
        for (const run of m.runs) {
          if (!run.active) continue;
          const doc = m.docs.get(run.id) ?? null;
          out.push({ on: run.on, run, doc, progress: runProgress(doc) });
        }
      }
      out.sort((a, b) => newest(a.run.startedAt, b.run.startedAt));
      return out;
    },

    docOf(on, id) {
      return machines.get(k(on))?.docs.get(id) ?? null;
    },

    // True when `next` ({on, id} or null) is already the pin.
    isPinned(next) {
      const pin = store.pinned;
      return next == null ? pin == null : Boolean(pin) && k(pin.on) === k(next.on) && pin.id === next.id;
    },

    // What picking `run` pins: the run, or null when it is the pinned one (a run row toggles).
    pickPin(run) {
      const pin = store.pinned;
      if (run == null || (pin && k(pin.on) === k(run.on) && pin.id === run.id)) return null;
      return { on: run.on, id: run.id };
    },

    // The run the bar shows: the pinned one, else the newest. `{run, doc, runs}`.
    barRun() {
      const runs = store.allRuns();
      const pin = store.pinned;
      const run = (pin && runs.find((r) => k(r.on) === k(pin.on) && r.id === pin.id)) || runs[0] || null;
      const m = run ? machines.get(k(run.on)) : null;
      return { runs, run, doc: (run && m && m.docs.get(run.id)) || null };
    },

    // The first machine error among the targets, else null.
    firstError() {
      for (const t of machinesOf() ?? []) {
        const e = machines.get(k(t.on))?.error;
        if (e) return e;
      }
      return null;
    },

    anyLoaded() {
      return [...machines.values()].some((x) => x.loaded);
    },

    // `pr batch cancel` for a run on machine `on` (`kill` also kills its processes).
    async cancel(on, runId, { kill } = {}) {
      const ran = await invoke(exec, store.ctxOf(on), 'pr', cancelArgv(runId, { kill }));
      return { ok: ran.ok, message: ran.ok ? (ran.stdout ?? '') : ran.error.message };
    },
  };
  shared?.join({
    machinesOf,
    pinned: () => store.pinned,
    onPulled: (m) => onPulled(acx, m),
  });
  return store;
}
