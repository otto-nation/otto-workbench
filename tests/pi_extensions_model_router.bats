#!/usr/bin/env bats
# Tests for the model-router Pi extension: which tier a workbench/auto request goes to.
# select-on: ai/pi/extensions/model-router/* ai/pi/extensions/_shared/workspace.ts ai/pi/extensions/_shared/spend.ts ai/pi/extensions/_shared/statements.ts ai/pi/extensions/_shared/tokenize.ts ai/pi/extensions-cli/detect.ts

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

# _decide INPUT_JSON — decide() on INPUT_JSON, printed as JSON. `planFiles` lists
# the paths the plan predicate answers yes for; `mutatingCommands` the bash
# commands the mutating predicate answers yes for. route.ts imports nothing, so
# node loads it directly.
_decide() {
  node --input-type=module -e "
    const { decide } = await import('$ROUTER/route.ts');
    const input = JSON.parse(process.argv[1]);
    const plans = new Set(input.planFiles ?? []);
    const mutating = new Set(input.mutatingCommands ?? []);
    const decision = decide({
      reason: input.reason, state: input.state, messages: input.messages ?? [],
      hasPrevious: input.hasPrevious ?? false, hasFailed: input.hasFailed ?? false,
      isPlanFile: (path) => plans.has(path),
      isMutatingBash: (command) => mutating.has(command),
    });
    console.log(JSON.stringify(decision));
  " "$1"
}

# Message fixtures, in the shapes Pi sends.
SKILL_COMMAND='{"role":"user","content":"<skill name=\"brainstorming\" location=\"/s/brainstorming/SKILL.md\">\nbody\n</skill>"}'
SKILL_READ='{"role":"assistant","content":[{"type":"toolCall","id":"r1","name":"read","arguments":{"path":"/home/u/.agents/skills/writing-plans/SKILL.md"}}]}'
DEBUGGER_SKILL='{"role":"user","content":"<skill name=\"debugger\" location=\"/s/debugger/SKILL.md\">\nbody\n</skill>"}'
POSTMORTEM_SKILL='{"role":"user","content":"<skill name=\"session-postmortem\" location=\"/s/session-postmortem/SKILL.md\">\nbody\n</skill>"}'
IRM_POSTMORTEM_SKILL='{"role":"user","content":"<skill name=\"postmortem\" location=\"/s/postmortem/SKILL.md\">\nbody\n</skill>"}'
WRITE_POSTMORTEM='{"role":"assistant","content":[{"type":"toolCall","id":"pm1","name":"write","arguments":{"path":"/state/sessions/abc/POSTMORTEM.md"}}]}'
WRITE_POSTMORTEM_OK='{"role":"toolResult","toolCallId":"pm1","isError":false,"content":[]}'
OTHER_SKILL='{"role":"user","content":"<skill name=\"pdf-tools\" location=\"/s/pdf-tools/SKILL.md\">x</skill>"}'
CI_SKILL='{"role":"user","content":"<skill name=\"ci-failures\" location=\"/s/ci-failures/SKILL.md\">\nfind the root cause\n</skill>"}'
EXEC_SKILL_READ='{"role":"assistant","content":[{"type":"toolCall","id":"x1","name":"read","arguments":{"path":"/home/u/.agents/skills/executing-plans/SKILL.md"}}]}'
TIED_SKILLS='{"role":"assistant","content":[{"type":"toolCall","id":"d1","name":"read","arguments":{"path":"/s/debugger/SKILL.md"}},{"type":"toolCall","id":"t1","name":"read","arguments":{"path":"/s/test-driven-development/SKILL.md"}}]}'
EDIT_CODE='{"role":"assistant","content":[{"type":"toolCall","id":"e1","name":"edit","arguments":{"path":"src/app.py"}}]}'
EDIT_CODE_OK='{"role":"toolResult","toolCallId":"e1","isError":false,"content":[]}'
EDIT_CODE_FAILED='{"role":"toolResult","toolCallId":"e1","isError":true,"content":[]}'
WRITE_PLAN='{"role":"assistant","content":[{"type":"toolCall","id":"w1","name":"write","arguments":{"path":"/ws/plans/p.md"}}]}'
WRITE_PLAN_OK='{"role":"toolResult","toolCallId":"w1","isError":false,"content":[]}'
BASH_SED='{"role":"assistant","content":[{"type":"toolCall","id":"b1","name":"bash","arguments":{"command":"sed -i src/app.py"}}]}'
BASH_SED_OK='{"role":"toolResult","toolCallId":"b1","isError":false,"content":[]}'
BASH_SED_FAIL='{"role":"toolResult","toolCallId":"b1","isError":true,"content":[]}'

