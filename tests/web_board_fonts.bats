#!/usr/bin/env bats
# Tests for bin/local/sync-web-board-fonts — the brand fonts vendored into the PR board web view.
bats_require_minimum_version 1.5.0
# select-on: bin/local/sync-web-board-fonts ai/herdr/web/public/brand/*

setup() {
  load 'test_helper'
  common_setup
  SYNC="$REPO_ROOT/bin/local/sync-web-board-fonts"
  VENDORED="$REPO_ROOT/ai/herdr/web/public/brand"
  BRAND="$BATS_TEST_TMPDIR/brand"
  # A stand-in brand package holding exactly what is vendored.
  mkdir -p "$BRAND/src"
  cp -R "$VENDORED/fonts" "$BRAND/src/fonts"
  cp "$VENDORED/fonts.css" "$BRAND/src/fonts.css"
}
teardown() { common_teardown; }

@test "sync-web-board-fonts --check: a brand package matching the vendored copy is in sync" {
  run "$SYNC" --check --brand "$BRAND"
  [ "$status" -eq 0 ]
}

@test "sync-web-board-fonts --check: a changed font file is stale (exit 1)" {
  printf 'x' >> "$BRAND/src/fonts/LeagueMonoVariable.woff2"
  run "$SYNC" --check --brand "$BRAND"
  [ "$status" -eq 1 ]
  [[ "$output" == *"stale"* ]]
}

@test "sync-web-board-fonts --check: a changed fonts.css is stale (exit 1)" {
  printf '/* x */\n' >> "$BRAND/src/fonts.css"
  run "$SYNC" --check --brand "$BRAND"
  [ "$status" -eq 1 ]
  [[ "$output" == *"fonts.css"* ]]
}

@test "sync-web-board-fonts: a brand dir without fonts, and a bad flag, exit 2" {
  run "$SYNC" --check --brand "$BATS_TEST_TMPDIR/nope"
  [ "$status" -eq 2 ]
  run "$SYNC" --bogus
  [ "$status" -eq 2 ]
  run "$SYNC" --brand
  [ "$status" -eq 2 ]
}

@test "the vendored brand fonts carry an OFL notice for each licensed family" {
  for f in LeagueSpartan LeagueMono IBMPlex; do
    grep -qi "open font license" "$VENDORED/fonts/OFL-$f.txt"
  done
}
