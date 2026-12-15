#!/usr/bin/env bats
# Tests for model-router failover: a tier's backup models, for a workbench/auto request and for a subagent.
# select-on: ai/pi/extensions/model-router/* ai/pi/extensions/_shared/tiers.ts ai/lib/agent/failover.py tests/pi_model_router_failover_fake.mjs tests/fixtures/failover_classifier_cases.json

bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  ROUTER="$REPO_ROOT/ai/pi/extensions/model-router"
  FAKE="$REPO_ROOT/tests/pi_model_router_failover_fake.mjs"
}

teardown() {
  common_teardown
}

# _js BODY — BODY run as a module with the fake's exports and the router's
# failover module in scope, its console.log output the test's output.
_js() {
  node --input-type=module -e '
    const fake = await import(process.argv[1]);
    const failover = await import(process.argv[2]);
    const { fakeRouter, failedOn, settleEvent, QUOTA_TEXT, TIERS, BACKUPS } = fake;
    '"$1"'
  ' -- "$FAKE" "$ROUTER/failover.ts" "${@:2}"
}

CLAUDE_REPLY='{"role":"assistant","provider":"anthropic","model":"claude-sonnet-5-5","stopReason":"stop","content":[]}'

# ─── The classifier the router compiles ────────────────────────────────────

@test "the router classifies every message the Python classifier does, from the same patterns" {
  run _js '
    import { readFileSync } from "node:fs";
    const cases = JSON.parse(readFileSync(process.argv[3], "utf8"));
    const markers = failover.compileMarkers(fake.realMarkers());
    const wrong = [];
    for (const [reason, texts] of Object.entries(cases)) {
      for (const text of texts) {
        if (failover.isProviderFailure(text, markers) !== (reason !== "non_trigger")) wrong.push([reason, text]);
      }
    }
    console.log(JSON.stringify(wrong));
  ' "$REPO_ROOT/tests/fixtures/failover_classifier_cases.json"
  [ "$status" -eq 0 ]
  [ "$output" = "[]" ]
}

@test "no markers, an unreadable pattern or no message is never a provider failure" {
  run _js '
    const markers = failover.compileMarkers(fake.realMarkers());
    console.log(JSON.stringify([
      failover.isProviderFailure(QUOTA_TEXT, undefined),
      failover.isProviderFailure(undefined, markers),
      failover.compileMarkers({ non_trigger: "(", quota: "a", provider_error: "b" }) === undefined,
      failover.isProviderFailure(QUOTA_TEXT, markers),
    ]));
  '
  [ "$output" = "[false,false,true,true]" ]
}

# ─── route(): a retry after a provider failure ─────────────────────────────

@test "a retry after quota goes to the tier's first backup instead of keeping the failed model" {
  run _js '
    const r = await fakeRouter();
    const model = await r.route({
      reason: "retry", state: { phase: "building" }, messages: [],
      failed: failedOn("anthropic", "claude-sonnet-5-5", QUOTA_TEXT),
    });
    console.log(model, JSON.stringify(r.notices.map((n) => n.level)));
  '
  [ "$status" -eq 0 ]
  [ "$output" = 'anthropic/claude-sonnet-4-6 ["warning"]' ]
}

@test "a retry after an error that is not the provider's keeps the failed model" {
  run _js '
    const r = await fakeRouter();
    const model = await r.route({
      reason: "retry", state: { phase: "building" }, messages: [],
      failed: failedOn("anthropic", "claude-sonnet-5-5", "403 permission denied"),
    });
    console.log(model, r.loads.failover);
  '
  [ "$output" = "anthropic/claude-sonnet-5-5 1" ]
}

@test "a session that never fails never reads the backups" {
  run _js '
    const r = await fakeRouter();
    await r.route({ reason: "user", messages: [] });
    await r.route({ reason: "retry", failed: failedOn("anthropic", "claude-sonnet-5-5", undefined), messages: [] });
    console.log(r.loads.failover);
  '
  [ "$output" = "0" ]
}

@test "backups on another vendor are skipped once the conversation is pinned, and the tier fallback answers" {
  run _js '
    const entries = [JSON.parse(process.argv[3])];
    const r = await fakeRouter({ entries });
    const state = { phase: "building" };
    const seen = [];
    let failed = failedOn("anthropic", "claude-sonnet-5-5", QUOTA_TEXT);
    for (let i = 0; i < 3; i++) {
      const model = await r.route({ reason: "retry", state, messages: [entries[0]], failed });
      seen.push(model);
      const [provider, id] = model.split("/");
      failed = failedOn(provider, id, QUOTA_TEXT);
    }
    console.log(JSON.stringify(seen));
  ' "$CLAUDE_REPLY"
  [ "$status" -eq 0 ]
  # sonnet-4-6 (backup), then deep (the tier fallback; grok is another vendor), then deep kept: all tried.
  [ "$output" = '["anthropic/claude-sonnet-4-6","anthropic/claude-opus-5-5","anthropic/claude-haiku-5-5"]' ]
}

