#!/usr/bin/env bats
# Tests for the Pi bash-timeout-guard predicate and handler decision.
setup() {
  load 'test_helper'
  common_setup
  # Shared across the file's cases so node's type-stripping is paid once; see
  # pi_extensions_testpipe.bats for why $BATS_FILE_TMPDIR rather than $TMPDIR.
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
}

teardown() {
  common_teardown
}

# _finding COMMAND [TIMEOUT] — prints `problem writer` for timeoutFinding, or `null`.
_finding() {
  run node --input-type=module -e "
    const { timeoutFinding } = await import('$REPO_ROOT/ai/pi/extensions/bash-timeout-guard/detect.ts');
    const t = process.argv[2] === '' ? undefined : Number(process.argv[2]);
    const f = timeoutFinding(process.argv[1], t);
    process.stdout.write(f === null ? 'null' : (f.problem + ' ' + f.writer).trim());
  " -- "$1" "${2:-}"
}

# _guard COMMAND TIMEOUT — prints `kind remaining [writer]` for applyTimeoutGuard.
# remaining is `none` when the tool timeout was stripped, else the number still on the input.
_guard() {
  run node --input-type=module -e "
    const { applyTimeoutGuard } = await import('$REPO_ROOT/ai/pi/extensions/bash-timeout-guard/detect.ts');
    const input = { command: process.argv[1], timeout: Number(process.argv[2]) };
    const action = applyTimeoutGuard(input);
    const remaining = input.timeout === undefined ? 'none' : String(input.timeout);
    const extra = action.kind === 'strip' ? (' ' + action.writer) : '';
    process.stdout.write(action.kind + ' ' + remaining + extra);
  " -- "$1" "$2"
}

@test "bash-timeout-guard: no timeout is never a finding" {
  _finding 'git push origin feat'
  [ "$status" -eq 0 ]
  [ "$output" = null ]
}

@test "bash-timeout-guard: a millisecond value passed as seconds is too long" {
  _finding 'echo hi' 15000
  [ "$status" -eq 0 ]
  [ "$output" = too_long ]
}

@test "bash-timeout-guard: an hour is the longest bound accepted" {
  _finding 'echo hi' 3600
  [ "$output" = null ]
  _finding 'echo hi' 3601
  [ "$output" = too_long ]
}

@test "bash-timeout-guard: a short bound on git is short_on_writer" {
  _finding 'git status' 15
  [ "$output" = "short_on_writer git" ]
}

@test "bash-timeout-guard: git anywhere in a statement list counts" {
  _finding 'cd /r && git -C /r fetch -q origin' 30
  [ "$output" = "short_on_writer git" ]
}

@test "bash-timeout-guard: an environment prefix does not hide the program" {
  _finding 'GIT_TRACE=1 git fetch' 30
  [ "$output" = "short_on_writer git" ]
}

@test "bash-timeout-guard: suites, pr and repo scripts are writers" {
  _finding 'pytest -q tests/x_test.py > /tmp/o 2>&1' 60
  [ "$output" = "short_on_writer pytest" ]
  _finding 'ai/bin/pr batch status' 20
  [ "$output" = "short_on_writer pr" ]
  _finding '/abs/repo/bin/local/validate-all' 120
  [ "$output" = "short_on_writer /abs/repo/bin/local/validate-all" ]
}

@test "bash-timeout-guard: the writer floor is five minutes" {
  _finding 'git fetch' 299
  [ "$output" = "short_on_writer git" ]
  _finding 'git fetch' 300
  [ "$output" = null ]
}

@test "bash-timeout-guard: a short bound on a command that writes no git state is allowed" {
  _finding 'ls -la /tmp' 10
  [ "$output" = null ]
}

# passes-at-base: negative cases — a word that is an argument or a string is not the program run
@test "bash-timeout-guard: git named as an argument or in quotes is not git run" {
  _finding 'grep -rn git notes.md' 10
  [ "$output" = null ]
  _finding "echo 'git push origin main'" 10
  [ "$output" = null ]
}

@test "bash-timeout-guard: a coreutils timeout shorter than the tool's is the gentle bound" {
  _finding 'timeout 10 git fetch origin' 15
  [ "$output" = null ]
  _finding 'timeout -k 5 10s git fetch origin' 15
  [ "$output" = null ]
}

@test "bash-timeout-guard: a coreutils timeout longer than the tool's is still cut off by it" {
  _finding 'timeout 600 git fetch origin' 30
  [ "$output" = "short_on_writer git" ]
  _finding 'timeout 2m pytest tests/' 60
  [ "$output" = "short_on_writer pytest" ]
}

@test "bash-timeout-guard: an unparseable timeout duration is unbounded and -k argument is not the program" {
  _finding 'timeout $T git fetch origin' 15
  [ "$output" = "short_on_writer git" ]
  _finding 'timeout -k 5 600 git fetch origin' 30
  [ "$output" = "short_on_writer git" ]
}

@test "bash-timeout-guard: a 120s timeout on pr ci is stripped, not blocked" {
  _guard 'pr ci' 120
  [ "$status" -eq 0 ]
  [ "$output" = "strip none pr" ]
}

