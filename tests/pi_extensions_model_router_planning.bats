#!/usr/bin/env bats
# Tests for model-router planning detection: bash skill reads, plan-write entry, and turn-0 classification.
# select-on: ai/pi/extensions/model-router/* ai/pi/extensions/_shared/tiers.ts ai/pi/extensions/_shared/statements.ts ai/pi/extensions/_shared/tokenize.ts ai/pi/extensions/_shared/workspace.ts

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

INCIDENT_TIERS_JSON='{"deep":{"provider":"google-vertex","id":"gemini-4-neon","level":"high"},"standard":{"provider":"google-vertex-claude","id":"claude-sonnet-5-5","level":"medium"},"light":{"provider":"google-vertex-claude","id":"claude-haiku-5-5","level":"low"}}'
ALL_CLAUDE_TIERS_JSON='{"deep":{"provider":"google-vertex-claude","id":"claude-opus-5-5","level":"high"},"standard":{"provider":"google-vertex-claude","id":"claude-sonnet-5-5","level":"medium"},"light":{"provider":"google-vertex-claude","id":"claude-haiku-5-5","level":"low"}}'
CLAUDE_REPLY='{"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"stop","content":[{"type":"text","text":"ok"}]}'

_bash_skills() {
  node --input-type=module -e "
    const { bashReadSkills } = await import('$ROUTER/detect.ts');
    console.log(JSON.stringify(bashReadSkills(process.argv[1])));
  " "$1"
}

_decide_planning() {
  node --input-type=module -e "
    const { decide } = await import('$ROUTER/route.ts');
    const { bashReadSkills } = await import('$ROUTER/detect.ts');
    const input = JSON.parse(process.argv[1]);
    const plans = new Set(input.planFiles ?? []);
    const mutating = new Set(input.mutatingCommands ?? []);
    const decision = decide({
      reason: input.reason,
      state: input.state,
      messages: input.messages ?? [],
      hasPrevious: input.hasPrevious ?? false,
      hasFailed: input.hasFailed ?? false,
      isPlanFile: (path) => plans.has(path),
      isMutatingBash: (command) => mutating.has(command),
      bashReadSkills,
    });
    console.log(JSON.stringify(decision));
  " "$1"
}

_route_and_settle() {
  node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const spec = JSON.parse(process.argv[2]);
    const tiers = JSON.parse(process.argv[3]);
    const plans = new Set(spec.planFiles ?? []);
    let definition;
    const handlers = {};
    const notices = [];
    const confirms = [];
    const sent = [];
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
        planFileTest: () => (path) => plans.has(path),
        mutatingBashTest: () => () => false,
      },
    );
    const branch = spec.branch ?? [];
    const ctx = {
      cwd: "/tmp",
      mode: "tui",
      isIdle: () => true,
      hasPendingMessages: () => false,
      ui: {
        setStatus() {},
        notify(msg, level) { notices.push({ msg, level }); },
        async confirm(title, body) { confirms.push({ title, body }); return true; },
      },
      sessionManager: { getEntries: () => branch, getBranch: () => branch },
      modelRegistry: {
        find(provider, id) { return { provider, id, contextWindow: 1000000 }; },
      },
    };
    const res = await definition.route({ thinkingLevel: "medium", messages: [], ...spec.req }, ctx);
    await handlers.agent_settled({ type: "agent_settled", aborted: false }, ctx);
    await new Promise((r) => setImmediate(r));
    console.log(JSON.stringify({
      model: `${res.model.provider}/${res.model.id}`,
      thinkingLevel: res.thinkingLevel,
      state: res.state ?? null,
      notices,
      confirms: confirms.map((c) => c.title),
      sent,
    }));
  ' -- "$ROUTER/wire.ts" "$1" "$2"
}

