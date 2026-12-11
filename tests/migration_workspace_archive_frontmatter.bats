#!/usr/bin/env bats
# Tests for bin/migrations/20261209-workspace-archive-frontmatter.sh — gives the
# documents already in plans/archive/ and specs/archive/ the frontmatter block
# they lack, through plans init.
#
# What the tool decides is covered by tests/plans_init_test.py. These
# cover what only the migration owns: that it reaches the archive the earlier
# migration did not, that a second run finds nothing, and that a repo with no
# archive is a no-op.
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup

  MIGRATION="$REPO_ROOT/bin/migrations/20261209-workspace-archive-frontmatter.sh"
  TMPDIR="$(cd "$BATS_TEST_TMPDIR" && pwd -P)"
  SEED="$TMPDIR/seed"
  CONTAINER="$TMPDIR/container"
  STATE="$TMPDIR/state"

  git init -q --initial-branch=main "$SEED"
  git -C "$SEED" -c user.email=t@t -c user.name=t commit -q --allow-empty -m init
  mkdir -p "$CONTAINER/workspace/plans/archive" "$CONTAINER/workspace/specs"
  git clone -q --bare "$SEED" "$CONTAINER/.git"
  git -C "$CONTAINER" worktree add -q "$CONTAINER/main" main
}

teardown() {
  common_teardown
}

_run_migration() {
  run --separate-stderr bash -c '
    info() { echo "INFO $*"; }
    warn() { echo "WARN $*" >&2; }
    BIN_SRC_DIR="$2/bin"
    AI_SRC_DIR="$2/ai"
    MIGRATION_NOOP=3
    MIGRATION_DEFERRED=4
    export WORKBENCH_STATE_DIR="$4"
    . "$1"
    migration_20261209_workspace_archive_frontmatter "$3"
  ' _ "$MIGRATION" "$REPO_ROOT" "$1" "$STATE"
}

@test "an archived legacy plan gets a block, parked when it called itself approved, with its original saved" {
  printf '# Old\n\nStatus: approved\n' > "$CONTAINER/workspace/plans/archive/2026-01-01-old.md"

  _run_migration "$CONTAINER/main"

  [ "$status" -eq 0 ]
  [[ "$output" == "INFO plans init: 1 without frontmatter given a block" ]]
  [ "$(head -5 "$CONTAINER/workspace/plans/archive/old.md")" = $'---\nstatus: parked\nbranch: n/a\ncreated: 2026-01-01\n---' ]
  saved=("$STATE"/workspace-backup/container-*/*/plans/archive/2026-01-01-old.md)
  [ "$(cat "${saved[0]}")" = $'# Old\n\nStatus: approved' ]
}

@test "a second run finds nothing to do and says nothing" {
  printf '# Old\n' > "$CONTAINER/workspace/plans/archive/old.md"
  _run_migration "$CONTAINER/main"

  _run_migration "$CONTAINER/main"

  [ "$status" -eq 3 ]
  [ -z "$output" ]
}

@test "a repo whose archive already has its blocks is a no-op" {
  printf -- '---\nstatus: shipped\nbranch: isaac/x\ncreated: 2026-01-01\npr: 4\n---\n\n# T\n' > "$CONTAINER/workspace/specs/done.md"
  mkdir "$CONTAINER/workspace/specs/archive"
  mv "$CONTAINER/workspace/specs/done.md" "$CONTAINER/workspace/specs/archive/done.md"

  _run_migration "$CONTAINER/main"

  [ "$status" -eq 3 ]
  [ ! -d "$STATE" ]
}
