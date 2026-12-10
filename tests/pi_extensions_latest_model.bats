#!/usr/bin/env bats
# Named model families resolve to the newest model Pi serves.
# select-on: ai/pi/extensions/model-router/*
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_TEST_TMPDIR/node-compile-cache"
  ROUTER="$REPO_ROOT/ai/pi/extensions/model-router"
}

teardown() {
  common_teardown
}

# _resolve <name> <available json> [configured json]
# Prints the resolved provider/id, or "ERR:<message>" with exit status 3.
_resolve() {
  node --input-type=module -e "
    const { resolveNamedModel, UnresolvedModelError } = await import('$ROUTER/latest.ts');
    try {
      process.stdout.write(resolveNamedModel(process.argv[1], JSON.parse(process.argv[2]), JSON.parse(process.argv[3])));
    } catch (error) {
      if (!(error instanceof UnresolvedModelError)) throw error;
      process.stdout.write('ERR:' + error.message);
      process.exit(3);
    }
  " "$1" "$2" "${3:-[]}"
}

@test "opus resolves to the highest version, comparing numerically" {
  run _resolve opus '[{"provider":"p","id":"claude-opus-4-6"},{"provider":"p","id":"claude-opus-5-5"},{"provider":"p","id":"claude-opus-4-10"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p/claude-opus-5-5" ]
}

@test "opus-4-10 beats opus-4-9 rather than losing as a string" {
  run _resolve opus '[{"provider":"p","id":"claude-opus-4-9"},{"provider":"p","id":"claude-opus-4-10"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p/claude-opus-4-10" ]
}

@test "grok-4.20 beats grok-4.7 rather than losing as a string" {
  run _resolve grok '[{"provider":"p","id":"grok-4.7"},{"provider":"p","id":"grok-4.20"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p/grok-4.20" ]
}

@test "a configured provider wins over a newer id on another provider" {
  run _resolve grok '[{"provider":"xai","id":"grok-4.7"},{"provider":"vertex","id":"grok-4.20"}]' '[{"provider":"xai","id":"grok-4.7"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "xai/grok-4.7" ]
}

@test "configured providers are ignored when no candidate uses one" {
  run _resolve grok '[{"provider":"xai","id":"grok-4.7"},{"provider":"vertex","id":"grok-4.20"}]' '[{"provider":"other","id":"x"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "vertex/grok-4.20" ]
}

@test "an explicit dotted version matches the dashed id" {
  run _resolve opus-4.9 '[{"provider":"p","id":"claude-opus-4-9"},{"provider":"p","id":"claude-opus-4-10"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p/claude-opus-4-9" ]
}

@test "an exact claude id resolves to that id" {
  run _resolve claude-opus-4-9 '[{"provider":"p","id":"claude-opus-4-9"},{"provider":"p","id":"claude-opus-4-10"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p/claude-opus-4-9" ]
}

@test "a dated id loses to the undated alias" {
  run _resolve sonnet '[{"provider":"p","id":"claude-sonnet-4-5-20250929"},{"provider":"p","id":"claude-sonnet-4-5"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p/claude-sonnet-4-5" ]
}

@test "an at-dated id loses to the undated alias" {
  run _resolve haiku '[{"provider":"p","id":"claude-haiku-4-5@20251001"},{"provider":"p","id":"claude-haiku-4-5"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p/claude-haiku-4-5" ]
}

@test "a dated newer version still beats an older undated one" {
  run _resolve sonnet '[{"provider":"p","id":"claude-sonnet-4-5"},{"provider":"p","id":"claude-sonnet-4-6-20260101"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p/claude-sonnet-4-6-20260101" ]
}

@test "a preview loses to the stable id at an equal version" {
  run _resolve gemini-pro '[{"provider":"p","id":"gemini-3-pro-preview"},{"provider":"p","id":"gemini-3-pro"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p/gemini-3-pro" ]
}

@test "an id with no variant suffix beats a suffixed one" {
  run _resolve grok '[{"provider":"p","id":"xai/grok-4.20-reasoning"},{"provider":"p","id":"xai/grok-4.20"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p/xai/grok-4.20" ]
}

@test "a slashed id parses from its last segment" {
  run _resolve grok '[{"provider":"google-vertex-grok","id":"xai/grok-4.20-reasoning"},{"provider":"google-vertex-grok","id":"xai/grok-4.7"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex-grok/xai/grok-4.20-reasoning" ]
}

@test "gemini-flash picks the highest gemini-N-flash" {
  run _resolve gemini-flash '[{"provider":"p","id":"gemini-2.5-flash"},{"provider":"p","id":"gemini-3-flash"},{"provider":"p","id":"gemini-3-pro"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p/gemini-3-flash" ]
}

@test "gemini-pro picks the highest gemini-N-pro" {
  run _resolve gemini-pro '[{"provider":"p","id":"gemini-2.5-pro"},{"provider":"p","id":"gemini-3-pro"},{"provider":"p","id":"gemini-4-flash"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p/gemini-3-pro" ]
}

@test "a non-numeric exact id resolves to its provider/id" {
  run _resolve gemini-4-neon '[{"provider":"google-vertex","id":"gemini-4-neon"},{"provider":"p","id":"claude-opus-4-9"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "a provider/id name resolves exactly" {
  run _resolve p2/claude-opus-4-9 '[{"provider":"p1","id":"claude-opus-4-9"},{"provider":"p2","id":"claude-opus-4-9"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "p2/claude-opus-4-9" ]
}

@test "lowest rank breaks a tie between equal ids" {
  run _resolve opus '[{"provider":"a","id":"claude-opus-5-5","rank":2},{"provider":"b","id":"claude-opus-5-5","rank":1}]'
  [ "$status" -eq 0 ]
  [ "$output" = "b/claude-opus-5-5" ]
}

@test "the same id on two unconfigured providers throws naming both" {
  run _resolve opus '[{"provider":"alpha","id":"claude-opus-5-5"},{"provider":"beta","id":"claude-opus-5-5"}]'
  [ "$status" -eq 3 ]
  [[ "$output" == ERR:* ]]
  [[ "$output" == *"alpha"* ]]
  [[ "$output" == *"beta"* ]]
  [[ "$output" == *'"opus"'* ]]
}

@test "empty available throws" {
  run _resolve opus '[]'
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:No models are available to resolve "opus".' ]
}

@test "an unknown family version throws" {
  run _resolve opus-9.9 '[{"provider":"p","id":"claude-opus-4-9"}]'
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:No available model matches "opus-9.9".' ]
}

@test "an unknown id throws" {
  run _resolve mystery-model '[{"provider":"p","id":"claude-opus-4-9"}]'
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:No available model matches "mystery-model".' ]
}
