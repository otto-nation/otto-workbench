#!/usr/bin/env bats
# The two harness halves of the queue-admission guard, held against each other
# and against bin/local/queue-guard-check, which owns the decision.
#
# Claude half: ai/claude/bin/claude-bash-guard.
# Pi half: ai/pi/extensions/queue-guard/detect.ts.
#
# select-on: bin/local/queue-guard-check ai/claude/bin/claude-bash-guard ai/pi/extensions/queue-guard/detect.ts ai/pi/extensions/queue-guard/index.ts

bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  export NO_COLOR=1
  TMPDIR="$(cd "$BATS_TEST_TMPDIR" && pwd -P)"
  export HOME="$TMPDIR/home"
  mkdir -p "$HOME"
  unset OTTO_QUEUE_ENTRY
  LISTED="$TMPDIR/listed"
  UNLISTED="$TMPDIR/unlisted"
  git init -q "$LISTED"
  git init -q "$UNLISTED"
  mkdir -p "$WORKBENCH_CONFIG_DIR"
  printf 'queue:\n  heavy_repos: [listed]\n' > "$WORKBENCH_CONFIG_DIR/config.yml"
  export WORKBENCH_CONFIG_DIR
}

teardown() {
  common_teardown
}

# _claude CWD COMMAND — 0 to allow, 2 to refuse. Stderr is kept for the reason.
# The call is a background one, so the foreground-wait rule of
# pr-background-guard does not decide these queue-admission cases.
_claude() {
  run --separate-stderr bash -c '
    jq -n --arg cwd "$1" --arg cmd "$2" "{cwd: \$cwd, tool_input: {command: \$cmd, run_in_background: true}}" \
      | "$3/ai/claude/bin/claude-bash-guard"
  ' _ "$1" "$2" "$REPO_ROOT"
}

# _pi CWD COMMAND — prints the refusal, or nothing.
_pi() {
  run node --input-type=module -e "
    import { commandRefusal } from '$REPO_ROOT/ai/pi/extensions/queue-guard/detect.ts';
    const reason = commandRefusal(process.argv[1], process.argv[2]);
    if (reason) process.stdout.write(reason);
  " "$2" "$1"
}

@test "Claude Code refuses a heavy command in a listed repo and names the queued form" {
  _claude "$LISTED" "golangci-lint run ./..."
  [ "$status" -eq 2 ]
  # shellcheck disable=SC2154  # stderr is set by bats' run --separate-stderr
  [[ "$stderr" == *"otto-queue submit --class heavy -- golangci-lint run ./..."* ]]
}

@test "Pi refuses the same command with the same reason" {
  _claude "$LISTED" "go test ./..."
  local claude_reason="${stderr#BLOCKED: }"
  _pi "$LISTED" "go test ./..."
  [ "$status" -eq 0 ]
  [ "$output" = "$claude_reason" ]
}

@test "both harnesses let an unlisted repo and a non-heavy command through" {
  _claude "$UNLISTED" "go test ./..."
  [ "$status" -eq 0 ]
  _pi "$UNLISTED" "go test ./..."
  [ -z "$output" ]
  _claude "$LISTED" "ls -la"
  [ "$status" -eq 0 ]
  _pi "$LISTED" "ls -la"
  [ -z "$output" ]
}

@test "both harnesses admit a command already run through otto-queue" {
  _claude "$LISTED" "otto-queue run --ticket --class heavy -- go test ./..."
  [ "$status" -eq 0 ]
  _pi "$LISTED" "otto-queue run --ticket --class heavy -- go test ./..."
  [ -z "$output" ]
  _claude "$LISTED" "otto-queue submit --class heavy -- go test ./..."
  [ "$status" -eq 0 ]
  _pi "$LISTED" "otto-queue submit --class heavy -- go test ./..."
  [ -z "$output" ]
  _claude "$LISTED" "otto-queue wait 12"
  [ "$status" -eq 0 ]
  _pi "$LISTED" "otto-queue wait 12"
  [ -z "$output" ]
}

