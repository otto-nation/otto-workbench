/**
 * The web board's data: the checkouts the agent's herdr-core terminals sit in (discovered with
 * `hc ls --json`), pulled through _lib/board_store.js — the same store the herdr-app mod pulls through
 * (`pr board` phases, owed when due, one pull per (machine, repo)) — and merged with boardState(…, 'all').
 * Each repo is published as it loads; changeFeed in sse.js broadcasts a snapshot when the board
 * changed, or a small status event when only the clock moved. One pull at a time; refreshes asked for
 * meanwhile collapse into one more (full wins over listing; a fresh ask sticks to the next full pull).
 * The snapshot's `refreshing` is true only for a manual (fresh) pull, running or queued.
 */
import { NO_WANT, createBoardStore, ctxKey } from '../../app/mods/_lib/board_store.js';
import { refreshTargets } from '../../app/mods/_lib/filters.js';
import { readJson } from '../../app/mods/_lib/board_data.js';
import { lsAllArgv, terminalTargets } from '../lib/targets.js';
import { toSnapshot } from '../lib/snapshot.js';
import { createLoadGate } from '../../app/mods/_lib/load_backoff.js';
import os from 'node:os';

const osLoad = () => ({ load: os.loadavg()[0], cores: os.cpus().length });

export { ctxKey };

// `want()` is what the connected pages show that needs on-demand data (main.js: owed while any page
// is on Mine); the store asks it when owed would start and again when the answer lands.
export function createBoard({ exec, name, version, now = Date.now, onChange = () => {}, want = () => NO_WANT }) {
  const store = createBoardStore({ exec, now });
  let targets = [];
  let discoveryError = null;
  let terminals = [];
  let view = null;
  let pulledAt = null;
  let inflight = null;
  // null: nothing queued; true: a listing-only pull; false: a full pull.
  let queued = null;
  let queuedFresh = false;
  // The Repo filter of the manual refresh waiting behind the running pull.
  let queuedFilters = null;
  // Whether the running pull is a manual one (a Refresh click): `refreshing` is that, not `inflight`,
  // so a background poll never spins the page's button.
  let inflightFresh = false;
  // Last reviews root per machine: the store only has one after a commit, so a first pull that
  // fails before publish would otherwise leave GET /api/review with nowhere to read.
  const reviewsRootByOn = new Map();

  async function discover() {
    try {
      const ran = await exec('hc', lsAllArgv(), {});
      if (ran.code !== 0) { discoveryError = (ran.stderr || `hc ls exit ${ran.code}`).trim(); return; }
      const parsed = readJson(ran.stdout);
      if (!parsed.ok) { discoveryError = 'hc ls printed no JSON'; return; }
      targets = terminalTargets(parsed.value);
      discoveryError = null;
    } catch (err) {
      // Keep the last targets: a core restart must not empty the board.
      discoveryError = String(err?.message ?? err);
    }
  }

  const merged = () => store.view(store.active(targets), 'all');

  async function pull(listingOnly, fresh, filters) {
    await discover();
    // A manual refresh reads only the repos the page's Repo filter leaves showing.
    const active = store.active(targets);
    const reading = fresh ? refreshTargets(active, filters, (c) => store.stateOf(c).repo?.slug) : active;
    const done = await store.pull({ targets: reading, listingOnly, fresh, want, keep: () => targets }, {
      onChange: () => { view = merged(); onChange(snapshot()); },
      onCommit: (state, ctx) => {
        if (state.reviewsRoot) reviewsRootByOn.set(ctx.on ?? '', state.reviewsRoot);
      },
    });
    if (done.terminals) terminals = done.terminals;
    view = merged();
    pulledAt = now();
  }

  function snapshot() {
    return toSnapshot(view, { name, version, updatedAt: pulledAt, refreshing: inflightFresh || (queued !== null && queuedFresh), discoveryError });
  }

  function refresh({ listingOnly = false, fresh = false, filters = null } = {}) {
    if (inflight) {
      queued = queued === null ? listingOnly : queued && listingOnly;
      queuedFresh = queuedFresh || fresh;
      if (fresh) queuedFilters = filters;
      return inflight;
    }
    // A manual refresh asks for every row, not for what the stamps say changed: on a full pull only,
    // as the mod's Refresh; a fresh ask queued behind a listing-only pull waits for the next full one.
    const runFresh = fresh && !listingOnly;
    if (fresh && listingOnly) { queuedFresh = true; queuedFilters = filters; }
    // A manual pull is refreshing from the click until it is done, including while it waits queued
    // behind a background pull; the flag is set with `inflight` so the first onChange already reads it.
    inflightFresh = runFresh;
    inflight = Promise.resolve().then(async () => {
      try {
        onChange(snapshot());
        await pull(listingOnly, runFresh, filters);
      } finally {
        inflight = null;
        inflightFresh = false;
        // A manual ask queued behind this pull keeps `refreshing` on through this snapshot
        // (queuedFresh), so the page's button does not flicker between the two pulls.
        onChange(snapshot());
        if (queued !== null) {
          const next = { listingOnly: queued, fresh: queuedFresh, filters: queuedFilters };
          queued = null;
          queuedFresh = false;
          queuedFilters = null;
          refresh(next);
        }
      }
    });
    return inflight;
  }

  return {
    refresh,
    snapshot,
    findPr: (repo, number) => view?.prs.find((p) => p.repoSlug === repo && p.number === number) ?? null,
    reviewsRootFor: (on) => store.reviewsRoot(on) ?? reviewsRootByOn.get(on ?? '') ?? null,
    prTerminals: () => terminals,
    pulledAt: () => pulledAt,
  };
}

/**
 * Polls only while a page is connected (hub.count() > 0): full every fullMs, listing-only every
 * listingMs — the mod's 180 s / 15 s. wake() is called when a page connects: a never-pulled or
 * fullMs-old board pulls fully, a listingMs-old one pulls the listing; a page entering Mine
 * (`owedWanted`) gets a listing pull now, which reads owed when due — the mod's comments-only refresh.
 */
export function createPoller({ board, hub, fullMs, listingMs, now = Date.now, every = setInterval, stopEvery = clearInterval, gates = [createLoadGate({ read: osLoad }), createLoadGate({ read: osLoad })] }) {
  const [fullGate, listingGate] = gates;
  const timers = [];
  return {
    start() {
      timers.push(every(() => { if (hub.count() > 0 && fullGate.pass()) board.refresh(); }, fullMs));
      timers.push(every(() => { if (hub.count() > 0 && listingGate.pass()) board.refresh({ listingOnly: true }); }, listingMs));
    },
    stop() { for (const t of timers.splice(0)) stopEvery(t); },
    wake(owedWanted = false) {
      const at = board.pulledAt();
      if (at == null || now() - at >= fullMs) board.refresh();
      else if (owedWanted || now() - at >= listingMs) board.refresh({ listingOnly: true });
    },
  };
}
