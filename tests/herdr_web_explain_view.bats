#!/usr/bin/env bats
# Structural and render tests for web PR detail Description and Explain tabs.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/web/public/detail_view.js ai/herdr/web/public/app.js ai/herdr/app/mods/_lib/pr_explain.js

setup() {
  load 'test_helper'
  common_setup
  load 'herdr_web_helper'
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
}
teardown() { common_teardown; }

DOM='class N {}
        class E extends N {
          constructor(tag) {
            super();
            this.tag = tag;
            this.tagName = tag;
            this.children = [];
            this.attrs = {};
            this.className = "";
            this.innerHTML = "";
            this.dataset = {};
            this.listeners = [];
            this.disabled = false;
            this.classList = {
              toggle: (name, on) => {
                const parts = this.className.split(/\s+/).filter(Boolean);
                const has = parts.includes(name);
                const next = on === undefined ? !has : Boolean(on);
                this.className = (next ? [...parts.filter((c) => c !== name), name] : parts.filter((c) => c !== name)).join(" ");
              },
              contains: (name) => this.className.split(/\s+/).includes(name),
            };
          }
          setAttribute(k, v) { this.attrs[k] = v; if (k === "disabled") this.disabled = true; }
          addEventListener(type, fn) { this.listeners.push([type, fn]); }
          append(...c) { this.children.push(...c); }
          prepend(...c) { this.children.unshift(...c); }
          replaceChildren(...c) { this.children = [...c]; }
          get textContent() { return this.children.map((c) => c.textContent ?? c.text ?? "").join(""); }
        }
        globalThis.Node = N;
        globalThis.document = { createElement: (t) => new E(t), createTextNode: (s) => ({ text: s, textContent: s }) };
        document.body = { classList: { toggle() {} }, querySelectorAll() { return []; } };
        const el = document.createElement("div");
        el.classList = { toggle() {} };
        const walk = (n, acc = []) => {
          if (n == null) return acc;
          if (Array.isArray(n)) { for (const x of n) walk(x, acc); return acc; }
          acc.push(n);
          for (const c of n.children ?? []) walk(c, acc);
          return acc;
        };
        const cls = (n) => String(n.className || "");
        const texts = () => walk(el).flatMap((n) => (n.text != null ? [n.text] : n.textContent && !n.children?.length ? [n.textContent] : []));
        const htmls = () => walk(el).map((n) => n.innerHTML).filter(Boolean);
        const btn = (label) => walk(el).find((n) => n.tagName === "button" && (n.children ?? []).some((c) => c.text === label));
        const click = (label) => {
          const b = btn(label);
          if (!b) throw new Error("missing button " + label);
          for (const [type, fn] of b.listeners) if (type === "click") fn();
        };
        const presentation = {
          ref: "o/n#1", title: "t", author: "a", branch: "b", base_branch: "",
          stats: { additions: "+0", deletions: "-0", files: "0 files" },
          tags: [], badges: [], issues: [], detail_issues: [], row_badges: [],
          ci: null, decision: null, review: null, busy: null,
        };
        const basePr = {
          number: 1, repoSlug: "o/n", title: "t", author: "a", branch: "b", presentation,
          reviewRuns: [], headSha: "abc1234ffff", hasCheckout: true, features: ["pr-explain"],
        };
        const teamPr = { ...basePr, isMine: false };
        const minePr = { ...basePr, number: 2, isMine: true, presentation: { ...presentation, ref: "o/n#2" } };
        const handlers = { onClose() {}, onTab() {}, onToggleHistory() {}, onToggleRun() {}, onPick() {}, onBack() {}, onCloseReading() {}, onRefreshDescription() {}, onGenerateExplain() {} };
        const state = (over) => ({
          tab: "review", openKey: null, historyOpen: false, bodies: new Map(), now: Date.parse("2026-12-14T14:00:00Z"),
          description: null, explain: null, ...over,
        });'

