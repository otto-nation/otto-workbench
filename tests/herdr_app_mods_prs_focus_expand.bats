#!/usr/bin/env bats
# The PRs mod's Focus Expand: a background `pr focus --out` terminal with no deadline, its result
# read only after it exited 0, killed and dropped on edit / close.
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
# focus terminal t9 (state, exit code), `reads` the paths herdr read, `ran` the herdr run() calls and
# `hc` every hc call. tick() fires the due 3 s watch timers once. The Focus box holds `text`.
FOCUS="$(cat <<'FOCUS_JS'
const fs = await import("node:fs");
const doc = { ...JSON.parse(fs.readFileSync(FIX, "utf8")), reviews_root: "/rv" };
H.spacesList = [{ active: true, machine: null, folder: "/w/box", tabs: [{ id: "tab0" }] }];
H.panesList = [{ pane: "p0", tab: "tab0", cwd: "/w/box" }];
H.focusedPane = { pane: "p0" };
const { default: PrsBoard } = await import(M + "/main.js");
const hc = []; const ran = []; const reads = [];
const started = () => hc.filter((a) => a[0] === "run").length;
const term = { state: "live", exit_code: null };
const result = { schema: 1, focus: "Auth races", model: "opus" };
let readFile = () => JSON.stringify(result);
let lastLine = "pr focus: model returned nothing";
const board = fakePr(doc);
// What `hc run|get|read` answer; any other call is the board's.
const answers = {
  run: () => ({ address: "t" + (8 + started()) }),
  get: (args) => ({ address: args[1], ...term }),
};
H.exec = async (cmd, args, opts = {}) => {
  hc.push(...(cmd === "hc" ? [args] : []));
  const reply = cmd === "hc" ? (answers[args[0]]?.(args) ?? (args[0] === "read" ? lastLine : null)) : null;
  return reply === null ? board(cmd, args, opts) : { code: 0, stdout: typeof reply === "string" ? "x\n" + reply + "\n\n" : JSON.stringify(reply), stderr: "" };
};
H.run = (name, args) => { ran.push([name, args]); return null; };
H.readTextFile = async (path) => { reads.push(path); return readFile(); };
const host = fakeCx();
// herdr's timer.after hands back a handle; readReview cancels its deadline through it.
const after = host.cx.timer.after;
host.cx.timer.after = (ms, fn) => { after(ms, fn); return { cancel() {} }; };
const b = new PrsBoard();
b.init({}, host.cx);
await host.settle();
b.focusInput = { value: () => b.text, set_value: (v) => { b.text = v; }, on: () => {} };
b.text = "check auth";
const pr7 = b.stateView().prs.find((p) => p.number === 7);
b.openDetail(pr7, host.cx);
b.detail = (await import(M + "/detail.js")).detailOf(pr7);
const tick = async () => {
  const due = host.timers.splice(0).filter((t) => t.kind === "after");
  await Promise.all(due.map((t) => t.fn(host.cx)));
  await host.settle();
};
const runLine = () => hc.find((a) => a[0] === "run")?.join(" ") ?? null;
FOCUS_JS
)"

@test "expand: the spinner state is set before anything is started" {
  _host "$FOCUS
    b.expandFocus();
    out({ mode: b.focusState.mode, started: started(), ran });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"mode":"expanding","started":0,"ran":[]}' ]
}

@test "expand: starts a labelled background terminal for pr focus --out under the reviews root" {
  _host "$FOCUS
    b.expandFocus(); await host.settle();
    const line = runLine();
    out({
      bg: line.startsWith('run --bg --json --cwd /w/box'),
      action: line.includes('--label otto.action=focus'),
      pr: line.includes('--label otto.pr=acme/box#7'),
      out: /--out \/rv\/focus-[a-z0-9]+-[0-9]+\/focus\.json\$/.test(line),
      argv: line.includes('focus --focus check auth --json'),
      mode: b.focusState.mode, polled: hc.filter((a) => a[0] === 'get').length,
    });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"bg":true,"action":true,"pr":true,"out":true,"argv":true,"mode":"expanding","polled":0}' ]
}

