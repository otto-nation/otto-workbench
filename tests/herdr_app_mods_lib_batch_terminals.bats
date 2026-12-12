#!/usr/bin/env bats
# _lib/batch_terminals.js and _lib/batch_runs.js: batch orchestration with no view, as a web
# board would drive it. The mod's own behaviour is pinned in herdr_app_mods_prs_batch_orchestration.bats.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/_lib/*.js tests/herdr_peel.mjs

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  LIB="$REPO_ROOT/ai/herdr/app/mods/_lib"
}
teardown() { common_teardown; }

# $1: a script body with `T` (batch_terminals), `R` (batch_runs), `hc` (hc calls), `term`, `fake(answer?)`.
# The body is a file path, not interpolated into -e. node --no-deprecation: DEP0205 on node 26.
_run() {
  local runjs="$BATS_TEST_TMPDIR/orch-run.mjs"
  {
    printf 'const T = await import(%s);\n' "$(node --no-deprecation -p 'JSON.stringify(process.argv[1])' "$LIB/batch_terminals.js")"
    printf 'const R = await import(%s);\n' "$(node --no-deprecation -p 'JSON.stringify(process.argv[1])' "$LIB/batch_runs.js")"
    printf '%s\n' \
      'const hc = [], term = {}; let n = 0, readOk = true;' \
      'const pr = (repo, number) => ({ repoSlug: repo, number, cwd: "/w/" + repo.split("/")[1], on: null });' \
      'const exec = async (cmd, args) => {' \
      '  if (cmd !== "hc") return { code: 1, stdout: "", stderr: "unexpected " + cmd };' \
      '  hc.push(args[0]);' \
      '  if (args[0] === "run") { const a = "t" + (++n); term[a] = { out: "", state: "live" }; return { code: 0, stdout: JSON.stringify({ address: a }), stderr: "" }; }' \
      '  if (args[0] === "read") return readOk ? { code: 0, stdout: term[args[1]].out, stderr: "" } : { code: 1, stdout: "", stderr: "" };' \
      '  if (args[0] === "get") return { code: 0, stdout: JSON.stringify({ address: args[1], state: term[args[1]].state }), stderr: "" };' \
      '  return { code: 1, stdout: "", stderr: "" };' \
      '};' \
      "const body = new (async () => {}).constructor('T', 'R', 'hc', 'term', 'pr', 'exec', 'setReadOk', $(node_body_read 2));" \
      'await body(T, R, hc, term, pr, exec, (v) => { readOk = v; });'
  } > "$runjs"
  run node --no-deprecation "$runjs" "$(node_body "$1")"
}

@test "terminals: startBatches reports each started group as it starts and the PRs of a group hc refused by repo" {
  _run '
    const started = [];
    const failing = async (cmd, args) => (args[0] === "run" && args.includes("otto.repo=o/b") ? { code: 1, stdout: "", stderr: "hc down" } : exec(cmd, args));
    const r = await T.startBatches({ exec: failing, prs: [pr("o/a", 1), pr("o/b", 2)], form: { steps: ["ci"] }, onStarted: (s) => started.push(s) });
    process.stdout.write(JSON.stringify({ started, errors: r.errors }));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"started":[{"tk":"\u0000o/a","terminal":"t1","repo":"o/a","keys":["o/a#1"]}],"errors":["o/b: hc down"]}' ]
}

@test "terminals: nothing runnable is one error and starts nothing" {
  _run '
    const r = await T.startBatches({ exec, prs: [{ ...pr("o/a", 1), cwd: null }], form: { steps: ["ci"] }, onStarted: () => hc.push("started") });
    process.stdout.write(JSON.stringify({ errors: r.errors, hc }));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"errors":["nothing to start: the PR is already running or has no checkout"],"hc":[]}' ]
}

@test "terminals: look follows a terminal until its run starts, then releases the PRs" {
  _run '
    const t = T.createLaunchTracker();
    await T.startBatches({ exec, prs: [pr("o/a", 1)], form: { steps: ["ci"] }, onStarted: (s) => t.add(s) });
    const tk = T.termKey(null, "o/a");
    const before = [t.isPending("o/a#1"), t.isPending("o/a#9"), t.terminalFor(null, "o/a")];
    const wait = await t.look(exec, tk);
    term.t1.out = "item_queued\n{\"kind\": \"run_started\"}\n";
    const done = await t.look(exec, tk);
    process.stdout.write(JSON.stringify({ before, wait, done, after: [t.isPending("o/a#1"), t.terminalFor(null, "o/a")], gone: await t.look(exec, tk) }));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"before":[true,false,"t1"],"wait":{"again":true},"done":{"again":false,"started":true,"keys":["o/a#1"],"note":null},"after":[false,"t1"],"gone":null}' ]
}

@test "terminals: an ended terminal that never started reports its last line; an unreadable one is given up on at MAX_UNREADABLE" {
  _run '
    const t = T.createLaunchTracker();
    await T.startBatches({ exec, prs: [pr("o/a", 1), pr("o/b", 2)], form: { steps: ["ci"] }, onStarted: (s) => t.add(s) });
    term.t1.state = "ended"; term.t1.out = "queued\nerror: locked\n";
    const ended = await t.look(exec, T.termKey(null, "o/a"));
    setReadOk(false);
    let last, looks = 0;
    do { last = await t.look(exec, T.termKey(null, "o/b")); looks += 1; } while (last.again);
    process.stdout.write(JSON.stringify({ ended, looks, last, max: T.MAX_UNREADABLE }));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"ended":{"again":false,"started":false,"keys":["o/a#1"],"note":"o/a: error: locked"},"looks":20,"last":{"again":false,"started":false,"keys":["o/b#2"],"note":"o/b: could not read its terminal t2; check it before starting again"},"max":20}' ]
}

