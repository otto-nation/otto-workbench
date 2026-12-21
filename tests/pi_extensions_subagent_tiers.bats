#!/usr/bin/env bats
# Subagent model names resolve to models.* — rewrite, guidelines, shared parser.
# select-on: ai/pi/extensions/model-router/* ai/pi/extensions/_shared/tiers.ts
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_TEST_TMPDIR/node-compile-cache"
  ROUTER="$REPO_ROOT/ai/pi/extensions/model-router"
  TIERS="$REPO_ROOT/ai/pi/extensions/_shared/tiers.ts"
}

teardown() {
  common_teardown
}

TIERS_JSON='{"deep":{"provider":"google-vertex","id":"gemini-4-neon","level":"high"},"standard":{"provider":"xai","id":"grok-4.6","level":"high"},"light":{"provider":"google-vertex-claude","id":"claude-haiku-4-5@20251001","level":"low"}}'

_resolve() {
  node --input-type=module -e "
    const { resolveSubagentModel } = await import('$ROUTER/subagent.ts');
    const tiers = JSON.parse(process.argv[1]);
    const requested = process.argv[2] === '' ? undefined : process.argv[2];
    const prompt = process.argv[3] ?? '';
    const value = resolveSubagentModel(requested, prompt, tiers);
    process.stdout.write(value === undefined ? 'UNSET' : value);
  " "$TIERS_JSON" "$1" "${2:-}"
}

