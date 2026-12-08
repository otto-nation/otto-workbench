#!/usr/bin/env bats
# Tests for wt-cleanup — a worktree `wt list` could not read is skipped, not
# treated as clean.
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

@test "a merged worktree whose state was not read is not removed" {
  _make_worktrees
  printf 'precious\n' > "$FEAT_WT/notes.txt"
  printf 'feat/unread\n' > "$GH_PR_MERGED"
  _write_worktrees <<JSON
[{"branch":"feat/unread","path":"$FEAT_WT","is_main":false,"is_current":false,"main_state":"","symbols":"","commit":{"timestamp":0},"unread":true}]
JSON
  _run_cleanup --no-grace-period
  [ "$status" -eq 0 ]
  [ ! -f "$WT_REMOVE_LOG" ]
  [[ "$output" == *"1 worktree(s) skipped: wt list could not read their state"* ]]
  [[ "$output" != *"no stale worktrees"* ]]
  grep -q "SKIP-UNREAD branch=feat/unread" "$CLEANUP_LOG_DIR/wt-cleanup.log"
}

@test "an old worktree whose state was not read is not removed under --age" {
  _make_worktrees
  printf 'precious\n' > "$FEAT_WT/notes.txt"
  _write_worktrees <<JSON
[{"branch":"feat/unread","path":"$FEAT_WT","is_main":false,"is_current":false,"main_state":"ahead","symbols":"↑3","commit":{"timestamp":0},"unread":true}]
JSON
  _run_cleanup --age 30 --no-grace-period
  [ "$status" -eq 0 ]
  [ ! -f "$WT_REMOVE_LOG" ]
  [[ "$output" == *"1 worktree(s) skipped"* ]]
}

@test "the skip is per row: a readable merged worktree is still removed" {
  _make_worktrees
  printf 'feat/unread\n' > "$GH_PR_MERGED"
  _write_worktrees <<JSON
[
  {"branch":"feat/unread","path":"$FEAT_WT","is_main":false,"is_current":false,"main_state":"","symbols":"","commit":{"timestamp":0},"unread":true},
  {"branch":"feat/readable","is_main":false,"is_current":false,"main_state":"integrated","symbols":"⊂","commit":{"timestamp":0}}
]
JSON
  _run_cleanup --no-grace-period
  [ "$status" -eq 0 ]
  grep -q "feat/readable" "$WT_REMOVE_LOG"
  [[ "$output" == *"removing: feat/readable"* ]]
  [[ "$output" == *"1 worktree(s) skipped"* ]]
  run ! grep -q "feat/unread" "$WT_REMOVE_LOG"
}

@test "an unread worktree is not counted by --count and --quiet stays quiet" {
  printf 'feat/unread\n' > "$GH_PR_MERGED"
  _write_worktrees <<'JSON'
[{"branch":"feat/unread","is_main":false,"is_current":false,"main_state":"","symbols":"","commit":{"timestamp":0},"unread":true}]
JSON
  _run_cleanup --quiet --count
  [ "$status" -eq 0 ]
  [ "$output" = "removed=0 dirty_merged=0" ]
  [ ! -f "$WT_REMOVE_LOG" ]
}

# passes-at-base: guards existing dirty-merged reporting against regressions
# from the unread check.
@test "a readable dirty merged worktree is still reported, not skipped as unread" {
  _write_worktrees <<'JSON'
[{"branch":"feat/dirty","is_main":false,"is_current":false,"main_state":"integrated","symbols":"⊂","commit":{"timestamp":0},"working_tree":{"untracked":true}}]
JSON
  _run_cleanup
  [ "$status" -eq 0 ]
  [ ! -f "$WT_REMOVE_LOG" ]
  [[ "$output" == *"Merged worktrees with uncommitted changes"* ]]
  [[ "$output" == *"feat/dirty"* ]]
  [[ "$output" != *"could not read"* ]]
}
