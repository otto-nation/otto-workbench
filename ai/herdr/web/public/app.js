// The board page: state, the event stream, and one render() for everything.
import { events, getJson, postJson, q, reviewUrl } from './api.js';
import { h, keepScroll, status, badge } from './dom.js';
import { loadUi, saveUi } from './prefs.js';
import { renderBoard, renderSections } from './board_view.js';
import { renderFilterBar } from './filter_bar.js';
import { renderLoad } from './load_status.js';
import { renderDetail } from './detail_view.js';
import { actionSlots, freshAct } from './actions_view.js';
import { boardModel, isStale, toggleFilter } from '../lib/view.js';
import { loadState, LOAD_DELAY_MS, errorStatus, errorsStatus } from '../../app/mods/_lib/load_state.js';
import { GLYPH } from '../../app/mods/_lib/status.js';
import { viewOf } from '../../app/mods/_lib/compact.js';
import { cardId } from '../../app/mods/_lib/scope.js';
import { patchRows } from '../../app/mods/_lib/diff.js';
import { MONO } from '../../app/mods/_lib/tokens.js';
import { relativeTime, runKey, readingKeyOf, historyRows, toggleHistory } from '../../app/mods/_lib/history.js';
import { STARTS_REVIEW } from '../../app/mods/_lib/actions.js';
import { applyOverlay, overlayAfter, reconcileOverlay } from '../../app/mods/_lib/board_overlay.js';

const $ = (s) => document.querySelector(s);
const MAX_EXPLAIN_POLL_MISSES = 5;
const freshDetail = () => ({ tab: 'review', openKey: null, historyOpen: false, bodies: new Map(), files: null, openFile: null, diff: null, slots: null, act: freshAct(), description: null, descriptionKey: null, explain: null, explainKey: null, explainSeq: 0, explainPoll: null, explainPollMisses: 0 });
const S = { ui: loadUi(), snap: null, sel: null, collapsed: new Set(['landed', 'merged']), refreshing: null, loadSince: null, detail: freshDetail(), overlay: {}, fetching: new Set() };
// Later phases register here: detailSlots (Phase 2/3/4), onBoard, onRun (Phase 2), headExtra, cardItem and
// boardOverride (Phase 4: the Batch page replaces the Mine board).
export const hooks = { detailSlots: null, onBoard: [], headExtra: null, cardItem: null, boardOverride: null };

const paintedPrs = () => applyOverlay(S.snap?.prs, S.overlay);
const selectedPr = () => (S.sel ? paintedPrs().find((p) => cardId(p) === S.sel) ?? null : null);

const STREAM = {
  board: (snap) => {
    S.snap = snap; settleRefresh(snap.refreshing);
    reconcileOverlay(S.overlay, snap.prs);
    const busy = loadState(snap.repoStates).busy;
    if (busy && S.loadSince == null) { S.loadSince = Date.now(); setTimeout(render, LOAD_DELAY_MS); }
    else if (!busy) S.loadSince = null;
    for (const fn of hooks.onBoard) fn(snap, S); render();
  },
  status: (st) => { if (S.snap) Object.assign(S.snap, st); settleRefresh(st.refreshing); render(); },
};

function setUi(ui) {
  const moved = ui.tab !== S.ui.tab;
  S.ui = ui; saveUi(ui);
  // The server reads owed only while a page shows Mine: tell it by resubscribing with the new tab.
  if (moved && S.es) { S.es.close(); S.es = events(STREAM, { view: ui.tab }); }
  render();
}
export const ui = () => S.ui;

function applyTheme() {
  const dark = S.ui.theme === 'dark' || (S.ui.theme === 'auto' && matchMedia('(prefers-color-scheme: dark)').matches);
  if (S.ui.theme === 'auto') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = S.ui.theme;
  const canvas = getComputedStyle(document.documentElement).getPropertyValue('--canvas').trim();
  document.querySelector('meta[name="theme-color"]').content = canvas;
  const label = `Theme: ${S.ui.theme}${S.ui.theme === 'auto' ? (dark ? ' (dark)' : ' (light)') : ''}`;
  $('#themeBtn').title = label;
  $('#themeBtn').setAttribute('aria-label', label);
}

