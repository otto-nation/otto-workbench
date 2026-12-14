#!/usr/bin/env bats
# The PRs mod's Description and Explain tabs: on-demand fetch, cache, generate, reattach.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/prs/*.js ai/herdr/app/mods/_lib/*.js ai/herdr/app/mods/_ui/*.js tests/herdr_app_host_helper.bash tests/fixtures/board_document.json

setup() {
  load 'test_helper'
  common_setup
  load 'herdr_app_host_helper'
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  _host_setup
}
teardown() { common_teardown; }

# A board over PR #7 whose machine reports reviews_root /rv. `term` is what `hc get` says about the
# explain terminal, `reads` the paths herdr read, `ran` the herdr run() calls and `hc` every hc
# call. tick() fires the due 3 s watch timers once.
BOARD=$(cat <<'BOARD_JS'
const fs = await import("node:fs");
const doc = { ...JSON.parse(fs.readFileSync(FIX, "utf8")), reviews_root: "/rv" };
H.spacesList = [{ active: true, machine: null, folder: "/w/box", tabs: [{ id: "tab0" }] }];
H.panesList = [{ pane: "p0", tab: "tab0", cwd: "/w/box" }];
H.focusedPane = { pane: "p0" };
const { default: PrsBoard } = await import(M + "/main.js");
const hc = []; const ran = []; const reads = []; const gh = [];
let descCalls = 0;
let descBody = "";
let explainFile = null;
let lastLine = "pr explain: model returned nothing";
let getFails = [];
const started = () => hc.filter((a) => a[0] === "run").length;
const term = { state: "live", exit_code: null };
const DOC = {
  schema: 1, repo: "acme/box", number: 7, head_sha: "aaa", model: "opus",
  generated_at: "2026-01-02T00:00:00Z", tldr: "Auth is now checked.",
  before: ["No auth on the write path"], after: ["Auth on every write"],
};
const board = fakePr(doc);
let lastRun = null;
const answers = {
  run: () => { lastRun = "t" + (8 + started()); return { address: lastRun }; },
  get: (args) => ({ address: args[1], ...term, labels: { "otto.action": "explain", "otto.pr": "acme/box#7" } }),
  ls: () => ({ terminals: lastRun && term.state === "live" ? [{ address: lastRun, state: "live" }] : [] }),
};
H.exec = async (cmd, args, opts = {}) => {
  const inner = peel(cmd, args);
  if (inner.cmd === "gh") {
    gh.push(inner.args);
    const path = inner.args[1] ?? "";
    if (path === "/repos/acme/box/pulls/7") {
      descCalls += 1;
      return { code: 0, stdout: JSON.stringify({ body: descBody }), stderr: "" };
    }
    return { code: 0, stdout: "[]", stderr: "" };
  }
  if (cmd === "hc") {
    hc.push(args);
    if (args[0] === "get" && getFails.length) {
      const f = getFails.shift();
      if (f === "nz") return { code: 1, stdout: "", stderr: "fail" };
      if (f === "bad") return { code: 0, stdout: "not-json", stderr: "" };
      if (f === "throw") throw new Error("boom");
    }
    const reply = answers[args[0]]?.(args) ?? (args[0] === "read" ? lastLine : null);
    if (reply !== null) {
      return { code: 0, stdout: typeof reply === "string" ? "x\n" + reply + "\n\n" : JSON.stringify(reply), stderr: "" };
    }
  }
  return board(cmd, args, opts);
};
H.run = (name, args) => { ran.push([name, args]); return null; };
H.readTextFile = async (path) => { reads.push(path); return path.endsWith("explain.json") ? explainFile : null; };
const host = fakeCx();
const after = host.cx.timer.after;
host.cx.timer.after = (ms, fn) => { after(ms, fn); return { cancel() {} }; };
const b = new PrsBoard();
b.init({}, host.cx);
await host.settle();
b.models = { values: () => ({}), reset() {}, render() { return null; } };
const pr7 = b.stateView().prs.find((p) => p.number === 7);
b.openDetail(pr7, host.cx);
b.detailView(pr7, host.cx);
await host.settle();
const key = "\0acme/box#7";
const rec = () => { globalThis.__gpuiRecord = []; b.detailView(pr7, host.cx); return globalThis.__gpuiRecord; };
const click = (id) => rec().find((e) => e.id === id).click();
const labels = (id) => rec().find((e) => e.id === id)?.children.filter((c) => typeof c === "string") ?? [];
const hasText = (s) => rec().some((e) => e.children.includes(s));
const tick = async () => {
  const due = host.timers.splice(0).filter((t) => t.kind === "after");
  await Promise.all(due.map((t) => t.fn(host.cx)));
  await host.settle();
};
const runLine = () => hc.find((a) => a[0] === "run")?.join(" ") ?? null;
BOARD_JS
)