@test "a new session starts on the standard tier" {
  run _decide '{"reason":"user","messages":[{"role":"user","content":"hi"}]}'
  [ "$status" -eq 0 ]
  [ "$output" = '{"tier":"standard"}' ]
}

@test "a planning skill loaded with /skill: marks planning, on deep" {
  run _decide "{\"reason\":\"user\",\"messages\":[$SKILL_COMMAND]}"
  [ "$output" = '{"tier":"deep","state":{"phase":"planning"}}' ]
}

@test "a planning skill the model reads marks planning, on deep" {
  run _decide "{\"reason\":\"continuation\",\"hasPrevious\":true,\"messages\":[$SKILL_READ]}"
  [ "$output" = '{"tier":"deep","state":{"phase":"planning"}}' ]
}

@test "an investigation skill loaded with /skill: marks planning, on deep" {
  run _decide "{\"reason\":\"user\",\"messages\":[$DEBUGGER_SKILL]}"
  [ "$output" = '{"tier":"deep","state":{"phase":"planning"}}' ]
}

@test "session-postmortem loaded with /skill: marks planning, on deep" {
  run _decide "{\"reason\":\"user\",\"messages\":[$POSTMORTEM_SKILL]}"
  [ "$output" = '{"tier":"deep","state":{"phase":"planning"}}' ]
}

@test "postmortem loaded with /skill: marks planning, on deep" {
  run _decide "{\"reason\":\"user\",\"messages\":[$IRM_POSTMORTEM_SKILL]}"
  [ "$output" = '{"tier":"deep","state":{"phase":"planning"}}' ]
}

@test "writing a session POSTMORTEM.md keeps the session planning, on deep" {
  run _decide "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"planning\"},\"planFiles\":[\"/state/sessions/abc/POSTMORTEM.md\"],\"messages\":[$SKILL_COMMAND,$WRITE_POSTMORTEM,$WRITE_POSTMORTEM_OK]}"
  [ "$output" = '{"tier":"deep","keep":"previous"}' ]
}

@test "any other skill leaves the session where it is" {
  run _decide "{\"reason\":\"user\",\"messages\":[$OTHER_SKILL]}"
  [ "$output" = '{"tier":"standard"}' ]
}

@test "writing the plan itself keeps the session planning, on deep" {
  run _decide "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"planning\"},\"planFiles\":[\"/ws/plans/p.md\"],\"messages\":[$SKILL_COMMAND,$WRITE_PLAN,$WRITE_PLAN_OK]}"
  [ "$output" = '{"tier":"deep","keep":"previous"}' ]
}

@test "the first edit outside the plans moves the session to building, on standard" {
  run _decide "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"planning\"},\"messages\":[$SKILL_COMMAND,$EDIT_CODE,$EDIT_CODE_OK]}"
  [ "$output" = '{"tier":"standard","state":{"phase":"building"}}' ]
}

@test "an edit that failed changed nothing, so the session stays planning" {
  run _decide "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"planning\"},\"messages\":[$SKILL_COMMAND,$EDIT_CODE,$EDIT_CODE_FAILED]}"
  [ "$output" = '{"tier":"deep","keep":"previous"}' ]
}

@test "a planning skill loaded after the build marks planning again, on deep" {
  # A second feature in one session, after a small fix.
  run _decide "{\"reason\":\"user\",\"state\":{\"phase\":\"building\"},\"messages\":[$EDIT_CODE,$EDIT_CODE_OK,$SKILL_COMMAND]}"
  [ "$output" = '{"tier":"deep","state":{"phase":"planning"}}' ]
}

@test "an edit after the planning skill leaves the old load behind" {
  run _decide "{\"reason\":\"user\",\"state\":{\"phase\":\"building\"},\"messages\":[$SKILL_COMMAND,$EDIT_CODE,$EDIT_CODE_OK]}"
  [ "$output" = '{"tier":"standard"}' ]
}

@test "with both events compacted out of view the stored phase stands" {
  run _decide '{"reason":"user","state":{"phase":"planning"},"messages":[{"role":"user","content":"continue"}]}'
  [ "$output" = '{"tier":"deep"}' ]
}

@test "a tool follow-up stays on the model that answered" {
  run _decide '{"reason":"continuation","hasPrevious":true,"state":{"phase":"planning"}}'
  [ "$output" = '{"tier":"deep","keep":"previous"}' ]
}

@test "a retry stays on the model that failed" {
  run _decide '{"reason":"retry","hasFailed":true,"hasPrevious":true}'
  [ "$output" = '{"tier":"standard","keep":"failed"}' ]
}