@test "both harnesses refuse a wrapped heavy command with the same reason" {
  _claude "$LISTED" "FOO=1 timeout 60 golangci-lint run"
  [ "$status" -eq 2 ]
  local claude_reason="${stderr#BLOCKED: }"
  [[ "$claude_reason" == *"otto-queue submit --class heavy -- FOO=1 timeout 60 golangci-lint run"* ]]
  _pi "$LISTED" "FOO=1 timeout 60 golangci-lint run"
  [ "$status" -eq 0 ]
  [ "$output" = "$claude_reason" ]
}

@test "both harnesses refuse git commit with a ticket and agree" {
  _claude "$LISTED" 'git commit -m "feat: x"'
  [ "$status" -eq 2 ]
  local claude_reason="${stderr#BLOCKED: }"
  [[ "$claude_reason" == *'otto-queue run --ticket --class heavy -- git commit -m "feat: x"'* ]]
  [[ "$claude_reason" != *"submit"* ]]
  _pi "$LISTED" 'git commit -m "feat: x"'
  [ "$status" -eq 0 ]
  [ "$output" = "$claude_reason" ]
}

@test "both harnesses refuse nested heavy work under an agent parent with a ticket" {
  export OTTO_QUEUE_ENTRY=1 OTTO_QUEUE_CLASS=agent
  _claude "$LISTED" "golangci-lint run"
  [ "$status" -eq 2 ]
  local claude_reason="${stderr#BLOCKED: }"
  [[ "$claude_reason" == *"otto-queue run --ticket --class heavy -- golangci-lint run"* ]]
  [[ "$claude_reason" != *"submit"* ]]
  _pi "$LISTED" "golangci-lint run"
  [ "$status" -eq 0 ]
  [ "$output" = "$claude_reason" ]
  unset OTTO_QUEUE_ENTRY OTTO_QUEUE_CLASS
}

@test "both harnesses admit nested heavy work under a heavy parent" {
  export OTTO_QUEUE_ENTRY=1 OTTO_QUEUE_CLASS=heavy
  _claude "$LISTED" "golangci-lint run"
  [ "$status" -eq 0 ]
  _pi "$LISTED" "golangci-lint run"
  [ -z "$output" ]
  unset OTTO_QUEUE_ENTRY OTTO_QUEUE_CLASS
}

@test "both harnesses resolve the listed repo from the command's target" {
  _claude "$UNLISTED" "git -C $LISTED commit -m x"
  [ "$status" -eq 2 ]
  local claude_reason="${stderr#BLOCKED: }"
  _pi "$UNLISTED" "git -C $LISTED commit -m x"
  [ "$output" = "$claude_reason" ]
  [[ "$output" == *"This repo (listed)"* ]]
  _claude "$LISTED" "git -C $UNLISTED commit -m x"
  [ "$status" -eq 0 ]
  _pi "$LISTED" "git -C $UNLISTED commit -m x"
  [ -z "$output" ]
}

@test "Pi queue-guard inspects both bash and job_start tool calls" {
  run node --input-type=module -e "
    import { guardedCommand } from '$REPO_ROOT/ai/pi/extensions/queue-guard/detect.ts';
    const out = [
      guardedCommand('bash', { command: 'python3 -m tasks lint' }),
      guardedCommand('job_start', { command: 'python3 -m tasks lint' }),
      guardedCommand('read', { command: 'python3 -m tasks lint' }),
      guardedCommand('job_start', {}),
    ];
    process.stdout.write(JSON.stringify(out));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '["python3 -m tasks lint","python3 -m tasks lint",null,null]' ]
}

@test "Pi queue-guard index.ts wires the typed tool-call helper to guardedCommand" {
  local index="$REPO_ROOT/ai/pi/extensions/queue-guard/index.ts"
  grep -qF 'isToolCallEventType("bash", event)' "$index"
  grep -qF '"job_start", event)' "$index"
  grep -qF 'guardedCommand("bash", event.input)' "$index"
  grep -qF 'commandRefusal(command, cwd)' "$index"
  grep -qF 'resolve(ctx.cwd, requested)' "$index"
}