@test "web detail_view renders Description and Explain tabs on Team and Mine PRs" {
  _web "$DOM
        const { renderDetail } = await import(W + '/public/detail_view.js');
        const tabs = [];
        const hdl = { ...handlers, onTab: (t) => tabs.push(t) };
        const labelsOf = () => walk(el).filter((n) => n.tagName === 'button').map((n) => (n.children ?? []).map((c) => c.text).join(''));
        renderDetail(el, teamPr, state({}), hdl);
        const team = { hasDesc: labelsOf().includes('Description'), hasExplain: labelsOf().includes('Explain') };
        click('Description');
        renderDetail(el, teamPr, state({ tab: 'description', historyOpen: true }), hdl);
        const histOnDesc = cls(btn('History')).split(/\s+/).includes('on');
        click('Description');
        renderDetail(el, minePr, state({}), hdl);
        const mine = { hasDesc: labelsOf().includes('Description'), hasExplain: labelsOf().includes('Explain') };
        click('Explain');
        renderDetail(el, minePr, state({ tab: 'explain', historyOpen: true }), hdl);
        const histOnExplain = cls(btn('History')).split(/\s+/).includes('on');
        click('Explain');
        renderDetail(el, teamPr, state({ historyOpen: true, tab: 'review' }), hdl);
        const histOnReview = cls(btn('History')).split(/\s+/).includes('on');
        out({ team, mine, tabs, histOnDesc, histOnExplain, histOnReview });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"team":{"hasDesc":true,"hasExplain":true},"mine":{"hasDesc":true,"hasExplain":true},"tabs":["description","review","explain","review"],"histOnDesc":false,"histOnExplain":false,"histOnReview":true}' ]
}

@test "web Description tab renders loading, empty, markdown, error, and Refresh" {
  _web "$DOM
        const { renderDetail } = await import(W + '/public/detail_view.js');
        const { renderMarkdown } = await import(W + '/lib/markdown.js');
        const clicks = [];
        const hdl = { ...handlers, onRefreshDescription: () => clicks.push('refresh') };
        const shot = (description) => {
          renderDetail(el, teamPr, state({ tab: 'description', description }), hdl);
          const refresh = btn('Refresh');
          return {
            loading: texts().includes('Loading description…'),
            empty: texts().includes('No description provided.'),
            md: htmls().some((s) => s.includes('<strong>Hi</strong>')),
            mdExact: htmls().includes(renderMarkdown('**Hi** there')),
            err: texts().includes('boom'),
            fallback: texts().includes('Could not load PR description'),
            hasRefresh: Boolean(refresh),
            refreshDisabled: Boolean(refresh?.disabled || refresh?.attrs?.disabled !== undefined),
          };
        };
        const loading = shot(null);
        click('Refresh');
        const empty = shot({ ok: true, body: '' });
        const ws = shot({ ok: true, body: '   ' });
        const md = shot({ ok: true, body: '**Hi** there' });
        click('Refresh');
        const err = shot({ ok: false, error: { message: 'boom' } });
        const fallback = shot({ ok: false, error: {} });
        const loadingObj = shot({ loading: true });
        out({ loading, empty, ws, md, err, fallback, loadingObj, clicks });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"loading":{"loading":true,"empty":false,"md":false,"mdExact":false,"err":false,"fallback":false,"hasRefresh":true,"refreshDisabled":true},"empty":{"loading":false,"empty":true,"md":false,"mdExact":false,"err":false,"fallback":false,"hasRefresh":true,"refreshDisabled":false},"ws":{"loading":false,"empty":true,"md":false,"mdExact":false,"err":false,"fallback":false,"hasRefresh":true,"refreshDisabled":false},"md":{"loading":false,"empty":false,"md":true,"mdExact":true,"err":false,"fallback":false,"hasRefresh":true,"refreshDisabled":false},"err":{"loading":false,"empty":false,"md":false,"mdExact":false,"err":true,"fallback":false,"hasRefresh":true,"refreshDisabled":false},"fallback":{"loading":false,"empty":false,"md":false,"mdExact":false,"err":false,"fallback":true,"hasRefresh":true,"refreshDisabled":false},"loadingObj":{"loading":true,"empty":false,"md":false,"mdExact":false,"err":false,"fallback":false,"hasRefresh":true,"refreshDisabled":true},"clicks":["refresh","refresh"]}' ]
}

