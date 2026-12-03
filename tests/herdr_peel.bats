#!/usr/bin/env bats
# Shared peel for herdr exec fakes (workbench-env wrap + launched argv after --).
bats_require_minimum_version 1.5.0
# select-on: tests/herdr_peel.mjs ai/herdr/app/mods/_lib/board_data.js

setup() {
  load 'test_helper'
  common_setup
}
teardown() { common_teardown; }

_peel() {
  run node --input-type=module -e "
    import { peel } from '$REPO_ROOT/tests/herdr_peel.mjs';
    import { toolCall } from '$REPO_ROOT/ai/herdr/app/mods/_lib/board_data.js';
    const out = (v) => process.stdout.write(JSON.stringify(v));
    $1
  "
}

@test "peel: a toolCall wrap of pr is pr board" {
  _peel '
    const w = toolCall({ on: null }, "pr", ["board", "--phase", "list"]);
    out(peel(w.cmd, w.args));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"cmd":"pr","args":["board","--phase","list"]}' ]
}

@test "peel: an isolate wrap yields the inner command" {
  _peel '
    const w = toolCall({ on: "box" }, "pr", ["board"], { isolate: { seconds: 55, memoryMax: "768M" } });
    out(peel(w.cmd, w.args));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"cmd":"pr","args":["board"]}' ]
}

@test "peel: nproc is identity" {
  _peel 'out(peel("nproc", []));'
  [ "$status" -eq 0 ]
  [ "$output" = '{"cmd":"nproc","args":[]}' ]
}

@test "peel: checkTools stays sh -c command -v" {
  _peel '
    const w = toolCall({ on: null }, "sh", ["-c", "command -v pr; command -v gh; command -v wt; true"]);
    out(peel(w.cmd, w.args));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"cmd":"sh","args":["-c","command -v pr; command -v gh; command -v wt; true"]}' ]
}

@test "peel: trailing -- is left as-is" {
  _peel 'out(peel("git", ["check-attr", "--"]));'
  [ "$status" -eq 0 ]
  [ "$output" = '{"cmd":"git","args":["check-attr","--"]}' ]
}

@test "peel: launched argv after -- is peeled" {
  _peel '
    const launched = toolCall({ on: null }, "pr", ["board"]);
    const outer = toolCall({ on: null }, "hc", ["run", "--", launched.cmd, ...launched.args]);
    out(peel(outer.cmd, outer.args));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"cmd":"hc","args":["run","--","pr","board"]}' ]
}