@test "a user turn routes to the phase's tier, not to whatever answered last" {
  run _decide '{"reason":"user","hasPrevious":true,"state":{"phase":"planning"}}'
  [ "$output" = '{"tier":"deep"}' ]
}

@test "a request outside the agent loop goes to light and carries no state" {
  run _decide "{\"reason\":\"direct\",\"hasPrevious\":true,\"state\":{\"phase\":\"planning\"},\"messages\":[$EDIT_CODE,$EDIT_CODE_OK]}"
  [ "$output" = '{"tier":"light"}' ]
}

@test "an execution skill after planning moves the session to building" {
  run _decide "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"planning\"},\"messages\":[$SKILL_COMMAND,$EXEC_SKILL_READ]}"
  [ "$output" = '{"tier":"standard","state":{"phase":"building"}}' ]
}

@test "when a deep skill and an execution skill share a message, building wins" {
  run _decide "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"planning\"},\"messages\":[$TIED_SKILLS]}"
  [ "$output" = '{"tier":"standard","state":{"phase":"building"}}' ]
}

@test "a successful mutating bash after planning moves the session to building" {
  run _decide "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"planning\"},\"mutatingCommands\":[\"sed -i src/app.py\"],\"messages\":[$SKILL_COMMAND,$BASH_SED,$BASH_SED_OK]}"
  [ "$output" = '{"tier":"standard","state":{"phase":"building"}}' ]
}

@test "a mutating bash that failed changed nothing, so the session stays planning" {
  run _decide "{\"reason\":\"continuation\",\"hasPrevious\":true,\"state\":{\"phase\":\"planning\"},\"mutatingCommands\":[\"sed -i src/app.py\"],\"messages\":[$SKILL_COMMAND,$BASH_SED,$BASH_SED_FAIL]}"
  [ "$output" = '{"tier":"deep","keep":"previous"}' ]
}

@test "dig deeper on a user turn goes to deep without changing the stored phase" {
  run _decide '{"reason":"user","messages":[{"role":"user","content":"dig deeper into auth"}]}'
  [ "$output" = '{"tier":"deep"}' ]
}

@test "the next user turn after dig deeper is back on standard" {
  run _decide '{"reason":"user","messages":[{"role":"user","content":"dig deeper into auth"},{"role":"assistant","content":"ok"},{"role":"user","content":"thanks"}]}'
  [ "$output" = '{"tier":"standard"}' ]
}

@test "dig deeper while building goes to deep for that turn only" {
  run _decide '{"reason":"user","state":{"phase":"building"},"messages":[{"role":"user","content":"find the root cause of this flake"}]}'
  [ "$output" = '{"tier":"deep"}' ]
}

@test "bare investigate does not go to deep" {
  run _decide '{"reason":"user","messages":[{"role":"user","content":"investigate the logs"}]}'
  [ "$output" = '{"tier":"standard"}' ]
}

@test "root cause inside an expanded skill body does not go to deep" {
  run _decide "{\"reason\":\"user\",\"messages\":[$CI_SKILL]}"
  [ "$output" = '{"tier":"standard"}' ]
}

@test "root cause after an expanded skill still goes to deep" {
  run _decide "{\"reason\":\"user\",\"messages\":[{\"role\":\"user\",\"content\":\"<skill name=\\\"ci-failures\\\" location=\\\"/s/ci-failures/SKILL.md\\\">\\nbody\\n</skill>\\nfind the root cause\"}]}"
  [ "$output" = '{"tier":"deep"}' ]
}

@test "a compaction summary mentioning dig deeper does not go to deep" {
  run _decide '{"reason":"user","messages":[{"role":"user","content":"The conversation history before this point was compacted into the following summary:\ndig deeper"}]}'
  [ "$output" = '{"tier":"standard"}' ]
}

@test "a quoted skill name in the middle of a message is not a load" {
  run _decide '{"reason":"user","messages":[{"role":"user","content":"see <skill name=\"brainstorming\" location=\"/s/brainstorming/SKILL.md\">x</skill>"}]}'
  [ "$output" = '{"tier":"standard"}' ]
}

@test "an unrecognized stored phase is treated as standard" {
  run _decide '{"reason":"user","state":{"phase":"deep"},"messages":[{"role":"user","content":"hi"}]}'
  [ "$output" = '{"tier":"standard"}' ]
}

# ── The tiers ─────────────────────────────────────────────────────────────────

_parse_tiers() {
  node --input-type=module -e "
    const { parseTiers } = await import('$ROUTER/detect.ts');
    try { console.log(JSON.stringify(parseTiers(process.argv[1]))); }
    catch (error) { console.log('ERROR ' + error.message); process.exit(3); }
  " "$1"
}