# Runs: an exec answering `pr batch status --list` / `status <id>` / `cancel`.
RUNS_EXEC='
  const run = (id, extra = {}) => ({ id, run_dir: "/s/" + id, started_at: "2026-11-14T10:0" + id.slice(1) + ":00Z", status: "done", active: false, items: 1, repos: ["o/n"], ...extra });
  const doc = (id, keys) => ({ schema_version: 2, active: false, run_dir: "/s/" + id, run: { id, status: "done", steps: ["ci"], items: keys.map((key) => ({ key, repo: key.split("#")[0], pr: Number(key.split("#")[1]), status: "done" })) } });
  const seen = [];
  const json = (v) => ({ code: 0, stdout: JSON.stringify(v), stderr: "" });
  const prExec = async (cmd, args, opts = {}) => {
    const full = args.join(" "); const line = full.slice(full.indexOf("sh pr ") + 6);
    seen.push(line.replace("--schema-version 2 ", ""));
    if (line.includes("status --list")) return json({ runs: [run("R1"), run("R2", { active: true })] });
    if (line.includes("status R1")) return json(doc("R1", ["o/n#7"]));
    if (line.includes("status R2")) return json(doc("R2", ["o/n#7", "o/n#8"]));
    return json({});
  };
  const cx = { spawn: (fn) => fn(cx), notify: () => {} };
'

@test "runs: a store pulls on a view-free scheduler, picks the owner of a PR and toggles the pin" {
  _run "$RUNS_EXEC"'
    const pulled = [];
    const store = R.createRunStore({ exec: prExec, machinesOf: () => [{ on: null, cwd: "/w/box" }], onPulled: (_, m) => pulled.push(m.runs.length) });
    store.prune();
    store.refreshOne(cx, "", { on: null, cwd: "/w/box" });
    await new Promise((r) => setTimeout(r, 20));
    const owner = store.ownerOf("o/n#7").run.id;
    const pin = store.pickPin({ on: null, id: "R1" });
    store.pinned = pin;
    const pinnedOwner = store.ownerOf("o/n#7").run.id;
    process.stdout.write(JSON.stringify({ seen, pulled, owner, pin, pinnedOwner, again: store.pickPin({ on: null, id: "R1" }),
      active: store.activeRuns().map((r) => [r.run.id, r.progress]), bar: store.barRun().run.id }));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"seen":["batch status --list","batch status R1 --full --offline","batch status R2 --full --stages --offline"],"pulled":[2],"owner":"R2","pin":{"on":null,"id":"R1"},"pinnedOwner":"R1","again":null,"active":[["R2",{"done":2,"total":2}]],"bar":"R1"}' ]
}

@test "runs: a pr that rejects --stages is read again without it" {
  _run "$RUNS_EXEC"'
    const old = async (cmd, args, opts) => {
      const full = args.join(" ");
      if (!full.includes("--stages")) return prExec(cmd, args, opts);
      seen.push("rejected " + full.slice(full.indexOf("sh pr ") + 6).replace("--schema-version 2 ", ""));
      return { code: 2, stdout: "", stderr: "pr: unrecognized arguments: --stages" };
    };
    const store = R.createRunStore({ exec: old, machinesOf: () => [{ on: null, cwd: "/w/box" }] });
    store.prune();
    store.refreshOne(cx, "", { on: null, cwd: "/w/box" });
    await new Promise((r) => setTimeout(r, 20));
    process.stdout.write(JSON.stringify({ seen, owner: store.ownerOf("o/n#8").run.id, error: [...store.machines.values()][0].error }));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"seen":["batch status --list","batch status R1 --full --offline","rejected batch status R2 --full --stages --offline","batch status R2 --full --offline"],"owner":"R2","error":null}' ]
}

@test "runs: cancel runs pr batch cancel with --kill only when asked" {
  _run "$RUNS_EXEC"'
    const store = R.createRunStore({ exec: prExec, machinesOf: () => [] });
    const a = await store.cancel(null, "R1");
    const b = await store.cancel(null, "R2", { kill: true });
    process.stdout.write(JSON.stringify({ a, b, seen }));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"a":{"ok":true,"message":"{}"},"b":{"ok":true,"message":"{}"},"seen":["batch cancel R1","batch cancel --kill R2"]}' ]
}

@test "runs: an active run owns a PR over a newer finished one" {
  _run "$RUNS_EXEC"'
    const swapped = async (cmd, args, opts) => {
      const full = args.join(" ");
      return full.includes("status --list") ? json({ runs: [run("R2"), run("R1", { active: true })] }) : prExec(cmd, args, opts);
    };
    const store = R.createRunStore({ exec: swapped, machinesOf: () => [{ on: null, cwd: "/w/box" }] });
    store.prune();
    store.refreshOne(cx, "", { on: null, cwd: "/w/box" });
    await new Promise((r) => setTimeout(r, 20));
    process.stdout.write(JSON.stringify({ owner: store.ownerOf("o/n#7").run.id, all: store.allRuns().map((r) => r.id) }));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"owner":"R1","all":["R2","R1"]}' ]
}