@test "expand: runs on with no deadline and ends with the terminal, then reads the file and shows the focus" {
  _host "$FOCUS
    b.expandFocus(); await host.settle();
    const boardCalls = calls.length;
    await Array.from({ length: 40 }).reduce((p) => p.then(tick), Promise.resolve());
    const quiet = calls.length === boardCalls;
    const stillLive = { mode: b.focusState.mode, reads: reads.length };
    term.state = 'finished'; term.exit_code = 0;
    await tick();
    out({ stillLive, quiet, mode: b.focusState.mode, text: b.focusState.text, model: b.focusState.model,
      read: /^\/rv\/focus-[a-z0-9]+-[0-9]+\/focus\.json\$/.test(reads[0]), reads: reads.length, ran });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"stillLive":{"mode":"expanding","reads":0},"quiet":true,"mode":"expanded","text":"Auth races","model":"opus","read":true,"reads":1,"ran":[]}' ]
}

@test "expand: a failed terminal shows its exit code and last line and never reads the file" {
  _host "$FOCUS
    b.expandFocus(); await host.settle();
    term.state = 'finished'; term.exit_code = 1;
    await tick();
    out({ mode: b.focusState.mode, error: b.focusState.error, reads: reads.length });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"mode":"error","error":"Expanding focus failed (exit 1): pr focus: model returned nothing","reads":0}' ]
}

@test "expand: a terminal that ends with no exit code is reported, and the file is not trusted" {
  _host "$FOCUS
    b.expandFocus(); await host.settle();
    term.state = 'finished';
    await tick();
    out({ error: b.focusState.error, reads: reads.length });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"error":"Expanding focus ended unexpectedly: pr focus: model returned nothing","reads":0}' ]
}

@test "expand: exit 0 with an unreadable or missing file is an error, not a result" {
  _host "$FOCUS
    readFile = () => null;
    b.expandFocus(); await host.settle();
    term.state = 'finished'; term.exit_code = 0;
    await tick();
    out({ mode: b.focusState.mode, error: b.focusState.error });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"mode":"error","error":"Expanding focus produced no result."}' ]
}

@test "expand: editing the Focus kills the terminal and drops the result" {
  _host "$FOCUS
    b.expandFocus(); await host.settle();
    b.text = 'something else';
    b.onFocusChange();
    const dropped = { mode: b.focusState.mode, ran: [...ran] };
    term.state = 'finished'; term.exit_code = 0;
    await tick();
    out({ dropped, mode: b.focusState.mode, reads: reads.length });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"dropped":{"mode":"raw","ran":[["terminal.kill",{"terminal":"t9"}]]},"mode":"raw","reads":0}' ]
}

@test "expand: starting a review while expanding kills the terminal and drops its result" {
  _host "$FOCUS
    b.expandFocus(); await host.settle();
    b.models = { values: () => ({}), reset() {} };
    const review = b.actions().find((a) => a.id === 'review');
    b.launch(review, host.cx); await host.settle();
    const launched = { mode: b.focusState.mode, source: b.focusState.source, ran: [...ran], runs: started() };
    term.state = 'finished'; term.exit_code = 0;
    await tick();
    out({ launched, mode: b.focusState.mode, reads: reads.length });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"launched":{"mode":"raw","source":"check auth","ran":[["terminal.kill",{"terminal":"t9"}]],"runs":2},"mode":"raw","reads":0}' ]
}

@test "expand: closing the PR kills the terminal and leaves no spinner behind" {
  _host "$FOCUS
    b.expandFocus(); await host.settle();
    b.closeDetail(host.cx);
    term.state = 'finished'; term.exit_code = 0;
    await tick();
    out({ ran, mode: b.focusState.mode, reads: reads.length });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"ran":[["terminal.kill",{"terminal":"t9"}]],"mode":"raw","reads":0}' ]
}

