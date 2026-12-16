#!/usr/bin/env bats
# Tests for model-router /model cross-vendor guard and /otto-handoff command.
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

TIERS_JSON='{"deep":{"provider":"google-vertex","id":"gemini-4-neon","level":"high"},"standard":{"provider":"google-vertex-claude","id":"claude-sonnet-5-5","level":"medium"},"light":{"provider":"google-vertex-claude","id":"claude-haiku-5-5","level":"low"}}'
AVAILABLE_JSON='[{"provider":"google-vertex","id":"gemini-4-neon"},{"provider":"google-vertex-claude","id":"claude-sonnet-5-5"},{"provider":"google-vertex-claude","id":"claude-opus-5-5"},{"provider":"xai","id":"grok-4.6"}]'

@test "parseHandoffArgs splits target and optional goal" {
  run node --input-type=module -e "
    const { parseHandoffArgs } = await import('$ROUTER/handoff.ts');
    console.log(JSON.stringify([
      parseHandoffArgs(''),
      parseHandoffArgs('   '),
      parseHandoffArgs('deep'),
      parseHandoffArgs('  grok   implement the fix  '),
    ]));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '[null,null,{"target":"deep","goal":""},{"target":"grok","goal":"implement the fix"}]' ]
}

@test "resolveHandoffTarget resolves tiers, auto, nicknames, families, provider/id, and rejects unset tier" {
  run node --input-type=module -e "
    const { resolveHandoffTarget } = await import('$ROUTER/handoff.ts');
    const tiers = JSON.parse(process.argv[1]);
    const available = JSON.parse(process.argv[2]);
    const configured = Object.values(tiers).filter((t) => t.provider).map(({ provider, id }) => ({ provider, id }));
    const results = [
      resolveHandoffTarget('DEEP', tiers, available, configured),
      resolveHandoffTarget('standard', tiers, available, configured),
      resolveHandoffTarget('auto', tiers, available, configured),
      resolveHandoffTarget('opus', tiers, available, configured),
      resolveHandoffTarget('neon', tiers, available, configured),
      resolveHandoffTarget('xai/grok-4.6', tiers, available, configured),
    ];
    let unsetErr = '';
    try { resolveHandoffTarget('light', { deep: tiers.deep }, available, configured); }
    catch (err) { unsetErr = err.message; }
    console.log(JSON.stringify({ results, unsetErr }));
  " "$TIERS_JSON" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'{"provider":"google-vertex","id":"gemini-4-neon","thinkingLevel":"high"}'* ]]
  [[ "$output" == *'{"provider":"google-vertex-claude","id":"claude-sonnet-5-5","thinkingLevel":"medium"}'* ]]
  [[ "$output" == *'{"provider":"workbench","id":"auto"}'* ]]
  [[ "$output" == *'{"provider":"google-vertex-claude","id":"claude-opus-5-5"}'* ]]
  [[ "$output" == *'{"provider":"xai","id":"grok-4.6"}'* ]]
  [[ "$output" == *'"unsetErr":"models.light is not configured'* ]]
}

@test "getHandoffMessages starts from the latest compaction onward" {
  run node --input-type=module -e "
    const { getHandoffMessages } = await import('$ROUTER/handoff.ts');
    const branch = [
      { type: 'message', id: 'm1', message: { role: 'user', content: 'old' } },
      { type: 'message', id: 'm2', message: { role: 'user', content: 'kept' } },
      { type: 'compaction', id: 'c1', firstKeptEntryId: 'm2', summary: 'sum', tokensBefore: 100, timestamp: '2026-12-12T00:00:00Z' },
      { type: 'message', id: 'm3', message: { role: 'assistant', content: 'after' } },
    ];
    const msgs = getHandoffMessages(branch);
    console.log(JSON.stringify(msgs.map((m) => m.role + ':' + (m.summary ?? m.content))));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '["compactionSummary:sum","user:kept","assistant:after"]' ]
}