@test "bashReadSkills extracts skill names from read-only file viewers" {
  run _bash_skills 'sed -n 1,60p /home/agent-maximum/.agents/skills/debugger/SKILL.md'
  [ "$status" -eq 0 ]
  [ "$output" = '["debugger"]' ]

  run _bash_skills 'cat ~/.agents/skills/brainstorming/SKILL.md | head -50'
  [ "$status" -eq 0 ]
  [ "$output" = '["brainstorming"]' ]

  run _bash_skills 'head -n 40 /s/writing-plans/SKILL.md && cat < /s/incident/SKILL.md'
  [ "$status" -eq 0 ]
  [ "$output" = '["writing-plans","incident"]' ]

  run _bash_skills "sed -e '1,20p' /s/debugger/SKILL.md"
  [ "$status" -eq 0 ]
  [ "$output" = '["debugger"]' ]
}

@test "bashReadSkills ignores in-place edits, redirects, sed scripts, and non-reader commands" {
  local cmd
  for cmd in \
    "sed -i 's/a/b/' /s/debugger/SKILL.md" \
    "sed --in-place 's/a/b/' /s/debugger/SKILL.md" \
    "sed 's|/debugger/SKILL.md|x|' foo.txt" \
    "cat > /s/debugger/SKILL.md" \
    "echo /s/debugger/SKILL.md" \
    "rg SKILL.md ai/skills/"
  do
    run _bash_skills "$cmd"
    [ "$status" -eq 0 ]
    [ "$output" = '[]' ]
  done
}

@test "reading a deep SKILL.md via bash sed enters planning and offers /otto-handoff deep on Claude-pinned branch" {
  local sed_call='{"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"toolUse","content":[{"type":"toolCall","id":"b1","name":"bash","arguments":{"command":"sed -n 1,60p /home/agent-maximum/.agents/skills/debugger/SKILL.md"}}]}'
  local sed_ok='{"role":"toolResult","toolCallId":"b1","isError":false,"content":[]}'
  local spec="{\"req\":{\"reason\":\"continuation\",\"messages\":[$CLAUDE_REPLY,$sed_call,$sed_ok]}}"

  run _route_and_settle "$spec" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  node --input-type=module -e '
    const out = JSON.parse(process.argv[1]);
    if (out.model !== "google-vertex-claude/claude-sonnet-5-5") process.exit(11);
    if (out.state?.phase !== "planning") process.exit(12);
    if (out.notices.length !== 1) process.exit(13);
    if (out.confirms[0] !== "Hand off to deep?") process.exit(14);
    if (out.sent[0]?.msg !== "/otto-handoff deep") process.exit(15);
  ' "$output"
}

# passes-at-base: failed bash skill read must stay on standard without flipping phase
@test "a failed bash skill read does not enter planning" {
  local sed_call='{"role":"assistant","content":[{"type":"toolCall","id":"b1","name":"bash","arguments":{"command":"sed -n 1,60p /s/debugger/SKILL.md"}}]}'
  local sed_fail='{"role":"toolResult","toolCallId":"b1","isError":true,"content":[]}'

  run _decide_planning "{\"reason\":\"continuation\",\"hasPrevious\":true,\"messages\":[$sed_call,$sed_fail]}"
  [ "$status" -eq 0 ]
  [ "$output" = '{"tier":"standard","keep":"previous"}' ]
}

@test "reading an execution SKILL.md via bash exits planning into building" {
  local cat_call='{"role":"assistant","content":[{"type":"toolCall","id":"b2","name":"bash","arguments":{"command":"cat /s/executing-plans/SKILL.md"}}]}'
  local cat_ok='{"role":"toolResult","toolCallId":"b2","isError":false,"content":[]}'

  run _decide_planning "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"planning\"},\"messages\":[$cat_call,$cat_ok]}"
  [ "$status" -eq 0 ]
  [ "$output" = '{"tier":"standard","state":{"phase":"building"}}' ]
}

