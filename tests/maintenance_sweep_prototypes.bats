#!/usr/bin/env bats
# Tests for maintenance/bin/sweep-prototypes — the timer step that runs
# `prototype gc --all --apply --quiet --count` and never fails the cycle.
#
# select-on: maintenance/bin/sweep-prototypes maintenance/bin/otto-workbench-maintenance

bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  TEST_HOME="$(cd "$TMPDIR" && pwd -P)/home"
  mkdir -p "$TEST_HOME"
  export HOME="$TEST_HOME"

  SCRIPT="$REPO_ROOT/maintenance/bin/sweep-prototypes"
  MAINTENANCE="$REPO_ROOT/maintenance/bin/otto-workbench-maintenance"
  CALL_LOG="$TEST_HOME/prototype.args"
  PROTOTYPE_STUB="$TEST_HOME/prototype"
}

teardown() {
  common_teardown
}

# _stub_prototype — records its arguments, prints STUB_COUNT on stdout and
# STUB_STDERR on stderr, and exits STUB_EXIT.
_stub_prototype() {
  printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >> "%s"\nif [[ -n "${STUB_STDERR:-}" ]]; then printf "%%s\\n" "$STUB_STDERR" >&2; fi\nif [[ -n "${STUB_COUNT:-}" ]]; then printf "%%s\\n" "$STUB_COUNT"; fi\nexit "${STUB_EXIT:-0}"\n' \
    "$CALL_LOG" > "$PROTOTYPE_STUB"
  chmod +x "$PROTOTYPE_STUB"
}

# _run_sweep — from `/`, the cwd launchd gives the timer, with a clean
# environment so the machine's real prototype cannot be reached. stderr is kept
# apart from stdout, since stdout is the result line the cycle logs.
_run_sweep() {
  local bin="${1-$PROTOTYPE_STUB}"
  run --separate-stderr env -i \
    HOME="$TEST_HOME" \
    PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" \
    PROTOTYPE_BIN="$bin" \
    STUB_COUNT="${STUB_COUNT:-}" \
    STUB_STDERR="${STUB_STDERR:-}" \
    STUB_EXIT="${STUB_EXIT:-0}" \
    bash -c "cd / && '$SCRIPT'"
}

@test "absent binary is skipped silently" {
  _run_sweep "$TEST_HOME/no-such-prototype"
  [ "$status" -eq 0 ]
  [ -z "$output" ]
  [ -z "$stderr" ]
}

@test "the default binary is prototype under the local bin dir" {
  mkdir -p "$TEST_HOME/.local/bin"
  PROTOTYPE_STUB="$TEST_HOME/.local/bin/prototype"
  _stub_prototype
  STUB_COUNT="repos=1 removed=0 stale_unreferenced=0 skipped=0 failed=0"
  run --separate-stderr env -i HOME="$TEST_HOME" PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" \
    STUB_COUNT="$STUB_COUNT" bash -c "cd / && '$SCRIPT'"
  [ "$status" -eq 0 ]
  [ "$output" = "$STUB_COUNT" ]
}

@test "happy path runs the sweep with its flags and prints one result line" {
  _stub_prototype
  STUB_COUNT="repos=2 removed=3 stale_unreferenced=1 skipped=0 failed=0"
  _run_sweep
  [ "$status" -eq 0 ]
  [ "$output" = "$STUB_COUNT" ]
  [ -z "$stderr" ]
  [ "$(cat "$CALL_LOG")" = "gc --all --apply --quiet --count" ]
}

@test "the warnings prototype gc prints on stderr reach the log" {
  _stub_prototype
  STUB_COUNT="repos=1 removed=0 stale_unreferenced=1 skipped=0 failed=0"
  STUB_STDERR="prototype gc: forgotten is named by no plan or spec and untouched for 40 days"
  _run_sweep
  [ "$status" -eq 0 ]
  [[ "$stderr" == *"forgotten is named by no plan or spec"* ]]
  [[ "$stderr" != *WARNING* ]]
}

@test "a failure warns with its exit code, keeps the count and exits 0" {
  _stub_prototype
  STUB_EXIT=1
  STUB_COUNT="repos=1 removed=0 stale_unreferenced=0 skipped=0 failed=1"
  STUB_STDERR="prototype gc: boom"
  _run_sweep
  [ "$status" -eq 0 ]
  [ "$output" = "$STUB_COUNT" ]
  [[ "$stderr" == *"WARNING: prototype gc failed (exit 1)"* ]]
  [[ "$stderr" == *"prototype gc: boom"* ]]
}

@test "a failure that printed no counts prints no result line" {
  _stub_prototype
  STUB_EXIT=2
  _run_sweep
  [ "$status" -eq 0 ]
  [ -z "$output" ]
  [[ "$stderr" == *"WARNING: prototype gc failed (exit 2)"* ]]
}

@test "the maintenance cycle sweeps prototypes after syncing plans and before sweeping worktrees" {
  # The sweep decides on the statuses plans sync just wrote, and runs before the
  # worktree sweep can remove the only registered worktree of a repo.
  local plans_line prototypes_line sweep_line
  plans_line="$(grep -n 'maintenance/bin/sync-plans' "$MAINTENANCE" | head -1 | cut -d: -f1)"
  prototypes_line="$(grep -n 'maintenance/bin/sweep-prototypes' "$MAINTENANCE" | head -1 | cut -d: -f1)"
  sweep_line="$(grep -n 'maintenance/bin/sweep-worktrees' "$MAINTENANCE" | head -1 | cut -d: -f1)"
  [ -n "$plans_line" ] && [ -n "$prototypes_line" ] && [ -n "$sweep_line" ]
  [ "$plans_line" -lt "$prototypes_line" ]
  [ "$prototypes_line" -lt "$sweep_line" ]
}
