#!/usr/bin/env bats
# Tests for ai/claude/migrations/20261214-agent-artifacts-to-agents-dir.sh — moves
# the generated anatomy index and ceiling-debt ledger from .claude/ to .agents/.
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  MIGRATION="$REPO_ROOT/ai/claude/migrations/20261214-agent-artifacts-to-agents-dir.sh"
  REPO="$TMPDIR/repo"
  mkdir -p "$REPO/.claude"
  printf '{}\n' > "$REPO/.claude/settings.json"
  git -C "$REPO" init -q --initial-branch=main
  git -C "$REPO" config user.email test@example.com
  git -C "$REPO" config user.name Test
  git -C "$REPO" add -A
  git -C "$REPO" commit -qm init
}

teardown() {
  common_teardown
}

# Runs the migration against PROJECT_DIR with the ui.sh helpers stubbed out.
# Sources the real lib/migrations.sh for MIGRATION_NOOP, which reaches a
# migration from the framework's own sourcing environment. Exit status is the
# function's own: the framework reads it to tell a move (0) from a work tree
# with nothing to move (MIGRATION_NOOP).
_run_migration() {
  bash -c '
    success() { echo "OK $*"; }
    warn()    { echo "WARN $*"; }
    WORKBENCH_DIR="$3"
    LIB_SRC_DIR="$3/lib"
    BIN_SRC_DIR="$3/bin"
    LEGACY_WORKBENCH_ROOT="$4/.unused-legacy"
    . "$WORKBENCH_DIR/lib/migrations.sh"
    . "$1"
    migration_20261214_agent_artifacts_to_agents_dir "$2"
  ' _ "$MIGRATION" "$1" "$REPO_ROOT" "$TMPDIR"
}

@test "moves the index and the ledger to .agents" {
  printf 'index\n' > "$REPO/.claude/anatomy.md"
  printf 'ledger\n' > "$REPO/.claude/ceiling-debt.md"

  run _run_migration "$REPO"
  [ "$status" -eq 0 ]
  [[ "$output" == *"Moved 2 generated artifact(s)"* ]]
  [ ! -e "$REPO/.claude/anatomy.md" ]
  [ ! -e "$REPO/.claude/ceiling-debt.md" ]
  [ "$(cat "$REPO/.agents/anatomy.md")" = "index" ]
  [ "$(cat "$REPO/.agents/ceiling-debt.md")" = "ledger" ]
}

@test "ignores what it moved" {
  printf 'index\n' > "$REPO/.claude/anatomy.md"

  run _run_migration "$REPO"
  [ "$status" -eq 0 ]
  git -C "$REPO" check-ignore -q .agents/anatomy.md
}

@test "leaves the rest of .claude alone" {
  printf 'index\n' > "$REPO/.claude/anatomy.md"

  run _run_migration "$REPO"
  [ "$status" -eq 0 ]
  [ -f "$REPO/.claude/settings.json" ]
}

@test "moves only the file that exists" {
  printf 'ledger\n' > "$REPO/.claude/ceiling-debt.md"

  run _run_migration "$REPO"
  [ "$status" -eq 0 ]
  [[ "$output" == *"Moved 1 generated artifact(s)"* ]]
  [ -f "$REPO/.agents/ceiling-debt.md" ]
  [ ! -e "$REPO/.agents/anatomy.md" ]
}

@test "a newer file already at the new path wins" {
  printf 'old\n' > "$REPO/.claude/anatomy.md"
  mkdir -p "$REPO/.agents"
  printf 'new\n' > "$REPO/.agents/anatomy.md"

  run _run_migration "$REPO"
  [ "$status" -eq 0 ]
  [ ! -e "$REPO/.claude/anatomy.md" ]
  [ "$(cat "$REPO/.agents/anatomy.md")" = "new" ]
}

@test "leaves a tracked copy where the project committed it" {
  printf 'committed\n' > "$REPO/.claude/anatomy.md"
  git -C "$REPO" add -f .claude/anatomy.md
  git -C "$REPO" commit -qm "track the index"

  run _run_migration "$REPO"
  # 3 is MIGRATION_NOOP, asserted as the literal the framework reads.
  [ "$status" -eq 3 ]
  [ "$(cat "$REPO/.claude/anatomy.md")" = "committed" ]
  [ ! -e "$REPO/.agents/anatomy.md" ]
  [ -z "$(git -C "$REPO" status --porcelain)" ]
}

@test "a work tree with nothing to move is a no-op, and so is a second run" {
  run _run_migration "$REPO"
  [ "$status" -eq 3 ]
  [ ! -e "$REPO/.agents" ]

  printf 'index\n' > "$REPO/.claude/anatomy.md"
  run _run_migration "$REPO"
  [ "$status" -eq 0 ]
  run _run_migration "$REPO"
  [ "$status" -eq 3 ]
}
