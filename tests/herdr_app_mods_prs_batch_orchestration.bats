#!/usr/bin/env bats
# Pins the PRs mod's batch orchestration — prs/batch_launcher.js (launch, watch a launched terminal,
# cancel) and prs/workflows.js (run list and docs per machine, pin, cancel) — so moving it into
# _lib is provably behaviour-preserving. The suite drives the two classes, which stay as the mod's
# scheduling facades, with herdr's host modules stubbed.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/prs/*.js ai/herdr/app/mods/_lib/*.js ai/herdr/app/mods/_ui/*.js tests/herdr_app_host_helper.bash

setup() {
  load 'test_helper'
  common_setup
  load 'herdr_app_host_helper'
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  _host_setup
}
teardown() { common_teardown; }

# A launcher over a stub Workflows (refresh/cancel recorded) and an exec answering hc run / read / get.
#   term[address] = { out, state }  what `hc read` / `hc get` say about a launched terminal
#   readOk / getOk                  false makes that hc call fail (an unreadable terminal)
#   hcRuns                          every `hc run` argv, joined
LAUNCH="$(cat <<'LAUNCH_JS'
const { BatchLauncher } = await import(M + "/batch_launcher.js");
const hcRuns = [], hcCalls = [], refreshed = [], cancels = [];
const term = {};
let readOk = true, getOk = true, runFails = {}, cancelResult = { ok: true, message: "" };
let n = 0, models = {};
const NO = { code: 1, stdout: "", stderr: "no" };
const yes = (stdout) => ({ code: 0, stdout, stderr: "" });
// One handler per hc subcommand (no `if` lines: the nesting validator reads this heredoc as shell).
const HC = {
  run: (args) => {
    hcRuns.push(args.join(" "));
    const repo = args[args.indexOf("--label") + 1].replace("otto.repo=", "");
    const address = "t" + (++n);
    term[address] = { out: "", state: "live" };
    return runFails[repo] ? { code: 1, stdout: "", stderr: runFails[repo] } : yes(JSON.stringify({ address }));
  },
  read: (args) => (readOk ? yes(term[args[1]].out) : NO),
  get: (args) => (getOk ? yes(JSON.stringify({ address: args[1], state: term[args[1]].state })) : NO),
};
H.exec = async (cmd, args) => {
  hcCalls.push(args[0]);
  return cmd === "hc" && HC[args[0]] ? HC[args[0]](args) : { code: 1, stdout: "", stderr: "unexpected " + cmd };
};
const wf = { machinesOf: () => [], refresh: () => refreshed.push("refresh"), cancel: async (on, id, o) => { cancels.push([on, id, o]); return cancelResult; } };
const pr = (repo, number, extra = {}) => ({ repoSlug: repo, number, cwd: "/w/" + repo.split("/")[1], on: null, state: "OPEN", ...extra });
const setup = () => {
  const host = fakeCx();
  const L = new BatchLauncher(host.cx, wf);
  L.models = { values: () => models };
  return { L, ...host };
};
// Fires the one pending watch timer; returns how many timers were armed afterwards.
const tickWatch = async (host) => {
  const t = host.timers.filter((x) => x.kind === "after");
  host.timers.length = 0;
  for (const x of t) await x.fn(host.cx);
  return host.timers.filter((x) => x.kind === "after").length;
};
LAUNCH_JS
)"

@test "launch: one hc run per repo group carries the batch argv; the PRs stay selected and pending" {
  _host "$LAUNCH
    const { L, settle, timers } = setup();
    const prs = [pr('o/a', 1), pr('o/a', 2), pr('o/b', 3)];
    L.selected = new Set(['o/a#1', 'o/a#2', 'o/b#3']);
    L.steps = new Set(['ci']);
    L.launch(prs);
    const during = { launching: L.launching, starting: L.starting };
    await settle();
    const runs = hcRuns.map((r) => r.slice(0, r.indexOf(' -- ')) + ' | ' + r.slice(r.indexOf('pr batch')));
    out({ during, runs, selected: [...L.selected], pending: [...L.pending.keys()], starting: L.starting,
      launching: L.launching, note: L.note, armed: timers.filter((x) => x.kind === 'after').map((x) => x.ms),
      terminals: [L.terminalFor(null, 'o/a'), L.terminalFor(null, 'o/b'), L.terminalFor(null, 'o/c')] });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"during":{"launching":true,"starting":true},"runs":["run --bg --json --cwd /w/a --label otto.repo=o/a --label otto.action=batch --label otto.app=pr | pr batch run --checkout /w/a --prs o/a#1,o/a#2 --steps ci","run --bg --json --cwd /w/b --label otto.repo=o/b --label otto.action=batch --label otto.app=pr | pr batch run --checkout /w/b --prs o/b#3 --steps ci"],"selected":["o/a#1","o/a#2","o/b#3"],"pending":["\u0000o/a","\u0000o/b"],"starting":true,"launching":false,"note":null,"armed":[3000,3000],"terminals":["t1","t2",null]}' ]
}