@test "the tiers are read from config models' tiers" {
  run _parse_tiers '{"tiers":{"deep":{"provider":"anthropic","id":"claude-opus-5-5","level":"high"},"standard":{"provider":"anthropic","id":"claude-sonnet-5-5","level":null},"light":{"provider":"anthropic","id":"claude-haiku-5-5","level":null}}}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"deep":{"provider":"anthropic","id":"claude-opus-5-5","level":"high"}'* ]]
}

@test "a tier unset or naming no provider is refused, naming the key" {
  run _parse_tiers '{"tiers":{"deep":{"provider":"anthropic","id":"claude-opus-5-5","level":null},"standard":{"provider":null,"id":"claude-sonnet-5-5","level":null}}}'
  [ "$status" -eq 3 ]
  [[ "$output" == *"set models.standard, models.light in config.yml"* ]]
}

@test "the router's provider and id are the ones sync writes" {
  run node --input-type=module -e "
    const { ROUTER_PROVIDER, ROUTER_ID } = await import('$ROUTER/route.ts');
    console.log(ROUTER_PROVIDER + '/' + ROUTER_ID);
  "
  [ "$status" -eq 0 ]
  run python3 -c "
import sys; sys.path.insert(0, '$REPO_ROOT/ai/lib')
from agent.harness_models import ROUTER_PROVIDER, ROUTER_ID
print(f'{ROUTER_PROVIDER}/{ROUTER_ID}')
"
  [ "$output" = "workbench/auto" ]
}

# ── Plans and specs ──────────────────────────────────────────────────────────

# _plan_test CWD PATH... — planFileTest(CWD) on each PATH, one yes/no per line.
_plan_test() {
  node --input-type=module -e "
    const { planFileTest } = await import('$ROUTER/detect.ts');
    const [cwd, ...paths] = process.argv.slice(1);
    const test = planFileTest(cwd);
    for (const path of paths) console.log(test(path) ? 'yes' : 'no');
  " "$@"
}

@test "a plan or spec in the workspace is told from the code beside it" {
  local root container
  root="$(cd "$BATS_TEST_TMPDIR" && pwd -P)"
  container="$root/container"
  git init -q --initial-branch=main "$root/seed"
  git -C "$root/seed" -c user.email=t@e -c user.name=T commit -q --allow-empty -m init
  mkdir -p "$container"
  git clone -q --bare "$root/seed" "$container/.git"
  git -C "$container" worktree add -q "$container/feature" -b feature

  run _plan_test "$container/feature" \
    "$container/workspace/plans/p.md" "$container/workspace/specs/new/s.md" \
    "src/app.py" "$container/feature/workspace/plans/p.md" "$container/workspace/plansish.md"
  [ "$status" -eq 0 ]
  [ "$output" = $'yes\nyes\nno\nno\nno' ]
}

@test "a session started from the container itself still tells a plan from code" {
  local root container
  root="$(cd "$BATS_TEST_TMPDIR" && pwd -P)"
  container="$root/container"
  git init -q --initial-branch=main "$root/seed"
  git -C "$root/seed" -c user.email=t@e -c user.name=T commit -q --allow-empty -m init
  mkdir -p "$container"
  git clone -q --bare "$root/seed" "$container/.git"
  git -C "$container" worktree add -q "$container/feature" -b feature

  run _plan_test "$container" "workspace/specs/s.md" "feature/src/app.py"
  [ "$status" -eq 0 ]
  [ "$output" = $'yes\nno' ]
}

@test "outside a repository with a workspace nothing is a plan" {
  run _plan_test "$BATS_TEST_TMPDIR" "$BATS_TEST_TMPDIR/plans/p.md"
  [ "$status" -eq 0 ]
  [ "$output" = "no" ]
}

@test "a session POSTMORTEM.md under the state dir stays a plan" {
  local state
  state="$BATS_TEST_TMPDIR/state"
  mkdir -p "$state/sessions/abc-123" "$state/reviews" "$BATS_TEST_TMPDIR/sessions/abc-123"
  printf 'x\n' > "$state/sessions/abc-123/POSTMORTEM.md"
  printf 'x\n' > "$state/sessions/abc-123/NOTES.md"
  printf 'x\n' > "$state/reviews/POSTMORTEM.md"
  printf 'x\n' > "$BATS_TEST_TMPDIR/sessions/abc-123/POSTMORTEM.md"
  export WORKBENCH_STATE_DIR="$state"
  unset XDG_STATE_HOME || true
  run _plan_test "$BATS_TEST_TMPDIR" \
    "$state/sessions/abc-123/POSTMORTEM.md" \
    "$state/sessions/abc-123/NOTES.md" \
    "$state/reviews/POSTMORTEM.md" \
    "$BATS_TEST_TMPDIR/sessions/abc-123/POSTMORTEM.md"
  [ "$status" -eq 0 ]
  [ "$output" = $'yes\nno\nno\nno' ]
}

