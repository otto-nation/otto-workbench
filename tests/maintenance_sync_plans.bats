#!/usr/bin/env bats
# Tests for maintenance/bin/sync-plans — the timer step that runs
# `plans sync --all --apply --quiet --count` and never fails the cycle.
#
# select-on: maintenance/bin/sync-plans maintenance/bin/otto-workbench-maintenance

bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  TEST_HOME="$(cd "$TMPDIR" && pwd -P)/home"
  mkdir -p "$TEST_HOME"
  export HOME="$TEST_HOME"

  SCRIPT="$REPO_ROOT/maintenance/bin/sync-plans"
  MAINTENANCE="$REPO_ROOT/maintenance/bin/otto-workbench-maintenance"
  CALL_LOG="$TEST_HOME/plans.args"
  PLANS_STUB="$TEST_HOME/plans"
}

teardown() {
  common_teardown
}

# _stub_plans — records its arguments, prints STUB_COUNT on stdout and
# STUB_STDERR on stderr, and exits STUB_EXIT.
_stub_plans() {
  printf '#!/usr/bin/env bash\nprintf "%%s\\n" "$*" >> "%s"\nif [[ -n "${STUB_STDERR:-}" ]]; then printf "%%s\\n" "$STUB_STDERR" >&2; fi\nif [[ -n "${STUB_COUNT:-}" ]]; then printf "%%s\\n" "$STUB_COUNT"; fi\nexit "${STUB_EXIT:-0}"\n' \
    "$CALL_LOG" > "$PLANS_STUB"
  chmod +x "$PLANS_STUB"
}

# _run_sync — from `/`, the cwd launchd gives the timer, with a clean
# environment so the machine's real plans cannot be reached. stderr is kept
# apart from stdout, since stdout is the result line the cycle logs.
_run_sync() {
  local plans_bin="${1-$PLANS_STUB}"
  run --separate-stderr env -i \
    HOME="$TEST_HOME" \
    PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" \
    PLANS_BIN="$plans_bin" \
    STUB_COUNT="${STUB_COUNT:-}" \
    STUB_STDERR="${STUB_STDERR:-}" \
    STUB_EXIT="${STUB_EXIT:-0}" \
    bash -c "cd / && '$SCRIPT'"
}

@test "absent binary is skipped silently" {
  _run_sync "$TEST_HOME/no-such-plans"
  [ "$status" -eq 0 ]
  [ -z "$output" ]
  [ -z "$stderr" ]
}

@test "the default binary is plans under the local bin dir" {
  mkdir -p "$TEST_HOME/.local/bin"
  PLANS_STUB="$TEST_HOME/.local/bin/plans"
  _stub_plans
  STUB_COUNT="workspaces=1 docs_updated=0 docs_ambiguous=0 docs_conflicts=0 docs_failed=0"
  run --separate-stderr env -i HOME="$TEST_HOME" PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" \
    STUB_COUNT="$STUB_COUNT" bash -c "cd / && '$SCRIPT'"
  [ "$status" -eq 0 ]
  [ "$output" = "$STUB_COUNT" ]
}

@test "happy path runs the sync with its flags and prints one result line" {
  _stub_plans
  STUB_COUNT="workspaces=2 docs_updated=1 docs_ambiguous=0 docs_conflicts=0 docs_failed=0"
  _run_sync
  [ "$status" -eq 0 ]
  [ "$output" = "$STUB_COUNT" ]
  [ -z "$stderr" ]
  [ "$(cat "$CALL_LOG")" = "sync --all --apply --quiet --count" ]
}

@test "exit 75 is logged as stopped early, keeps the partial count and exits 0" {
  _stub_plans
  STUB_EXIT=75
  STUB_COUNT="workspaces=1 docs_updated=0 docs_ambiguous=0 docs_conflicts=0 docs_failed=0"
  _run_sync
  [ "$status" -eq 0 ]
  [ "$output" = "$STUB_COUNT" ]
  [[ "$stderr" == *"stopped early, next cycle"* ]]
  [[ "$stderr" != *WARNING* ]]
}

@test "any other failure warns with its exit code and exits 0" {
  _stub_plans
  STUB_EXIT=1
  STUB_COUNT="workspaces=1 docs_updated=0 docs_ambiguous=0 docs_conflicts=0 docs_failed=1"
  STUB_STDERR="plans sync: lookup failed"
  _run_sync
  [ "$status" -eq 0 ]
  [ "$output" = "$STUB_COUNT" ]
  [[ "$stderr" == *"WARNING: plans sync failed (exit 1)"* ]]
  [[ "$stderr" == *"plans sync: lookup failed"* ]]
}

@test "a failure that printed no counts prints no result line" {
  _stub_plans
  STUB_EXIT=2
  _run_sync
  [ "$status" -eq 0 ]
  [ -z "$output" ]
  [[ "$stderr" == *"WARNING: plans sync failed (exit 2)"* ]]
}

@test "the maintenance cycle syncs plans before the worktree sweep" {
  # A bare container registered only at a merged feature worktree leaves the
  # registry once the sweep removes that worktree; plans sync --all reads it.
  local sweep_line plans_line
  sweep_line="$(grep -n 'maintenance/bin/sweep-worktrees' "$MAINTENANCE" | head -1 | cut -d: -f1)"
  plans_line="$(grep -n 'maintenance/bin/sync-plans' "$MAINTENANCE" | head -1 | cut -d: -f1)"
  [ -n "$sweep_line" ]
  [ -n "$plans_line" ]
  [ "$plans_line" -lt "$sweep_line" ]
}