export function openPr(pr, tab = null) {
  S.pendingTab = tab;
  location.hash = `#/pr/${pr.repoSlug}/${pr.number}`;
}

function routeFromHash() {
  const m = /^#\/pr\/([^/]+\/[^/]+)\/(\d+)$/.exec(location.hash);
  const next = m ? `pr-${m[1]}#${m[2]}` : null;
  if (next !== S.sel) {
    clearTimeout(S.detail.explainPoll);
    S.sel = next;
    S.detail = freshDetail();
  }
  if (S.pendingTab) { S.detail.tab = S.pendingTab; S.pendingTab = null; }
  render();
}

async function loadDescription(pr, { force = false } = {}) {
  const key = cardId(pr);
  if (!force && S.detail.descriptionKey === key && S.detail.description?.ok !== false) return;
  S.detail.descriptionKey = key;
  S.detail.description = { loading: true };
  if (force) render();
  try {
    const params = force ? { repo: pr.repoSlug, number: pr.number, refresh: '1' } : { repo: pr.repoSlug, number: pr.number };
    const res = await getJson(`/api/description?${q(params)}`);
    if (S.detail.descriptionKey === key) S.detail.description = res;
  } catch (err) {
    if (S.detail.descriptionKey === key) S.detail.description = { ok: false, error: { message: err.message } };
  }
  render();
}

function scheduleExplainPoll(pr) {
  clearTimeout(S.detail.explainPoll);
  S.detail.explainPoll = setTimeout(() => {
    const cur = selectedPr();
    if (cur && cardId(cur) === cardId(pr) && S.detail.explain?.running) loadExplain(cur, { quiet: true });
  }, 3000);
}

async function loadExplain(pr, { quiet = false } = {}) {
  const key = cardId(pr);
  // Skip an in-flight or finished GET for this PR (quiet polls still refresh). Mutate loading
  // synchronously when called from render(); do not re-enter render() before the await.
  if (!quiet && S.detail.explainKey === key && S.detail.explain) return;
  const seq = ++S.detail.explainSeq;
  S.detail.explainKey = key;
  if (!quiet) S.detail.explain = { ...(S.detail.explain ?? {}), loading: true };
  try {
    const res = await getJson(`/api/explain?${q({ repo: pr.repoSlug, number: pr.number })}`);
    if (seq !== S.detail.explainSeq || S.detail.explainKey !== key) return;
    S.detail.explainPollMisses = 0;
    S.detail.explain = { loading: false, doc: res.doc ?? null, running: Boolean(res.running), error: res.error ?? null };
    if (res.running) scheduleExplainPoll(pr);
  } catch (err) {
    if (seq !== S.detail.explainSeq || S.detail.explainKey !== key) return;
    if (quiet) {
      S.detail.explainPollMisses += 1;
      if (S.detail.explainPollMisses < MAX_EXPLAIN_POLL_MISSES) {
        S.detail.explain = { ...(S.detail.explain ?? {}), loading: false, running: true };
        scheduleExplainPoll(pr);
      } else {
        S.detail.explain = { ...(S.detail.explain ?? {}), loading: false, running: false, error: err.message };
      }
    } else {
      S.detail.explain = { ...(S.detail.explain ?? {}), loading: false, running: false, error: err.message };
    }
  }
  render();
}