@test "web Explain tab renders empty, gated, fresh, stale, running, and error-with-doc" {
  _web "$DOM
        const { renderDetail } = await import(W + '/public/detail_view.js');
        const { renderMarkdown } = await import(W + '/lib/markdown.js');
        const { renderExplainMarkdown, explainButtonState, explainViewState } = await import(L + '/pr_explain.js');
        const gens = [];
        const hdl = { ...handlers, onGenerateExplain: () => gens.push(1) };
        const doc = {
          schema: 1, repo: 'o/n', number: 1, head_sha: 'abc1234ffff', model: 'xai/grok-4.6',
          generated_at: '2026-12-14T12:00:00Z', tldr: 'Locks refresh.', before: ['Raced.'], after: ['Locked.'],
        };
        const shot = (pr, explain) => {
          renderDetail(el, pr, state({ tab: 'explain', explain }), hdl);
          const gen = btn('Generate');
          const regen = btn('Regenerate');
          const b = regen ?? gen;
          return {
            empty: texts().includes('No explanation yet — click Generate to summarize before/after changes.'),
            loading: texts().includes('Loading explanation…'),
            generating: texts().includes('Generating…'),
            tldr: htmls().some((s) => s.includes('Locks refresh.')),
            mdExact: htmls().includes(renderMarkdown(renderExplainMarkdown(doc))),
            meta: texts().includes('xai/grok-4.6 · abc1234 · 2h ago'),
            stale: texts().includes(explainViewState({ doc: { ...doc, head_sha: 'oldold0' }, headSha: pr.headSha }).staleNote),
            err: texts().includes('model refused'),
            generate: Boolean(gen),
            regenerate: Boolean(regen),
            disabled: Boolean(b?.disabled || b?.attrs?.disabled !== undefined),
            title: b?.attrs?.title ?? null,
            btn: b ? explainButtonState({ features: pr.features ?? [], repoDir: pr.hasCheckout ? 'checkout' : null, running: Boolean(explain?.running), hasDoc: Boolean(explain?.doc) }) : null,
          };
        };
        const empty = shot(teamPr, { loading: false, doc: null, running: false });
        click('Generate');
        const loading = shot(teamPr, null);
        const loadingObj = shot(teamPr, { loading: true });
        const outdated = shot({ ...teamPr, features: [] }, { loading: false, doc: null });
        const noCheckout = shot({ ...teamPr, hasCheckout: false }, { loading: false, doc: null });
        const fresh = shot(teamPr, { loading: false, doc, running: false });
        const stale = shot(teamPr, { loading: false, doc: { ...doc, head_sha: 'oldold0' }, running: false });
        const running = shot(teamPr, { loading: false, doc, running: true });
        const failed = shot(teamPr, { loading: false, doc, running: false, error: 'model refused' });
        out({
          empty: { empty: empty.empty, generate: empty.generate, disabled: empty.disabled, title: empty.title },
          loading: { loading: loading.loading, empty: loading.empty, disabled: loading.disabled, generate: loading.generate },
          loadingObj: { loading: loadingObj.loading, disabled: loadingObj.disabled },
          outdated: { disabled: outdated.disabled, title: outdated.title, generate: outdated.generate },
          noCheckout: { disabled: noCheckout.disabled, title: noCheckout.title },
          fresh: { tldr: fresh.tldr, mdExact: fresh.mdExact, meta: fresh.meta, regenerate: fresh.regenerate, generate: fresh.generate, stale: fresh.stale },
          stale: { stale: stale.stale, tldr: stale.tldr, regenerate: stale.regenerate },
          running: { generating: running.generating, disabled: running.disabled, regenerate: running.regenerate, tldr: running.tldr },
          failed: { err: failed.err, tldr: failed.tldr, generating: failed.generating },
          gens,
        });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"empty":{"empty":true,"generate":true,"disabled":false,"title":null},"loading":{"loading":true,"empty":false,"disabled":true,"generate":true},"loadingObj":{"loading":true,"disabled":true},"outdated":{"disabled":true,"title":"Update pr on this machine to explain PRs (otto-workbench sync)","generate":true},"noCheckout":{"disabled":true,"title":"No checkout for this repo"},"fresh":{"tldr":true,"mdExact":true,"meta":true,"regenerate":true,"generate":false,"stale":false},"stale":{"stale":true,"tldr":true,"regenerate":true},"running":{"generating":true,"disabled":true,"regenerate":true,"tldr":true},"failed":{"err":true,"tldr":true,"generating":false},"gens":[1]}' ]
}