@test "writing a plan file enters planning and triggers /otto-handoff deep offer on Claude-pinned branch" {
  local write_plan='{"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"toolUse","content":[{"type":"toolCall","id":"w1","name":"write","arguments":{"path":"/ws/plans/tier-backup-models.md"}}]}'
  local write_ok='{"role":"toolResult","toolCallId":"w1","isError":false,"content":[]}'
  local spec="{\"planFiles\":[\"/ws/plans/tier-backup-models.md\"],\"req\":{\"reason\":\"continuation\",\"messages\":[$CLAUDE_REPLY,$write_plan,$write_ok]}}"

  run _route_and_settle "$spec" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  node --input-type=module -e '
    const out = JSON.parse(process.argv[1]);
    if (out.model !== "google-vertex-claude/claude-sonnet-5-5") process.exit(11);
    if (out.state?.phase !== "planning") process.exit(12);
    if (out.notices.length !== 1) process.exit(13);
    if (out.confirms[0] !== "Hand off to deep?") process.exit(14);
    if (out.sent[0]?.msg !== "/otto-handoff deep") process.exit(15);
  ' "$output"
}

# passes-at-base: rewriting or editing a plan file during building must stay building
@test "editing or rewriting a plan file during building does not re-enter planning" {
  local edit_plan='{"role":"assistant","content":[{"type":"toolCall","id":"ep1","name":"edit","arguments":{"path":"/ws/plans/p.md"}}]}'
  local edit_ok='{"role":"toolResult","toolCallId":"ep1","isError":false,"content":[]}'
  run _decide_planning "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"building\"},\"planFiles\":[\"/ws/plans/p.md\"],\"messages\":[$edit_plan,$edit_ok]}"
  [ "$status" -eq 0 ]
  [ "$output" = '{"tier":"standard","keep":"previous"}' ]

  local write_plan='{"role":"assistant","content":[{"type":"toolCall","id":"wp1","name":"write","arguments":{"path":"/ws/plans/p.md"}}]}'
  local write_ok='{"role":"toolResult","toolCallId":"wp1","isError":false,"content":[]}'
  run _decide_planning "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"building\"},\"planFiles\":[\"/ws/plans/p.md\"],\"messages\":[$write_plan,$write_ok]}"
  [ "$status" -eq 0 ]
  [ "$output" = '{"tier":"standard","keep":"previous"}' ]
}

# passes-at-base: failed plan write must not enter planning
@test "a failed plan write does not enter planning" {
  local write_plan='{"role":"assistant","content":[{"type":"toolCall","id":"w1","name":"write","arguments":{"path":"/ws/plans/p.md"}}]}'
  local write_fail='{"role":"toolResult","toolCallId":"w1","isError":true,"content":[]}'

  run _decide_planning "{\"reason\":\"continuation\",\"hasPrevious\":true,\"planFiles\":[\"/ws/plans/p.md\"],\"messages\":[$write_plan,$write_fail]}"
  [ "$status" -eq 0 ]
  [ "$output" = '{"tier":"standard","keep":"previous"}' ]
}

# passes-at-base: parallel source edit wins tie over bash skill read and plan write in the same turn
@test "parallel source edit in the same turn wins over bash skill read and plan write" {
  local combo='{"role":"assistant","content":[{"type":"toolCall","id":"b1","name":"bash","arguments":{"command":"cat /s/debugger/SKILL.md"}},{"type":"toolCall","id":"w1","name":"write","arguments":{"path":"/ws/plans/p.md"}},{"type":"toolCall","id":"e1","name":"edit","arguments":{"path":"src/app.py"}}]}'
  local e_ok='{"role":"toolResult","toolCallId":"e1","isError":false,"content":[]}'
  local b_ok='{"role":"toolResult","toolCallId":"b1","isError":false,"content":[]}'
  local w_ok='{"role":"toolResult","toolCallId":"w1","isError":false,"content":[]}'

  run _decide_planning "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"planning\"},\"planFiles\":[\"/ws/plans/p.md\"],\"messages\":[$combo,$e_ok,$b_ok,$w_ok]}"
  [ "$status" -eq 0 ]
  [ "$output" = '{"tier":"standard","state":{"phase":"building"}}' ]
}

