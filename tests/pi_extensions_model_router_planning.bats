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

@test "reading a deep SKILL.md via bash sed enters planning and offers /handoff deep on Claude-pinned branch" {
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
    if (out.sent[0]?.msg !== "/handoff deep") process.exit(15);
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

@test "writing a plan file enters planning and triggers /handoff deep offer on Claude-pinned branch" {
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
    if (out.sent[0]?.msg !== "/handoff deep") process.exit(15);
  ' "$output"
}

# passes-at-base: editing a plan file during building (e.g. frontmatter tweak) must stay building
@test "editing a plan file during building does not re-enter planning" {
  local edit_plan='{"role":"assistant","content":[{"type":"toolCall","id":"ep1","name":"edit","arguments":{"path":"/ws/plans/p.md"}}]}'
  local edit_ok='{"role":"toolResult","toolCallId":"ep1","isError":false,"content":[]}'

  run _decide_planning "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"building\"},\"planFiles\":[\"/ws/plans/p.md\"],\"messages\":[$edit_plan,$edit_ok]}"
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
