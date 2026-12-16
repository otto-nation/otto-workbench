#!/usr/bin/env bats
# Tests for model-router vendor classification, vendor-coherent routing, and phase-boundary offers.
# select-on: ai/pi/extensions/model-router/* ai/pi/extensions/_shared/tiers.ts

bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  ROUTER="$REPO_ROOT/ai/pi/extensions/model-router"
}

teardown() {
  common_teardown
}

_vendor_of() {
  node --input-type=module -e "
    const { vendorOf } = await import('$ROUTER/vendor.ts');
    const result = vendorOf(JSON.parse(process.argv[1]));
    process.stdout.write(result === undefined ? 'UNDEFINED' : result);
  " "$1"
}

_session_vendor() {
  node --input-type=module -e "
    const { sessionVendor, latestSuccessfulAssistant } = await import('$ROUTER/vendor.ts');
    const entries = JSON.parse(process.argv[1]);
    console.log(JSON.stringify({
      vendor: sessionVendor(entries) ?? null,
      latest: latestSuccessfulAssistant(entries) ?? null,
    }));
  " "$1"
}

@test "vendorOf classifies Anthropic providers and Claude model ids" {
  local spec
  for spec in \
    '{"provider":"anthropic","id":"claude-sonnet-5-5"}' \
    '{"provider":"google-vertex-claude","id":"claude-haiku-5-5"}' \
    '{"provider":"openrouter","id":"anthropic/claude-opus-5-5"}' \
    '{"provider":"bedrock","id":"us.anthropic.claude-sonnet-4-5-20250929-v1:0"}' \
    '{"provider":"bedrock","id":"arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.anthropic.claude-opus-4-6-v1"}' \
    '{"provider":"custom","id":"claude-opus-5-5"}'
  do
    run _vendor_of "$spec"
    [ "$status" -eq 0 ]
    [ "$output" = "anthropic" ]
  done
}

@test "vendorOf classifies Google provider and Gemini ids, but not non-Gemini vertex models" {
  run _vendor_of '{"provider":"google","id":"future-model"}'
  [ "$status" -eq 0 ]
  [ "$output" = "google" ]

  run _vendor_of '{"provider":"google-vertex","id":"gemini-4-neon"}'
  [ "$status" -eq 0 ]
  [ "$output" = "google" ]

  run _vendor_of '{"provider":"openrouter","id":"google/gemini-3-pro"}'
  [ "$status" -eq 0 ]
  [ "$output" = "google" ]

  run _vendor_of '{"provider":"google-vertex","id":"meta/llama-4-maverick"}'
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/meta/llama-4-maverick" ]
}

@test "vendorOf classifies xAI and OpenAI providers and model ids" {
  local spec
  for spec in \
    '{"provider":"xai","id":"grok-4.6"}' \
    '{"provider":"google-vertex-grok","id":"xai/grok-4.20-reasoning"}'
  do
    run _vendor_of "$spec"
    [ "$status" -eq 0 ]
    [ "$output" = "xai" ]
  done

  for spec in \
    '{"provider":"openai","id":"o3"}' \
    '{"provider":"openai-codex","id":"codex-1"}' \
    '{"provider":"azure-openai","id":"gpt-5.4"}' \
    '{"provider":"openrouter","id":"openai/gpt-5.4"}'
  do
    run _vendor_of "$spec"
    [ "$status" -eq 0 ]
    [ "$output" = "openai" ]
  done
}

@test "vendorOf returns undefined for workbench/auto" {
  run _vendor_of '{"provider":"workbench","id":"auto"}'
  [ "$status" -eq 0 ]
  [ "$output" = "UNDEFINED" ]
}

@test "vendorOf treats two unknown models on one provider as distinct vendors" {
  run _vendor_of '{"provider":"local","id":"Qwen-3"}'
  [ "$status" -eq 0 ]
  local first="$output"

  run _vendor_of '{"provider":"local","id":"Llama-4"}'
  [ "$status" -eq 0 ]
  local second="$output"

  [ "$first" = "local/qwen-3" ]
  [ "$second" = "local/llama-4" ]
  [ "$first" != "$second" ]
}

@test "vendorOf matches model id prefixes on boundaries only" {
  run _vendor_of '{"provider":"custom","id":"myclaude-1"}'
  [ "$status" -eq 0 ]
  [ "$output" = "custom/myclaude-1" ]

  run _vendor_of '{"provider":"custom","id":"mygemini-4"}'
  [ "$status" -eq 0 ]
  [ "$output" = "custom/mygemini-4" ]
}