@test "bash-timeout-guard: a millisecond value is still blocked and the timeout is left on the call" {
  _guard 'pr ci' 15000
  [ "$status" -eq 0 ]
  [ "$output" = "block 15000" ]
}

@test "bash-timeout-guard: a writer at the five-minute floor keeps its timeout" {
  _guard 'git fetch' 300
  [ "$status" -eq 0 ]
  [ "$output" = "pass 300" ]
}

@test "bash-timeout-guard: stripping a short writer timeout is logged" {
  run node --input-type=module -e "
    const { stripLogLine } = await import('$REPO_ROOT/ai/pi/extensions/bash-timeout-guard/detect.ts');
    process.stdout.write(stripLogLine('pr', 120));
  "
  [ "$status" -eq 0 ]
  [ "$output" = 'bash-timeout-guard: dropped 120s timeout on `pr`; ran with no tool timeout' ]
}

@test "bash-timeout-guard: the handler strips short writers and logs instead of blocking" {
  local index="$REPO_ROOT/ai/pi/extensions/bash-timeout-guard/index.ts"
  grep -qF 'applyTimeoutGuard(event.input)' "$index"
  grep -qF 'stripLogLine' "$index"
  grep -qF 'appendEntry' "$index"
  grep -qF 'DROP_ENTRY_TYPE' "$index"
  grep -qF 'ctx.mode !== "tui"' "$index"
  grep -qF 'ctx.ui.notify' "$index"
  grep -qF 'before_agent_start' "$index"
  grep -qF 'addBashTimeoutGuideline' "$index"
  grep -qF 'tool_result' "$index"
  grep -qF 'appendDropNoteToResult' "$index"
  grep -qF 'agent_end' "$index"
  ! grep -q 'is refused' "$index"
}

@test "bash-timeout-guard: the bash guideline names every writer and instructs timeout <seconds> <cmd>" {
  run node --input-type=module -e "
    const { BASH_TIMEOUT_GUIDELINE, WRITERS, modelDropNote } = await import('$REPO_ROOT/ai/pi/extensions/bash-timeout-guard/detect.ts');
    const tick = String.fromCharCode(96);
    for (const w of WRITERS) {
      if (!BASH_TIMEOUT_GUIDELINE.includes(tick + w + tick)) process.exit(1);
    }
    if (!BASH_TIMEOUT_GUIDELINE.includes('bin/local/')) process.exit(1);
    const expected = tick + 'timeout <seconds> <cmd>' + tick;
    if (!BASH_TIMEOUT_GUIDELINE.includes(expected)) process.exit(2);
    if (BASH_TIMEOUT_GUIDELINE.includes('coreutils')) process.exit(3);
    const note = modelDropNote('git', 15);
    if (!note.includes(expected)) process.exit(4);
    if (note.includes('coreutils')) process.exit(5);
    process.stdout.write('ok');
  "
  [ "$status" -eq 0 ]
  [ "$output" = ok ]
}

@test "bash-timeout-guard: adding the guideline is idempotent and does not mutate the existing array" {
  run node --input-type=module -e "
    const { addBashTimeoutGuideline, BASH_TIMEOUT_GUIDELINE } = await import('$REPO_ROOT/ai/pi/extensions/bash-timeout-guard/detect.ts');
    const original = ['keep'];
    const guidelines = { bash: original };
    addBashTimeoutGuideline(guidelines);
    if (original.length !== 1) process.exit(1);
    if (guidelines.bash === original) process.exit(1);
    if (guidelines.bash[0] !== 'keep') process.exit(1);
    if (guidelines.bash[1] !== BASH_TIMEOUT_GUIDELINE) process.exit(1);
    const after = guidelines.bash;
    addBashTimeoutGuideline(guidelines);
    if (guidelines.bash !== after) process.exit(1);
    if (guidelines.bash.length !== 2) process.exit(1);
    process.stdout.write('ok');
  "
  [ "$status" -eq 0 ]
  [ "$output" = ok ]
}

@test "bash-timeout-guard: a drop note keeps structuredContent and does not mutate content" {
  run node --input-type=module -e "
    const { appendDropNoteToResult, modelDropNote } = await import('$REPO_ROOT/ai/pi/extensions/bash-timeout-guard/detect.ts');
    const content = [{ type: 'text', text: 'ok' }];
    const structured = { exit_code: 0 };
    const patch = appendDropNoteToResult(content, structured, 'git', 15);
    if (content.length !== 1) process.exit(1);
    if (patch.structuredContent !== structured) process.exit(1);
    if (patch.content[0].text !== 'ok') process.exit(1);
    if (patch.content[1].text !== modelDropNote('git', 15)) process.exit(1);
    const bare = appendDropNoteToResult(content, undefined, 'pr', 20);
    if ('structuredContent' in bare) process.exit(1);
    if (bare.content[1].text !== modelDropNote('pr', 20)) process.exit(1);
    process.stdout.write('ok');
  "
  [ "$status" -eq 0 ]
  [ "$output" = ok ]
}
