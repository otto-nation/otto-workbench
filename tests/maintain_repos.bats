#!/usr/bin/env bats
# Tests for maintenance/bin/maintain-repos — MIDX, commit-graph, and
# promisor-pack compaction on the maintenance timer.
#
# select-on: maintenance/bin/maintain-repos maintenance/bin/otto-workbench-maintenance lib/projects.sh

bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  TEST_HOME="$(cd "$TMPDIR" && pwd -P)/home"
  mkdir -p "$TEST_HOME"
  export HOME="$TEST_HOME"
  gate_sandbox

  SCRIPT="$REPO_ROOT/maintenance/bin/maintain-repos"
}

teardown() {
  common_teardown
}

# _git_ident DIR — identity so commits in this fixture do not need a global.
_git_ident() {
  git -C "$1" config user.email test@example.com
  git -C "$1" config user.name Test
}

# _seed_repo DIR — one commit, a commit-graph, and a pack+MIDX so a healthy
# pass has nothing to write.
_seed_repo() {
  local dir="$1"
  _git_ident "$dir"
  git -C "$dir" commit --allow-empty -qm init
  git -C "$dir" -c gc.auto=0 repack -d
  git -C "$dir" multi-pack-index write
  git -C "$dir" commit-graph write --reachable --changed-paths
}

# _run_maintain — from `/`, the cwd launchd gives the timer.
_run_maintain() {
  run env -i \
    HOME="$TEST_HOME" \
    PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin" \
    WORKBENCH_STATE_DIR="$WORKBENCH_STATE_DIR" \
    WORKBENCH_CACHE_DIR="$WORKBENCH_CACHE_DIR" \
    WORKBENCH_CONFIG_DIR="$WORKBENCH_CONFIG_DIR" \
    bash -c "cd / && '$SCRIPT'"
}

@test "an empty registry visits nothing" {
  _run_maintain
  [ "$status" -eq 0 ]
  [ "$output" = "repos=0 maintained=0 compacted=0 skipped=0 failed=0" ]
}

@test "a healthy repo below thresholds skips repack and reports compacted=0" {
  local dir
  dir="$(gate_repo a)"
  _seed_repo "$dir"

  _run_maintain
  [ "$status" -eq 0 ]
  [ "$output" = "repos=1 maintained=0 compacted=0 skipped=0 failed=0" ]
}