@test "a session POSTMORTEM.md written with a ~/ path stays a plan" {
  local home state
  home="$BATS_TEST_TMPDIR/home"
  state="$home/.local/state/workbench"
  mkdir -p "$state/sessions/abc-123"
  printf 'x\n' > "$state/sessions/abc-123/POSTMORTEM.md"
  export HOME="$home"
  unset WORKBENCH_STATE_DIR XDG_STATE_HOME || true
  # The subject is the unexpanded token Pi stores, not a shell expansion.
  # shellcheck disable=SC2088
  run _plan_test "$BATS_TEST_TMPDIR" \
    "~/.local/state/workbench/sessions/abc-123/POSTMORTEM.md" \
    "@~/.local/state/workbench/sessions/abc-123/POSTMORTEM.md"
  [ "$status" -eq 0 ]
  [ "$output" = $'yes\nyes' ]
}

@test "a session POSTMORTEM.md under XDG_STATE_HOME stays a plan" {
  local xdg
  xdg="$BATS_TEST_TMPDIR/xdg"
  mkdir -p "$xdg/workbench/sessions/abc-123"
  printf 'x\n' > "$xdg/workbench/sessions/abc-123/POSTMORTEM.md"
  export XDG_STATE_HOME="$xdg"
  unset WORKBENCH_STATE_DIR || true
  run _plan_test "$BATS_TEST_TMPDIR" "$xdg/workbench/sessions/abc-123/POSTMORTEM.md"
  [ "$status" -eq 0 ]
  [ "$output" = "yes" ]
}

@test "a session POSTMORTEM.md under default HOME stays a plan" {
  local home
  home="$BATS_TEST_TMPDIR/home"
  mkdir -p "$home/.local/state/workbench/sessions/abc-123"
  printf 'x\n' > "$home/.local/state/workbench/sessions/abc-123/POSTMORTEM.md"
  export HOME="$home"
  unset WORKBENCH_STATE_DIR XDG_STATE_HOME || true
  run _plan_test "$BATS_TEST_TMPDIR" \
    "$home/.local/state/workbench/sessions/abc-123/POSTMORTEM.md"
  [ "$status" -eq 0 ]
  [ "$output" = "yes" ]
}

# _mutating PLAN_JSON COMMAND... — mutatingBashTest on each COMMAND, one yes/no.
_mutating() {
  node --input-type=module -e "
    const { mutatingBashTest } = await import('$ROUTER/detect.ts');
    const plans = new Set(JSON.parse(process.argv[1]));
    const test = mutatingBashTest((path) => plans.has(path));
    for (const cmd of process.argv.slice(2)) console.log(test(cmd) ? 'yes' : 'no');
  " "$@"
}

@test "mutating bash: sed -i and git apply leave; git fetch and scratch redirects do not" {
  run _mutating '[]' 'sed -i src/app.py' 'git apply foo.patch' 'git fetch origin' \
    'pytest tests/foo.py > /tmp/out.txt 2>&1' 'rg foo'
  [ "$status" -eq 0 ]
  [ "$output" = $'yes\nyes\nno\nno\nno' ]
}

@test "mutating bash: tee with a redirect fd is not a destination, env-prefixed apply is" {
  run _mutating '[]' \
    'pytest tests/foo.py | tee /tmp/out.txt 2>&1' \
    'echo hi | tee /ws/plans/p.md 2>/dev/null' \
    'FOO=1 git apply foo.patch' \
    'LANG=C sed -i s/a/b/ src/app.py'
  [ "$status" -eq 0 ]
  [ "$output" = $'no\nyes\nyes\nyes' ]
}

@test "mutating bash: sed -i script and BSD suffix are not file operands" {
  run _mutating '["/ws/plans/p.md"]' \
    'sed -i s/foo/bar/ /ws/plans/p.md' \
    'sed -i "" s/foo/bar/ /ws/plans/p.md' \
    'sed -i s/foo/bar/ /tmp/out.txt' \
    'sed --in-place s/foo/bar/ src/app.py'
  [ "$status" -eq 0 ]
  [ "$output" = $'no\nno\nno\nyes' ]
}

