#!/usr/bin/env bats
# Tests for step_pi_entrypoint in ai/pi/steps.sh — removing the `pi` link Pi's
# installer leaves in ~/.local/bin, which would shadow a repo's mise pin.
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  LOCAL_BIN="$TMPDIR/home/.local/bin"
  PI_BIN="$TMPDIR/home/.pi/agent/bin"
  PI_STEPS="$REPO_ROOT/ai/pi/steps.sh"
  mkdir -p "$LOCAL_BIN" "$PI_BIN"
  printf '#!/usr/bin/env bash\necho managed-pi\n' > "$PI_BIN/pi"
  chmod +x "$PI_BIN/pi"
}

teardown() {
  common_teardown
}

# _run_entrypoint [PATH] — runs the step in its own bash against the sandbox and
# prints PATH=$PATH on the second-to-last line, then `command -v pi` (or no-pi).
_run_entrypoint() {
  bash -c '
    set -e
    success() { echo "OK $*"; }
    warn()    { echo "WARN $*"; }
    err()     { echo "ERR $*"; }
    LOCAL_BIN_DIR="$2"
    PI_BIN_DIR="$3"
    PATH="$4"
    . "$1"
    step_pi_entrypoint
    echo "PATH=$PATH"
    command -v pi || echo "no-pi"
  ' _ "$PI_STEPS" "$LOCAL_BIN" "$PI_BIN" "${1:-$LOCAL_BIN:/usr/bin:/bin}"
}

@test "removes the link that resolves to the managed launcher" {
  ln -s ../../.pi/agent/bin/pi "$LOCAL_BIN/pi"

  run _run_entrypoint
  [ "$status" -eq 0 ]
  [ ! -e "$LOCAL_BIN/pi" ] && [ ! -L "$LOCAL_BIN/pi" ]
  [ -x "$PI_BIN/pi" ]
}

@test "leaves a regular file and names it" {
  printf '#!/usr/bin/env bash\necho mine\n' > "$LOCAL_BIN/pi"
  chmod +x "$LOCAL_BIN/pi"

  run _run_entrypoint
  [ "$status" -eq 0 ]
  [ -f "$LOCAL_BIN/pi" ] && [ ! -L "$LOCAL_BIN/pi" ]
  [[ "$output" == *"WARN $LOCAL_BIN/pi"* ]]
}

@test "leaves a link to anything else and names it" {
  printf '#!/usr/bin/env bash\necho other\n' > "$TMPDIR/other-pi"
  chmod +x "$TMPDIR/other-pi"
  ln -s "$TMPDIR/other-pi" "$LOCAL_BIN/pi"

  run _run_entrypoint
  [ "$status" -eq 0 ]
  [ -L "$LOCAL_BIN/pi" ]
  [[ "$output" == *"WARN $LOCAL_BIN/pi"* ]]
}

@test "leaves a link whose launcher is not executable" {
  ln -s ../../.pi/agent/bin/pi "$LOCAL_BIN/pi"
  chmod -x "$PI_BIN/pi"

  run _run_entrypoint
  [ "$status" -eq 0 ]
  [ -L "$LOCAL_BIN/pi" ]
}

@test "is idempotent" {
  ln -s ../../.pi/agent/bin/pi "$LOCAL_BIN/pi"

  run _run_entrypoint
  [ "$status" -eq 0 ]
  run _run_entrypoint
  [ "$status" -eq 0 ]
  [[ "$output" != *"WARN"* ]]
  [[ "$output" != *"ERR"* ]]
}

@test "pi still resolves afterwards because the launcher directory joins PATH" {
  ln -s ../../.pi/agent/bin/pi "$LOCAL_BIN/pi"

  run _run_entrypoint
  [ "$status" -eq 0 ]
  [[ "$output" == *"PATH=$LOCAL_BIN:/usr/bin:/bin:$PI_BIN"* ]]
  [ "${lines[-1]}" = "$PI_BIN/pi" ]
}

@test "leaves a regular file and names it — operator LOCAL_BIN_DIR/pi still wins" {
  printf '#!/usr/bin/env bash\necho mine\n' > "$LOCAL_BIN/pi"
  chmod +x "$LOCAL_BIN/pi"
  MISE_SHIMS="$TMPDIR/mise-shims"
  mkdir -p "$MISE_SHIMS"

  run _run_entrypoint "$LOCAL_BIN:$MISE_SHIMS:/usr/bin:/bin"
  [ "$status" -eq 0 ]
  [ -f "$LOCAL_BIN/pi" ] && [ ! -L "$LOCAL_BIN/pi" ]
  [[ "$output" == *"WARN $LOCAL_BIN/pi"* ]]
  [[ "$output" == *"PATH=$LOCAL_BIN:$MISE_SHIMS:/usr/bin:/bin:$PI_BIN"* ]]
  [[ "$output" != *"PATH=$PI_BIN:$LOCAL_BIN"* ]]
  [ "${lines[-1]}" = "$LOCAL_BIN/pi" ]
}

@test "clears a hashed pi entry after removing the managed symlink" {
  ln -s ../../.pi/agent/bin/pi "$LOCAL_BIN/pi"
  run bash -c '
    set -e
    success() { echo "OK $*"; }
    warn()    { echo "WARN $*"; }
    err()     { echo "ERR $*"; }
    LOCAL_BIN_DIR="$2"
    PI_BIN_DIR="$3"
    PATH="$2:/usr/bin:/bin"
    hash -p "$2/pi" pi
    . "$1"
    step_pi_entrypoint
    command -v pi
  ' _ "$PI_STEPS" "$LOCAL_BIN" "$PI_BIN"
  [ "$status" -eq 0 ]
  [ "${lines[-1]}" = "$PI_BIN/pi" ]
}

@test "leaves symlink untouched when realpath fails or is absent" {
  printf '#!/usr/bin/env bash\necho other\n' > "$TMPDIR/other-pi"
  chmod +x "$TMPDIR/other-pi"
  ln -s "$TMPDIR/other-pi" "$LOCAL_BIN/pi"
  mkdir -p "$TMPDIR/empty-bin"
  printf '#!/usr/bin/env bash\nexit 1\n' > "$TMPDIR/empty-bin/realpath"
  chmod +x "$TMPDIR/empty-bin/realpath"

  run bash -c '
    set -e
    success() { echo "OK $*"; }
    warn()    { echo "WARN $*"; }
    err()     { echo "ERR $*"; }
    LOCAL_BIN_DIR="$2"
    PI_BIN_DIR="$3"
    PATH="$5:$2:/usr/bin:/bin"
    . "$1"
    step_pi_entrypoint
    echo "PATH=$PATH"
  ' _ "$PI_STEPS" "$LOCAL_BIN" "$PI_BIN" unused "$TMPDIR/empty-bin"
  [ "$status" -eq 0 ]
  [ -L "$LOCAL_BIN/pi" ]
  [[ "$output" == *"WARN $LOCAL_BIN/pi"* ]]
}

@test "a launcher directory already on PATH is not added twice" {
  ln -s ../../.pi/agent/bin/pi "$LOCAL_BIN/pi"

  run _run_entrypoint "$LOCAL_BIN:$PI_BIN:/usr/bin:/bin"
  [ "$status" -eq 0 ]
  [[ "$output" == *"PATH=$LOCAL_BIN:$PI_BIN:/usr/bin:/bin"* ]]
}