@test "opening a PR does not fetch the description or read explain.json" {
  _host "$BOARD
    out({
      desc: descCalls,
      explain: reads.filter((p) => String(p).endsWith('explain.json')).length,
      description: labels('detail-description'),
      explainTab: labels('detail-explain'),
      history: labels('detail-history'),
      files: labels('detail-files'),
    });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"desc":0,"explain":0,"description":["Description"],"explainTab":["Explain"],"history":["History"],"files":["Files"]}' ]
}

@test "Description fetches on demand, caches, shows a blank placeholder, and Refresh bypasses the cache" {
  _host "$BOARD
    descBody = '';
    click('detail-description'); await host.settle();
    const blank = { calls: descCalls, empty: hasText('No description provided.') };
    click('detail-files');
    click('detail-description'); await host.settle();
    const cached = descCalls;
    descBody = 'Hello body';
    click('desc-refresh'); await host.settle();
    out({ blank, cached, refreshed: descCalls, body: b.descriptions.get(key).body, refresh: labels('desc-refresh') });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"blank":{"calls":1,"empty":true},"cached":1,"refreshed":2,"body":"Hello body","refresh":["Refresh"]}' ]
}

@test "Explain reads the cache on demand, shows empty state, and never auto-launches" {
  _host "$BOARD
    click('detail-explain'); await host.settle();
    out({
      read: reads.includes('/rv/explain-acme--box-7/explain.json'),
      empty: hasText('No explanation yet — click Generate to summarize before/after changes.'),
      generate: labels('explain-generate'),
      enabled: rec().find((e) => e.id === 'explain-generate').click != null,
      started: started(),
    });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"read":true,"empty":true,"generate":["Generate"],"enabled":true,"started":0}' ]
}

@test "Generate launches hc run --bg explain, renders the doc on exit 0, and keeps it on failure" {
  _host "$BOARD
    click('detail-explain'); await host.settle();
    click('explain-generate'); await host.settle();
    const line = runLine();
    const launched = {
      bg: line.startsWith('run --bg --json --cwd /w/box'),
      action: line.includes('--label otto.action=explain'),
      pr: line.includes('--label otto.pr=acme/box#7'),
      out: line.includes('--out /rv/explain-acme--box-7/explain.json'),
      argv: line.includes('explain --json'),
      running: b.explains.get(key).running,
    };
    explainFile = JSON.stringify(DOC);
    term.state = 'finished'; term.exit_code = 0;
    await tick();
    const ok = { tldr: b.explains.get(key).doc.tldr, before: b.explains.get(key).doc.before, after: b.explains.get(key).doc.after, label: labels('explain-generate') };
    term.state = 'live'; term.exit_code = null;
    click('explain-generate'); await host.settle();
    term.state = 'finished'; term.exit_code = 1;
    await tick();
    const fail = { tldr: b.explains.get(key).doc.tldr, error: b.explains.get(key).error, caption: hasText(b.explains.get(key).error) };
    out({ launched, ok, fail, runs: started() });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"launched":{"bg":true,"action":true,"pr":true,"out":true,"argv":true,"running":true},"ok":{"tldr":"Auth is now checked.","before":["No auth on the write path"],"after":["Auth on every write"],"label":["Regenerate"]},"fail":{"tldr":"Auth is now checked.","error":"Explaining PR failed (exit 1): pr explain: model returned nothing","caption":true},"runs":2}' ]
}