async function startExplain(pr) {
  const key = cardId(pr);
  const seq = ++S.detail.explainSeq;
  S.detail.explainKey = key;
  S.detail.explain = { ...(S.detail.explain ?? {}), loading: false, running: true, error: null };
  render();
  try {
    await postJson('/api/explain', { repo: pr.repoSlug, number: pr.number });
    if (seq !== S.detail.explainSeq || S.detail.explainKey !== key) return;
    S.detail.explainPollMisses = 0;
    scheduleExplainPoll(pr);
  } catch (err) {
    if (seq !== S.detail.explainSeq || S.detail.explainKey !== key) return;
    if (err.status === 409 && err.body?.reason === 'Already generating') {
      S.detail.explain = { ...(S.detail.explain ?? {}), running: true, error: null };
      S.detail.explainPollMisses = 0;
      scheduleExplainPoll(pr);
    } else {
      S.detail.explain = { ...(S.detail.explain ?? {}), running: false, error: err.message };
    }
    render();
  }
}

async function loadFiles(pr) {
  const key = `${cardId(pr)}@${pr.headSha}`;
  if (S.detail.filesKey === key) return;
  S.detail.filesKey = key;
  S.detail.files = null;
  try { S.detail.files = await getJson(`/api/files?${q({ repo: pr.repoSlug, number: pr.number })}`); }
  catch (err) { S.detail.files = { ok: false, error: { message: err.message } }; }
  render();
}

async function pickFile(pr, path) {
  S.detail.openFile = path;
  S.detail.diff = null;
  render();
  try {
    const r = await getJson(`/api/patch?${q({ repo: pr.repoSlug, number: pr.number, path })}`);
    S.detail.diff = r.ok === false ? { error: r.error?.message ?? 'Could not load the diff' }
      : r.patch == null ? { rows: null } : patchRows(r.patch, MONO.charPx);
  } catch (err) { S.detail.diff = { error: err.message }; }
  if (S.detail.openFile === path) render();
}

async function loadRunBody(pr, key) {
  const cached = S.detail.bodies.get(key);
  if (S.fetching.has(key)) return;
  if (cached === null) return;
  if (S.detail.bodies.has(key) && cached?.ok !== false) return;
  const wasFail = cached?.ok === false;
  if (!wasFail) S.detail.bodies.set(key, null);
  S.fetching.add(key);
  const run = (pr.reviewRuns ?? []).map((r) => r.run).find((r) => r && runKey(r) === key);
  try {
    // A key no run on the card holds asks for nothing: a blank (machine, stamp) would name the live run here.
    if (!run) throw new Error('that run is no longer on this PR');
    S.detail.bodies.set(key, await getJson(reviewUrl(pr, run)));
  } catch (err) { S.detail.bodies.set(key, { ok: false, error: { message: err.message } }); }
  S.fetching.delete(key);
  if (wasFail && S.detail.bodies.get(key)?.ok === false) return;
  render();
}

function selectRun(pr, key) {
  if (S.detail.openKey === key) return;
  S.detail.openKey = key;
  render();
  loadRunBody(pr, key);
}

// DESIGN.md toast: popover treatment, glyph plus text, no timer. It stays until the next message
// replaces it or the reader closes it; a failure is announced (role="alert").
export function toast(msg, kind = 'none') {
  const t = $('#toast');
  t.setAttribute('role', kind === 'fail' ? 'alert' : 'status');
  t.replaceChildren(status(kind, msg, { role: 'body' }),
    h('button', { class: 'icon-btn', title: 'Dismiss', 'aria-label': 'Dismiss', onclick: () => { t.hidden = true; } }, GLYPH.fail));
  t.hidden = false;
}

function setAct(patch) {
  S.detail.act = { ...S.detail.act, ...patch };
  render();
}

// The server runs the rule again and refuses what is not offered; its reason is what the reader sees.
async function runAction(pr, action, confirmed = false) {
  setAct({ busy: true, confirm: null });
  try {
    await postJson('/api/action', { repo: pr.repoSlug, number: pr.number, id: action.id, confirmed, focus: S.detail.act.focus });
    if (STARTS_REVIEW.has(action.id)) {
      overlayAfter({ overlay: S.overlay, action: 'start', pr });
    }
    toast(`${action.label} started`, 'pass');
  } catch (err) {
    if (STARTS_REVIEW.has(action.id)) {
      overlayAfter({ overlay: S.overlay, action: 'fail', pr });
    }
    toast(err.message, 'fail');
  }
  setAct({ busy: false });
}