@test "opus rewrites to models.deep" {
  run _resolve opus
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "grok rewrites to models.standard" {
  run _resolve grok
  [ "$output" = "xai/grok-4.6" ]
}

@test "gemini rewrites to models.light" {
  run _resolve gemini
  [ "$output" = "google-vertex-claude/claude-haiku-4-5@20251001" ]
}

@test "a Superpowers capable tier rewrites to models.deep" {
  run _resolve capable
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "a workbench tier name rewrites to that tier's provider/id" {
  run _resolve deep
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "a provider/id is left alone" {
  run _resolve "google-vertex-claude/claude-opus-5-5"
  [ "$output" = "google-vertex-claude/claude-opus-5-5" ]
}

@test "the user naming opus on this turn keeps opus" {
  run _resolve opus "use opus for the plan review"
  [ "$output" = "opus" ]
}

@test "a workbench tier word in the user prompt still rewrites to models.*" {
  run _resolve deep "do a deep review"
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "standard in the user prompt still rewrites to models.standard" {
  run _resolve standard "follow the standard format"
  [ "$output" = "xai/grok-4.6" ]
}

@test "light in the user prompt still rewrites to models.light" {
  run _resolve light "run a light pass"
  [ "$output" = "google-vertex-claude/claude-haiku-4-5@20251001" ]
}

@test "gemini-cli does not count as naming gemini" {
  run _resolve gemini "run gemini-cli on the tree"
  [ "$output" = "google-vertex-claude/claude-haiku-4-5@20251001" ]
}

@test "do not use opus does not keep the opus shortcut" {
  run _resolve opus "don't use opus"
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "opus was too slow does not keep the opus shortcut" {
  run _resolve opus "opus was too slow"
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "a future versioned opus id rewrites to models.deep" {
  run _resolve opus-5.6
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "a bare gemini-4-neon id is not rewritten to light" {
  run _resolve gemini-4-neon
  [ "$output" = "gemini-4-neon" ]
}

@test "an unset models.deep cannot leak the opus shortcut" {
  run node --input-type=module -e "
    const { resolveSubagentModel } = await import('$ROUTER/subagent.ts');
    const value = resolveSubagentModel('opus', '', {});
    process.stdout.write(value === undefined ? 'UNSET' : value);
  "
  [ "$output" = "UNSET" ]
}

@test "rewrite walks tasks and chain" {
  run node --input-type=module -e "
    const { rewriteSubagentInput } = await import('$ROUTER/subagent.ts');
    const tiers = JSON.parse(process.argv[1]);
    const input = { model: 'opus', tasks: [{ model: 'grok' }], chain: [{ model: 'gemini' }] };
    rewriteSubagentInput(input, '', tiers);
    console.log(JSON.stringify(input));
  " "$TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"google-vertex/gemini-4-neon"'* ]]
  [[ "$output" == *'"model":"xai/grok-4.6"'* ]]
  [[ "$output" == *'"model":"google-vertex-claude/claude-haiku-4-5@20251001"'* ]]
}

@test "vendor grok/opus guidelines are stripped; workbench bullets are kept" {
  run node --input-type=module -e "
    const { isVendorSubagentGuideline, subagentTierGuidelines } = await import('$ROUTER/subagent.ts');
    const vendor = 'Prefer grok for most subagents. gemini is volume/rote; opus is judgement.';
    const pin = 'This session pins subagents to the parent model. Passing grok, gemini, opus is ignored.';
    const ours = subagentTierGuidelines(JSON.parse(process.argv[1])).join('\\n');
    console.log(JSON.stringify({
      vendor: isVendorSubagentGuideline(vendor),
      pin: isVendorSubagentGuideline(pin),
      ours: isVendorSubagentGuideline(ours),
      namesDeep: ours.includes('models.deep'),
      namesOpusTarget: ours.includes('Do not pass opus'),
    }));
  " "$TIERS_JSON"
  [ "$output" = '{"vendor":true,"pin":false,"ours":false,"namesDeep":true,"namesOpusTarget":true}' ]
}

@test "the tier guideline says a user-named model goes in bare and resolves to what Pi serves" {
  run node --input-type=module -e "
    const { subagentTierGuidelines } = await import('$ROUTER/subagent.ts');
    const ours = subagentTierGuidelines(JSON.parse(process.argv[1])).join('\\n');
    console.log(JSON.stringify({
      bare: ours.includes('goes in bare (a family such as \`opus\`, a version such as \`opus-5.5\`, or an id)'),
      newest: ours.includes('resolves it to the newest model Pi serves'),
      passthrough: ours.includes('A \`provider/id\` is passed through unchanged'),
      blocks: ours.includes('blocks the call with a reason'),
      oldContract: ours.includes('workbench/auto') || ours.includes('and fails'),
      preferTiers: ours.includes('prefer the tier'),
    }));
  " "$TIERS_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = '{"bare":true,"newest":true,"passthrough":true,"blocks":true,"oldContract":false,"preferTiers":true}' ]
}

@test "the tier guidelines route mid-conversation model requests to subagent and /otto-handoff, and survive stripping" {
  run node --input-type=module -e "
    const { isVendorSubagentGuideline, subagentTierGuidelines } = await import('$ROUTER/subagent.ts');
    const bullets = subagentTierGuidelines(JSON.parse(process.argv[1]));
    const joined = bullets.join('\\n');
    console.log(JSON.stringify({
      allKept: bullets.every((b) => !isVendorSubagentGuideline(b)),
      isolation: joined.includes('in-thread switch to another vendor'),
      handoff: joined.includes('/otto-handoff <tier|model> [goal]'),
      neonExample: joined.includes('use neon to investigate'),
    }));
  " "$TIERS_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = '{"allKept":true,"isolation":true,"handoff":true,"neonExample":true}' ]
}

@test "parsePartialTiers keeps a tier that names no provider" {
  run node --input-type=module -e "
    const { parsePartialTiers } = await import('$TIERS');
    console.log(JSON.stringify(parsePartialTiers(process.argv[1])));
  " '{"tiers":{"light":{"provider":null,"id":"claude-haiku-4-5","level":null}}}'
  [ "$status" -eq 0 ]
  [ "$output" = '{"light":{"provider":null,"id":"claude-haiku-4-5","level":null}}' ]
}

@test "parseTiers still refuses a missing provider, naming the key" {
  run node --input-type=module -e "
    const { parseTiers } = await import('$TIERS');
    try { parseTiers(process.argv[1]); }
    catch (error) { console.log(error.message); process.exit(3); }
  " '{"tiers":{"deep":{"provider":"anthropic","id":"claude-opus-5-5","level":null},"standard":{"provider":null,"id":"claude-sonnet-5-5","level":null}}}'
  [ "$status" -eq 3 ]
  [[ "$output" == *"set models.standard, models.light in config.yml"* ]]
}

_seed_router_tiers() {
  export WORKBENCH_CONFIG_DIR="$BATS_TEST_TMPDIR/config"
  mkdir -p "$WORKBENCH_CONFIG_DIR"
  printf '%s\n' 'models:' '  deep: google-vertex/gemini-4-neon:high' '  standard: xai/grok-4.6:high' '  light: google-vertex-claude/claude-haiku-4-5@20251001:low' '  session: auto' \
    > "$WORKBENCH_CONFIG_DIR/config.yml"
}

@test "tool_call rewrites a subagent opus model onto models.deep" {
  _seed_router_tiers
  run node --input-type=module -e '
    const { wire: register } = await import(process.argv[1]);
    const handlers = {};
    register({ registerVirtualModel() {}, registerCommand() {}, on(event, fn) { handlers[event] = fn; } });
    const event = {
      messageType: "user",
      prompt: "review the plan",
      systemPromptOptions: {
        selectedTools: ["read", "bash", "subagent"],
        promptGuidelines: ["Prefer grok for most subagents. gemini is volume/rote; opus is judgement."],
      },
    };
    await handlers.before_agent_start(event);
    const input = { model: "opus" };
    await handlers.tool_call({ toolName: "subagent", input }, { modelRegistry: { getAvailable: () => [] } });
    const g = event.systemPromptOptions.promptGuidelines.join("\n");
    console.log(JSON.stringify({ model: input.model, strippedVendor: !g.includes("Prefer grok"), namesDeep: g.includes("models.deep") }));
  ' -- "$ROUTER/wire.ts"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"google-vertex/gemini-4-neon"'* ]]
  [[ "$output" == *'"strippedVendor":true'* ]]
  [[ "$output" == *'"namesDeep":true'* ]]
}

@test "before_agent_start omits subagent tier guidelines when subagent is not an active tool" {
  _seed_router_tiers
  run node --input-type=module -e '
    const { wire: register } = await import(process.argv[1]);
    const handlers = {};
    register({ registerVirtualModel() {}, registerCommand() {}, on(event, fn) { handlers[event] = fn; } });
    const event = {
      messageType: "user",
      prompt: "review the plan",
      systemPromptOptions: {
        selectedTools: ["read", "bash", "edit", "write"],
        promptGuidelines: ["Keep it short."],
      },
    };
    await handlers.before_agent_start(event);
    const g = event.systemPromptOptions.promptGuidelines.join("\n");
    console.log(JSON.stringify({ kept: g.includes("Keep it short."), namesSubagent: g.includes("models.deep") }));
  ' -- "$ROUTER/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"kept":true,"namesSubagent":false}' ]
}

@test "a custom-message turn does not keep the previous user prompt for the escape hatch" {
  _seed_router_tiers
  run node --input-type=module -e '
    const { wire: register } = await import(process.argv[1]);
    const handlers = {};
    register({ registerVirtualModel() {}, registerCommand() {}, on(event, fn) { handlers[event] = fn; } });
    await handlers.before_agent_start({
      messageType: "user",
      prompt: "use opus for the plan review",
      systemPromptOptions: {},
    });
    await handlers.before_agent_start({
      messageType: "custom",
      prompt: "tool result",
      systemPromptOptions: {},
    });
    const input = { model: "opus" };
    await handlers.tool_call({ toolName: "subagent", input }, { modelRegistry: { getAvailable: () => [] } });
    console.log(input.model);
  ' -- "$ROUTER/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/gemini-4-neon" ]
}

@test "a tier read that could not run is retried, not cached as no tiers" {
  local shim="$BATS_TEST_TMPDIR/shim"
  mkdir -p "$shim"
  # Fails the first call (a timeout or failed start under load), then answers.
  cat > "$shim/python3" <<SH
#!/usr/bin/env bash
count_file="$BATS_TEST_TMPDIR/python3-calls"
n=\$(cat "\$count_file" 2>/dev/null || echo 0)
echo \$((n + 1)) > "\$count_file"
[[ "\$n" -eq 0 ]] && exit 1
printf '%s' '{"tiers":$TIERS_JSON}'
SH
  chmod +x "$shim/python3"
  PATH="$shim:$PATH" run node --input-type=module -e '
    const { loadPartialTiers } = await import(process.argv[1]);
    const first = loadPartialTiers();
    const second = loadPartialTiers();
    const third = loadPartialTiers();
    console.log(JSON.stringify([Object.keys(first), Object.keys(second), Object.keys(third)]));
  ' -- "$TIERS"
  [ "$status" -eq 0 ]
  [ "$output" = '[[],["deep","standard","light"],["deep","standard","light"]]' ]
  [ "$(cat "$BATS_TEST_TMPDIR/python3-calls")" = "2" ]
}

@test "a successful empty tier read is cached, not re-spawned" {
  local shim="$BATS_TEST_TMPDIR/shim"
  mkdir -p "$shim"
  cat > "$shim/python3" <<SH
#!/usr/bin/env bash
count_file="$BATS_TEST_TMPDIR/python3-calls"
n=\$(cat "\$count_file" 2>/dev/null || echo 0)
echo \$((n + 1)) > "\$count_file"
printf '%s' '{"tiers":{}}'
SH
  chmod +x "$shim/python3"
  PATH="$shim:$PATH" run node --input-type=module -e '
    const { loadPartialTiers } = await import(process.argv[1]);
    loadPartialTiers(); loadPartialTiers(); loadPartialTiers();
  ' -- "$TIERS"
  [ "$status" -eq 0 ]
  [ "$(cat "$BATS_TEST_TMPDIR/python3-calls")" = "1" ]
}

@test "a failover read that could not run is retried, not cached as empty" {
  local shim="$BATS_TEST_TMPDIR/shim"
  mkdir -p "$shim"
  cat > "$shim/python3" <<SH
#!/usr/bin/env bash
count_file="$BATS_TEST_TMPDIR/python3-calls"
n=\$(cat "\$count_file" 2>/dev/null || echo 0)
echo \$((n + 1)) > "\$count_file"
[[ "\$n" -eq 0 ]] && exit 1
printf '%s' '{"backups":{"deep":[{"provider":"xai","id":"grok-4.6","level":"high"}]},"failover_markers":{"non_trigger":"a","quota":"b","provider_error":"c"}}'
SH
  chmod +x "$shim/python3"
  PATH="$shim:$PATH" run node --input-type=module -e '
    const { loadFailover } = await import(process.argv[1]);
    const r = [loadFailover(), loadFailover(), loadFailover()];
    console.log(JSON.stringify(r.map((c) => [Object.keys(c.backups), c.markers === undefined ? null : c.markers.quota])));
  ' -- "$TIERS"
  [ "$status" -eq 0 ]
  [ "$output" = '[[[],null],[["deep"],"b"],[["deep"],"b"]]' ]
  [ "$(cat "$BATS_TEST_TMPDIR/python3-calls")" = "2" ]
}