@test "a stale MIDX is rewritten and verifies" {
  local dir gitdir pack
  dir="$(gate_repo a)"
  _seed_repo "$dir"
  gitdir="$(git -C "$dir" rev-parse --absolute-git-dir)"
  git -C "$dir" commit --allow-empty -qm two
  git -C "$dir" -c gc.auto=0 repack -d
  for pack in "$gitdir"/objects/pack/*.pack; do
    [[ -f "$pack" ]] || continue
    touch -r "$pack" "$gitdir/objects/pack/multi-pack-index"
    # packed-refs / pack newer than the MIDX: rewind the MIDX only.
    touch -d '1970-01-01 00:00:00' "$gitdir/objects/pack/multi-pack-index" \
      || touch -t 197001010000 "$gitdir/objects/pack/multi-pack-index"
    break
  done

  _run_maintain
  [ "$status" -eq 0 ]
  [[ "$output" == *"repos=1 maintained=1 compacted=0 skipped=0 failed=0"* ]]
  git --git-dir="$gitdir" multi-pack-index verify
}

@test "a missing commit-graph is written and verifies" {
  local dir gitdir
  dir="$(gate_repo a)"
  _seed_repo "$dir"
  gitdir="$(git -C "$dir" rev-parse --absolute-git-dir)"
  rm -f "$gitdir/objects/info/commit-graph"
  rm -rf "$gitdir/objects/info/commit-graphs"

  _run_maintain
  [ "$status" -eq 0 ]
  [ "$output" = "repos=1 maintained=1 compacted=0 skipped=0 failed=0" ]
  git --git-dir="$gitdir" commit-graph verify
}

@test "packed-refs.lock skips the repo and does not touch it" {
  local dir gitdir graph_before
  dir="$(gate_repo a)"
  _git_ident "$dir"
  git -C "$dir" commit --allow-empty -qm init
  gitdir="$(git -C "$dir" rev-parse --absolute-git-dir)"
  : > "$gitdir/packed-refs.lock"
  graph_before="$gitdir/objects/info/commit-graph"

  _run_maintain
  [ "$status" -eq 0 ]
  [[ "$output" == *"repos=1 maintained=0 compacted=0 skipped=1 failed=0"* ]]
  [ ! -e "$graph_before" ]
}

@test "gc.pid skips the repo" {
  local dir gitdir
  dir="$(gate_repo a)"
  _seed_repo "$dir"
  gitdir="$(git -C "$dir" rev-parse --absolute-git-dir)"
  : > "$gitdir/gc.pid"

  _run_maintain
  [ "$status" -eq 0 ]
  [[ "$output" == *"repos=1 maintained=0 compacted=0 skipped=1 failed=0"* ]]
}

@test "a busy repo does not block the rest" {
  local busy ok gitdir
  busy="$(gate_repo busy)"
  ok="$(gate_repo ok)"
  _git_ident "$busy"
  git -C "$busy" commit --allow-empty -qm init
  gitdir="$(git -C "$busy" rev-parse --absolute-git-dir)"
  : > "$gitdir/packed-refs.lock"
  _seed_repo "$ok"

  _run_maintain
  [ "$status" -eq 0 ]
  [[ "$output" == *"repos=2 maintained=0 compacted=0 skipped=1 failed=0"* ]]
}

@test "promisor packs above 100 are compacted locally with -A, not -a" {
  local origin clone gitdir blob pack base i
  origin="$(cd "$TMPDIR" && pwd -P)/origin"
  clone="$(cd "$TMPDIR" && pwd -P)/clone"
  mkdir -p "$origin"
  GIT_CEILING_DIRECTORIES="$TMPDIR" git -C "$origin" init --quiet
  _git_ident "$origin"
  git -C "$origin" config uploadpack.allowFilter true
  printf 'blob\n' > "$origin/f"
  git -C "$origin" add f
  git -C "$origin" commit -qm init
  printf 'blob2\n' > "$origin/f"
  git -C "$origin" add f
  git -C "$origin" commit -qm two
  GIT_CEILING_DIRECTORIES="$TMPDIR" git clone --quiet --no-local --filter=blob:none \
    "file://$origin" "$clone"
  gitdir="$(git -C "$clone" rev-parse --absolute-git-dir)"
  _git_ident "$clone"
  git -C "$clone" -c gc.auto=0 repack -d
  base=""
  for pack in "$gitdir"/objects/pack/*.pack; do
    [[ -f "$pack" ]] || continue
    base="${pack%.pack}"
    break
  done
  [[ -n "$base" ]]
  for i in $(seq 1 101); do
    hex=$(printf '%040d' "$i")
    cp "$base.pack" "$gitdir/objects/pack/pack-$hex.pack"
    [[ -f "$base.idx" ]] && cp "$base.idx" "$gitdir/objects/pack/pack-$hex.idx"
    : > "$gitdir/objects/pack/pack-$hex.promisor"
  done
  # Unreachable blob in a local (non-promisor) pack: -A loosens it, -a -d drops it.
  blob=$(printf 'unreachable-secret\n' | git -C "$clone" hash-object -w --stdin)
  printf '%s\n' "$blob" | git --git-dir="$gitdir" pack-objects "$gitdir/objects/pack/pack" >/dev/null
  rm -f "$gitdir/objects/${blob:0:2}/${blob:2}"
  git -C "$clone" config remote.origin.promisor true
  git -C "$clone" remote set-url origin "file://$TMPDIR/no-such-origin"
  printf '%s\n' "$clone" >> "$WORKBENCH_STATE_DIR/projects.registry"

  _run_maintain
  [ "$status" -eq 0 ]
  [[ "$output" == *"compacted=1"* ]]
  [[ "$output" == *"failed=0"* ]]
  # -A keeps the unreachable object; -a -d would have dropped it.
  git --git-dir="$gitdir" cat-file -t "$blob"
  # Origin is unreachable: a lazy fetch would have failed the pass.
  [ "$(find "$gitdir/objects/pack" -name '*.promisor' | wc -l | tr -d ' ')" -lt 101 ]
}

@test "otto-workbench-maintenance runs maintain-repos before sweep-worktrees" {
  local script="$REPO_ROOT/maintenance/bin/otto-workbench-maintenance"
  grep -n 'maintenance/bin/maintain-repos' "$script"
  grep -n 'maintenance/bin/sweep-worktrees' "$script"
  local maintain_line sweep_line
  maintain_line="$(grep -n 'maintenance/bin/maintain-repos' "$script" | head -1 | cut -d: -f1)"
  sweep_line="$(grep -n 'maintenance/bin/sweep-worktrees' "$script" | head -1 | cut -d: -f1)"
  [[ "$maintain_line" -lt "$sweep_line" ]]
}