@test "launch: the form's steps, AI, auto-publish, rebase-behind and model overrides reach the batch argv" {
  _host "$LAUNCH
    const { BATCH_PHASES } = await import(M + '/_lib/model_overrides.js');
    models = { [BATCH_PHASES[0]]: 'opus-x' };
    const { L, settle } = setup();
    L.selected = new Set(['o/a#1']);
    L.steps = new Set(['rebase', 'ci']); L.withAi = new Set(['rebase']); L.autoPublish = true; L.rebaseBehind = true;
    L.launch([pr('o/a', 1)]);
    await settle();
    out({ phase: BATCH_PHASES[0], argv: hcRuns.map((r) => r.slice(r.indexOf('sh pr ') + 3)) });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"phase":"single","argv":["pr --phase-model single=opus-x batch run --checkout /w/a --prs o/a#1 --steps rebase,ci --with-ai rebase --auto-publish ff --rebase behind"]}' ]
}

@test "launch: an hc failure on one repo notes it and still starts the other; a second launch while starting is ignored" {
  _host "$LAUNCH
    runFails['o/a'] = 'hc down';
    const { L, settle } = setup();
    L.selected = new Set(['o/a#1', 'o/b#3']);
    L.steps = new Set(['ci']);
    L.launch([pr('o/a', 1), pr('o/b', 3)]);
    await settle();
    const runsBefore = hcRuns.length;
    L.launch([pr('o/a', 1), pr('o/b', 3)]);
    await settle();
    out({ note: L.note, pending: [...L.pending.keys()], again: hcRuns.length - runsBefore });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"note":"o/a: hc down","pending":["\u0000o/b"],"again":0}' ]
}

@test "launch: nothing runnable notes why and starts nothing" {
  _host "$LAUNCH
    const { L, settle } = setup();
    L.selected = new Set(['o/a#1']);
    L.launch([pr('o/a', 1, { cwd: null })]);
    await settle();
    out({ note: L.note, runs: hcRuns.length, launching: L.launching });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"note":"nothing to start: the PR is already running or has no checkout","runs":0,"launching":false}' ]
}

@test "watch: a run_started line drops the PRs from the selection, clears pending and refreshes the runs" {
  _host "$LAUNCH
    const host = setup(); const { L, settle } = host;
    L.selected = new Set(['o/a#1', 'o/b#3']);
    L.steps = new Set(['ci']);
    L.launch([pr('o/a', 1), pr('o/b', 3)]);
    await settle();
    term.t1.out = 'item_queued\n{\"kind\": \"run_started\"}\n';
    const armed = await tickWatch(host);
    out({ armed, selected: [...L.selected], pending: [...L.pending.keys()], refreshed, hc: hcCalls, note: L.note, pendingPr: L.isPending('o/b#3'), involves: L.involvesPr(pr('o/b', 3)) });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"armed":1,"selected":["o/b#3"],"pending":["\u0000o/b"],"refreshed":["refresh"],"hc":["run","run","read","get","read","get"],"note":null,"pendingPr":true,"involves":true}' ]
}

