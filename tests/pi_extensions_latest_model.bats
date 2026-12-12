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

@test "two variants on one provider throw naming ids with no repeated provider" {
  run _resolve grok-4.20 '[{"provider":"p","id":"grok-4.20-reasoning"},{"provider":"p","id":"grok-4.20-non-reasoning"}]'
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:"grok-4.20" is ambiguous between ids p/grok-4.20-reasoning, p/grok-4.20-non-reasoning. Pass provider/id.' ]
}

@test "the same id on two providers names the providers once each" {
  run _resolve opus '[{"provider":"alpha","id":"claude-opus-5-5"},{"provider":"beta","id":"claude-opus-5-5"}]'
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:"opus" is ambiguous between providers alpha, beta: alpha/claude-opus-5-5, beta/claude-opus-5-5. Pass provider/id.' ]
}

@test "a family name resolves whatever its case" {
  local requested
  for requested in Opus OPUS-5.5 Claude-Opus-5-5; do
    run _resolve "$requested" '[{"provider":"p","id":"claude-opus-4-9"},{"provider":"p","id":"claude-opus-5-5"}]'
    [ "$status" -eq 0 ]
    [ "$output" = "p/claude-opus-5-5" ]
  done
}

@test "an exact id in another case returns the registry casing" {
  run _resolve GEMINI-4-NEON '[{"provider":"google-vertex","id":"gemini-4-neon"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "empty available throws" {
  run _resolve opus '[]'
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:No models are available to resolve "opus". Pass a provider/id from `pi --list-models`, or omit `model`.' ]
}

@test "a family with no table entry resolves to the one configured model in it" {
  run _resolve gemini '[{"provider":"google-vertex","id":"gemini-4-neon"},{"provider":"xai","id":"grok-4.6"}]' '[{"provider":"google-vertex","id":"gemini-4-neon"},{"provider":"xai","id":"grok-4.6"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "a nickname with no configured match resolves to a lone served candidate" {
  run _resolve gemini '[{"provider":"google-vertex","id":"gemini-4-neon"}]' '[{"provider":"xai","id":"grok-4.6"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "a family with no table entry throws naming two distinct configured models" {
  run _resolve gemini '[{"provider":"google-vertex","id":"gemini-4-neon"},{"provider":"google-vertex","id":"gemini-4-ember"}]' '[{"provider":"google-vertex","id":"gemini-4-neon"},{"provider":"google-vertex","id":"gemini-4-ember"}]'
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:"gemini" matches several configured models: google-vertex/gemini-4-neon, google-vertex/gemini-4-ember. Pass a provider/id from `pi --list-models`, or omit `model`.' ]
}

@test "a configured model Pi does not serve is not a family match" {
  run _resolve gemini '[{"provider":"xai","id":"grok-4.6"}]' '[{"provider":"google-vertex","id":"gemini-4-neon"}]'
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:No available model matches "gemini". Pass a provider/id from `pi --list-models`, or omit `model`.' ]
}