@test "web app.js fetches /api/description and /api/explain on demand and POSTs /api/explain" {
  _web "
        const fs = await import('node:fs');
        const src = fs.readFileSync(W + '/public/app.js', 'utf8');
        const wiring = {
          description: src.includes('/api/description') && src.includes('async function loadDescription') && src.includes('description?.ok !== false'),
          explainGet: src.includes('/api/explain') && src.includes('async function loadExplain'),
          explainPost: src.includes(\"postJson('/api/explain'\") && src.includes('async function startExplain'),
          tabLoad: src.includes(\"S.detail.tab === 'description'\") && src.includes(\"S.detail.tab === 'explain'\"),
          handlers: src.includes('onRefreshDescription') && src.includes('onGenerateExplain'),
          fresh: src.includes('description: null') && src.includes('explainPoll: null'),
        };
        out(wiring);"
  [ "$status" -eq 0 ]
  [ "$output" = '{"description":true,"explainGet":true,"explainPost":true,"tabLoad":true,"handlers":true,"fresh":true}' ]
}

APP='
class N {}
class E extends N {
  constructor(tag) {
    super();
    this.tag = tag; this.tagName = tag; this.children = []; this.attrs = {};
    this.className = ""; this.innerHTML = ""; this.dataset = {}; this.listeners = [];
    this.disabled = false; this.title = ""; this.hidden = false; this.id = "";
    this.classList = {
      toggle: (name, on) => {
        const parts = this.className.split(/\s+/).filter(Boolean);
        const has = parts.includes(name);
        const next = on === undefined ? !has : Boolean(on);
        this.className = (next ? [...parts.filter((c) => c !== name), name] : parts.filter((c) => c !== name)).join(" ");
      },
      contains: (name) => this.className.split(/\s+/).includes(name),
    };
  }
  setAttribute(k, v) { this.attrs[k] = v; if (k === "disabled") this.disabled = true; }
  addEventListener(type, fn) { this.listeners.push([type, fn]); }
  append(...c) { this.children.push(...c); }
  prepend(...c) { this.children.unshift(...c); }
  replaceChildren(...c) { this.children = [...c]; }
  querySelectorAll() { return []; }
  contains() { return false; }
  get textContent() { return this.children.map((c) => c.textContent ?? c.text ?? "").join(""); }
  set textContent(v) { this.children = v ? [{ text: String(v), textContent: String(v) }] : []; }
}
globalThis.Node = N;
const byId = {};
globalThis.document = {
  createElement: (t) => new E(t),
  createTextNode: (s) => ({ text: s, textContent: s }),
  querySelector(s) {
    if (s.startsWith("meta[name=")) return byId.themeColor;
    if (s.startsWith("#")) return byId[s.slice(1)] ?? null;
    return null;
  },
  querySelectorAll(s) {
    if (s === "#tabSeg button") return (byId.tabSeg?.children ?? []).filter((c) => c.tagName === "button");
    return [];
  },
  addEventListener() {},
  documentElement: { dataset: {} },
};
document.body = new E("body");
document.body.dataset = { version: "test" };
document.body.querySelectorAll = () => [];
const mk = (id, tag = "div") => { const e = new E(tag); e.id = id; byId[id] = e; return e; };
mk("tabSeg"); mk("refresh", "button"); mk("themeBtn", "button"); mk("toast");
mk("headStatus"); mk("errors"); mk("updateStrip"); mk("filters"); mk("loadStrip");
mk("loadProgress"); mk("headExtra"); mk("updated"); mk("msections"); mk("board"); mk("detail");
byId.themeColor = { content: "" };
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.matchMedia = () => ({ matches: false, addEventListener() {} });
globalThis.getComputedStyle = () => ({ getPropertyValue: () => "#fff" });
const winListeners = {};
globalThis.window = {
  innerWidth: 1400,
  addEventListener(type, fn) { (winListeners[type] ??= []).push(fn); },
  dispatchEvent(ev) { for (const fn of winListeners[ev.type] ?? []) fn(ev); },
};
let locHash = "";
globalThis.location = { get hash() { return locHash; }, set hash(v) { locHash = v; }, reload() {} };
class FakeES {
  constructor(url) { FakeES.last = this; this.url = url; this.handlers = {}; }
  addEventListener(name, fn) { this.handlers[name] = fn; }
  close() {}
  fire(name, data) { this.handlers[name]?.({ data: JSON.stringify(data) }); }
}
globalThis.EventSource = FakeES;
const scheduled = [];
const cleared = [];
let tid = 1;
globalThis.setTimeout = (fn, ms) => { const id = tid++; scheduled.push({ id, fn, ms }); return id; };
globalThis.clearTimeout = (id) => { cleared.push(id); };
globalThis.setInterval = () => 0;
const fetches = [];
let explainGet = { doc: null, running: false, error: null };
let explainGetFail = false;
let explainPost = { status: 202, body: { ok: true } };
globalThis.fetch = async (url, opts = {}) => {
  const u = String(url);
  fetches.push({ url: u, method: opts.method ?? "GET" });
  if (u.startsWith("/api/explain") && (opts.method ?? "GET") === "POST") {
    return { status: explainPost.status, ok: explainPost.status < 400, json: async () => explainPost.body };
  }
  if (u.startsWith("/api/explain")) {
    if (explainGetFail) return { status: 500, ok: false, json: async () => ({ error: "poll boom" }) };
    return { status: 200, ok: true, json: async () => explainGet };
  }
  if (u.startsWith("/api/files")) return { status: 200, ok: true, json: async () => ({ ok: true, files: [] }) };
  return { status: 200, ok: true, json: async () => ({}) };
};
const walk = (n, acc = []) => {
  if (n == null) return acc;
  if (Array.isArray(n)) { for (const x of n) walk(x, acc); return acc; }
  acc.push(n);
  for (const c of n.children ?? []) walk(c, acc);
  return acc;
};
const texts = () => walk(byId.detail).flatMap((n) => (n.text != null ? [n.text] : n.textContent && !n.children?.length ? [n.textContent] : []));
const btn = (label) => walk(byId.detail).find((n) => n.tagName === "button" && (n.children ?? []).some((c) => c.text === label));
const click = (label) => {
  const b = btn(label);
  if (!b) throw new Error("missing button " + label);
  for (const [type, fn] of b.listeners) if (type === "click") fn();
};
const presentation = {
  ref: "o/n#1", title: "t", author: "a", branch: "b", base_branch: "",
  stats: { additions: "+0", deletions: "-0", files: "0 files" },
  tags: [], badges: [], issues: [], detail_issues: [], row_badges: [],
  ci: null, decision: null, review: null, busy: null,
};
const pr = {
  number: 1, repoSlug: "o/n", title: "t", author: "a", branch: "b", presentation,
  reviewRuns: [], headSha: "abc1234ffff", hasCheckout: true, features: ["pr-explain"],
  isMine: false, isDraft: false, state: "OPEN",
};
const snap = { me: "me", repoSlugs: ["o/n"], prs: [pr], columns: [], errors: [], repoStates: [], name: "n", version: "test" };
const flush = async () => { for (let i = 0; i < 20; i++) await Promise.resolve(); };
const firePolls = async (n = 1) => {
  for (let i = 0; i < n; i++) {
    const t = scheduled.find((x) => x.ms === 3000 && !cleared.includes(x.id) && !x.done);
    if (!t) throw new Error("no poll");
    t.done = true;
    await t.fn();
    await flush();
  }
};
await import(W + "/public/app.js");
FakeES.last.fire("board", snap);
locHash = "#/pr/o/n/1";
window.dispatchEvent({ type: "hashchange" });
await flush();
'

@test "web app.js startExplain keeps polling on 409 Already generating and stops on other errors" {
  _web "$APP
        click('Explain'); await flush();
        explainPost = { status: 409, body: { error: 'refused', reason: 'Already generating' } };
        click('Generate'); await flush();
        const already = {
          generating: texts().includes('Generating…'),
          err: texts().some((s) => String(s).includes('Already generating')),
          poll: scheduled.some((x) => x.ms === 3000 && !cleared.includes(x.id)),
        };
        explainPost = { status: 409, body: { error: 'refused', reason: 'No checkout for this repo' } };
        click('Generate'); await flush();
        const other = {
          generating: texts().includes('Generating…'),
          err: texts().includes('No checkout for this repo'),
        };
        out({ already, other });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"already":{"generating":true,"err":false,"poll":true},"other":{"generating":false,"err":true}}' ]
}

@test "web app.js caps consecutive quiet explain poll failures and surfaces the error" {
  _web "$APP
        explainGet = { doc: null, running: true, error: null };
        click('Explain'); await flush();
        explainGetFail = true;
        await firePolls(2);
        const transient = { generating: texts().includes('Generating…'), err: texts().includes('poll boom'), more: scheduled.some((x) => x.ms === 3000 && !x.done && !cleared.includes(x.id)) };
        explainGetFail = false;
        await firePolls(1);
        const recovered = { generating: texts().includes('Generating…'), err: texts().includes('poll boom') };
        explainGetFail = true;
        await firePolls(4);
        const beforeCap = { generating: texts().includes('Generating…'), err: texts().includes('poll boom') };
        const beforeTimers = scheduled.filter((x) => x.ms === 3000 && !x.done && !cleared.includes(x.id)).length;
        await firePolls(1);
        const afterTimers = scheduled.filter((x) => x.ms === 3000 && !x.done && !cleared.includes(x.id)).length;
        const capped = { generating: texts().includes('Generating…'), err: texts().includes('poll boom'), afterTimers, beforeTimers };
        out({ transient, recovered, beforeCap, capped });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"transient":{"generating":true,"err":false,"more":true},"recovered":{"generating":true,"err":false},"beforeCap":{"generating":true,"err":false},"capped":{"generating":false,"err":true,"afterTimers":0,"beforeTimers":1}}' ]
}