hooks.detailSlots = (pr, st) => actionSlots(pr, st.detail.act, {
  onRun: (a) => (a.confirm ? setAct({ confirm: a }) : runAction(pr, a)),
  onConfirm: (a) => runAction(pr, a, true),
  onCancel: () => setAct({ confirm: null }),
  onFocus: (text) => { S.detail.act.focus = text; },
});

// A click holds `S.refreshing` until a snapshot says the manual pull is over. `snapshot.refreshing`
// is true only for a manual pull (server/board.js), from the click's arrival to its end, so a false one
// means "over" only when it was produced after the server took the click: either an earlier snapshot
// showed it running, or the POST has been answered (`acked`). Anything else is a background pull's
// snapshot sent before the click landed, and clearing on it would stop the spinner at once.
function settleRefresh(running) {
  const r = S.refreshing;
  if (!r) return;
  if (running) r.running = true;
  else if (r.running || r.acked) S.refreshing = null;
}

function refreshNow() {
  if (S.refreshing) return;
  const mine = { running: false, acked: false };
  S.refreshing = mine;
  const asked = postJson('/api/refresh', { filters: S.ui.filters })
    .then(() => { mine.acked = true; })
    .catch((err) => { if (S.refreshing === mine) S.refreshing = null; toast(err.message, 'fail'); render(); });
  render();
  return asked;
}

function renderErrors(errors, now) {
  // The header names the first failure as the mod's does; the strip lists up to three with Retry.
  const head = errorsStatus(errors, now);
  $('#headStatus').replaceChildren(...(head ? [badge(head), h('span', { class: 'why trunc' }, errors[0].message)] : []));
  $('#errors').replaceChildren(...errors.slice(0, 3).map((e) => h('div', { class: 'row' },
    badge(errorStatus(e, now)), h('span', { class: 'trunc' }, `${e.folder ? `${e.folder} on ` : ''}${e.where}: ${e.message}`))),
    ...(errors.length && !(S.snap?.prs ?? []).length ? [h('button', { class: 'btn', onclick: refreshNow }, 'Retry')] : []));
}

// An open page keeps the scripts it loaded, so after a deploy it runs the old UI against the new server
// until it is reloaded. The server's version arrives with every snapshot, and the page's own is on <body>.
// The reader decides when to reload: it drops an open review's scroll position and any typed focus text.
function renderUpdate() {
  const stale = isStale(document.body.dataset.version, S.snap?.version);
  $('#updateStrip').replaceChildren(...(stale ? [h('div', { class: 'row' },
    status('warn', 'A newer version of the board is available'),
    h('button', { class: 'btn', onclick: () => location.reload() }, 'Reload'))] : []));
}

// The Refresh button spins for this page's own click, or for a manual pull any page started.
function renderRefresh() {
  const refreshing = Boolean(S.refreshing) || Boolean(S.snap?.refreshing);
  $('#refresh').classList.toggle('spinning', refreshing);
  $('#refresh').disabled = refreshing;
  $('#refresh').title = refreshing ? 'Refreshing…' : 'Refresh';
}