@test "buildHandoff prompts differ cleanly with and without a goal" {
  run node --input-type=module -e "
    const { buildHandoffSystemPrompt, buildHandoffUserPrompt } = await import('$ROUTER/handoff.ts');
    console.log(JSON.stringify({
      withGoalUser: buildHandoffUserPrompt('CONV', 'ship task 3').includes('ship task 3'),
      noGoalUser: !buildHandoffUserPrompt('CONV', '').includes(\"User's Goal\"),
      withGoalSys: buildHandoffSystemPrompt(true).includes('goal'),
      noGoalSys: buildHandoffSystemPrompt(false).includes('next steps'),
    }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"withGoalUser":true,"noGoalUser":true,"withGoalSys":true,"noGoalSys":true}' ]
}

_run_model_select() {
  node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const spec = JSON.parse(process.argv[2]);
    const handlers = {};
    const setModelCalls = [];
    const notices = [];
    const pi = {
      registerVirtualModel() {},
      registerCommand() {},
      on(event, fn) { handlers[event] = fn; },
      async setModel(model) {
        setModelCalls.push(`${model.provider}/${model.id}`);
        if (spec.reemitOnSetModel) {
          await handlers.model_select(
            { type: "model_select", model, previousModel: spec.event.model, source: "set" },
            ctx,
          );
        }
        return true;
      },
      setThinkingLevel() {},
      sendUserMessage() {},
    };
    const ctx = {
      model: spec.event.model,
      ui: {
        setStatus() {},
        notify(msg, level) { notices.push({ msg, level }); },
      },
      sessionManager: {
        getBranch: () => spec.branch ?? [],
        getEntries: () => spec.branch ?? [],
      },
      modelRegistry: {
        find(provider, id) { return { provider, id }; },
      },
    };
    wire(pi, { loadPartialTiers: () => ({}) });
    await handlers.model_select(spec.event, ctx);
    console.log(JSON.stringify({ setModelCalls, notices }));
  ' -- "$ROUTER/wire.ts" "$1"
}

@test "model_select allows any switch on turn 0" {
  run _run_model_select '{"branch":[],"event":{"model":{"provider":"xai","id":"grok-4.6"},"previousModel":{"provider":"google-vertex","id":"gemini-4-neon"},"source":"set"}}'
  [ "$status" -eq 0 ]
  [ "$output" = '{"setModelCalls":[],"notices":[]}' ]
}

@test "model_select allows a same-vendor switch and workbench/auto" {
  local branch='[{"type":"message","message":{"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"stop"}}]'
  run _run_model_select "{\"branch\":$branch,\"event\":{\"model\":{\"provider\":\"google-vertex-claude\",\"id\":\"claude-opus-5-5\"},\"previousModel\":{\"provider\":\"google-vertex-claude\",\"id\":\"claude-sonnet-5-5\"},\"source\":\"set\"}}"
  [ "$status" -eq 0 ]
  [ "$output" = '{"setModelCalls":[],"notices":[]}' ]

  run _run_model_select "{\"branch\":$branch,\"event\":{\"model\":{\"provider\":\"workbench\",\"id\":\"auto\"},\"previousModel\":{\"provider\":\"google-vertex-claude\",\"id\":\"claude-sonnet-5-5\"},\"source\":\"set\"}}"
  [ "$status" -eq 0 ]
  [ "$output" = '{"setModelCalls":[],"notices":[]}' ]
}

@test "model_select reverts cross-vendor set and cycle once without re-triggering" {
  local branch='[{"type":"message","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"stop"}}]'
  local src
  for src in set cycle; do
    run _run_model_select "{\"reemitOnSetModel\":true,\"branch\":$branch,\"event\":{\"model\":{\"provider\":\"xai\",\"id\":\"grok-4.6\"},\"previousModel\":{\"provider\":\"google-vertex\",\"id\":\"gemini-4-neon\"},\"source\":\"$src\"}}"
    [ "$status" -eq 0 ]
    [[ "$output" == *'"setModelCalls":["google-vertex/gemini-4-neon"]'* ]]
    [[ "$output" == *'Cannot switch vendors mid-conversation (google → xai) — run /otto-handoff xai/grok-4.6 for a fresh session, or ask for a subagent.'* ]]
  done
  run node --input-type=module -e "
    const { resolveHandoffTarget } = await import('$ROUTER/handoff.ts');
    const tiers = JSON.parse(process.argv[1]);
    const available = JSON.parse(process.argv[2]);
    const configured = Object.values(tiers).filter((t) => t.provider).map(({ provider, id }) => ({ provider, id }));
    console.log(JSON.stringify(resolveHandoffTarget('xai/grok-4.6', tiers, available, configured)));
  " "$TIERS_JSON" "$AVAILABLE_JSON"
  [ "$status" -eq 0 ]
  [ "$output" = '{"provider":"xai","id":"grok-4.6"}' ]
}

@test "model_select falls back to latest successful assistant when previousModel is absent" {
  local branch='[{"type":"message","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"stop"}}]'
  run _run_model_select "{\"branch\":$branch,\"event\":{\"model\":{\"provider\":\"xai\",\"id\":\"grok-4.6\"},\"source\":\"set\"}}"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"setModelCalls":["google-vertex/gemini-4-neon"]'* ]]
}

@test "model_select ignores restore" {
  local branch='[{"type":"message","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"stop"}}]'
  run _run_model_select "{\"branch\":$branch,\"event\":{\"model\":{\"provider\":\"xai\",\"id\":\"grok-4.6\"},\"previousModel\":{\"provider\":\"google-vertex\",\"id\":\"gemini-4-neon\"},\"source\":\"restore\"}}"
  [ "$status" -eq 0 ]
  [ "$output" = '{"setModelCalls":[],"notices":[]}' ]
}

_run_handoff() {
  node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const { HANDOFF_STASH_KEY } = await import(process.argv[2]);
    const spec = JSON.parse(process.argv[3]);
    const tiers = JSON.parse(process.argv[4]);
    const available = JSON.parse(process.argv[5]);

    const commands = {};
    const handlers = {};
    const log = {
      setModel: [],
      setThinkingLevel: [],
      notices: [],
      editorText: [],
      completeModels: [],
      completePrompt: null,
      newSessionCalls: [],
      freshSetModel: [],
      freshThinking: [],
    };
    const pi = {
      registerVirtualModel() {},
      registerCommand(name, def) { commands[name] = def; },
      on(event, fn) { handlers[event] = fn; },
      async setModel(m) { log.setModel.push(`${m.provider}/${m.id}`); return true; },
      setThinkingLevel(l) { log.setThinkingLevel.push(l); },
      sendUserMessage() {},
    };
    const deps = {
      loadTiers: () => tiers,
      loadPartialTiers: () => tiers,
      convertToLlm: (msgs) => msgs.map((m) => {
        if (m && typeof m === "object" && m.role === "compactionSummary") {
          return { role: "user", content: typeof m.summary === "string" ? m.summary : "" };
        }
        return m;
      }),
      serializeConversation: (msgs) => msgs
        .filter((m) => m && (m.role === "user" || m.role === "assistant" || m.role === "toolResult"))
        .map((m) => {
          if (typeof m.content === "string") return m.content;
          if (Array.isArray(m.content)) {
            return m.content.map((b) => (b && b.type === "text" ? b.text : "")).join("");
          }
          return "";
        })
        .join("\n"),
      newLoader: () => {
        const controller = new AbortController();
        return { signal: controller.signal, abort: () => controller.abort() };
      },
      uuid: () => "test-uuid",
    };
    wire(pi, deps);

    const ctx = {
      mode: spec.mode ?? "tui",
      model: spec.currentModel ?? { provider: "google-vertex", id: "gemini-4-neon" },
      waitForIdle: async () => {},
      sessionManager: {
        getBranch: () => spec.branch ?? [],
        getEntries: () => spec.branch ?? [],
        getSessionFile: () => spec.sessionFile ?? "/tmp/s1.jsonl",
      },
      modelRegistry: {
        getAvailable: () => available,
        find(provider, id) {
          if (provider === "workbench" && id === "auto") return { provider, id };
          return available.find((m) => m.provider === provider && m.id === id);
        },
        async complete(model, prompt, _opts) {
          log.completeModels.push(`${model.provider}/${model.id}`);
          const user = prompt?.messages?.[0];
          const content = user?.content;
          log.completePrompt = typeof content === "string"
            ? content
            : Array.isArray(content)
              ? content.map((b) => (b && b.type === "text" ? b.text : "")).join("")
              : "";
          if (spec.completeBehavior === "throw") throw new Error("provider 503");
          if (spec.completeBehavior === "error") return { stopReason: "error", errorMessage: "refused", content: [] };
          if (spec.completeBehavior === "abort") return { stopReason: "aborted", content: [] };
          return { stopReason: "stop", content: [{ type: "text", text: "SUMMARY BODY" }] };
        },
      },
      ui: {
        setStatus() {},
        notify(msg, level) { log.notices.push({ msg, level }); },
        setEditorText(t) { log.editorText.push(t); },
        async custom(factory) {
          return await new Promise((resolve) => {
            const loader = factory({}, {}, {}, resolve);
            if (spec.cancelLoader && loader.onAbort) {
              loader.abort?.();
              loader.onAbort();
            }
          });
        },
      },
      async newSession(options) {
        log.newSessionCalls.push({
          parentSession: options.parentSession,
          stashAtNewSession: globalThis[HANDOFF_STASH_KEY] ?? null,
        });
        if (spec.cancelNewSession) return { cancelled: true };
        const freshHandlers = {};
        const freshPi = {
          registerVirtualModel() {},
          registerCommand() {},
          on(event, fn) { freshHandlers[event] = fn; },
          async setModel(m) { log.freshSetModel.push(`${m.provider}/${m.id}`); return true; },
          setThinkingLevel(l) { log.freshThinking.push(l); },
          sendUserMessage() {},
        };
        wire(freshPi, deps);
        await freshHandlers.session_start(
          {
            type: "session_start",
            reason: spec.freshReason ?? "new",
            previousSessionFile: spec.freshPrevFile ?? options.parentSession,
          },
          {
            model: { provider: "workbench", id: "auto" },
            ui: { setStatus() {}, notify() {} },
            sessionManager: { getBranch: () => [], getEntries: () => [] },
            modelRegistry: ctx.modelRegistry,
          },
        );
        if (options.withSession) {
          await options.withSession({
            ui: {
              setEditorText(t) { log.editorText.push(t); },
              notify(msg, level) { log.notices.push({ msg, level }); },
            },
          });
        }
        return { cancelled: false };
      },
    };

    await commands["otto-handoff"].handler(spec.args ?? "", ctx);
    log.stashAfter = globalThis[HANDOFF_STASH_KEY] ?? null;
    console.log(JSON.stringify(log));
  ' -- "$ROUTER/wire.ts" "$ROUTER/handoff.ts" "$1" "$TIERS_JSON" "$AVAILABLE_JSON"
}

@test "handoff on an empty branch switches in place without newSession" {
  run _run_handoff '{"args":"standard build it","branch":[]}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"setModel":["google-vertex-claude/claude-sonnet-5-5"]'* ]]
  [[ "$output" == *'"setThinkingLevel":["medium"]'* ]]
  [[ "$output" == *'"editorText":["build it"]'* ]]
  [[ "$output" == *'"newSessionCalls":[]'* ]]
}