@test "watch: a live terminal that has not started is looked at again; an ended one without a start returns its last line as a note and keeps the selection" {
  _host "$LAUNCH
    const host = setup(); const { L, settle } = host;
    L.selected = new Set(['o/a#1']);
    L.steps = new Set(['ci']);
    L.launch([pr('o/a', 1)]);
    await settle();
    term.t1.out = 'queued\n';
    const live = await tickWatch(host);
    term.t1.state = 'ended'; term.t1.out = 'queued\nerror: another run holds o/a\n';
    const ended = await tickWatch(host);
    out({ live, ended, selected: [...L.selected], pending: L.pending.size, note: L.note, refreshed, starting: L.starting });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"live":1,"ended":0,"selected":["o/a#1"],"pending":0,"note":"o/a: error: another run holds o/a","refreshed":[],"starting":false}' ]
}

@test "watch: an ended terminal with no output says the batch ended before it started" {
  _host "$LAUNCH
    const host = setup(); const { L, settle } = host;
    L.selected = new Set(['o/a#1']);
    L.steps = new Set(['ci']);
    L.launch([pr('o/a', 1)]);
    await settle();
    term.t1.state = 'ended';
    await tickWatch(host);
    out({ note: L.note });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"note":"o/a: the batch ended before it started"}' ]
}

@test "watch: an unreadable terminal is retried 19 times and given up on at the 20th with a note" {
  _host "$LAUNCH
    const host = setup(); const { L, settle } = host;
    L.selected = new Set(['o/a#1']);
    L.steps = new Set(['ci']);
    L.launch([pr('o/a', 1)]);
    await settle();
    readOk = false;
    const armed = [];
    for (let i = 0; i < 20; i++) armed.push(await tickWatch(host));
    out({ armed: armed.join(','), pending: L.pending.size, note: L.note, selected: [...L.selected] });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"armed":"1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,0","pending":0,"note":"o/a: could not read its terminal t1; check it before starting again","selected":["o/a#1"]}' ]
}

@test "watch: a readable answer resets the unreadable count" {
  _host "$LAUNCH
    const host = setup(); const { L, settle } = host;
    L.selected = new Set(['o/a#1']);
    L.steps = new Set(['ci']);
    L.launch([pr('o/a', 1)]);
    await settle();
    readOk = false;
    for (let i = 0; i < 19; i++) await tickWatch(host);
    readOk = true;
    await tickWatch(host);
    const mid = L.pending.get('\u0000o/a').unreadable;
    readOk = false;
    for (let i = 0; i < 19; i++) await tickWatch(host);
    out({ mid, pending: L.pending.size, note: L.note });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"mid":0,"pending":1,"note":null}' ]
}

@test "fixOne: one step for one PR starts at once and leaves the form and selection alone" {
  _host "$LAUNCH
    const { L, settle } = setup();
    L.steps = new Set(['ci', 'comments']); L.withAi = new Set(['comments']); L.selected = new Set(['o/z#9']);
    const ok = L.fixOne(pr('o/a', 1), { steps: ['rebase'], ai: true });
    await settle();
    const busy = L.fixOne(pr('o/a', 2), { steps: ['ci'], ai: false });
    out({ ok, busy, runs: hcRuns.map((r) => r.slice(r.indexOf('pr batch'))), steps: [...L.steps], withAi: [...L.withAi], selected: [...L.selected], scope: [...L.scope] });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"ok":true,"busy":false,"runs":["pr batch run --checkout /w/a --prs o/a#1 --steps rebase --with-ai rebase"],"steps":["ci","comments"],"withAi":["comments"],"selected":["o/z#9"],"scope":["o/a#1"]}' ]
}

@test "cancel: the confirm decides kill; a refusal becomes the note; dismiss clears the confirm" {
  _host "$LAUNCH
    const { L } = setup();
    L.askCancel('mac', 'R1', true);
    const asked = L.confirm;
    cancelResult = { ok: false, message: 'no such run' };
    await L.cancel('mac', 'R1');
    const a = { cancels: [...cancels], note: L.note, confirm: L.confirm };
    L.note = null; cancels.length = 0; cancelResult = { ok: true, message: 'x' };
    L.askCancel(null, 'R2', false);
    L.dismissCancel();
    await L.cancel(null, 'R2');
    out({ asked, a, b: { cancels, note: L.note } });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"asked":{"key":"mac\u0000R1","kill":true},"a":{"cancels":[["mac","R1",{"kill":true}]],"note":"no such run","confirm":null},"b":{"cancels":[[null,"R2",{}]],"note":null}}' ]
}