@test "mutating bash: git apply dry-run flags do not mutate" {
  run _mutating '[]' 'git apply --check foo.patch' 'git apply --stat foo.patch' 'git apply foo.patch'
  [ "$status" -eq 0 ]
  [ "$output" = $'no\nno\nyes' ]
}

@test "mutating bash: a redirect into a plan stays a plan write" {
  run _mutating '["/ws/plans/p.md"]' 'cat > /ws/plans/p.md'
  [ "$status" -eq 0 ]
  [ "$output" = "no" ]
}

@test "scratch prefixes match the review-guard list" {
  run node --input-type=module -e "
    const router = await import('$ROUTER/detect.ts');
    const review = await import('$REPO_ROOT/ai/pi/extensions-cli/detect.ts');
    console.log(JSON.stringify(router.SCRATCH_PREFIXES) === JSON.stringify(review.SCRATCH_PREFIXES) ? 'yes' : 'no');
  "
  [ "$status" -eq 0 ]
  [ "$output" = "yes" ]
}

# ── The registered model, end to end ─────────────────────────────────────────

# _route REQUEST_JSON — loads wire.ts with a stand-in `pi` and `ctx`, routes
# REQUEST_JSON, and prints the provider/id and level it went to. wire.ts
# imports only types from the SDK, so node loads it; the tiers come from the
# real `config models` against the sandbox config.
_route() {
  node --input-type=module -e "
    const { wire: register } = await import('$ROUTER/wire.ts');
    let definition;
    register({ registerVirtualModel: (d) => { definition = d; }, registerCommand() {}, on() {} });
    const ctx = {
      cwd: process.argv[2],
      modelRegistry: { find: (provider, id) => provider === 'nowhere' ? undefined : { provider, id, contextWindow: id.endsWith('luna') ? 200000 : 1000000 } },
    };
    const request = JSON.parse(process.argv[1]);
    try {
      const route = await definition.route({ thinkingLevel: 'medium', messages: [], ...request }, ctx);
      console.log(definition.provider + '/' + definition.id, route.model.provider + '/' + route.model.id, route.thinkingLevel);
    } catch (error) { console.log('ERROR ' + error.message); process.exit(3); }
  " "$1" "$BATS_TEST_TMPDIR"
}

_seed_tiers() {
  export WORKBENCH_CONFIG_DIR="$BATS_TEST_TMPDIR/config"
  mkdir -p "$WORKBENCH_CONFIG_DIR"
  printf '%s\n' 'models:' "  deep: $1" "  standard: $2" "  light: $3" '  session: auto' \
    > "$WORKBENCH_CONFIG_DIR/config.yml"
}

@test "a user turn reaches the standard tier's model at its level" {
  _seed_tiers anthropic/claude-opus-5-5:high anthropic/claude-sonnet-5-5:low openai/gpt-6-luna
  run _route '{"reason":"user"}'
  [ "$status" -eq 0 ]
  [ "$output" = "workbench/auto anthropic/claude-sonnet-5-5 low" ]
}

@test "a planning skill reaches the deep tier's model at its level" {
  _seed_tiers anthropic/claude-opus-5-5:high anthropic/claude-sonnet-5-5:low openai/gpt-6-luna
  run _route "{\"reason\":\"user\",\"messages\":[$SKILL_COMMAND]}"
  [ "$status" -eq 0 ]
  [ "$output" = "workbench/auto anthropic/claude-opus-5-5 high" ]
}

@test "a tier with no level runs at the level the session selected" {
  _seed_tiers anthropic/claude-opus-5-5 anthropic/claude-sonnet-5-5 openai/gpt-6-luna
  run _route '{"reason":"direct"}'
  [ "$output" = "workbench/auto openai/gpt-6-luna medium" ]
}

@test "a follow-up keeps the model that answered, at its level" {
  _seed_tiers anthropic/claude-opus-5-5 anthropic/claude-sonnet-5-5 openai/gpt-6-luna
  run _route '{"reason":"continuation","previous":{"model":{"provider":"p","id":"answered"},"thinkingLevel":"high"}}'
  [ "$output" = "workbench/auto p/answered high" ]
}

@test "a summary goes to light only when light can hold the conversation" {
  _seed_tiers anthropic/claude-opus-5-5 anthropic/claude-sonnet-5-5 openai/gpt-6-luna
  run _route '{"reason":"direct","previous":{"model":{"provider":"anthropic","id":"claude-opus-5-5","contextWindow":1000000},"thinkingLevel":"high"}}'
  [ "$output" = "workbench/auto anthropic/claude-opus-5-5 high" ]
  run _route '{"reason":"direct","previous":{"model":{"provider":"anthropic","id":"claude-opus-5-5","contextWindow":100000}}}'
  [ "$output" = "workbench/auto openai/gpt-6-luna medium" ]
}

