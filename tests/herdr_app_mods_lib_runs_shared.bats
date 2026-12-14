#!/usr/bin/env bats
# _lib/runs_shared.js and the shared mode of createRunStore: the batch runs every copy of the prs
# mod reads once, however many copies are open.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/_lib/runs_shared.js ai/herdr/app/mods/_lib/batch_runs.js

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  LIB="$REPO_ROOT/ai/herdr/app/mods/_lib"
}
teardown() { common_teardown; }

# $1: a script body with `shared` (runs_shared.js), `runs` (batch_runs.js), `clock` (set clock.t to
# move time), `calls` (every exec call, joined), and `mkcx()` (a scheduler that counts redraws).
_run() {
  local runjs="$BATS_TEST_TMPDIR/runs-run.mjs"
  {
    printf 'const shared = await import(%s);\n' "$(node --no-deprecation -p 'JSON.stringify(process.argv[1])' "$LIB/runs_shared.js")"
    printf 'const runs = await import(%s);\n' "$(node --no-deprecation -p 'JSON.stringify(process.argv[1])' "$LIB/batch_runs.js")"
    printf 'const clock = { t: 1000 };\n'
    printf 'const calls = [];\n'
    # `pr batch status --list` answers one active run r1; every other call answers a document
    # that does not parse, which still records the call.
    printf 'const exec = async (cmd, args) => {\n'
    printf '  calls.push([cmd, ...args].join(" "));\n'
    printf '  const list = args.includes("--list");\n'
    printf '  return { code: 0, stdout: list ? JSON.stringify({ runs: [{ id: "r1", active: true }] }) : "{}", stderr: "" };\n'
    printf '};\n'
    printf 'const mkcx = () => { const cx = { n: 0, spawn: (fn) => { cx.last = fn(cx); }, notify: () => { cx.n += 1; } }; return cx; };\n'
    printf '%s\n' "$1"
  } > "$runjs"
  run --separate-stderr node --no-deprecation "$runjs"
}

@test "two copies asking for the shared runs get one machine map" {
  _run 'const b = shared.sharedRuns(() => clock.t);
const again = shared.sharedRuns();
console.log(again === b && again.machines === b.machines && again.watching === b.watching);'
  [ "$status" -eq 0 ]
  [ "$output" = "true" ]
}

@test "a timer tick yields to one that ran within the gap, then runs once it has passed" {
  _run 'const b = shared.sharedRuns(() => clock.t);
const first = b.tick(7500);
clock.t += 7499;
const early = b.tick(7500);
clock.t += 1;
const late = b.tick(7500);
console.log(first, early, late);'
  [ "$status" -eq 0 ]
  [ "$output" = "true false true" ]
}

@test "a change redraws every copy and drops one whose callback throws" {
  _run 'const b = shared.sharedRuns();
const seen = [];
b.subscribe(() => seen.push("panel"));
b.subscribe(() => { throw new Error("closed"); });
b.subscribe(() => seen.push("tab"));
b.changed();
b.changed();
console.log(seen.join(","));'
  [ "$status" -eq 0 ]
  [ "$output" = "panel,tab,panel,tab" ]
}

@test "a copy reads the runs another copy pulled" {
  _run 'const b = shared.sharedRuns();
const local = () => [{ on: null, cwd: "/w" }];
const a = runs.createRunStore({ exec, machinesOf: local, shared: b, acx: mkcx() });
const c = runs.createRunStore({ exec, machinesOf: local, shared: b, acx: mkcx() });
const cx = mkcx();
a.refreshOne(cx, "", { on: null, cwd: "/w" });
await cx.last;
console.log(c.allRuns().map((r) => r.id).join(","), c.anyLoaded(), calls.filter((x) => x.includes("--list")).length);'
  [ "$status" -eq 0 ]
  [ "$output" = "r1 true 1" ]
}

@test "a pull keeps the document another copy pinned" {
  _run 'const b = shared.sharedRuns();
const local = () => [{ on: null, cwd: "/w" }];
const a = runs.createRunStore({ exec, machinesOf: local, shared: b, acx: mkcx() });
const c = runs.createRunStore({ exec, machinesOf: local, shared: b, acx: mkcx() });
c.pinned = { on: null, id: "r2" };
const cx = mkcx();
a.refreshOne(cx, "", { on: null, cwd: "/w" });
await cx.last;
console.log(calls.some((x) => x.includes("status r2 ")));'
  [ "$status" -eq 0 ]
  [ "$output" = "true" ]
}

@test "every joined copy runs its own onPulled with its own context, not the puller's" {
  _run 'const b = shared.sharedRuns();
const local = () => [{ on: null, cwd: "/w" }];
const seen = [];
const a = runs.createRunStore({ exec, machinesOf: local, shared: b, acx: "panel", onPulled: (cx) => seen.push(`a:${cx}`) });
runs.createRunStore({ exec, machinesOf: local, shared: b, acx: "tab", onPulled: (cx) => seen.push(`b:${cx}`) });
const cx = mkcx();
a.refreshOne(cx, "", { on: null, cwd: "/w" });
await cx.last;
console.log(seen.join(","));'
  [ "$status" -eq 0 ]
  [ "$output" = "a:panel,b:tab" ]
}

@test "a pull redraws every copy through the shared subscribers" {
  _run 'const b = shared.sharedRuns();
const local = () => [{ on: null, cwd: "/w" }];
const a = runs.createRunStore({ exec, machinesOf: local, shared: b, acx: mkcx() });
let other = 0;
b.subscribe(() => { other += 1; });
const cx = mkcx();
a.refreshOne(cx, "", { on: null, cwd: "/w" });
await cx.last;
console.log(cx.n, other);'
  [ "$status" -eq 0 ]
  [ "$output" = "1 1" ]
}

@test "pruning one copy's targets keeps a machine another copy still reads" {
  _run 'const b = shared.sharedRuns();
const a = runs.createRunStore({ exec, machinesOf: () => [{ on: null, cwd: "/w" }], shared: b, acx: mkcx() });
runs.createRunStore({ exec, machinesOf: () => [{ on: "host", cwd: "/h" }], shared: b, acx: mkcx() });
const cx = mkcx();
a.refreshOne(cx, "", { on: null, cwd: "/w" });
await cx.last;
a.refreshOne(cx, "host", { on: "host", cwd: "/h" });
await cx.last;
a.prune();
console.log([...b.machines.keys()].sort().join(","));'
  [ "$status" -eq 0 ]
  [ "$output" = ",host" ]
}

@test "Workflows joins the shared runs and its timer tick yields through them" {
  local wf="$REPO_ROOT/ai/herdr/app/mods/prs/workflows.js"
  grep -qF "shared: this.shared," "$wf"
  grep -qF "this.shared.tick(TICK_GAP_MS)" "$wf"
  grep -qF "this.watching = this.shared.watching;" "$wf"
}

@test "a store built without the shared runs keeps its own machine map" {
  _run 'const local = () => [{ on: null, cwd: "/w" }];
const a = runs.createRunStore({ exec, machinesOf: local });
const c = runs.createRunStore({ exec, machinesOf: local });
const cx = mkcx();
a.refreshOne(cx, "", { on: null, cwd: "/w" });
await cx.last;
console.log(a.anyLoaded(), c.anyLoaded());'
  [ "$status" -eq 0 ]
  [ "$output" = "true false" ]
}