@test "applyPreset and reset: a preset selects exactly the keys not pending; reset keeps pending ones" {
  _host "$LAUNCH
    const host = setup(); const { L, settle } = host;
    L.selected = new Set(['o/a#1']); L.steps = new Set(['ci']);
    L.launch([pr('o/a', 1)]);
    await settle();
    L.applyPreset(['o/a#1', 'o/b#2'], { steps: ['rebase'], ai: true, rebaseBehind: true });
    const a = { selected: [...L.selected], steps: [...L.steps], ai: [...L.withAi], behind: L.rebaseBehind };
    L.selected.add('o/b#3');
    const can = L.canClear();
    L.reset();
    out({ a, can, selected: [...L.selected], noteKept: L.note });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"a":{"selected":["o/b#2"],"steps":["rebase"],"ai":["rebase"],"behind":true},"can":true,"selected":[],"noteKept":null}' ]
}

# Workflows over an exec that answers batch status --list / status <id> per machine.
WORKFLOWS="$(cat <<'WF_JS'
const { Workflows } = await import(M + "/workflows.js");
const seen = [];
const run = (id, extra = {}) => ({ id, run_dir: "/s/" + id, started_at: "2026-11-14T10:0" + id.slice(1) + ":00Z", status: "done", active: false, items: 1, repos: ["o/n"], ...extra });
const docOf = (id, keys, active = false) => ({ schema_version: 2, active, run_dir: "/s/" + id, run: { id, status: active ? "running" : "done", steps: ["ci"],
  items: keys.map((key) => ({ key, repo: key.split("#")[0], pr: Number(key.split("#")[1]), status: active ? "running" : "done" })) } });
let lists = { "": [run("R1"), run("R2", { active: true })] };
let docs = { R1: docOf("R1", ["o/n#7"]), R2: docOf("R2", ["o/n#7", "o/n#8"], true) };
let failStatus = null, failList = false;
const json = (v) => ({ code: 0, stdout: JSON.stringify(v), stderr: "" });
// First match wins; no `if` lines (the nesting validator reads this heredoc as shell).
const ANSWERS = [
  [(l) => l.includes("batch status --list"), (o) => (failList ? { code: 1, stdout: "", stderr: "list boom" } : json({ runs: lists[o.on ?? ""] ?? [] }))],
  [(l) => /batch status R\d/.test(l), (o, l) => (failStatus === l.match(/batch status (R\d)/)[1] ? { code: 1, stdout: "", stderr: "status boom" } : json(docs[l.match(/batch status (R\d)/)[1]]))],
  [(l) => l.includes("batch cancel"), () => json({})],
];
H.exec = async (cmd, args, opts = {}) => {
  ({ cmd, args } = peel(cmd, args));
  const line = [cmd, ...args].join(" ");
  seen.push({ line, on: opts.on ?? null });
  const load = cmd === "nproc" || (cmd === "cat" && args[0] === "/proc/loadavg");
  const hit = ANSWERS.find(([match]) => match(line));
  return load ? { code: 1, stdout: "", stderr: "no load" } : hit ? hit[1](opts, line) : { code: 1, stdout: "", stderr: "unexpected " + line };
};
const loadWf = async (targets = [{ on: null, cwd: "/w/box" }]) => {
  const host = fakeCx();
  const w = new Workflows(host.cx, () => targets);
  w.show();
  await host.settle();
  return { w, ...host };
};
WF_JS
)"

@test "workflows: show pulls the run list, then a doc for each active run and each run's repos once" {
  _host "$WORKFLOWS
    const { w, timers } = await loadWf();
    const m = w.machines.get('');
    out({ lines: seen.map((s) => s.line.replace(/--schema-version 2 /, '')), runs: m.runs.map((r) => [r.id, r.active, r.on]),
      docs: [...m.docs.keys()], loaded: m.loaded, error: m.error, every: timers.filter((x) => x.kind === 'every').map((x) => x.ms) });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"lines":["pr batch status --list","pr batch status R1 --full --offline","pr batch status R2 --full --stages --offline"],"runs":[["R1",false,null],["R2",true,null]],"docs":["R1","R2"],"loaded":true,"error":null,"every":[15000,3000]}' ]
}