@test "the virtual model offers every level a tier may carry" {
  run node --input-type=module -e "
    const { wire: register } = await import('$ROUTER/wire.ts');
    let definition;
    register({ registerVirtualModel: (d) => { definition = d; }, registerCommand() {}, on() {} });
    console.log(definition.thinkingLevels.join(','));
  "
  [ "$output" = "off,minimal,low,medium,high,xhigh,max" ]
  run python3 -c "
import sys; sys.path.insert(0, '$REPO_ROOT/ai/lib')
from core.phases import Thinking
print(','.join(Thinking))
"
  [ "$output" = "off,minimal,low,medium,high,xhigh,max" ]
}

@test "a config that cannot be read ends the request with what config models said" {
  _seed_tiers anthropic/claude-opus-5-5 anthropic/claude-sonnet-5-5 openai/gpt-6-luna
  printf '%s\n' 'models:' '  session: auto' > "$WORKBENCH_CONFIG_DIR/config.yml"
  run _route '{"reason":"user"}'
  [ "$status" -eq 3 ]
  [[ "$output" == "ERROR workbench/auto could not read the tiers: models.session: auto routes between all three tiers"* ]]
}

@test "a tier pi does not list ends the request with the key to fix" {
  _seed_tiers anthropic/claude-opus-5-5 nowhere/model openai/gpt-6-luna
  run _route '{"reason":"user"}'
  [ "$status" -eq 3 ]
  [[ "$output" == *"models.standard is nowhere/model, which pi does not list"* ]]
}

@test "index.ts imports only its siblings and SDK types" {
  run grep -nE '^import .*from "\.\./' "$ROUTER/index.ts"
  [ "$status" -eq 1 ]
}

@test "isAutoModel: only workbench/auto" {
  run node --input-type=module -e "
    const { isAutoModel } = await import('$ROUTER/detect.ts');
    console.log(JSON.stringify([
      isAutoModel({ provider: 'workbench', id: 'auto' }),
      isAutoModel({ provider: 'google-vertex-claude', id: 'claude-opus-5-5' }),
      isAutoModel(undefined),
    ]));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '[true,false,false]' ]
}

@test "Auto sets a spend status line; a pinned model clears it" {
  run node --input-type=module -e '
    const { wire: register } = await import(process.argv[1]);
    const handlers = {};
    const calls = [];
    register({ registerVirtualModel() {}, registerCommand() {}, on(event, fn) { handlers[event] = fn; } });
    const sessionManager = { getEntries: () => [
      { message: { role: "assistant", model: "claude-opus-5-5", usage: { cost: { total: 1.5 } } } },
    ] };
    const ui = { setStatus: (key, text) => { calls.push([key, text]); } };
    const auto = { model: { provider: "workbench", id: "auto" }, ui, sessionManager };
    await handlers.session_start({}, auto);
    await handlers.turn_end({}, auto);
    await handlers.agent_end({}, auto);
    await handlers.model_select({}, { model: { provider: "x", id: "y" }, ui, sessionManager });
    console.log(JSON.stringify({
      events: Object.keys(handlers).sort(),
      start: calls[0],
      refreshed: calls[1],
      settled: calls[2],
      cleared: calls[3],
    }));
  ' -- "$ROUTER/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"events":["agent_before_settle","agent_end","agent_settled","before_agent_start","before_provider_request","model_select","session_start","tool_call","tool_result","turn_end"],"start":["spend","opus $1.50"],"refreshed":["spend","opus $1.50"],"settled":["spend","opus $1.50"],"cleared":["spend",null]}' ]
}

@test "spend status on turn_end sees entries appended after message_end" {
  run node --input-type=module -e '
    const { wire: register } = await import(process.argv[1]);
    const handlers = {};
    const calls = [];
    register({ registerVirtualModel() {}, registerCommand() {}, on(event, fn) { handlers[event] = fn; } });
    const entries = [];
    const sessionManager = { getEntries: () => entries };
    const ui = { setStatus: (key, text) => { calls.push([key, text]); } };
    const auto = { model: { provider: "workbench", id: "auto" }, ui, sessionManager };
    await handlers.session_start({}, auto);
    if (handlers.message_end) await handlers.message_end({}, auto);
    const beforeAppend = calls[calls.length - 1];
    entries.push({ message: { role: "assistant", model: "claude-opus-5-5", usage: { cost: { total: 1.5 } } } });
    await handlers.turn_end({}, auto);
    console.log(JSON.stringify({ events: Object.keys(handlers).sort(), beforeAppend, afterTurnEnd: calls[calls.length - 1] }));
  ' -- "$ROUTER/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"events":["agent_before_settle","agent_end","agent_settled","before_agent_start","before_provider_request","model_select","session_start","tool_call","tool_result","turn_end"],"beforeAppend":["spend","$0.00"],"afterTurnEnd":["spend","opus $1.50"]}' ]
}

