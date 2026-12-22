#!/usr/bin/env bats
# Tests for the Pi pr-background-guard predicate and the Claude Code half in
# claude-bash-guard. The fixture repo lets owners-check allow, so a foreground
# `pr` is refused by this rule rather than the owner boundary.
# select-on: ai/pi/extensions/* ai/claude/bin/*
setup() {
  load 'test_helper'
  common_setup
  # Shared across the file's cases so node's type-stripping is paid once; see
  # pi_extensions_testpipe.bats for why $BATS_FILE_TMPDIR rather than $TMPDIR.
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  DETECT="$REPO_ROOT/ai/pi/extensions/pr-background-guard/detect.ts"
  GUARD="$REPO_ROOT/ai/claude/bin/claude-bash-guard"
  export HOME="$TMPDIR/home"
  mkdir -p "$HOME"
  unset GH_REPO GH_HOST WORKBENCH_ALLOW_UPSTREAM WORKBENCH_ALLOW_CROSS_REF
  _owners_config otto-nation
  _upstream_repo git@github.com:otto-nation/svc.git
}

teardown() {
  common_teardown
}

# _prog COMMAND — prints the program foregroundPrProgram matched, or `null`.
_prog() {
  run node --input-type=module -e "
    const { foregroundPrProgram } = await import('$DETECT');
    const v = foregroundPrProgram(process.argv[1]);
    process.stdout.write(v === null ? 'null' : v);
  " -- "$1"
}

# _assert_prog COMMAND EXPECTED — fails unless foregroundPrProgram answers EXPECTED.
_assert_prog() {
  local cmd="$1" expected="$2"
  _prog "$cmd"
  [ "$status" -eq 0 ]
  [ "$output" = "$expected" ]
}