@test "sessionVendor returns null on an empty or user-only branch" {
  run _session_vendor '[]'
  [ "$status" -eq 0 ]
  [ "$output" = '{"vendor":null,"latest":null}' ]

  run _session_vendor '[{"type":"message","message":{"role":"user","content":"hi"}}]'
  [ "$status" -eq 0 ]
  [ "$output" = '{"vendor":null,"latest":null}' ]
}

@test "sessionVendor skips error and aborted assistant turns and handles both entry and message shapes" {
  local entries='[
    {"type":"message","message":{"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"error"}},
    {"type":"message","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"aborted"}},
    {"type":"message","message":{"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"stop"}},
    {"type":"message","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"toolUse"}},
    {"type":"message","message":{"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"error"}},
    {"type":"message","message":{"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"aborted"}}
  ]'
  run _session_vendor "$entries"
  [ "$status" -eq 0 ]
  [ "$output" = '{"vendor":"google","latest":{"provider":"google-vertex","id":"gemini-4-neon"}}' ]

  local raw='[
    {"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"error"},
    {"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"stop"},
    {"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"stop"},
    {"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"error"}
  ]'
  run _session_vendor "$raw"
  [ "$status" -eq 0 ]
  [ "$output" = '{"vendor":"google","latest":{"provider":"google-vertex","id":"gemini-4-neon"}}' ]
}

# Incident 01a2661a tier set: deep=google, standard=anthropic, light=anthropic.
INCIDENT_TIERS_JSON='{"deep":{"provider":"google-vertex","id":"gemini-4-neon","level":"high"},"standard":{"provider":"google-vertex-claude","id":"claude-sonnet-5-5","level":"medium"},"light":{"provider":"google-vertex-claude","id":"claude-haiku-5-5","level":"low"}}'
ALL_CLAUDE_TIERS_JSON='{"deep":{"provider":"google-vertex-claude","id":"claude-opus-5-5","level":"high"},"standard":{"provider":"google-vertex-claude","id":"claude-sonnet-5-5","level":"medium"},"light":{"provider":"google-vertex-claude","id":"claude-haiku-5-5","level":"low"}}'

EDIT_CODE='{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"toolUse","content":[{"type":"toolCall","id":"e1","name":"edit","arguments":{"path":"src/app.py"}}]}'
EDIT_CODE_OK='{"role":"toolResult","toolCallId":"e1","isError":false,"content":[]}'
CLAUDE_REPLY='{"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"stop","content":[{"type":"text","text":"ok"}]}'
SKILL_COMMAND='{"role":"user","content":"<skill name=\"brainstorming\" location=\"/s/brainstorming/SKILL.md\">\nbody\n</skill>"}'

_route_vendor() {
  node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const tiers = JSON.parse(process.argv[2]);
    const requests = JSON.parse(process.argv[3]);
    const startModel = process.argv[4] ? JSON.parse(process.argv[4]) : null;
    const branchEntries = process.argv[5] ? JSON.parse(process.argv[5]) : [];
    let definition;
    const handlers = {};
    wire(
      {
        registerVirtualModel(d) { definition = d; },
        on(event, fn) { handlers[event] = fn; },
        registerCommand() {},
        async setModel() { return true; },
        setThinkingLevel() {},
        sendUserMessage() {},
      },
      {
        loadTiers: () => tiers,
        loadPartialTiers: () => tiers,
        planFileTest: () => () => false,
        mutatingBashTest: () => () => false,
      },
    );
    const notices = [];
    const ui = {
      setStatus() {},
      notify(msg, level) { notices.push({ msg, level }); },
    };
    const ctx = {
      cwd: "/tmp",
      ui,
      model: startModel ?? { provider: "workbench", id: "auto" },
      sessionManager: { getEntries: () => branchEntries, getBranch: () => branchEntries },
      modelRegistry: {
        find(provider, id) {
          return { provider, id, contextWindow: id.includes("haiku") ? 200000 : 1000000 };
        },
      },
    };
    if (startModel && handlers.session_start) {
      await handlers.session_start({ type: "session_start", reason: "startup" }, ctx);
    }
    const startNotices = notices.splice(0);
    const routes = [];
    for (const req of requests) {
      try {
        const res = await definition.route({ thinkingLevel: "medium", messages: [], ...req }, ctx);
        routes.push({
          model: `${res.model.provider}/${res.model.id}`,
          thinkingLevel: res.thinkingLevel,
          state: res.state ?? null,
        });
      } catch (error) {
        routes.push({ error: error.message });
      }
    }
    console.log(JSON.stringify({ startNotices, routes, routeNotices: notices }));
  ' -- "$ROUTER/wire.ts" "$1" "$2" "${3:-}" "${4:-}"
}

@test "incident 01a2661a regression: Google-pinned branch flipping to building stays on gemini-4-neon" {
  local req="[{\"reason\":\"continuation\",\"state\":{\"phase\":\"planning\"},\"messages\":[$EDIT_CODE,$EDIT_CODE_OK]}]"
  run _route_vendor "$INCIDENT_TIERS_JSON" "$req"
  [ "$status" -eq 0 ]
  node --input-type=module -e '
    const out = JSON.parse(process.argv[1]);
    if (out.routes[0].model !== "google-vertex/gemini-4-neon") process.exit(11);
    if (out.routes[0].state?.phase !== "building") process.exit(12);
  ' "$output"
}

@test "Claude-pinned branch flipping to planning stays on Claude while storing phase planning" {
  local req="[{\"reason\":\"user\",\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]}]"
  run _route_vendor "$INCIDENT_TIERS_JSON" "$req"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"google-vertex-claude/claude-sonnet-5-5"'* ]]
  [[ "$output" == *'"state":{"phase":"planning"}'* ]]
}

@test "all-Claude tier set still routes planning to deep and building to standard" {
  local opus_edit='{"role":"assistant","provider":"google-vertex-claude","model":"claude-opus-5-5","stopReason":"toolUse","content":[{"type":"toolCall","id":"e2","name":"edit","arguments":{"path":"src/app.py"}}]}'
  local opus_ok='{"role":"toolResult","toolCallId":"e2","isError":false,"content":[]}'
  local req="[{\"reason\":\"user\",\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]},{\"reason\":\"continuation\",\"state\":{\"phase\":\"planning\"},\"messages\":[$CLAUDE_REPLY,$opus_edit,$opus_ok]}]"
  run _route_vendor "$ALL_CLAUDE_TIERS_JSON" "$req"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"google-vertex-claude/claude-opus-5-5","thinkingLevel":"high","state":{"phase":"planning"}'* ]]
  [[ "$output" == *'"model":"google-vertex-claude/claude-sonnet-5-5","thinkingLevel":"medium","state":{"phase":"building"}'* ]]
  [[ "$output" == *'"routeNotices":[]'* ]]
}

@test "direct compaction on a Google-pinned branch with a Claude light tier stays on Google" {
  local req="[{\"reason\":\"direct\",\"previous\":{\"model\":{\"provider\":\"google-vertex\",\"id\":\"gemini-4-neon\",\"contextWindow\":1000000},\"thinkingLevel\":\"high\"},\"messages\":[$EDIT_CODE]}]"
  run _route_vendor "$INCIDENT_TIERS_JSON" "$req"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"google-vertex/gemini-4-neon"'* ]]
  [[ "$output" == *'"routeNotices":[]'* ]]
}

@test "turn 0 with an empty branch uses the decided tier regardless of vendor" {
  local req="[{\"reason\":\"user\",\"messages\":[$SKILL_COMMAND]}]"
  run _route_vendor "$INCIDENT_TIERS_JSON" "$req"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"google-vertex/gemini-4-neon"'* ]]
}

@test "a failed model of another vendor is not kept on retry" {
  local req="[{\"reason\":\"retry\",\"state\":{\"phase\":\"building\"},\"failed\":{\"model\":{\"provider\":\"google-vertex-claude\",\"id\":\"claude-sonnet-5-5\"},\"thinkingLevel\":\"medium\"},\"messages\":[$EDIT_CODE]}]"
  run _route_vendor "$INCIDENT_TIERS_JSON" "$req"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"google-vertex/gemini-4-neon"'* ]]
}

@test "no same-vendor tier falls back to previous, and throws naming /otto-handoff when previous is absent" {
  local xai_msg='{"role":"assistant","provider":"xai","model":"grok-4.6","stopReason":"stop","content":[]}'
  local with_prev="[{\"reason\":\"user\",\"previous\":{\"model\":{\"provider\":\"xai\",\"id\":\"grok-4.6\"},\"thinkingLevel\":\"high\"},\"messages\":[$xai_msg]}]"
  run _route_vendor "$INCIDENT_TIERS_JSON" "$with_prev"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"xai/grok-4.6"'* ]]

  local no_prev="[{\"reason\":\"user\",\"messages\":[$xai_msg]}]"
  run _route_vendor "$INCIDENT_TIERS_JSON" "$no_prev"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"error":"workbench/auto: this conversation is on xai, and no models.* tier is — run /otto-handoff standard to continue on another vendor."'* ]]
}

@test "substitution notice fires once per (phase, vendor) pair; session_start notice fires only for mixed vendors" {
  local req="[{\"reason\":\"user\",\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]},{\"reason\":\"user\",\"state\":{\"phase\":\"planning\"},\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]}]"
  run _route_vendor "$INCIDENT_TIERS_JSON" "$req" '{"provider":"workbench","id":"auto"}'
  [ "$status" -eq 0 ]
  node --input-type=module -e '
    const out = JSON.parse(process.argv[1]);
    if (out.startNotices.length !== 1) process.exit(11);
    if (!out.startNotices[0].msg.includes("tiers span") || !out.startNotices[0].msg.includes("/otto-handoff <tier>")) process.exit(12);
    if (out.routeNotices.length !== 1) process.exit(13);
  ' "$output"

  run _route_vendor "$ALL_CLAUDE_TIERS_JSON" '[]' '{"provider":"workbench","id":"auto"}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"startNotices":[]'* ]]
}

_run_offer() {
  node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const spec = JSON.parse(process.argv[2]);
    const tiers = JSON.parse(process.argv[3]);
    let definition;
    const handlers = {};
    const sent = [];
    const notices = [];
    const confirms = [];
    let idle = spec.idleAfterConfirm ?? true;
    wire(
      {
        registerVirtualModel(d) { definition = d; },
        registerCommand() {},
        on(event, fn) { handlers[event] = fn; },
        async setModel() { return true; },
        setThinkingLevel() {},
        sendUserMessage(msg, opts) { sent.push({ msg, opts }); },
      },
      {
        loadTiers: () => tiers,
        loadPartialTiers: () => tiers,
        planFileTest: () => () => false,
        mutatingBashTest: () => () => false,
      },
    );
    const ctx = {
      cwd: "/tmp",
      mode: spec.mode ?? "tui",
      isIdle: () => idle,
      hasPendingMessages: () => spec.pending ?? false,
      ui: {
        setStatus() {},
        notify(msg, level) { notices.push({ msg, level }); },
        async confirm(title, body) {
          confirms.push({ title, body });
          const idx = confirms.length - 1;
          return spec.answers ? Boolean(spec.answers[idx]) : true;
        },
      },
      sessionManager: { getEntries: () => [], getBranch: () => [] },
      modelRegistry: {
        find(provider, id) { return { provider, id, contextWindow: 1000000 }; },
      },
    };
    const confirmCountsBeforeSettle = [];
    for (const step of spec.steps) {
      if (step.type === "route") {
        await definition.route({ thinkingLevel: "medium", messages: [], ...step.req }, ctx);
        confirmCountsBeforeSettle.push(confirms.length);
      } else if (step.type === "settle") {
        await handlers.agent_settled({ type: "agent_settled", aborted: false }, ctx);
        await new Promise((r) => setImmediate(r));
      }
    }
    console.log(JSON.stringify({ confirmCountsBeforeSettle, confirms, sent, notices }));
  ' -- "$ROUTER/wire.ts" "$1" "$2"
}

@test "phase-boundary offer survives keep-previous continuations and retries before settle" {
  local spec="{\"answers\":[true],\"steps\":[{\"type\":\"route\",\"req\":{\"reason\":\"user\",\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]}},{\"type\":\"route\",\"req\":{\"reason\":\"continuation\",\"state\":{\"phase\":\"planning\"},\"previous\":{\"model\":{\"provider\":\"google-vertex-claude\",\"id\":\"claude-sonnet-5-5\"},\"thinkingLevel\":\"medium\"},\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]}},{\"type\":\"route\",\"req\":{\"reason\":\"retry\",\"failed\":{\"model\":{\"provider\":\"google-vertex-claude\",\"id\":\"claude-sonnet-5-5\"},\"thinkingLevel\":\"medium\"},\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]}},{\"type\":\"settle\"}]}"
  run _run_offer "$spec" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  node --input-type=module -e '
    const out = JSON.parse(process.argv[1]);
    if (out.confirmCountsBeforeSettle[0] !== 0) process.exit(11);
    if (out.confirms.length !== 1) process.exit(12);
    if (out.confirms[0].title !== "Hand off to deep?") process.exit(13);
    if (out.sent.length !== 1) process.exit(14);
    if (out.sent[0].msg !== "/otto-handoff deep") process.exit(15);
  ' "$output"
}

@test "phase-boundary offer never confirms from route and sends /otto-handoff deep on yes while idle" {
  local spec="{\"answers\":[true],\"steps\":[{\"type\":\"route\",\"req\":{\"reason\":\"user\",\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]}},{\"type\":\"settle\"}]}"
  run _run_offer "$spec" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  node --input-type=module -e '
    const out = JSON.parse(process.argv[1]);
    if (out.confirmCountsBeforeSettle[0] !== 0) process.exit(11);
    if (out.confirms.length !== 1) process.exit(12);
    if (out.confirms[0].title !== "Hand off to deep?") process.exit(13);
    if (out.sent.length !== 1) process.exit(14);
    if (out.sent[0].msg !== "/otto-handoff deep") process.exit(15);
    if (out.sent[0].opts?.expandPromptTemplates !== true) process.exit(16);
  ' "$output"
}

@test "phase-boundary offer skips without declining when a turn started before yes" {
  local spec="{\"idleAfterConfirm\":false,\"answers\":[true,true],\"steps\":[{\"type\":\"route\",\"req\":{\"reason\":\"user\",\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]}},{\"type\":\"settle\"},{\"type\":\"route\",\"req\":{\"reason\":\"user\",\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]}},{\"type\":\"settle\"}]}"
  run _run_offer "$spec" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  node --input-type=module -e '
    const out = JSON.parse(process.argv[1]);
    if (out.confirms.length !== 2) process.exit(11);
    if (out.sent.length !== 0) process.exit(12);
    if (!out.notices.some((n) => n.msg === "Handoff skipped: a turn started.")) process.exit(13);
  ' "$output"
}

@test "phase-boundary offer remembers declined (phase, tier) but still offers a different pair" {
  local dig_deeper='{"role":"user","content":"dig deeper into this"}'
  local spec="{\"answers\":[false,true],\"steps\":[{\"type\":\"route\",\"req\":{\"reason\":\"user\",\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]}},{\"type\":\"settle\"},{\"type\":\"route\",\"req\":{\"reason\":\"user\",\"state\":{\"phase\":\"planning\"},\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]}},{\"type\":\"settle\"},{\"type\":\"route\",\"req\":{\"reason\":\"user\",\"state\":{\"phase\":\"building\"},\"messages\":[$CLAUDE_REPLY,$dig_deeper]}},{\"type\":\"settle\"}]}"
  run _run_offer "$spec" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  node --input-type=module -e '
    const out = JSON.parse(process.argv[1]);
    if (out.confirms.length !== 2) process.exit(11);
    if (out.sent.length !== 1 || out.sent[0].msg !== "/otto-handoff deep") process.exit(12);
  ' "$output"
}

@test "phase-boundary offer does not prompt on all-Claude tiers, non-TUI mode, or pending messages" {
  local base_steps="[{\"type\":\"route\",\"req\":{\"reason\":\"user\",\"messages\":[$CLAUDE_REPLY,$SKILL_COMMAND]}},{\"type\":\"settle\"}]"

  run _run_offer "{\"steps\":$base_steps}" "$ALL_CLAUDE_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"confirms":[]'* ]]

  run _run_offer "{\"mode\":\"print\",\"steps\":$base_steps}" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"confirms":[]'* ]]

  run _run_offer "{\"pending\":true,\"steps\":$base_steps}" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"confirms":[]'* ]]
}

@test "route preserves vendor pin from sessionManager.getBranch after compaction drops earlier replies from request.messages" {
  local user='{"role":"user","content":"continue"}'
  local summary='{"role":"user","content":"COMPACTION_SUMMARY"}'
  local req="[{\"reason\":\"user\",\"messages\":[$summary,$user]}]"
  local branch="[$EDIT_CODE,{\"type\":\"compaction\",\"id\":\"c1\",\"firstKeptEntryId\":\"u1\",\"summary\":\"COMPACTION_SUMMARY\",\"tokensBefore\":100,\"timestamp\":\"2026-12-12T00:00:00Z\"}]"
  run _route_vendor "$INCIDENT_TIERS_JSON" "$req" "" "$branch"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"google-vertex/gemini-4-neon"'* ]]
}