_route_turn0() {
  node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const spec = JSON.parse(process.argv[2]);
    const tiers = JSON.parse(process.argv[3]);
    let definition;
    const notices = [];
    const completeCalls = [];
    wire(
      {
        registerVirtualModel(d) { definition = d; },
        registerCommand() {},
        on() {},
        async setModel() { return true; },
        setThinkingLevel() {},
        sendUserMessage() {},
      },
      {
        loadTiers: () => tiers,
        loadPartialTiers: () => tiers,
        planFileTest: () => () => false,
        mutatingBashTest: () => () => false,
        classifyTimeoutMs: spec.timeoutMs ?? 3000,
      },
    );
    const controller = new AbortController();
    const branch = spec.branch ?? [];
    const ctx = {
      cwd: "/tmp",
      mode: "tui",
      ui: {
        setStatus() {},
        notify(msg, level) { notices.push({ msg, level }); },
      },
      sessionManager: { getEntries: () => branch, getBranch: () => branch },
      modelRegistry: {
        find(provider, id) {
          if (spec.missingLight && id === tiers.light.id) return undefined;
          return { provider, id, contextWindow: 1000000 };
        },
        async complete(model, context, options) {
          completeCalls.push({
            model: `${model.provider}/${model.id}`,
            maxTokens: options?.maxTokens,
            cacheRetention: options?.cacheRetention,
            userText: context.messages[0]?.content?.[0]?.text ?? "",
          });
          if (spec.completeBehavior === "throw") {
            if (spec.abortDuringCall) controller.abort();
            throw new Error("provider down");
          }
          if (spec.completeBehavior === "error") {
            return { stopReason: "error", errorMessage: "rate limited", content: [] };
          }
          if (spec.completeBehavior === "timeout") {
            return await new Promise((resolve) => {
              const keepAlive = setTimeout(() => resolve({ stopReason: "stop", content: [{ type: "text", text: "planning" }] }), 2000);
              options.signal.addEventListener("abort", () => {
                clearTimeout(keepAlive);
                resolve({ stopReason: "aborted", content: [] });
              }, { once: true });
            });
          }
          return {
            stopReason: "stop",
            content: [{ type: "text", text: spec.reply ?? "standard" }],
          };
        },
      },
    };
    try {
      const res = await definition.route(
        { thinkingLevel: "medium", messages: [], signal: controller.signal, ...spec.req },
        ctx,
      );
      console.log(JSON.stringify({
        model: `${res.model.provider}/${res.model.id}`,
        thinkingLevel: res.thinkingLevel,
        state: res.state ?? null,
        completeCalls,
        notices,
      }));
    } catch (error) {
      console.log(JSON.stringify({ error: error.message, completeCalls, notices }));
    }
  ' -- "$ROUTER/wire.ts" "$1" "$2"
}