# ── Gemini 4 thought signatures ───────────────────────────────────────────────

_inject() {
  node --input-type=module -e "
    const { injectThoughtSignatures, SKIP_THOUGHT_SIGNATURE } = await import('$ROUTER/thought.ts');
    const payload = JSON.parse(process.argv[1]);
    const result = injectThoughtSignatures(payload);
    console.log(JSON.stringify({ skip: SKIP_THOUGHT_SIGNATURE, result: result ?? null }));
  " "$1"
}

@test "gemini-4 unsigned first functionCall gets the skip sentinel" {
  run _inject '{"model":"gemini-4-neon","contents":[{"role":"user","parts":[{"text":"hi"}]},{"role":"model","parts":[{"functionCall":{"name":"read","args":{"path":"a"}}},{"functionCall":{"name":"bash","args":{"command":"ls"}}}]}]}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"skip":"skip_thought_signature_validator"'* ]]
  [[ "$output" == *'"thoughtSignature":"skip_thought_signature_validator"'* ]]
  # Parallel sibling stays unsigned: the second functionCall has no thoughtSignature key.
  [[ "$output" == *'{"functionCall":{"name":"bash","args":{"command":"ls"}}}'* ]]
}

@test "gemini-4 injects skip on an unsigned step after a signed native step" {
  run _inject '{"model":"gemini-4-neon","contents":[{"role":"model","parts":[{"functionCall":{"name":"read","args":{}},"thoughtSignature":"native-sig===="}]},{"role":"model","parts":[{"functionCall":{"name":"bash","args":{"command":"ls"}}}]}]}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"thoughtSignature":"native-sig===="'* ]]
  [[ "$output" == *'"thoughtSignature":"skip_thought_signature_validator"'* ]]
}

@test "gemini-4 injects skip when text precedes the first functionCall" {
  run _inject '{"model":"gemini-4-neon","contents":[{"role":"model","parts":[{"text":"thinking"},{"thought":"hidden"},{"functionCall":{"name":"read","args":{}}}]}]}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"thoughtSignature":"skip_thought_signature_validator"'* ]]
}

@test "gemini-4 parallel sibling of a signed first call stays unsigned" {
  run _inject '{"model":"gemini-4-neon","contents":[{"role":"model","parts":[{"functionCall":{"name":"read","args":{}},"thoughtSignature":"native-sig===="},{"functionCall":{"name":"bash","args":{}}}]}]}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"result":null'* ]]
}

@test "gemini-4 native thoughtSignature is left alone" {
  run _inject '{"model":"gemini-4-neon","contents":[{"role":"model","parts":[{"functionCall":{"name":"read","args":{}},"thoughtSignature":"native-sig===="}]}]}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"result":null'* ]]
}

@test "gemini-3 unsigned functionCall is left alone" {
  run _inject '{"model":"gemini-3.1-pro-preview","contents":[{"role":"model","parts":[{"functionCall":{"name":"read","args":{}}}]}]}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"result":null'* ]]
}

@test "a non-gemini payload is left alone" {
  run _inject '{"model":"grok-4.6","contents":[{"role":"model","parts":[{"functionCall":{"name":"read","args":{}}}]}]}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"result":null'* ]]
}

@test "a prefixed gemini-4 model id still gets the sentinel" {
  run _inject '{"model":"publishers/google/gemini-4-neon","contents":[{"role":"model","parts":[{"functionCall":{"name":"read","args":{}}}]}]}'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"thoughtSignature":"skip_thought_signature_validator"'* ]]
}

@test "before_provider_request injects the sentinel on a gemini-4 payload" {
  run node --input-type=module -e '
    const { wire: register } = await import(process.argv[1]);
    const handlers = {};
    register({ registerVirtualModel() {}, registerCommand() {}, on(event, fn) { handlers[event] = fn; } });
    const payload = { model: "gemini-4-neon", contents: [{ role: "model", parts: [{ functionCall: { name: "read", args: {} } }] }] };
    const result = await handlers.before_provider_request({ type: "before_provider_request", payload }, {});
    console.log(JSON.stringify(result?.contents?.[0]?.parts?.[0]?.thoughtSignature ?? null));
  ' -- "$ROUTER/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '"skip_thought_signature_validator"' ]
}