@test "workflows: a second copy draws from the runs the first read, and one poll serves both timers" {
  _host "$WORKFLOWS
    const first = await loadWf();
    const listCalls = () => seen.filter((s) => s.line.includes('batch status --list')).length;
    const afterFirst = listCalls();
    const second = fakeCx();
    const w2 = new Workflows(second.cx, () => [{ on: null, cwd: '/w/box' }]);
    w2.show();
    await second.settle();
    const afterOpen = listCalls();
    const tick = (host) => host.timers.find((x) => x.kind === 'every' && x.ms === 15000).fn(host.cx);
    await tick(first);
    await first.settle();
    await tick(second);
    await second.settle();
    out({ afterFirst, afterOpen, afterTicks: listCalls(), runs: w2.allRuns().map((r) => r.id) });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"afterFirst":1,"afterOpen":1,"afterTicks":2,"runs":["R2","R1"]}' ]
}

@test "workflows: the active run owns a PR over a newer finished one; activeRuns carries progress; pin overrides" {
  _host "$WORKFLOWS
    const { w } = await loadWf();
    const pick = () => w.docFor('o/n', 7)?.run.id;
    const a = pick();
    w.pin(null, 'R1');
    const b = pick();
    w.pickRun({ on: null, id: 'R1' });
    out({ a, b, unpinned: w.pinned, active: w.activeRuns().map((r) => [r.run.id, r.progress]), item: w.itemFor('o/n', 8)?.key, none: w.itemFor('o/n', 99),
      owner: w.ownerOf('o/n#8')?.run.id, all: w.allRuns().map((r) => r.id) });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"a":"R2","b":"R1","unpinned":null,"active":[["R2",{"done":0,"total":2}]],"item":"o/n#8","none":null,"owner":"R2","all":["R2","R1"]}' ]
}

@test "workflows: a failed doc read keeps the last good doc and reports the error; a failed list reports it and keeps the runs" {
  _host "$WORKFLOWS
    const { w, settle } = await loadWf();
    failStatus = 'R2';
    w.refresh(w.acx); await settle();
    const m = w.machines.get('');
    const a = { docs: [...m.docs.keys()], error: m.error, bar: w.barState().error };
    failStatus = null; failList = true;
    w.refresh(w.acx); await settle();
    out({ a, error: m.error, runs: m.runs.length });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"a":{"docs":["R1","R2"],"error":{"message":"status boom"},"bar":{"message":"status boom"}},"error":{"message":"list boom"},"runs":2}' ]
}

@test "workflows: a refresh while one is in flight runs once more afterwards, not twice at once" {
  _host "$WORKFLOWS
    const { w, settle } = await loadWf();
    seen.length = 0;
    w.refresh(w.acx); w.refresh(w.acx); w.refresh(w.acx);
    await settle(); await new Promise((r) => setTimeout(r, 5)); await settle();
    out({ lists: seen.filter((s) => s.line.includes('--list')).length });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"lists":2}' ]
}

@test "workflows: a machine that leaves the targets is dropped with its pin; cancel passes kill and refreshes" {
  _host "$WORKFLOWS
    let targets = [{ on: null, cwd: '/w/box' }, { on: 'mac', cwd: '/w/r' }];
    lists.mac = [run('R3')]; docs.R3 = docOf('R3', ['o/m#1']);
    const host = fakeCx();
    const w = new Workflows(host.cx, () => targets);
    w.show(); await host.settle();
    const both = [...w.machines.keys()];
    w.pin('mac', 'R3'); await host.settle();
    const res = await w.cancel('mac', 'R3', { kill: true }); await host.settle();
    const cancelLine = seen.filter((s) => s.line.includes('batch cancel')).map((s) => [s.line.replace(/--schema-version 2 /, ''), s.on]);
    targets = [{ on: null, cwd: '/w/box' }];
    w.refresh(host.cx);
    out({ both, res, cancelLine, after: [...w.machines.keys()], pinned: w.pinned });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"both":["","mac"],"res":{"ok":true,"message":"{}"},"cancelLine":[["pr batch cancel --kill R3","mac"]],"after":[""],"pinned":null}' ]
}