@test "History from Description/Explain returns to review; ensureExplain keeps an in-flight generate" {
  _host "$BOARD
    click('detail-description'); await host.settle();
    click('detail-history');
    const fromDesc = { tab: b.tab, historyOpen: b.historyOpen };
    b.historyOpen = false;
    click('detail-explain'); await host.settle();
    click('detail-history');
    const fromExplain = { tab: b.tab, historyOpen: b.historyOpen };
    b.historyOpen = false;
    b.tab = 'review';
    b.explains.delete(key);
    let releaseRead, releaseRun;
    const heldRead = new Promise((r) => { releaseRead = r; });
    const heldRun = new Promise((r) => { releaseRun = r; });
    H.readTextFile = async (path) => {
      if (String(path).endsWith('explain.json')) await heldRead;
      reads.push(path);
      return explainFile;
    };
    const prevExec = H.exec;
    H.exec = async (cmd, args, opts = {}) => {
      if (cmd === 'hc' && args[0] === 'run') await heldRun;
      return prevExec(cmd, args, opts);
    };
    click('detail-explain');
    const generateHeld = rec().find((e) => e.id === 'explain-generate').click == null;
    b.runExplain(b.detail);
    const during = { running: b.explains.get(key).running, loading: b.explains.get(key).loading };
    releaseRead();
    for (let i = 0; i < 100 && b.explains.get(key).loading; i++) await Promise.resolve();
    const afterEnsure = {
      running: b.explains.get(key).running,
      loading: b.explains.get(key).loading,
      terminal: b.explains.get(key).terminal ?? null,
    };
    releaseRun();
    await host.settle();
    out({ fromDesc, fromExplain, generateHeld, during, afterEnsure, afterRun: { running: b.explains.get(key).running, terminal: b.explains.get(key).terminal ?? null } });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"fromDesc":{"tab":"review","historyOpen":true},"fromExplain":{"tab":"review","historyOpen":true},"generateHeld":true,"during":{"running":true,"loading":true},"afterEnsure":{"running":true,"loading":false,"terminal":null},"afterRun":{"running":true,"terminal":"t9"}}' ]
}

@test "closing a PR does not kill a running explain terminal; reopening reattaches" {
  _host "$BOARD
    click('detail-explain'); await host.settle();
    click('explain-generate'); await host.settle();
    const terminal = b.explains.get(key).terminal;
    b.closeDetail(host.cx);
    const closed = { ran: [...ran], watching: b.watching.has(terminal), started: started() };
    b.watching.delete(terminal);
    b.explains.delete(key);
    b.openDetail(pr7, host.cx);
    b.detailView(pr7, host.cx);
    await host.settle();
    out({
      closed,
      terminal,
      reattached: b.explains.get(key).running && b.explains.get(key).terminal === terminal && b.watching.has(terminal),
      started: started(),
      ran,
    });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"closed":{"ran":[],"watching":true,"started":1},"terminal":"t9","reattached":true,"started":1,"ran":[]}' ]
}

@test "watch retries transient hc get failures before settling explain as ended" {
  _host "$BOARD
    click('detail-explain'); await host.settle();
    click('explain-generate'); await host.settle();
    getFails = ['nz', 'bad', 'throw'];
    await tick();
    const afterNz = { running: b.explains.get(key).running, error: b.explains.get(key).error };
    await tick();
    const afterBad = { running: b.explains.get(key).running, error: b.explains.get(key).error };
    await tick();
    const afterThrow = { running: b.explains.get(key).running, error: b.explains.get(key).error };
    explainFile = JSON.stringify(DOC);
    term.state = 'finished'; term.exit_code = 0;
    await tick();
    const recovered = {
      running: b.explains.get(key).running,
      tldr: b.explains.get(key).doc?.tldr ?? null,
      error: b.explains.get(key).error,
    };
    term.state = 'live'; term.exit_code = null;
    explainFile = null;
    click('explain-generate'); await host.settle();
    getFails = ['nz', 'nz', 'nz', 'nz'];
    await tick(); await tick(); await tick(); await tick();
    await tick();
    getFails = ['nz', 'nz', 'nz', 'nz', 'nz'];
    await tick(); await tick(); await tick(); await tick();
    const beforeCap = { running: b.explains.get(key).running, error: b.explains.get(key).error };
    await tick();
    const capped = { running: b.explains.get(key).running, error: b.explains.get(key).error };
    out({ afterNz, afterBad, afterThrow, recovered, beforeCap, capped });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"afterNz":{"running":true,"error":null},"afterBad":{"running":true,"error":null},"afterThrow":{"running":true,"error":null},"recovered":{"running":false,"tldr":"Auth is now checked.","error":null},"beforeCap":{"running":true,"error":null},"capped":{"running":false,"error":"Explaining PR ended unexpectedly: pr explain: model returned nothing"}}' ]
}