@test "handoff switches in place on user-only and failed-first-reply branches" {
  local user_only='[{"type":"message","message":{"role":"user","content":"hi"}}]'
  run _run_handoff "{\"args\":\"standard build it\",\"branch\":$user_only}"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"setModel":["google-vertex-claude/claude-sonnet-5-5"]'* ]]
  [[ "$output" == *'"editorText":["build it"]'* ]]
  [[ "$output" == *'"newSessionCalls":[]'* ]]

  local failed='[{"type":"message","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"error"}},{"type":"message","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"aborted"}}]'
  run _run_handoff "{\"args\":\"standard build it\",\"branch\":$failed}"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"setModel":["google-vertex-claude/claude-sonnet-5-5"]'* ]]
  [[ "$output" == *'"editorText":["build it"]'* ]]
  [[ "$output" == *'"newSessionCalls":[]'* ]]
}

@test "handoff summarizes on current physical model, stashes target, applies it in session_start, and seeds editor" {
  local branch='[{"type":"message","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"stop","content":[{"type":"text","text":"plan"}]}}]'
  run _run_handoff "{\"args\":\"standard implement\",\"currentModel\":{\"provider\":\"workbench\",\"id\":\"auto\"},\"branch\":$branch}"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"completeModels":["google-vertex/gemini-4-neon"]'* ]]
  [[ "$output" == *'"freshSetModel":["google-vertex-claude/claude-sonnet-5-5"]'* ]]
  [[ "$output" == *'"freshThinking":["medium"]'* ]]
  [[ "$output" == *'"editorText":["SUMMARY BODY"]'* ]]
  [[ "$output" == *'"stashAfter":null'* ]]
}