@test "classify.ts parses strict planning/standard verdicts and clips oversized prompts" {
  run node --input-type=module -e "
    const { parseTurn0Classification, buildTurn0ClassifyContext, CLASSIFY_PROMPT_CAP } = await import('$ROUTER/classify.ts');
    const longPrompt = 'a'.repeat(CLASSIFY_PROMPT_CAP + 500);
    const ctx = buildTurn0ClassifyContext(longPrompt, 1);
    console.log(JSON.stringify({
      parsed: [
        parseTurn0Classification('planning'),
        parseTurn0Classification('  \`PLANNING.\`  '),
        parseTurn0Classification('standard'),
        parseTurn0Classification('planning maybe') ?? null,
        parseTurn0Classification('') ?? null,
        parseTurn0Classification('deep') ?? null,
      ],
      clippedLen: ctx.messages[0].content[0].text.length,
      cap: CLASSIFY_PROMPT_CAP,
    }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"parsed":["planning","planning","standard",null,null,null],"clippedLen":4000,"cap":4000}' ]
}

@test "turn-0 regression (01a27a51-148c): free-form planning prompt routes directly to deep before pinning" {
  local spec='{"reply":"planning","req":{"reason":"user","messages":[{"role":"user","content":"we need to support and set backup models for light/standard/deep"}]}}'
  run _route_turn0 "$spec" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  node --input-type=module -e '
    const out = JSON.parse(process.argv[1]);
    if (out.model !== "google-vertex/gemini-4-neon") process.exit(11);
    if (out.thinkingLevel !== "high") process.exit(12);
    if (out.state?.phase !== "planning") process.exit(13);
    if (out.completeCalls.length !== 1) process.exit(14);
    if (out.completeCalls[0].model !== "google-vertex-claude/claude-haiku-5-5") process.exit(15);
    if (out.completeCalls[0].maxTokens !== 16) process.exit(16);
    if (out.completeCalls[0].cacheRetention !== "none") process.exit(17);
  ' "$output"
}

@test "turn-0 classifier keeps standard-classified prompts on standard with no phase change" {
  local spec='{"reply":"standard","req":{"reason":"user","messages":[{"role":"user","content":"fix the typo in README.md"}]}}'
  run _route_turn0 "$spec" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  node --input-type=module -e '
    const out = JSON.parse(process.argv[1]);
    if (out.model !== "google-vertex-claude/claude-sonnet-5-5") process.exit(11);
    if (out.state !== null) process.exit(12);
    if (out.completeCalls.length !== 1) process.exit(13);
    if (out.notices.length !== 0) process.exit(14);
  ' "$output"
}

# passes-at-base: gating tests assert no classifier call on non-qualifying turns
@test "turn-0 classifier is skipped for same-vendor tiers, /skill: expansions, deep phrases, and pinned or non-user turns" {
  # Same-vendor deep/standard
  run _route_turn0 '{"reply":"planning","req":{"reason":"user","messages":[{"role":"user","content":"design auth"}]}}' "$ALL_CLAUDE_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"completeCalls":[]'* ]]
  [[ "$output" == *'"model":"google-vertex-claude/claude-sonnet-5-5"'* ]]

  # Non-deep /skill: expansion
  local ci_skill='{"role":"user","content":"<skill name=\"ci-failures\" location=\"/s/ci-failures/SKILL.md\">\nbody\n</skill>"}'
  run _route_turn0 "{\"reply\":\"planning\",\"req\":{\"reason\":\"user\",\"messages\":[$ci_skill]}}" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"completeCalls":[]'* ]]
  [[ "$output" == *'"model":"google-vertex-claude/claude-sonnet-5-5"'* ]]

  # Deep phrase already decided deep
  run _route_turn0 '{"reply":"standard","req":{"reason":"user","messages":[{"role":"user","content":"dig deeper into auth"}]}}' "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"completeCalls":[]'* ]]
  [[ "$output" == *'"model":"google-vertex/gemini-4-neon"'* ]]

  # Already-pinned branch (turn 2+)
  run _route_turn0 "{\"reply\":\"planning\",\"req\":{\"reason\":\"user\",\"messages\":[$CLAUDE_REPLY,{\"role\":\"user\",\"content\":\"design a new feature\"}]}}" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"completeCalls":[]'* ]]

  # Non-user reason (continuation)
  run _route_turn0 '{"reply":"planning","req":{"reason":"continuation","messages":[{"role":"user","content":"design auth"}]}}' "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"completeCalls":[]'* ]]
}

@test "turn-0 classifier failures warn and degrade to standard, while user abort propagates" {
  local base_msg='[{"role":"user","content":"design auth"}]'

  run _route_turn0 "{\"completeBehavior\":\"error\",\"req\":{\"reason\":\"user\",\"messages\":$base_msg}}" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"google-vertex-claude/claude-sonnet-5-5"'* ]]
  [[ "$output" == *'"level":"warning"'* ]]
  [[ "$output" == *'rate limited'* ]]

  run _route_turn0 "{\"completeBehavior\":\"timeout\",\"timeoutMs\":20,\"req\":{\"reason\":\"user\",\"messages\":$base_msg}}" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"google-vertex-claude/claude-sonnet-5-5"'* ]]
  [[ "$output" == *'timed out'* ]]

  run _route_turn0 "{\"missingLight\":true,\"req\":{\"reason\":\"user\",\"messages\":$base_msg}}" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"google-vertex-claude/claude-sonnet-5-5"'* ]]
  [[ "$output" == *'is not listed'* ]]

  run _route_turn0 "{\"reply\":\"maybe\",\"req\":{\"reason\":\"user\",\"messages\":$base_msg}}" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"model":"google-vertex-claude/claude-sonnet-5-5"'* ]]
  [[ "$output" == *'unrecognized verdict (reply: \"maybe\")'* ]]

  run _route_turn0 "{\"completeBehavior\":\"throw\",\"abortDuringCall\":true,\"req\":{\"reason\":\"user\",\"messages\":$base_msg}}" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"error":"provider down"'* ]]
}

@test "offer-triggered /otto-handoff deep keeps workbench/auto with seeded planning phase and offers standard on later build edit" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const tiers = JSON.parse(process.argv[2]);
    const available = [
      { provider: "workbench", id: "auto" },
      { provider: "google-vertex", id: "gemini-4-neon" },
      { provider: "google-vertex-claude", id: "claude-sonnet-5-5" },
      { provider: "google-vertex-claude", id: "claude-haiku-5-5" },
    ];
    const makeSession = () => {
      let def;
      const handlers = {};
      const commands = {};
      const setModels = [];
      const notices = [];
      const confirms = [];
      const sent = [];
      const completeCalls = [];
      const pi = {
        registerVirtualModel(d) { def = d; },
        registerCommand(name, c) { commands[name] = c; },
        on(ev, fn) { handlers[ev] = fn; },
        async setModel(m) { setModels.push(`${m.provider}/${m.id}`); return true; },
        setThinkingLevel() {},
        sendUserMessage(msg, opts) { sent.push({ msg, opts }); },
      };
      wire(pi, {
        loadTiers: () => tiers,
        loadPartialTiers: () => tiers,
        planFileTest: () => () => false,
        mutatingBashTest: () => () => false,
        serializeConversation: () => "CONV",
        convertToLlm: (m) => m,
      });
      return { get def() { return def; }, handlers, commands, setModels, notices, confirms, sent, completeCalls };
    };

    const s1 = makeSession();
    const s2 = makeSession();
    const s1Branch = [
      { type: "message", message: { role: "assistant", provider: "google-vertex-claude", model: "claude-sonnet-5-5", stopReason: "stop", content: [{ type: "text", text: "ok" }] } },
      { type: "message", message: { role: "user", content: "dig deeper into this" } },
    ];
    const makeCtx = (sess, branch, file, onNewSession) => ({
      cwd: "/tmp",
      mode: "tui",
      model: { provider: "workbench", id: "auto" },
      isIdle: () => true,
      hasPendingMessages: () => false,
      waitForIdle: async () => {},
      ui: {
        setStatus() {},
        notify(msg, level) { sess.notices.push({ msg, level }); },
        async confirm(title, body) { sess.confirms.push({ title, body }); return true; },
        setEditorText() {},
        async custom(factory) {
          return await new Promise((resolve) => factory({}, {}, {}, resolve));
        },
      },
      sessionManager: { getEntries: () => branch, getBranch: () => branch, getSessionFile: () => file },
      modelRegistry: {
        getAvailable: () => available,
        find(provider, id) { return { provider, id, contextWindow: 1000000 }; },
        async complete(model) {
          sess.completeCalls.push(`${model.provider}/${model.id}`);
          return { stopReason: "stop", content: [{ type: "text", text: "SUMMARY" }] };
        },
      },
      newSession: onNewSession,
    });

    const ctx1 = makeCtx(s1, s1Branch, "/sessions/s1.jsonl", async (opts) => {
      const ctx2 = makeCtx(s2, [], "/sessions/s2.jsonl", async () => ({ cancelled: true }));
      await s2.handlers.session_start({ type: "session_start", reason: "new", previousSessionFile: opts.parentSession }, ctx2);
      await opts.withSession(ctx2);
      return { cancelled: false };
    });

    // Trigger deep offer from building via "dig deeper" (offer.phase=building, offer.tier=deep)
    await s1.def.route({ reason: "user", state: { phase: "building" }, thinkingLevel: "medium", messages: s1Branch.map((e) => e.message) }, ctx1);
    await s1.handlers.agent_settled({ type: "agent_settled", aborted: false }, ctx1);
    await new Promise((r) => setImmediate(r));
    // Dispatch the /otto-handoff deep command that agent_settled queued
    await s1.commands["otto-handoff"].handler("deep", ctx1);

    // Fresh session s2: turn 0 must route directly to gemini-4-neon with state planning and zero classifier calls
    const ctx2 = makeCtx(s2, [], "/sessions/s2.jsonl", async () => ({ cancelled: true }));
    const r0 = await s2.def.route({ reason: "user", thinkingLevel: "medium", messages: [{ role: "user", content: "SUMMARY" }] }, ctx2);
    const s2Turn0CompleteCalls = s2.completeCalls.length;

    // Later non-plan edit in s2 flips to building and offers /otto-handoff standard
    const editMsg = { role: "assistant", provider: "google-vertex", model: "gemini-4-neon", stopReason: "toolUse", content: [{ type: "toolCall", id: "e1", name: "edit", arguments: { path: "src/a.ts" } }] };
    const editOk = { role: "toolResult", toolCallId: "e1", isError: false, content: [] };
    const ctx2Build = makeCtx(s2, [{ type: "message", message: editMsg }, { type: "message", message: editOk }], "/sessions/s2.jsonl", async () => ({ cancelled: true }));
    const r1 = await s2.def.route({ reason: "continuation", state: r0.state, thinkingLevel: "medium", messages: [editMsg, editOk] }, ctx2Build);
    await s2.handlers.agent_settled({ type: "agent_settled", aborted: false }, ctx2Build);
    await new Promise((r) => setImmediate(r));

    // Accept the /otto-handoff standard offer; summary containing a DEEP_PHRASES string must still route to standard
    const s3 = makeSession();
    const ctx2Handoff = makeCtx(s2, [{ type: "message", message: editMsg }, { type: "message", message: editOk }], "/sessions/s2.jsonl", async (opts) => {
      const ctx3 = makeCtx(s3, [], "/sessions/s3.jsonl", async () => ({ cancelled: true }));
      await s3.handlers.session_start({ type: "session_start", reason: "new", previousSessionFile: opts.parentSession }, ctx3);
      await opts.withSession(ctx3);
      return { cancelled: false };
    });
    await s2.commands["otto-handoff"].handler("standard", ctx2Handoff);
    const ctx3 = makeCtx(s3, [], "/sessions/s3.jsonl", async () => ({ cancelled: true }));
    const r3 = await s3.def.route({
      reason: "user",
      thinkingLevel: "medium",
      messages: [{ role: "user", content: "Summary: we had to find the root cause before editing src/a.ts." }],
    }, ctx3);

    console.log(JSON.stringify({
      s2SetModels: s2.setModels,
      s2Turn0Model: `${r0.model.provider}/${r0.model.id}`,
      s2Turn0State: r0.state,
      s2Turn0CompleteCalls,
      s2BuildState: r1.state,
      s2BuildConfirms: s2.confirms.map((c) => c.title),
      s2BuildSent: s2.sent.map((x) => x.msg),
      s3SetModels: s3.setModels,
      s3Turn0Model: `${r3.model.provider}/${r3.model.id}`,
      s3Turn0State: r3.state,
      s3CompleteCalls: s3.completeCalls,
    }));
  ' -- "$ROUTER/wire.ts" "$INCIDENT_TIERS_JSON"
  [ "$status" -eq 0 ]
  node --input-type=module -e '
    const out = JSON.parse(process.argv[1]);
    if (out.s2SetModels[0] !== "workbench/auto") process.exit(11);
    if (out.s2Turn0Model !== "google-vertex/gemini-4-neon") process.exit(12);
    if (out.s2Turn0State?.phase !== "planning") process.exit(13);
    if (out.s2Turn0CompleteCalls !== 0) process.exit(14);
    if (out.s2BuildState?.phase !== "building") process.exit(15);
    if (out.s2BuildConfirms[0] !== "Hand off to standard?") process.exit(16);
    if (out.s2BuildSent[0] !== "/otto-handoff standard") process.exit(17);
    if (out.s3SetModels[0] !== "workbench/auto") process.exit(18);
    if (out.s3Turn0Model !== "google-vertex-claude/claude-sonnet-5-5") process.exit(19);
    if (out.s3Turn0State?.phase !== "building") process.exit(20);
    if (out.s3CompleteCalls.length !== 0) process.exit(21);
  ' "$output"
}