# _claude_fg COMMAND [BG [AGENT]] — run claude-bash-guard from the fixture repo.
# BG is `true` to set run_in_background; AGENT is a non-empty agent_id.
# Sets _CLAUDE_VERDICT (allowed|blocked) and _CLAUDE_OUT. Status is not read
# through `$?` after an assignment: that would report the assignment.
_claude_fg() {
  local rc=0 payload
  payload=$(python3 -c '
import json, sys
p = {"cwd": sys.argv[4], "tool_input": {"command": sys.argv[1]}}
if sys.argv[2] == "true":
    p["tool_input"]["run_in_background"] = True
if sys.argv[3]:
    p["agent_id"] = sys.argv[3]
print(json.dumps(p))
' "$1" "${2:-false}" "${3:-}" "$TMPDIR/repo")
  _CLAUDE_OUT=$(printf '%s' "$payload" | "$GUARD" 2>&1) || rc=$?
  if ((rc == 0)); then
    _CLAUDE_VERDICT=allowed
  else
    _CLAUDE_VERDICT=blocked
  fi
}

# _coerce COMMAND TIMEOUT — TIMEOUT is `omit`, or a number.
# Prints `null remaining` or `program previous remaining`.
# remaining / previous are `unset` when timeout_minutes is undefined.
_coerce() {
  run node --input-type=module -e "
    const { coercePrJobTimeout } = await import('$DETECT');
    const input = { command: process.argv[1] };
    if (process.argv[2] !== 'omit') input.timeout_minutes = Number(process.argv[2]);
    const info = coercePrJobTimeout(input);
    const remaining = input.timeout_minutes === undefined ? 'unset' : String(input.timeout_minutes);
    if (info === null) {
      process.stdout.write('null ' + remaining);
    } else {
      const prev = info.previous === undefined ? 'unset' : String(info.previous);
      process.stdout.write(info.program + ' ' + prev + ' ' + remaining);
    }
  " -- "$1" "$2"
}

@test "foregroundPrProgram: pr subcommands match" {
  _assert_prog 'pr create' pr
  _assert_prog 'pr review --self --fix' pr
  _assert_prog 'pr comments' pr
  _assert_prog 'pr ci' pr
  _assert_prog 'pr push' pr
  _assert_prog 'pr update' pr
  _assert_prog 'pr status' pr
  _assert_prog 'pr batch report' pr
}

@test "foregroundPrProgram: standalone review and path-qualified forms match" {
  _assert_prog 'review --self' review
  _assert_prog 'ai/bin/pr status' pr
  _assert_prog '/usr/local/bin/review --self' review
}

@test "foregroundPrProgram: env prefix, compound, multi-line, and pipe still match" {
  _assert_prog 'FOO=1 pr create' pr
  _assert_prog 'cd /wt && pr push' pr
  _assert_prog $'echo start\npr create' pr
  _assert_prog 'pr comments | jq .' pr
}

@test "foregroundPrProgram: an argument, string, or wrapper is not the program run" {
  _assert_prog 'gh pr view 123' null
  _assert_prog 'gh pr create' null
  _assert_prog 'git commit -m "pr review"' null
  _assert_prog 'echo pr create' null
  _assert_prog 'rg "pr review" docs/' null
  _assert_prog 'otto-queue submit -- pr review --self' null
}

@test "foregroundPrProgram: a pr create inside a heredoc body is content, not a command" {
  _assert_prog 'cat > /tmp/s.sh <<EOF
pr create
EOF' null
}

@test "foregroundPrProgram: help flags exempt a statement" {
  _assert_prog 'pr -h' null
  _assert_prog 'pr --help' null
  _assert_prog 'pr --tool-schema' null
  _assert_prog 'pr batch run --help' null
  _assert_prog 'review -h' null
  _assert_prog 'review --help' null
}

@test "foregroundPrProgram: quoted help, a later statement, and -- do not exempt" {
  _assert_prog 'pr --help && pr create' pr
  _assert_prog 'pr create --title "--help"' pr
  _assert_prog 'pr create --title "foo --help bar"' pr
  _assert_prog 'pr review -- --help' pr
}

@test "coercePrJobTimeout: omitted timeout is coerced to 0 and previous is unset" {
  _coerce 'pr create' omit
  [ "$status" -eq 0 ]
  [ "$output" = "pr unset 0" ]
}

@test "coercePrJobTimeout: a finite timeout is coerced to 0 and previous is kept" {
  _coerce 'pr review --self' 15
  [ "$status" -eq 0 ]
  [ "$output" = "pr 15 0" ]
}

@test "coercePrJobTimeout: already-zero is a no-op" {
  _coerce 'pr create' 0
  [ "$status" -eq 0 ]
  [ "$output" = "null 0" ]
}

@test "coercePrJobTimeout: a non-pr command is a no-op and the timeout is left alone" {
  _coerce 'git status' 15
  [ "$status" -eq 0 ]
  [ "$output" = "null 15" ]
}

@test "coercePrJobTimeout: pr --help is a no-op and the timeout is left alone" {
  _coerce 'pr --help' 15
  [ "$status" -eq 0 ]
  [ "$output" = "null 15" ]
}

@test "addPrBackgroundGuideline: appends once, is idempotent, and does not mutate the existing array" {
  run node --input-type=module -e "
    const { addPrBackgroundGuideline, PR_BACKGROUND_GUIDELINE } = await import('$DETECT');
    const original = ['keep'];
    const guidelines = { bash: original };
    addPrBackgroundGuideline(guidelines);
    if (original.length !== 1) process.exit(1);
    if (guidelines.bash === original) process.exit(1);
    if (guidelines.bash[0] !== 'keep') process.exit(1);
    if (guidelines.bash[1] !== PR_BACKGROUND_GUIDELINE) process.exit(1);
    const after = guidelines.bash;
    addPrBackgroundGuideline(guidelines);
    if (guidelines.bash !== after) process.exit(1);
    if (guidelines.bash.length !== 2) process.exit(1);
    process.stdout.write('ok');
  "
  [ "$status" -eq 0 ]
  [ "$output" = ok ]
}

@test "appendCoerceNoteToResult: appends the note, keeps structuredContent, and does not mutate content" {
  run node --input-type=module -e "
    const { appendCoerceNoteToResult, coerceNote } = await import('$DETECT');
    const content = [{ type: 'text', text: 'ok' }];
    const structured = { exit_code: 0 };
    const patch = appendCoerceNoteToResult(content, structured, 'pr', 15);
    if (content.length !== 1) process.exit(1);
    if (patch.structuredContent !== structured) process.exit(1);
    if (patch.content[0].text !== 'ok') process.exit(1);
    if (patch.content[1].text !== coerceNote('pr', 15)) process.exit(1);
    const bare = appendCoerceNoteToResult(content, undefined, 'review', undefined);
    if ('structuredContent' in bare) process.exit(1);
    if (bare.content[1].text !== coerceNote('review', undefined)) process.exit(1);
    process.stdout.write('ok');
  "
  [ "$status" -eq 0 ]
  [ "$output" = ok ]
}

@test "pr-background-guard: block reason, guideline, and coerce note match the contract" {
  run node --input-type=module -e "
    const {
      PR_BACKGROUND_GUIDELINE, prBlockReason, coerceNote, shouldAdviseJobStart,
    } = await import('$DETECT');
    const tick = String.fromCharCode(96);
    if (typeof shouldAdviseJobStart !== 'function') process.exit(1);
    if (!PR_BACKGROUND_GUIDELINE.includes(tick + 'pr' + tick)) process.exit(1);
    if (!PR_BACKGROUND_GUIDELINE.includes('job_start')) process.exit(1);
    if (!PR_BACKGROUND_GUIDELINE.includes('timeout_minutes: 0')) process.exit(1);
    if (!prBlockReason('pr').includes('Do not run ' + tick + 'pr' + tick + ' in foreground bash')) process.exit(1);
    if (!prBlockReason('review').includes('job_start with timeout_minutes: 0')) process.exit(1);
    if (!prBlockReason('pr').includes('See general.md')) process.exit(1);
    if (!coerceNote('pr', undefined).includes('was unset/default 30')) process.exit(1);
    if (!coerceNote('pr', null).includes('was unset/default 30')) process.exit(1);
    if (!coerceNote('review', 15).includes('was 15')) process.exit(1);
    process.stdout.write('ok');
  "
  [ "$status" -eq 0 ]
  [ "$output" = ok ]
}

@test "pr-background-guard: index.ts wires block, coerce, guideline, and does not import _shared" {
  local index="$REPO_ROOT/ai/pi/extensions/pr-background-guard/index.ts"
  grep -qF 'shouldAdviseJobStart(pi.getActiveTools(), ctx.mode)' "$index"
  grep -qF 'addPrBackgroundGuideline' "$index"
  grep -qF 'foregroundPrProgram(event.input.command)' "$index"
  grep -qF 'prBlockReason' "$index"
  grep -qF 'coercePrJobTimeout(event.input)' "$index"
  grep -qF 'appendCoerceNoteToResult' "$index"
  ! grep -Eq "from ['\"]\\.\\./_" "$index"
}

@test "claude-bash-guard: parity with foregroundPrProgram" {
  local cmd pi
  local -a blocked=(
    'pr create --draft'
    'pr review --self --fix'
    'pr comments --fix'
    'pr ci'
    'pr push --expect abc'
    'pr status'
    'review --self'
    'ai/bin/pr status'
    'FOO=1 pr create'
    'cd /tmp/wt && pr push'
    'pr comments | jq .'
    'pr --help && pr create'
    'pr create --title "--help"'
    'pr create --title "foo --help bar"'
    'pr review -- --help'
    "'pr' create"
    '"pr" status'
    '"ai/bin/pr" create'
    '(pr)'
    '((pr status))'
  )
  local -a allowed=(
    'pr -h'
    'pr --help'
    'pr --tool-schema'
    'pr batch run --help'
    'review -h'
    'gh pr view 123'
    'git commit -m "pr review"'
    'echo pr create'
    'otto-queue submit -- pr review --self'
    '(pr --help)'
  )
  local heredoc=$'cat > /tmp/s.sh <<EOF\npr create\nEOF'
  for cmd in "${blocked[@]}"; do
    _prog "$cmd"
    pi="$output"
    [[ "$pi" == pr || "$pi" == review ]] || {
      echo "pi missed: $cmd -> $pi"
      return 1
    }
    _claude_fg "$cmd"
    [[ "$_CLAUDE_VERDICT" == blocked ]] || {
      echo "claude allowed: $cmd ($_CLAUDE_OUT)"
      return 1
    }
    [[ "$_CLAUDE_OUT" == *"run_in_background: true"* ]] || {
      echo "wrong rule: $cmd ($_CLAUDE_OUT)"
      return 1
    }
  done
  allowed+=("$heredoc")
  for cmd in "${allowed[@]}"; do
    _prog "$cmd"
    [[ "$output" == null ]] || {
      echo "pi blocked: $cmd -> $output"
      return 1
    }
    _claude_fg "$cmd"
    [[ "$_CLAUDE_VERDICT" == allowed ]] || {
      echo "claude blocked: $cmd ($_CLAUDE_OUT)"
      return 1
    }
  done
}

@test "claude-bash-guard: run_in_background allows pr create and review" {
  _claude_fg 'pr create --draft' true
  [[ "$_CLAUDE_VERDICT" == allowed ]] || {
    echo "blocked: $_CLAUDE_OUT"
    return 1
  }
  _claude_fg 'review --self' true
  [[ "$_CLAUDE_VERDICT" == allowed ]] || {
    echo "blocked: $_CLAUDE_OUT"
    return 1
  }
}

@test "claude-bash-guard: a subagent may run a foreground pr read" {
  _claude_fg 'pr status'
  [[ "$_CLAUDE_VERDICT" == blocked ]] || {
    echo "empty agent_id allowed: $_CLAUDE_OUT"
    return 1
  }
  [[ "$_CLAUDE_OUT" == *"run_in_background: true"* ]]
  _claude_fg 'pr status' false sub-1
  [[ "$_CLAUDE_VERDICT" == allowed ]] || {
    echo "subagent blocked: $_CLAUDE_OUT"
    return 1
  }
}

@test "coercePrJobTimeout: otto-queue run and wait coerce to 0 inside job_start" {
  _coerce 'cd /wt && otto-queue run --ticket --class heavy -- git commit -m "fix"' 20
  [ "$status" -eq 0 ]
  [ "$output" = "otto-queue 20 0" ]

  _coerce 'otto-queue wait 18259' omit
  [ "$status" -eq 0 ]
  [ "$output" = "otto-queue unset 0" ]

  _coerce 'otto-queue run --ticket -- git commit -m "fix"' 0
  [ "$status" -eq 0 ]
  [ "$output" = "null 0" ]

  _coerce 'otto-queue status' 20
  [ "$status" -eq 0 ]
  [ "$output" = "null 20" ]

  _coerce 'otto-queue submit --follow -- make build' 20
  [ "$status" -eq 0 ]
  [ "$output" = "otto-queue 20 0" ]

  _coerce 'otto-queue submit -- make build' 20
  [ "$status" -eq 0 ]
  [ "$output" = "null 20" ]

  _coerce 'otto-queue status --class run' 20
  [ "$status" -eq 0 ]
  [ "$output" = "null 20" ]

  _coerce 'otto-queue run --help' 20
  [ "$status" -eq 0 ]
  [ "$output" = "null 20" ]

}

@test "foreground waiting otto-queue is blocked by both harnesses, other subcommands are not" {
  local cmd
  for cmd in \
    'otto-queue run --ticket --class heavy -- git commit -m "fix"' \
    'otto-queue wait 18259' \
    "otto-queue 'run' --ticket -- make build" \
    'otto-queue "wait" 18259' \
    "otto-queue 'submit' --follow -- make build" \
    'ai/bin/otto-queue submit --follow -- make build' \
    'otto-queue run --ticket -- git commit -m x 2>&1 | tail -5'; do
    _assert_prog "$cmd" otto-queue
    _claude_fg "$cmd"
    [[ "$_CLAUDE_VERDICT" == blocked ]] || {
      echo "claude allowed: $cmd ($_CLAUDE_OUT)"
      return 1
    }
    [[ "$_CLAUDE_OUT" == *"run_in_background: true"* ]]
    # Background and subagent calls stay allowed.
    _claude_fg "$cmd" true
    [[ "$_CLAUDE_VERDICT" == allowed ]] || {
      echo "claude blocked background: $cmd ($_CLAUDE_OUT)"
      return 1
    }
    _claude_fg "$cmd" false sub-1
    [[ "$_CLAUDE_VERDICT" == allowed ]] || {
      echo "claude blocked subagent: $cmd ($_CLAUDE_OUT)"
      return 1
    }
  done
  for cmd in 'otto-queue status' 'otto-queue submit -- make build' \
    'otto-queue run --help' 'otto-queue status --class run'; do
    _assert_prog "$cmd" null
    _claude_fg "$cmd"
    [[ "$_CLAUDE_VERDICT" == allowed ]] || {
      echo "claude blocked: $cmd ($_CLAUDE_OUT)"
      return 1
    }
  done
}