@test "handoff opens a fresh session with goal only when summary fails" {
  local branch='[{"type":"message","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"stop","content":[]}}]'
  run _run_handoff "{\"args\":\"standard keep going\",\"completeBehavior\":\"throw\",\"branch\":$branch}"
  [ "$status" -eq 0 ]
  [[ "$output" == *'Summary failed (provider 503) — opening a fresh session with the goal only.'* ]]
  [[ "$output" == *'"editorText":["keep going"]'* ]]
  [[ "$output" == *'"freshSetModel":["google-vertex-claude/claude-sonnet-5-5"]'* ]]
}

@test "handoff cancel leaves session and stash untouched" {
  local branch='[{"type":"message","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"stop","content":[]}}]'
  run _run_handoff "{\"args\":\"standard keep going\",\"cancelLoader\":true,\"branch\":$branch}"
  [ "$status" -eq 0 ]
  [[ "$output" == *'Handoff cancelled.'* ]]
  [[ "$output" == *'"newSessionCalls":[]'* ]]
  [[ "$output" == *'"stashAfter":null'* ]]
}

@test "handoff deletes stash when newSession is cancelled or previousSessionFile mismatches" {
  local branch='[{"type":"message","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"stop","content":[]}}]'
  run _run_handoff "{\"args\":\"standard\",\"cancelNewSession\":true,\"branch\":$branch}"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"stashAfter":null'* ]]

  run _run_handoff "{\"args\":\"standard\",\"freshPrevFile\":\"/tmp/other.jsonl\",\"branch\":$branch}"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"freshSetModel":[]'* ]]
  [[ "$output" == *'"stashAfter":null'* ]]
}

