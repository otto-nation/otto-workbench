#!/usr/bin/env bats
# Tests for opening a plan or spec, and the branch's session, from the Plans panel (pure over fake herdr deps).
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/_lib/plans_open.js ai/herdr/app/mods/_lib/run_session.js ai/herdr/app/mods/_lib/launch.js

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
}

teardown() {
  common_teardown
}

# _js BODY — runs BODY with o (plans_open.js), out(v), row(over) and fake(opts) in scope.
# fake() returns {calls, d}: d is the deps object; calls.exec / calls.run record what ran.
# `ls` answers `hc ls`; `ask` answers `pr ... target session --json`.
_js() {
  run node --input-type=module -e "
    import * as o from '$REPO_ROOT/ai/herdr/app/mods/_lib/plans_open.js';
    import { peel } from '$REPO_ROOT/tests/herdr_peel.mjs';
    const out = (v) => process.stdout.write(JSON.stringify(v));
    const row = (over = {}) => Object.assign({ key: 'r:plans:a.md', repo: 'r', branch: 'feat/x', worktree: '/w/x',
      sessionBlock: null, planPath: '/w/plans/a.md', specPath: '/w/specs/a.md' }, over);
    const RECIPE = JSON.stringify({ session_id: 'target-abc', name: 'n', cwd: '/w/x' });
    const fake = ({ ls = { code: 0, stdout: '[]', stderr: '' }, ask = { code: 0, stdout: RECIPE, stderr: '' }, panes = [] } = {}) => {
      const calls = { exec: [], run: [] };
      const runReply = { code: 0, stdout: JSON.stringify({ address: 'T1' }), stderr: '' };
      const d = {
        exec: async (cmd, args) => {
          ({ cmd, args } = peel(cmd, args));
          calls.exec.push([cmd].concat(args));
          if (cmd === 'hc' && args[0] === 'ls') return ls;
          if (cmd === 'hc') return runReply;
          return ask;
        },
        run: (name, args) => { calls.run.push([name, args]); },
        panes: () => panes,
        spaces: () => [],
        terminals: () => [{ address: 'T1' }],
        sleep: async () => {},
      };
      return { calls, d };
    };
    $1
  "
}

@test "pagerArgv and findDocArgv: less -R on the file; the lookup is by the document label" {
  _js 'out([o.pagerArgv("/w/plans/a.md"), o.findDocArgv("/w/plans/a.md")])'
  [ "$status" -eq 0 ]
  [ "$output" = '[["less","-R","--","/w/plans/a.md"],["ls","--json","--label","otto.doc=/w/plans/a.md"]]' ]
}

@test "openDoc: a live terminal labelled with the document is brought forward, nothing starts" {
  _js '
    const f = fake({ ls: { code: 0, stdout: JSON.stringify([{ address: "T9", state: "live" }]), stderr: "" } });
    const res = await o.openDoc(f.d, "/w/plans/a.md");
    out([res, f.calls.exec, f.calls.run]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[{"ok":true,"opened":"focused"},[["hc","ls","--json","--label","otto.doc=/w/plans/a.md"]],[["terminal.keep",{"terminal":"T9"}]]]' ]
}

@test "openDoc: with none open it starts the pager in the file's folder and keeps it as a tab" {
  _js '
    const f = fake();
    const res = await o.openDoc(f.d, "/w/plans/a.md");
    out([res, f.calls.exec[1].slice(0, 5), f.calls.exec[1].filter((a) => a.startsWith("otto.")), f.calls.exec[1].slice(-4), f.calls.run]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[{"ok":true,"opened":"started"},["hc","run","--bg","--json","--cwd"],["otto.action=doc","otto.app=pr","otto.doc=/w/plans/a.md"],["less","-R","--","/w/plans/a.md"],[["terminal.keep",{"terminal":"T1"}]]]' ]
}

@test "openDoc: a failed lookup refuses rather than start a second pager" {
  _js '
    const f = fake({ ls: { code: 1, stdout: "", stderr: "hc down" } });
    const res = await o.openDoc(f.d, "/w/plans/a.md");
    out([res, f.calls.exec.length]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[{"ok":false,"message":"could not look for an open document: hc down"},1]' ]
}

@test "openDoc: a second click while the first is pending starts nothing" {
  _js '
    const f = fake();
    const [a, b] = await Promise.all([o.openDoc(f.d, "/w/plans/a.md"), o.openDoc(f.d, "/w/plans/a.md")]);
    out([a.ok, b, f.calls.exec.filter((c) => c[1] === "run").length]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[true,{"ok":true,"opened":"pending"},1]' ]
}

@test "openPlanSession: asks pr in the worktree with both documents attached and starts pr target session --attach" {
  _js '
    const f = fake();
    const res = await o.openPlanSession(f.d, row());
    const started = f.calls.exec.find((c) => c[0] === "hc" && c[1] === "run");
    out([res, f.calls.exec[0], started.slice(started.indexOf("--") + 1)]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[{"ok":true,"opened":"started"},["pr","--branch","feat/x","target","session","--json","--attach","/w/plans/a.md","--attach","/w/specs/a.md"],["pr","target","session","--attach","/w/plans/a.md","--attach","/w/specs/a.md"]]' ]
}

@test "openPlanSession: a spec-only row attaches the one file it has" {
  _js '
    const f = fake();
    await o.openPlanSession(f.d, row({ planPath: null }));
    out(f.calls.exec[0].slice(5));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '["--json","--attach","/w/specs/a.md"]' ]
}

@test "openPlanSession: a row that cannot open says why and runs nothing" {
  _js '
    const f = fake();
    const res = await o.openPlanSession(f.d, row({ sessionBlock: "no worktree holds feat/x" }));
    out([res, f.calls.exec.length, f.calls.run.length]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[{"ok":false,"message":"no worktree holds feat/x"},0,0]' ]
}

@test "openPlanSession: a session already open for the branch is brought forward, not started again" {
  _js '
    const f = fake({ ls: { code: 0, stdout: JSON.stringify([{ address: "T9", state: "live" }]), stderr: "" } });
    const res = await o.openPlanSession(f.d, row());
    out([res, f.calls.exec.filter((c) => c[1] === "run").length, f.calls.run]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[{"ok":true,"opened":"focused"},0,[["terminal.keep",{"terminal":"T9"}]]]' ]
}

@test "openDoc: a remote machine is passed to hc run --on" {
  _js '
    const f = fake();
    const res = await o.openDoc(f.d, "/w/plans/a.md", "box");
    const started = f.calls.exec.find((c) => c[0] === "hc" && c[1] === "run");
    out([res.ok, started.includes("--on"), started.includes("box")]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[true,true,true]' ]
}

@test "openPlanSession: a row.on is passed to pr and hc" {
  _js '
    const f = fake();
    await o.openPlanSession(f.d, row({ on: "box" }));
    const started = f.calls.exec.find((c) => c[0] === "hc" && c[1] === "run");
    out([f.calls.exec[0][0], started.includes("--on"), started.includes("box")]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '["pr",true,true]' ]
}