@test "before a first reply a backup on another vendor may answer" {
  run _js '
    const r = await fakeRouter({ backups: { standard: [BACKUPS.standard[1]] } });
    console.log(await r.route({
      reason: "retry", state: { phase: "building" }, messages: [],
      failed: failedOn("anthropic", "claude-sonnet-5-5", QUOTA_TEXT),
    }));
  '
  [ "$output" = "xai/grok-4.6" ]
}

@test "a backup Pi does not list is passed over" {
  run _js '
    const r = await fakeRouter({ unavailable: ["anthropic/claude-sonnet-4-6"] });
    console.log(await r.route({
      reason: "retry", state: { phase: "building" }, messages: [],
      failed: failedOn("anthropic", "claude-sonnet-5-5", QUOTA_TEXT),
    }));
  '
  [ "$output" = "xai/grok-4.6" ]
}

@test "the failed model is kept when every model in reach has failed" {
  run _js '
    const r = await fakeRouter({ backups: {} });
    const state = { phase: "building" };
    const first = await r.route({
      reason: "retry", state, messages: [], failed: failedOn("anthropic", "claude-sonnet-5-5", QUOTA_TEXT),
    });
    const second = await r.route({
      reason: "retry", state, messages: [], failed: failedOn("anthropic", "claude-opus-5-5", QUOTA_TEXT),
    });
    const third = await r.route({
      reason: "retry", state, messages: [], failed: failedOn("anthropic", "claude-haiku-5-5", QUOTA_TEXT),
    });
    console.log(JSON.stringify([first, second, third]));
  '
  [ "$output" = '["anthropic/claude-opus-5-5","anthropic/claude-haiku-5-5","anthropic/claude-haiku-5-5"]' ]
}

# ─── agent_before_settle: an error Pi does not retry ───────────────────────

@test "an unretried quota error drops the failed reply and continues, and route then skips the failed model" {
  run _js '
    const r = await fakeRouter();
    const event = settleEvent({ provider: "anthropic", model: "claude-sonnet-5-5", errorMessage: QUOTA_TEXT });
    const result = await r.handlers.agent_before_settle(event, r.ctx);
    const next = await r.route({ reason: "user", state: { phase: "building" }, messages: [] });
    console.log(JSON.stringify({ result, next, level: r.notices.at(-1)?.level }));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '{"result":{"entries":[{"type":"context_edit","targetId":"e1","replacement":null}],"continue":true},"next":"anthropic/claude-sonnet-4-6","level":"warning"}' ]
}

@test "the settle handler leaves aborted runs, other models, other errors and exhausted chains alone" {
  run _js '
    const r = await fakeRouter();
    const quota = { provider: "anthropic", model: "claude-sonnet-5-5", errorMessage: QUOTA_TEXT };
    const out = [];
    out.push(await r.handlers.agent_before_settle(settleEvent({ ...quota, outcome: "aborted" }), r.ctx));
    out.push(await r.handlers.agent_before_settle(settleEvent({ ...quota, outcome: "completed" }), r.ctx));
    out.push(await r.handlers.agent_before_settle(settleEvent({ ...quota, errorMessage: "403 permission denied" }), r.ctx));
    out.push(await r.handlers.agent_before_settle(settleEvent({ ...quota, provider: "other", model: "x" }), r.ctx));
    out.push(await r.handlers.agent_before_settle(settleEvent(quota), { ...r.ctx, model: { provider: "anthropic", id: "claude-opus-5-5" } }));
    console.log(JSON.stringify(out.map((v) => v ?? null)));
  '
  [ "$output" = "[null,null,null,null,null]" ]
}

@test "failovers in one turn stop after the last model in reach, with a notice" {
  run _js '
    const entries = [JSON.parse(process.argv[3])];
    const r = await fakeRouter({ entries });
    const continued = [];
    let model = "anthropic/claude-sonnet-5-5";
    for (let i = 0; i < 10; i++) {
      const [provider, id] = model.split("/");
      const result = await r.handlers.agent_before_settle(settleEvent({ provider, model: id, errorMessage: QUOTA_TEXT }), r.ctx);
      if (!result) break;
      continued.push(model);
      model = await r.route({ reason: "user", state: { phase: "building" }, messages: [entries[0]] });
    }
    console.log(JSON.stringify({ continued, last: r.notices.at(-1).msg }));
  ' "$CLAUDE_REPLY"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"continued":["anthropic/claude-sonnet-5-5","anthropic/claude-sonnet-4-6","anthropic/claude-opus-5-5"]'* ]]
  [[ "$output" == *"no backup is left"* ]]
}