export function render() {
  const now = Date.now();
  renderUpdate();
  renderRefresh();
  const model = boardModel(S.snap ? { ...S.snap, prs: paintedPrs() } : S.snap, S.ui);
  for (const b of document.querySelectorAll('#tabSeg button')) {
    b.classList.toggle('on', b.dataset.tab === S.ui.tab);
    b.setAttribute('aria-selected', b.dataset.tab === S.ui.tab ? 'true' : 'false');
  }
  renderFilterBar($('#filters'), model.bar, { onAction: (a) => setUi(toggleFilter(S.ui, a)) });
  renderErrors(S.snap?.errors ?? [], now);
  renderLoad({ head: $('#headStatus'), strip: $('#loadStrip'), bar: $('#loadProgress') },
    loadState(S.snap?.repoStates, { since: S.loadSince, now }));
  $('#headExtra').replaceChildren(...(hooks.headExtra ? [hooks.headExtra(S)].flat().filter(Boolean) : []));
  $('#updated').textContent = S.snap?.updatedAt ? `updated ${relativeTime(new Date(S.snap.updatedAt).toISOString(), now)}` : '';
  const compact = viewOf(window.innerWidth) === 'compact';
  keepScroll(document.body, () => {
    // Phase 4's Batch page replaces the Mine board in whichever container this width shows.
    const override = hooks.boardOverride?.(S, model);
    const loading = S.snap == null || Boolean(S.snap.loading && !S.snap.repos);
    if (override) {
      (compact ? $('#msections') : $('#board')).replaceChildren(override);
    } else if (compact) {
      renderSections($('#msections'), model, { loading, collapsed: S.collapsed, selectedId: S.sel, onOpen: (pr) => openPr(pr), itemOf: hooks.cardItem,
        onToggleSection: (key) => { S.collapsed.has(key) ? S.collapsed.delete(key) : S.collapsed.add(key); render(); } });
    } else {
      renderBoard($('#board'), model, { loading, selectedId: S.sel, onOpen: (pr) => openPr(pr), itemOf: hooks.cardItem });
    }
    const pr = selectedPr();
    if (pr) {
      const rows = historyRows((pr.reviewRuns ?? []).map((r) => r.run), now);
      const next = readingKeyOf(rows, S.detail.openKey);
      if (next !== S.detail.openKey) S.detail.openKey = next;
      if (next != null) loadRunBody(pr, next);
    }
    if (pr && S.detail.tab === 'files') loadFiles(pr);
    if (pr && S.detail.tab === 'description') loadDescription(pr);
    if (pr && S.detail.tab === 'explain') loadExplain(pr);
    S.detail.slots = pr && hooks.detailSlots ? hooks.detailSlots(pr, S) : null;
    renderDetail($('#detail'), pr, { ...S.detail, now, name: S.snap?.name }, {
      onClose: () => { location.hash = ''; },
      onTab: (tab) => {
        S.detail.tab = tab; S.detail.openFile = null; S.detail.diff = null;
        if (tab === 'explain' && !S.detail.explain?.running) {
          S.detail.explainKey = null;
        }
        render();
      },
      onToggleHistory: () => {
        const next = toggleHistory(S.detail.tab, S.detail.historyOpen);
        S.detail.tab = next.tab;
        S.detail.historyOpen = next.historyOpen;
        render();
      },
      onToggleRun: (key) => selectRun(pr, key),
      onPick: (path) => pickFile(pr, path),
      onBack: () => { S.detail.openFile = null; S.detail.diff = null; render(); },
      onCloseReading: () => { S.detail.openKey = null; render(); },
      onRefreshDescription: () => loadDescription(pr, { force: true }),
      onGenerateExplain: () => startExplain(pr),
      itemOf: hooks.cardItem,
    });
  });
}

function boot() {
  $('#tabSeg').addEventListener('click', (e) => { const t = e.target.closest('[data-tab]'); if (t) setUi({ ...S.ui, tab: t.dataset.tab }); });
  $('#refresh').addEventListener('click', refreshNow);
  $('#themeBtn').addEventListener('click', () => { setUi({ ...S.ui, theme: { auto: 'light', light: 'dark', dark: 'auto' }[S.ui.theme] }); applyTheme(); });
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', applyTheme);
  window.addEventListener('hashchange', routeFromHash);
  window.addEventListener('resize', () => render());
  setInterval(render, 30000);
  applyTheme();
  S.es = events(STREAM, { view: S.ui.tab });
  routeFromHash();
}

boot();