@test "web app.js re-fetches /api/explain when re-entering the Explain tab" {
  _web "$APP
        const doc = {
          schema: 1, repo: 'o/n', number: 1, head_sha: 'abc1234ffff', model: 'xai/grok-4.6',
          generated_at: '2026-12-14T12:00:00Z', tldr: 'Locks refresh.', before: ['Raced.'], after: ['Locked.'],
        };
        click('Explain'); await flush();
        const firstGets = fetches.filter((f) => f.url.startsWith('/api/explain') && f.method === 'GET').length;
        const empty = texts().includes('No explanation yet — click Generate to summarize before/after changes.');
        click('Files'); await flush();
        explainGet = { doc, running: false, error: null };
        click('Explain'); await flush();
        const secondGets = fetches.filter((f) => f.url.startsWith('/api/explain') && f.method === 'GET').length;
        const shown = texts().some((s) => String(s).includes('Locks refresh.')) || walk(byId.detail).some((n) => String(n.innerHTML || '').includes('Locks refresh.'));
        out({ firstGets, empty, secondGets, shown });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"firstGets":1,"empty":true,"secondGets":2,"shown":true}' ]
}

@test "web app.js clears the explain poll timer on hashchange navigation" {
  _web "$APP
        explainGet = { doc: null, running: true, error: null };
        click('Explain'); await flush();
        const poll = scheduled.find((x) => x.ms === 3000);
        const before = fetches.filter((f) => f.url.startsWith('/api/explain') && f.method === 'GET').length;
        locHash = '';
        window.dispatchEvent({ type: 'hashchange' });
        await flush();
        const gotClear = poll != null && cleared.includes(poll.id);
        if (poll) await poll.fn();
        await flush();
        const after = fetches.filter((f) => f.url.startsWith('/api/explain') && f.method === 'GET').length;
        out({ gotClear, stale: after > before });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"gotClear":true,"stale":false}' ]
}