@test "a new prompt, a session start and a completed turn each forget the models that failed" {
  run _js '
    const out = [];
    for (const forget of [
      (r) => r.handlers.before_agent_start({ messageType: "user", prompt: "x", systemPromptOptions: {} }),
      (r) => r.handlers.session_start({ reason: "startup" }, r.ctx),
      (r) => r.handlers.turn_end({ outcome: "completed" }, r.ctx),
      (r) => r.handlers.turn_end({ outcome: "error" }, r.ctx),
    ]) {
      const r = await fakeRouter();
      await r.handlers.agent_before_settle(settleEvent({ provider: "anthropic", model: "claude-sonnet-5-5", errorMessage: QUOTA_TEXT }), r.ctx);
      await forget(r);
      out.push(await r.route({ reason: "user", state: { phase: "building" }, messages: [] }));
    }
    console.log(JSON.stringify(out));
  '
  [ "$output" = '["anthropic/claude-sonnet-5-5","anthropic/claude-sonnet-5-5","anthropic/claude-sonnet-5-5","anthropic/claude-sonnet-4-6"]' ]
}

@test "a user-reason route after a failover does not forget the failed model" {
  run _js '
    const r = await fakeRouter();
    await r.handlers.agent_before_settle(settleEvent({ provider: "anthropic", model: "claude-sonnet-5-5", errorMessage: QUOTA_TEXT }), r.ctx);
    const a = await r.route({ reason: "user", state: { phase: "building" }, messages: [] });
    const b = await r.route({ reason: "user", state: { phase: "building" }, messages: [] });
    console.log(a, b);
  '
  [ "$output" = "anthropic/claude-sonnet-4-6 anthropic/claude-sonnet-4-6" ]
}

# ─── subagent: a directive naming the backup ───────────────────────────────

# _subagent SCRIPT — SCRIPT with a router whose tiers are the fake's, a `call(input)`
# that runs tool_call and a `result(id, details, isError)` that runs tool_result.
_subagent() {
  _js '
    const r = await fakeRouter();
    await r.handlers.before_agent_start({ messageType: "user", prompt: "review it", systemPromptOptions: {} });
    const call = (id, input) => r.handlers.tool_call({ toolName: "subagent", toolCallId: id, input }, r.ctx);
    const result = (id, details, isError = false, text = "done") => r.handlers.tool_result(
      { toolName: "subagent", toolCallId: id, details, isError, content: [{ type: "text", text }] }, r.ctx);
    const note = (value) => value?.content?.at(-1)?.text ?? null;
    '"$1"
}

@test "a parallel subagent task that fails on quota is told its tier's first backup, with isError unset" {
  run _subagent '
    await call("c1", { tasks: [{ task: "a", model: "standard" }, { task: "b", model: "light" }] });
    const out = await result("c1", { results: [
      { exitCode: 1, stopReason: "error", errorMessage: QUOTA_TEXT },
      { exitCode: 0, stopReason: "stop" },
    ] });
    console.log(note(out));
  '
  [ "$status" -eq 0 ]
  [ "$output" = 'Task 1 on models.standard failed: the provider reported an error a backup model can answer. Run it again with model "anthropic/claude-sonnet-4-6" (models.backups.standard[0]).' ]
}

