#!/usr/bin/env bats
# Tests for bin/local/verify-fix — what a fix pass runs on its own edits: the
# validators, then the directly-reached tests.
#
# The script resolves its root from its own path, so each case copies it into a
# throwaway root whose validate-all and run-tests are stubs that record their
# call. What is under test is the order and the status pass-through, not the
# gates themselves.

setup() {
  load 'test_helper'
  common_setup
  FAKE_ROOT="$TMPDIR/root"
  mkdir -p "$FAKE_ROOT/bin/local"
  cp "$REPO_ROOT/bin/local/verify-fix" "$FAKE_ROOT/bin/local/verify-fix"
  CALLS="$TMPDIR/calls"
  : > "$CALLS"
}

teardown() {
  common_teardown
}

# _stub NAME STATUS — a gate that records its name and arguments, then exits STATUS.
_stub() {
  cat > "$FAKE_ROOT/bin/local/$1" <<STUB
#!/usr/bin/env bash
echo "$1 \$*" >> "$CALLS"
exit $2
STUB
  chmod +x "$FAKE_ROOT/bin/local/$1"
}

@test "validators run before the tests, and both are green" {
  _stub validate-all 0
  _stub run-tests 0
  run "$FAKE_ROOT/bin/local/verify-fix"
  [ "$status" -eq 0 ]
  [ "$(cat "$CALLS")" = "$(printf 'validate-all --quiet\nrun-tests --changed --direct')" ]
}

@test "a red validator run stops before the tests and keeps its own status" {
  _stub validate-all 3
  _stub run-tests 0
  run "$FAKE_ROOT/bin/local/verify-fix"
  [ "$status" -eq 3 ]
  [ "$(cat "$CALLS")" = "validate-all --quiet" ]
}

@test "red tests keep the runner's own status" {
  _stub validate-all 0
  _stub run-tests 75
  run "$FAKE_ROOT/bin/local/verify-fix"
  [ "$status" -eq 75 ]
}

@test "the base re-run skips the validators" {
  _stub validate-all 1
  _stub run-tests 0
  run env WORKBENCH_FIX_BASELINE=1 "$FAKE_ROOT/bin/local/verify-fix"
  [ "$status" -eq 0 ]
  [ "$(cat "$CALLS")" = "run-tests --changed --direct" ]
}

@test "an empty baseline variable still runs the validators" {
  _stub validate-all 0
  _stub run-tests 0
  run env WORKBENCH_FIX_BASELINE= "$FAKE_ROOT/bin/local/verify-fix"
  [ "$status" -eq 0 ]
  [[ "$(cat "$CALLS")" == validate-all* ]]
}

@test "an argument is a usage error and runs nothing" {
  _stub validate-all 0
  _stub run-tests 0
  run "$FAKE_ROOT/bin/local/verify-fix" --all
  [ "$status" -eq 2 ]
  [ ! -s "$CALLS" ]
}

@test "an explicit empty argument is a usage error and runs nothing" {
  _stub validate-all 0
  _stub run-tests 0
  run "$FAKE_ROOT/bin/local/verify-fix" ""
  [ "$status" -eq 2 ]
  [ ! -s "$CALLS" ]
}

@test "the repo's fix.verify_command is this script" {
  run grep -E '^  verify_command: bin/local/verify-fix$' "$REPO_ROOT/.workbench.yml"
  [ "$status" -eq 0 ]
}