@test "a trailing hyphen-bounded nickname like neon resolves to gemini-4-neon" {
  run _resolve neon '[{"provider":"google-vertex","id":"gemini-4-neon"},{"provider":"xai","id":"grok-4.6"}]' '[]'
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "a configured nickname match beats an unconfigured served candidate" {
  run _resolve neon \
    '[{"provider":"google-vertex","id":"gemini-4-neon"},{"provider":"other","id":"other-neon"}]' \
    '[{"provider":"google-vertex","id":"gemini-4-neon"}]'
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "an ambiguous served nickname throws listing all matching candidates" {
  run _resolve neon \
    '[{"provider":"google-vertex","id":"gemini-4-neon"},{"provider":"other","id":"other-neon"}]' \
    '[]'
  [ "$status" -eq 3 ]
  [[ "$output" == *'"neon"'* ]]
  [[ "$output" == *"google-vertex/gemini-4-neon"* ]]
  [[ "$output" == *"other/other-neon"* ]]
}

@test "a non-boundary substring does not match as a nickname" {
  run _resolve eon '[{"provider":"google-vertex","id":"gemini-4-neon"}]' '[{"provider":"google-vertex","id":"gemini-4-neon"}]'
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:No available model matches "eon". Pass a provider/id from `pi --list-models`, or omit `model`.' ]
}

@test "a user-named gemini resolves to the configured gemini tier" {
  run _subagent gemini "use gemini for this" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "an unknown family version throws" {
  run _resolve opus-9.9 '[{"provider":"p","id":"claude-opus-4-9"}]'
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:No available model matches "opus-9.9". Pass a provider/id from `pi --list-models`, or omit `model`.' ]
}

@test "an unknown id throws" {
  run _resolve mystery-model '[{"provider":"p","id":"claude-opus-4-9"}]'
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:No available model matches "mystery-model". Pass a provider/id from `pi --list-models`, or omit `model`.' ]
}

TIERS_JSON='{"deep":{"provider":"google-vertex","id":"gemini-4-neon","level":"high"},"standard":{"provider":"xai","id":"grok-4.6","level":"high"},"light":{"provider":"google-vertex-claude","id":"claude-haiku-4-5@20251001","level":"low"}}'
AVAILABLE_JSON='[{"provider":"anthropic","id":"claude-opus-4-9"},{"provider":"anthropic","id":"claude-opus-5-5"},{"provider":"google-vertex","id":"gemini-4-neon"},{"provider":"xai","id":"grok-4.6"}]'

# _subagent <requested> <prompt> [available json]
# Prints the resolved model ("undefined" when it inherits), or "ERR:<message>" with exit status 3.
_subagent() {
  node --input-type=module -e "
    const { resolveSubagentModel } = await import('$ROUTER/subagent.ts');
    const { UnresolvedModelError } = await import('$ROUTER/latest.ts');
    const available = process.argv[4] ? JSON.parse(process.argv[4]) : undefined;
    try {
      process.stdout.write(String(resolveSubagentModel(process.argv[1], process.argv[2], JSON.parse(process.argv[3]), available)));
    } catch (error) {
      if (!(error instanceof UnresolvedModelError)) throw error;
      process.stdout.write('ERR:' + error.message);
      process.exit(3);
    }
  " "$1" "$2" "$TIERS_JSON" "${3:-}"
}

@test "a user-named opus resolves to the newest opus Pi serves" {
  run _subagent opus "review these with an opus subagent" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "anthropic/claude-opus-5-5" ]
}

@test "subagent resolves a hyphen-bounded nickname like neon" {
  run _subagent neon "use neon to investigate" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "an article after the verb still counts as naming opus" {
  local prompt
  for prompt in "run an opus subagent" "using the opus"; do
    run _subagent opus "$prompt" "$AVAILABLE_JSON"
    [ "$status" -eq 0 ]
    [ "$output" = "anthropic/claude-opus-5-5" ]
  done
}

@test "a dotted version in the prompt matches the dashed and claude-prefixed spellings" {
  local requested
  for requested in opus-5.5 opus-5-5 claude-opus-5-5; do
    run _subagent "$requested" "use opus 5.5" "$AVAILABLE_JSON"
    [ "$status" -eq 0 ]
    [ "$output" = "anthropic/claude-opus-5-5" ]
  done
}

@test "a versioned opus the prompt did not name rewrites onto the deep tier" {
  run _subagent opus-5.5 "run an opus subagent" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "a negated or incidental opus mention still rewrites onto the deep tier" {
  local prompt
  for prompt in "don't use an opus" "opus was too slow"; do
    run _subagent opus "$prompt" "$AVAILABLE_JSON"
    [ "$status" -eq 0 ]
    [ "$output" = "google-vertex/gemini-4-neon" ]
  done
}

@test "a claude-prefixed id in the prompt counts as naming the model" {
  run _subagent opus "use claude-opus-5-5" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "anthropic/claude-opus-5-5" ]
}

@test "a claude-prefixed id before the word subagent counts as naming the model" {
  run _subagent claude-opus-5-5 "spin up a claude-opus-5-5 subagent" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "anthropic/claude-opus-5-5" ]
}

@test "a claude-and-space spelling with a dotted version counts as naming the model" {
  run _subagent opus-5.5 "use claude opus 5.5" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "anthropic/claude-opus-5-5" ]
}

@test "a bare family with a versioned mention in the prompt resolves to the latest" {
  run _subagent opus "use opus-4.9" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "anthropic/claude-opus-5-5" ]
}