@test "the recommended backup that fails too advances to the next one" {
  run _subagent '
    await call("c1", { model: "standard", task: "a" });
    await result("c1", { results: [{ exitCode: 1, errorMessage: QUOTA_TEXT }] });
    await call("c2", { model: "anthropic/claude-sonnet-4-6", task: "a" });
    const out = await result("c2", { results: [{ exitCode: 1, errorMessage: "529 overloaded_error" }] });
    await call("c3", { model: "xai/grok-4.6", task: "a" });
    const last = await result("c3", { results: [{ exitCode: 1, errorMessage: QUOTA_TEXT }] });
    console.log(JSON.stringify([note(out)?.match(/model "([^"]+)"/)?.[1], last ?? null]));
  '
  [ "$output" = '["xai/grok-4.6",null]' ]
}

@test "an explicit provider/id nothing recommended gets no backup, and neither does a failure that is not the provider's" {
  run _subagent '
    await call("c1", { model: "anthropic/claude-sonnet-5-5", task: "a" });
    const explicit = await result("c1", { results: [{ exitCode: 1, errorMessage: QUOTA_TEXT }] });
    await call("c2", { model: "standard", task: "a" });
    const other = await result("c2", { results: [{ exitCode: 1, errorMessage: "403 permission denied" }] });
    await call("c3", { task: "a" });
    const inherit = await result("c3", { results: [{ exitCode: 1, errorMessage: QUOTA_TEXT }] });
    console.log(JSON.stringify([explicit ?? null, other ?? null, inherit ?? null]));
  '
  [ "$output" = "[null,null,null]" ]
}

@test "a chain step that fails is told its backup by step" {
  run _subagent '
    await call("c1", { chain: [{ task: "a", model: "deep" }, { task: "b", model: "light" }] });
    const out = await result("c1", { results: [{ exitCode: 1, stopReason: "error", errorMessage: QUOTA_TEXT }] });
    console.log(note(out));
  '
  [[ "$output" == *'Task 1 on models.deep failed'*'"xai/grok-4.6" (models.backups.deep[0])'* ]]
}

@test "a call refused before anything ran is told the first backup Pi lists" {
  run _subagent '
    await call("c1", { model: "standard", task: "a" });
    const out = await result("c1", { results: [] }, true,
      "Subagent model \"standard\" (anthropic/claude-sonnet-5-5) cannot run here: no credentials for provider \"anthropic\".");
    console.log(note(out));
  '
  [[ "$output" == *'"anthropic/claude-sonnet-4-6" (models.backups.standard[0])'* ]]
}

@test "a backup Pi does not list is passed over in a directive" {
  run _js '
    const r = await fakeRouter({ unavailable: ["anthropic/claude-sonnet-4-6"] });
    await r.handlers.before_agent_start({ messageType: "user", prompt: "x", systemPromptOptions: {} });
    await r.handlers.tool_call({ toolName: "subagent", toolCallId: "c1", input: { model: "standard", task: "a" } }, r.ctx);
    const out = await r.handlers.tool_result({ toolName: "subagent", toolCallId: "c1", isError: false,
      details: { results: [{ exitCode: 1, errorMessage: QUOTA_TEXT }] }, content: [{ type: "text", text: "x" }] }, r.ctx);
    console.log(out.content.at(-1).text.match(/model "([^"]+)"/)[1]);
  '
  [ "$output" = "xai/grok-4.6" ]
}

@test "a new prompt forgets the backups a directive recommended" {
  run _subagent '
    await call("c1", { model: "standard", task: "a" });
    await result("c1", { results: [{ exitCode: 1, errorMessage: QUOTA_TEXT }] });
    await r.handlers.before_agent_start({ messageType: "user", prompt: "next", systemPromptOptions: {} });
    await call("c2", { model: "anthropic/claude-sonnet-4-6", task: "a" });
    console.log(JSON.stringify((await result("c2", { results: [{ exitCode: 1, errorMessage: QUOTA_TEXT }] })) ?? null));
  '
  [ "$output" = "null" ]
}

@test "a pinned vendor with no primary tier fails over to its next backup instead of looping on request.previous" {
  run _js '
    const entry = { type: "message", id: "a1", message: { role: "assistant", provider: "openai", model: "gpt-a", stopReason: "stop", content: [] } };
    const b = (id) => ({ provider: "openai", id, thinkingLevel: "medium" });
    const r = await fakeRouter({ backups: { standard: [b("gpt-a"), b("gpt-b")] }, entries: [entry] });
    const prev = (id) => ({ model: { provider: "openai", id } });
    await r.handlers.agent_before_settle(settleEvent({ provider: "openai", model: "gpt-a", errorMessage: QUOTA_TEXT }), r.ctx);
    const first = await r.route({ reason: "retry", state: { phase: "building" }, messages: [entry], previous: prev("gpt-a") });
    await r.handlers.agent_before_settle(settleEvent({ provider: "openai", model: "gpt-b", errorMessage: QUOTA_TEXT, id: "e2" }), r.ctx);
    const second = await r.route({ reason: "retry", state: { phase: "building" }, messages: [entry], previous: prev("gpt-b") });
    console.log(first, second);
  '
  [ "$status" -eq 0 ]
  [ "$output" = "openai/gpt-b openai/gpt-b" ]
}

@test "tierOfModel checks primaries before backups when a lower tier primary is a higher tier backup" {
  run _js '
    const key = `${TIERS.standard.provider}/${TIERS.standard.id}`;
    console.log(failover.tierOfModel(key, TIERS, { deep: [TIERS.standard] }));
  '
  [ "$output" = "standard" ]
}
