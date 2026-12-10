#!/usr/bin/env bats
# _lib/board_shared.js: the board store and pull bookkeeping every copy of the prs mod shares.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/_lib/board_shared.js ai/herdr/app/mods/_lib/board_store.js

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  LIB="$REPO_ROOT/ai/herdr/app/mods/_lib"
}
teardown() { common_teardown; }

# $1: a script body with `b` (sharedBoard), `shared` (the module) and `clock` (set clock.t to move time).
_run() {
  local runjs="$BATS_TEST_TMPDIR/shared-run.mjs"
  {
    printf 'const shared = await import(%s);\n' "$(node --no-deprecation -p 'JSON.stringify(process.argv[1])' "$LIB/board_shared.js")"
    printf 'const clock = { t: 1000 };\n'
    printf 'const b = shared.sharedBoard(async () => ({ code: 0, stdout: "", stderr: "" }), () => clock.t);\n'
    printf '%s\n' "$1"
  } > "$runjs"
  run --separate-stderr node --no-deprecation "$runjs"
}

@test "two copies asking for the board get one store" {
  _run 'const again = shared.sharedBoard(async () => null);
console.log(again === b && again.store === b.store);'
  [ "$status" -eq 0 ]
  [ "$output" = "true" ]
}

@test "a timer tick yields to a pull of the same kind that is running" {
  _run 'const first = b.claim("full", 90000);
const second = b.claim("full", 90000);
console.log(typeof first, second);'
  [ "$status" -eq 0 ]
  [ "$output" = "function null" ]
}

@test "a timer tick yields to a pull that finished within the gap, then runs once it has passed" {
  _run 'b.claim("full", 90000)();
clock.t += 89999;
const early = b.claim("full", 90000);
clock.t += 1;
const late = b.claim("full", 90000);
console.log(early, typeof late);'
  [ "$status" -eq 0 ]
  [ "$output" = "null function" ]
}

@test "a manual pull runs while another is in flight, and kinds do not block each other" {
  _run 'b.claim("full", 90000);
const manual = b.claim("full");
const listing = b.claim("listing", 7500);
console.log(typeof manual, typeof listing);'
  [ "$status" -eq 0 ]
  [ "$output" = "function function" ]
}

@test "a change redraws every copy and drops one whose callback throws" {
  _run 'const seen = [];
b.subscribe(() => seen.push("panel"));
b.subscribe(() => { throw new Error("closed"); });
b.subscribe(() => seen.push("tab"));
b.changed();
b.changed();
console.log(seen.join(","));'
  [ "$status" -eq 0 ]
  [ "$output" = "panel,tab,panel,tab" ]
}
