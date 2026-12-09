#!/usr/bin/env bats
# Tests for bin/migrations/20261208-workspace-docs-frontmatter.sh — gives the
# plans and specs written before the frontmatter contract the block they lack,
# through workspace-doc-init.
#
# What the tool decides is covered by tests/workspace_doc_init_test.py. These
# cover what only the migration owns: which targets it skips without work
# (an ordinary clone, a workspace with nothing to do), that a second run
# finds nothing, that a tool failure is retried while a
# refusal is not, and that the originals land under the state root the test
# pinned rather than the operator's.
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup

  MIGRATION="$REPO_ROOT/bin/migrations/20261208-workspace-docs-frontmatter.sh"
  # Physical path: on macOS mktemp hands back /var/..., git reports the
  # /private/var/... it resolves to, and the path comparisons below fail.
  TMPDIR="$(cd "$BATS_TEST_TMPDIR" && pwd -P)"
  SEED="$TMPDIR/seed"
  CONTAINER="$TMPDIR/container"
  STATE="$TMPDIR/state"

  git init -q --initial-branch=main "$SEED"
  git -C "$SEED" -c user.email=t@t -c user.name=t commit -q --allow-empty -m init
}

teardown() {
  common_teardown
}

_make_container() {
  mkdir -p "$CONTAINER/workspace/plans" "$CONTAINER/workspace/specs"
  git clone -q --bare "$SEED" "$CONTAINER/.git"
  git -C "$CONTAINER" worktree add -q "$CONTAINER/main" main
}

# The framework passes the work tree as the only argument and provides
# BIN_SRC_DIR, AI_SRC_DIR, the status constants and the ui helpers.
_run_migration() {
  run --separate-stderr bash -c '
    info() { echo "INFO $*"; }
    warn() { echo "WARN $*" >&2; }
    BIN_SRC_DIR="$2/bin"
    AI_SRC_DIR="${AI_SRC_OVERRIDE:-$2/ai}"
    MIGRATION_NOOP=3
    MIGRATION_DEFERRED=4
    export WORKBENCH_STATE_DIR="$4"
    . "$1"
    migration_20261208_workspace_docs_frontmatter "$3"
  ' _ "$MIGRATION" "$REPO_ROOT" "$1" "$STATE"
}

@test "a legacy plan gets its block and the original is saved under the state root" {
  _make_container
  printf '# Old\n\nStatus: draft for review\n' > "$CONTAINER/workspace/plans/2026-01-01-old.md"

  _run_migration "$CONTAINER/main"

  [ "$status" -eq 0 ]
  [[ "$output" == "INFO workspace-doc-init: 1 without frontmatter given a block" ]]
  [ "$(head -4 "$CONTAINER/workspace/plans/2026-01-01-old.md")" = $'---\nstatus: draft\nbranch: n/a\n---' ]
  saved=("$STATE"/workspace-backup/container-*/*/plans/2026-01-01-old.md)
  [ "$(cat "${saved[0]}")" = $'# Old\n\nStatus: draft for review' ]
}

@test "a second run finds nothing to do and says nothing" {
  _make_container
  printf '# Old\n' > "$CONTAINER/workspace/plans/2026-01-01-old.md"
  _run_migration "$CONTAINER/main"

  _run_migration "$CONTAINER/main"

  [ "$status" -eq 3 ]
  [ -z "$output" ]
}

@test "a workspace with no plans or specs is a no-op" {
  _make_container

  _run_migration "$CONTAINER/main"

  [ "$status" -eq 3 ]
  [ ! -d "$STATE" ]
}

@test "a document that already has a block is not touched" {
  _make_container
  printf -- '---\nstatus: approved\nbranch: n/a\n---\n\n# T\n' > "$CONTAINER/workspace/plans/p.md"
  before="$(cat "$CONTAINER/workspace/plans/p.md")"

  _run_migration "$CONTAINER/main"

  [ "$status" -eq 3 ]
  [ "$(cat "$CONTAINER/workspace/plans/p.md")" = "$before" ]
}

@test "an ordinary clone has no workspace and is a no-op" {
  git clone -q "$SEED" "$TMPDIR/clone"

  _run_migration "$TMPDIR/clone"

  [ "$status" -eq 3 ]
  [ ! -d "$STATE" ]
}

@test "a refused document is warned about by name and is a no-op, not a change" {
  _make_container
  printf '# T\n\xe9\n' > "$CONTAINER/workspace/plans/latin.md"

  _run_migration "$CONTAINER/main"

  [ "$status" -eq 3 ]
  [[ "$stderr" == *"latin.md"*"UTF-8"* ]]
  [ "$(printf '# T\n\xe9\n' | od -An -c)" = "$(od -An -c < "$CONTAINER/workspace/plans/latin.md")" ]
}

# The tool exits 75 for an I/O failure a later run may get past, and anything
# else above 1 is the tool itself failing; both are retried, neither recorded.
@test "a tool that fails outright, or reports a retryable I/O failure, is retried on the next run" {
  _make_container
  printf '# Old\n' > "$CONTAINER/workspace/plans/p.md"
  mkdir -p "$TMPDIR/ai/bin"

  for code in 7 75; do
    printf '#!/usr/bin/env bash\nexit %s\n' "$code" > "$TMPDIR/ai/bin/workspace-doc-init"
    chmod +x "$TMPDIR/ai/bin/workspace-doc-init"

    AI_SRC_OVERRIDE="$TMPDIR/ai" _run_migration "$CONTAINER/main"

    [ "$status" -eq 1 ]
    [[ "$stderr" == *"exit $code"*"will retry on next run"* ]]
  done
}