@test "a negated claude-prefixed id still rewrites onto the deep tier" {
  run _subagent claude-opus-5-5 "don't use claude-opus-5-5" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "gemini-cli does not count as naming gemini" {
  run _subagent gemini "run gemini-cli for this" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex-claude/claude-haiku-4-5@20251001" ]
}

@test "no model named in the prompt rewrites onto the tier even with available given" {
  run _subagent opus "review these changes" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "a user-named opus with nothing available throws" {
  run _subagent opus "use opus for this" '[]'
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:No models are available to resolve "opus". Pass a provider/id from `pi --list-models`, or omit `model`.' ]
}

@test "a user-named opus without available stays as written" {
  run _subagent opus "use opus for this"
  [ "$status" -eq 0 ]
  [ "$output" = "opus" ]
}

@test "a bare non-alias id resolves through its exact id" {
  run _subagent gemini-4-neon "review these changes" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "an unknown non-alias id stays unchanged rather than throwing" {
  run _subagent mystery-model "review these changes" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = "mystery-model" ]
}

@test "rewriteSubagentInput throws when one task entry cannot be resolved" {
  run node --input-type=module -e "
    const { rewriteSubagentInput } = await import('$ROUTER/subagent.ts');
    const { UnresolvedModelError } = await import('$ROUTER/latest.ts');
    const input = { tasks: [{ model: 'opus' }, { model: 'opus-9.9' }] };
    try {
      rewriteSubagentInput(input, 'use opus 9.9 and use opus', JSON.parse(process.argv[1]), JSON.parse(process.argv[2]));
    } catch (error) {
      if (!(error instanceof UnresolvedModelError)) throw error;
      process.stdout.write('ERR:' + error.message);
      process.exit(3);
    }
  " "$TIERS_JSON" "$AVAILABLE_JSON"
  [ "$status" -eq 3 ]
  [ "$output" = 'ERR:No available model matches "opus-9.9". Pass a provider/id from `pi --list-models`, or omit `model`.' ]
}

@test "rewriteSubagentInput resolves a named task and tiers the rest" {
  run node --input-type=module -e "
    const { rewriteSubagentInput } = await import('$ROUTER/subagent.ts');
    const input = { tasks: [{ model: 'opus' }, { model: 'grok' }] };
    rewriteSubagentInput(input, 'use opus', JSON.parse(process.argv[1]), JSON.parse(process.argv[2]));
    process.stdout.write(JSON.stringify(input.tasks.map((t) => t.model)));
  " "$TIERS_JSON" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = '["anthropic/claude-opus-5-5","xai/grok-4.6"]' ]
}

_seed_router_tiers() {
  export WORKBENCH_CONFIG_DIR="$BATS_TEST_TMPDIR/config"
  mkdir -p "$WORKBENCH_CONFIG_DIR"
  printf '%s\n' 'models:' '  deep: google-vertex/gemini-4-neon:high' '  standard: xai/grok-4.6:high' '  light: google-vertex-claude/claude-haiku-4-5@20251001:low' '  session: auto' \
    > "$WORKBENCH_CONFIG_DIR/config.yml"
}

# _fire_tool_call <tool name> <user prompt> <registry json> <input json>
# Prints {"result":<handler return>,"input":<input after the call>}.
_fire_tool_call() {
  node --input-type=module -e '
    const { wire: register } = await import(process.argv[1]);
    const handlers = {};
    register({ registerVirtualModel() {}, registerCommand() {}, on(event, fn) { handlers[event] = fn; } });
    await handlers.before_agent_start({ messageType: "user", prompt: process.argv[3], systemPromptOptions: {} });
    const models = JSON.parse(process.argv[4]);
    const ctx = { modelRegistry: { getAvailable: () => models } };
    const input = JSON.parse(process.argv[5]);
    const result = await handlers.tool_call({ toolName: process.argv[2], input }, ctx);
    console.log(JSON.stringify({ result: result ?? null, input }));
  ' -- "$ROUTER/wire.ts" "$1" "$2" "$3" "$4"
}

@test "tool_call sets a named opus to the newest opus the registry serves" {
  _seed_router_tiers
  run _fire_tool_call subagent "use opus for the plan review" \
    '[{"provider":"p","id":"claude-opus-4-6"},{"provider":"p","id":"claude-opus-5-5"},{"provider":"p","id":"claude-opus-4-10"}]' \
    '{"model":"opus"}'
  [ "$status" -eq 0 ]
  [ "$output" = '{"result":null,"input":{"model":"p/claude-opus-5-5"}}' ]
}

@test "tool_call blocks a named opus the registry cannot resolve" {
  _seed_router_tiers
  run _fire_tool_call subagent "use opus for the plan review" '[]' '{"model":"opus"}'
  [ "$status" -eq 0 ]
  [ "$output" = '{"result":{"block":true,"reason":"No models are available to resolve \"opus\". Pass a provider/id from `pi --list-models`, or omit `model`."},"input":{"model":"opus"}}' ]
}

@test "tool_call leaves a non-subagent tool untouched" {
  _seed_router_tiers
  run _fire_tool_call bash "use opus for the plan review" '[]' '{"model":"opus"}'
  [ "$status" -eq 0 ]
  [ "$output" = '{"result":null,"input":{"model":"opus"}}' ]
}

@test "tool_call with no model named still rewrites the alias onto its tier" {
  _seed_router_tiers
  run _fire_tool_call subagent "review the plan" \
    '[{"provider":"p","id":"claude-opus-5-5"}]' '{"model":"opus"}'
  [ "$status" -eq 0 ]
  [ "$output" = '{"result":null,"input":{"model":"google-vertex/gemini-4-neon"}}' ]
}