@test "handoff serializes compacted branch summary into the summarization prompt" {
  local branch='[
    {"type":"message","id":"m1","message":{"role":"user","content":"PRE_COMPACTION_SHOULD_NOT_APPEAR"}},
    {"type":"message","id":"m2","message":{"role":"user","content":"POST_COMPACTION_KEPT"}},
    {"type":"compaction","id":"c1","firstKeptEntryId":"m2","summary":"COMPACTION_SUMMARY_TEXT","tokensBefore":100,"timestamp":"2026-12-12T00:00:00Z"},
    {"type":"message","id":"m3","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"stop","content":[{"type":"text","text":"POST_COMPACTION_ASSISTANT"}]}}
  ]'
  run _run_handoff "{\"args\":\"standard implement\",\"currentModel\":{\"provider\":\"workbench\",\"id\":\"auto\"},\"branch\":$branch}"
  [ "$status" -eq 0 ]
  [[ "$output" == *'COMPACTION_SUMMARY_TEXT'* ]]
  [[ "$output" == *'POST_COMPACTION_KEPT'* ]]
  [[ "$output" == *'POST_COMPACTION_ASSISTANT'* ]]
  [[ "$output" != *'PRE_COMPACTION_SHOULD_NOT_APPEAR'* ]]
}

# _pi_package — the installed Pi SDK's directory, or empty. The managed install
# keeps it under the agent dir's current release; an npm-global install under
# `npm root -g`. CI has neither, so the cases that need Pi skip there.
_pi_package() {
  local launcher agent version
  launcher="$(command -v pi 2>/dev/null)" || true
  if [[ -n "$launcher" ]]; then
    agent="$(dirname "$(dirname "$launcher")")"
    version="$(cat "$agent/install/current-version" 2>/dev/null)" || true
    local managed="$agent/install/releases/$version/node_modules/@earendil-works/pi-coding-agent"
    [[ -n "$version" && -f "$managed/package.json" ]] && { printf '%s' "$managed"; return 0; }
  fi
  local global
  global="$(npm root -g 2>/dev/null)/@earendil-works/pi-coding-agent"
  [[ -f "$global/package.json" ]] && printf '%s' "$global"
  return 0
}

@test "handoff preserves compaction summary through real Pi convertToLlm and serializeConversation" {
  local pkg
  pkg="$(_pi_package)"
  [[ -n "$pkg" ]] || skip "pi not installed — nothing to ask about convertToLlm"
  run node --input-type=module -e "
    const { convertToLlm, serializeConversation } = await import(process.argv[1]);
    const { getHandoffMessages } = await import(process.argv[2]);
    const branch = [
      { type: 'message', id: 'm1', message: { role: 'user', content: 'PRE_COMPACTION_SHOULD_NOT_APPEAR' } },
      { type: 'message', id: 'm2', message: { role: 'user', content: 'POST_COMPACTION_KEPT' } },
      { type: 'compaction', id: 'c1', firstKeptEntryId: 'm2', summary: 'COMPACTION_SUMMARY_TEXT', tokensBefore: 100, timestamp: '2026-12-12T00:00:00Z' },
      { type: 'message', id: 'm3', message: { role: 'assistant', provider: 'google-vertex', model: 'gemini-4-neon', stopReason: 'stop', content: [{ type: 'text', text: 'POST_COMPACTION_ASSISTANT' }] } },
    ];
    const text = serializeConversation(convertToLlm(getHandoffMessages(branch)));
    console.log(text);
  " -- "$pkg/dist/index.js" "$ROUTER/handoff.ts"
  [ "$status" -eq 0 ]
  [[ "$output" == *'COMPACTION_SUMMARY_TEXT'* ]]
  [[ "$output" == *'POST_COMPACTION_KEPT'* ]]
  [[ "$output" == *'POST_COMPACTION_ASSISTANT'* ]]
  [[ "$output" != *'PRE_COMPACTION_SHOULD_NOT_APPEAR'* ]]
}
