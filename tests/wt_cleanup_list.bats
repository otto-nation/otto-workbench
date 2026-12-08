#!/usr/bin/env bats
# Tests for wt-cleanup's `wt list` invocation: timeout, concurrency, stderr.
#
# select-on: bin/wt-cleanup

bats_require_minimum_version 1.5.0

setup_file() {
  load 'test_helper'
  load 'wt_cleanup_helper'
  _wt_cleanup_mocks
}

setup() {
  load 'test_helper'
  load 'wt_cleanup_helper'
  common_setup
  _wt_cleanup_env
  source "$REPO_ROOT/bin/wt-cleanup"
}

teardown() {
  common_teardown
}

_empty_list() {
  jq -n '{schema: 2, repo: {}, collected: {}, items: []}' > "$WT_JSON"
}

@test "wt list is invoked with list.timeout-ms=30000" {
  _empty_list
  _run_cleanup
  [ "$status" -eq 0 ]
  grep -q 'list --format json --config-set list.timeout-ms=30000' "$WT_LIST_ARGS_FILE"
}

# passes-at-base: asserts the ambient value is left alone when already set
@test "ambient WORKTRUNK_MAX_CONCURRENT_COMMANDS is preserved" {
  _empty_list
  export WORKTRUNK_MAX_CONCURRENT_COMMANDS=7
  _run_cleanup
  [ "$status" -eq 0 ]
  grep -qx '7' "$WT_LIST_ENV_FILE"
}

@test "unset WORKTRUNK_MAX_CONCURRENT_COMMANDS defaults to min(32, 2 * cpu_count)" {
  _empty_list
  unset WORKTRUNK_MAX_CONCURRENT_COMMANDS
  local n expected
  n=$(cpu_count) || n=4
  expected=$((n * 2))
  (( expected > 32 )) && expected=32
  _run_cleanup
  [ "$status" -eq 0 ]
  grep -qx "$expected" "$WT_LIST_ENV_FILE"
}

@test "wt list stderr is printed when the collect fails" {
  local stub_bin="$BATS_TEST_TMPDIR/failing-wt"
  mkdir -p "$stub_bin"
  cat > "$stub_bin/wt" <<'FAKEWT'
#!/usr/bin/env bash
[[ "$1" == "list" ]] || exit 0
echo "collect timed out" >&2
exit 1
FAKEWT
  chmod +x "$stub_bin/wt"
  PATH="$stub_bin:$PATH"

  _run_cleanup

  [ "$status" -eq 1 ]
  [[ "$output" == *"wt list --format json failed"* ]]
  [[ "$output" == *"collect timed out"* ]]
}