@test "expand: a second click kills the first terminal and ignores its result" {
  _host "$FOCUS
    b.expandFocus(); await host.settle();
    b.focusState = { ...b.focusState, mode: 'raw' };
    b.expandFocus(); await host.settle();
    term.state = 'finished'; term.exit_code = 0;
    await tick();
    const outs = hc.filter((a) => a[0] === 'run').map((a) => a.join(' ').match(/--out (\\S+)/)[1]);
    out({ killed: ran, mode: b.focusState.mode, readsSecond: reads.length === 1 && reads[0] === outs[1], distinct: outs[0] !== outs[1], runs: started() });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"killed":[["terminal.kill",{"terminal":"t9"}]],"mode":"expanded","readsSecond":true,"distinct":true,"runs":2}' ]
}

@test "expand: dropped as hc starts the terminal, that terminal is killed" {
  _host "$FOCUS
    b.expandFocus();
    b.text = 'other';
    b.onFocusChange();
    await host.settle();
    out({ ran, mode: b.focusState.mode, runs: started() });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"ran":[["terminal.kill",{"terminal":"t9"}]],"mode":"raw","runs":1}' ]
}

@test "expand: a terminal that ended for a dropped request reads and shows nothing" {
  _host "$FOCUS
    b.expandFocus(); await host.settle();
    b.focusReqId += 1;
    const before = hc.length;
    await b.settleExpansion({ reqId: b.focusReqId - 1, text: 'check auth', out: '/rv/x', d: b.detail, terminal: 't9', entry: { exitCode: 1 } }, host.cx);
    await b.settleExpansion({ reqId: b.focusReqId - 1, text: 'check auth', out: '/rv/x', d: b.detail, terminal: 't9', entry: { exitCode: 0 } }, host.cx);
    out({ mode: b.focusState.mode, hc: hc.length - before, reads: reads.length });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"mode":"expanding","hc":0,"reads":0}' ]
}

@test "expand: an unknown reviews root says so and starts nothing" {
  _host "$FOCUS
    b.store.reviewsRoot = () => null;
    b.expandFocus(); await host.settle();
    out({ mode: b.focusState.mode, error: b.focusState.error, started: started() });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"mode":"error","error":"Could not expand focus: this machine'"'"'s reviews folder is not known yet.","started":0}' ]
}

# renderActionBar with a Focus box in `mode`; the bar's button, its caption and the spinning glyphs.
BAR="$(cat <<'BAR_JS'
const { renderActionBar } = await import(M + "/detail.js");
const { expandButtonState } = await import(M + "/_lib/focus_expand.js");
const bar = (mode) => {
  globalThis.__gpuiRecord = [];
  renderActionBar([{ id: "review", label: "Review", enabled: true }], {
    onAction: () => {}, focusInput: {},
    focusExpand: {
      button: expandButtonState({ rawInput: "auth", expanding: mode === "expanding", mode, repoDir: "/w", features: ["focus-expand", "focus-out"] }),
      state: { mode, source: "auth", text: null, model: null, error: null },
      onExpand: () => {}, onUseOriginal: () => {},
    },
  });
  const rec = globalThis.__gpuiRecord;
  const button = rec.find((e) => e.id === "focus-expand");
  return {
    label: button.children.filter((c) => typeof c === "string"), enabled: button.click != null,
    caption: rec.filter((e) => e.children.includes("Expanding…") && e.id == null).length,
    spinning: rec.filter((e) => e.spin === 900).length,
  };
};
BAR_JS
)"

@test "action bar: Expanding… shows a spinning glyph and a disabled Expanding… button" {
  _host "$BAR
    out(bar('expanding'));"
  [ "$status" -eq 0 ]
  [ "$output" = '{"label":["Expanding…"],"enabled":false,"caption":1,"spinning":1}' ]
}

@test "action bar: no spinner and an enabled Expand button when not expanding" {
  _host "$BAR
    out(bar('raw'));"
  [ "$status" -eq 0 ]
  [ "$output" = '{"label":["Expand"],"enabled":true,"caption":0,"spinning":0}' ]
}
