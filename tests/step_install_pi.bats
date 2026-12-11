#!/usr/bin/env bats
# Tests for step_install_pi in ai/pi/steps.sh — the step that makes `pi` exist on
# a machine whose Pi setup previously wrote settings and skills for a binary
# nobody had installed. The shared branch logic lives in install_via_installer
# and is exercised in full by tests/step_install_claude.bats; this covers the
# wiring — the guard command, the URL, and the label Pi's messages carry.
# select-on: lib/ui.sh ai/pi/steps.sh
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  unset __MISE_DIFF
  STUBS="$TMPDIR/stubs"
  mkdir -p "$STUBS"
  mkdir -p "$TMPDIR/home"

  # Exported, because the stub and the script it prints for bash to run are
  # separate processes that read them from the environment.
  export INSTALLER_BODY="$TMPDIR/installer.sh"
  export INSTALLER_RAN="$TMPDIR/installer-ran"

  cat > "$STUBS/curl" <<'EOF'
#!/usr/bin/env bash
if [[ -n "${CURL_FAILS:-}" ]]; then
  exit 22
fi
cat "$INSTALLER_BODY"
EOF
  chmod +x "$STUBS/curl"
  printf 'touch "$INSTALLER_RAN"\n' > "$INSTALLER_BODY"
}

teardown() {
  common_teardown
}

# Runs the step against a PATH holding only the stubs and the base system, so a
# pi or curl the developer happens to have is never reached. PATH is narrowed
# after the libs load, since output.sh needs a modern bash to source at all.
#
# HOME is redirected before the libs load: the Pi paths in lib/constants.sh are
# resolved from it at source time.
_run_step() {
  bash -c '
    HOME="$3"
    . "$2/lib/ui.sh"
    . "$2/ai/pi/steps.sh"
    PATH="$1"
    PI_INSTALL_URL="https://example.invalid/install.sh"
    step_install_pi
  ' _ "${PATH_OVERRIDE:-$STUBS:/usr/bin:/bin}" "$REPO_ROOT" "$TMPDIR/home"
}

@test "a machine that already has pi installs nothing" {
  # An npm-global pi under Homebrew's node is what the installer itself
  # produces — `npm install -g` into `npm prefix -g` is its default path, and
  # `pi update` maintains that copy. Reinstalling over it is work, not repair.
  printf '#!/bin/sh\nexit 0\n' > "$STUBS/pi"
  chmod +x "$STUBS/pi"

  run _run_step
  [ "$status" -eq 0 ]
  [[ "$output" == *"Pi already installed"* ]]
  [ ! -e "$INSTALLER_RAN" ]
}

# A repo that pins pi through mise leaves a shim behind with no global version.
# The shim resolves, so `command -v pi` calls the machine installed, and every
# directory outside that repo has no pi.
_write_shim() {
  mkdir -p "$TMPDIR/home/.local/share/mise/shims"
  printf '#!/bin/sh\necho "mise ERROR No version is set for shim: pi" >&2\nexit 1\n' \
    > "$TMPDIR/home/.local/share/mise/shims/pi"
  chmod +x "$TMPDIR/home/.local/share/mise/shims/pi"
}

@test "a mise shim with no version behind it does not count as pi installed" {
  _write_shim

  MISE_DATA_DIR="$TMPDIR/home/.local/share/mise" \
    PATH_OVERRIDE="$TMPDIR/home/.local/share/mise/shims:$STUBS:/usr/bin:/bin" run _run_step
  [ "$status" -eq 0 ]
  [ -f "$INSTALLER_RAN" ]
  [[ "$output" == *"Pi installed"* ]]
}

@test "the installer runs with mise's shims off PATH, which Pi's installer would refuse" {
  _write_shim
  printf 'printf "%%s" "$PATH" > "$INSTALLER_PATH"\ntouch "$INSTALLER_RAN"\n' > "$INSTALLER_BODY"
  export INSTALLER_PATH="$TMPDIR/installer-path"

  MISE_DATA_DIR="$TMPDIR/home/.local/share/mise" \
    PATH_OVERRIDE="$TMPDIR/home/.local/share/mise/shims:$STUBS:/usr/bin:/bin" run _run_step
  [ "$status" -eq 0 ]
  [ -f "$INSTALLER_RAN" ]
  [ "$(cat "$INSTALLER_PATH")" = "$STUBS:/usr/bin:/bin" ]
}

@test "a mise shim with a pi behind it still counts as installed" {
  _write_shim
  mkdir -p "$TMPDIR/managed"
  printf '#!/bin/sh\nexit 0\n' > "$TMPDIR/managed/pi"
  chmod +x "$TMPDIR/managed/pi"

  MISE_DATA_DIR="$TMPDIR/home/.local/share/mise" \
    PATH_OVERRIDE="$TMPDIR/home/.local/share/mise/shims:$TMPDIR/managed:$STUBS:/usr/bin:/bin" run _run_step
  [ "$status" -eq 0 ]
  [[ "$output" == *"Pi already installed"* ]]
  [ ! -e "$INSTALLER_RAN" ]
}

@test "a machine without pi runs the installer" {
  run _run_step
  [ "$status" -eq 0 ]
  [ -f "$INSTALLER_RAN" ]
  [[ "$output" == *"Pi installed"* ]]
}

@test "a failed install is not reported as an install" {
  export CURL_FAILS=1

  run _run_step
  [ "$status" -eq 1 ]
  [[ "$output" == *"installer failed"* ]]
  [[ "$output" != *"Pi installed"* ]]
}

@test "a machine without curl says how to install by hand" {
  # An empty PATH rather than a deleted stub: /usr/bin carries a real curl, and
  # with that on PATH the step reaches the network and fails one branch further
  # on — passing this assertion without ever running the guard it is named for.
  mkdir -p "$TMPDIR/empty"
  PATH_OVERRIDE="$TMPDIR/empty" run _run_step
  [ "$status" -ne 0 ]
  [[ "$output" == *"curl not found"* ]]
  [[ "$output" == *"https://example.invalid/install.sh"* ]]
  [ ! -e "$INSTALLER_RAN" ]
}

@test "sync leaves a machine without pi alone" {
  # sync re-applies config; it does not install. Without the guard it writes
  # settings and skills for a binary that is not there — the state this branch
  # exists to end. HOME is redirected before the libs load, since the Pi paths
  # in lib/constants.sh are resolved from it at source time.
  mkdir -p "$TMPDIR/home"
  run bash -c '
    HOME="$3"
    . "$2/lib/ui.sh"
    . "$2/ai/pi/steps.sh"
    PATH="$1"
    sync_pi
  ' _ "$STUBS:/usr/bin:/bin" "$REPO_ROOT" "$TMPDIR/home"
  [ "$status" -eq 0 ]
  [[ "$output" == *"pi not found"* ]]
  [ ! -e "$TMPDIR/home/.pi" ]
}

@test "installs global pi when run from inside a repo that pins pi" {
  repo="$TMPDIR/pinned-repo"
  mkdir -p "$repo" "$TMPDIR/home/.local/share/mise/shims" "$STUBS"
  cat > "$repo/.mise.toml" <<'EOF'
[tools]
pi = "1.0.0"
EOF
  printf '#!/bin/sh\necho "mise ERROR No version is set for shim: pi" >&2\nexit 1\n' \
    > "$TMPDIR/home/.local/share/mise/shims/pi"
  chmod +x "$TMPDIR/home/.local/share/mise/shims/pi"
  printf '#!/bin/sh\nexit 1\n' > "$STUBS/mise"
  chmod +x "$STUBS/mise"

  MISE_DATA_DIR="$TMPDIR/home/.local/share/mise" \
    run bash -c '
    HOME="$3"
    cd "$4" || exit 1
    . "$2/lib/ui.sh"
    . "$2/ai/pi/steps.sh"
    PATH="$1"
    PI_INSTALL_URL="https://example.invalid/install.sh"
    step_install_pi
  ' _ "$TMPDIR/home/.local/share/mise/shims:$STUBS:/usr/bin:/bin" "$REPO_ROOT" "$TMPDIR/home" "$repo"
  [ "$status" -eq 0 ]
  [ -f "$INSTALLER_RAN" ]
  [[ "$output" == *"Pi installed"* ]]
}

@test "installer keeps mise-managed node on PATH while hiding the pi shim" {
  _write_shim
  node_dir="$TMPDIR/home/.local/share/mise/installs/node/20.0.0/bin"
  mkdir -p "$node_dir"
  printf '#!/bin/sh\nexit 0\n' > "$node_dir/node"
  chmod +x "$node_dir/node"
  printf '#!/bin/sh\n  if [ "$1" = "which" ] && [ "$2" = "node" ]; then
    echo "%s"
    exit 0
  fi
  exit 1
' "$node_dir/node" > "$STUBS/mise"
  chmod +x "$STUBS/mise"
  printf 'printf "%%s" "$PATH" > "$INSTALLER_PATH"\ntouch "$INSTALLER_RAN"\n' > "$INSTALLER_BODY"
  export INSTALLER_PATH="$TMPDIR/installer-path"

  MISE_DATA_DIR="$TMPDIR/home/.local/share/mise" \
    PATH_OVERRIDE="$TMPDIR/home/.local/share/mise/shims:$STUBS:/usr/bin:/bin" run _run_step
  [ "$status" -eq 0 ]
  [ -f "$INSTALLER_RAN" ]
  installer_path="$(cat "$INSTALLER_PATH")"
  [[ ":$installer_path:" == *":$node_dir:"* ]]
  [[ ":$installer_path:" != *":$TMPDIR/home/.local/share/mise/shims:"* ]]
}

@test "activated mise hook-env does not put the pi shim back on the installer PATH" {
  # Under `mise activate`, __MISE_DIFF is set and _pi_user_scope runs
  # `mise hook-env -s bash` to drop a repo-pinned pi. hook-env re-exports PATH
  # with mise's shims dir included, so stripping shims before _pi_user_scope is
  # undone before the installer runs.
  _write_shim
  project_pi="$TMPDIR/project-pi"
  node_dir="$TMPDIR/home/.local/share/mise/installs/node/20.0.0/bin"
  mkdir -p "$project_pi" "$node_dir"
  printf '#!/bin/sh\nexit 0\n' > "$project_pi/pi"
  printf '#!/bin/sh\nexit 0\n' > "$node_dir/node"
  chmod +x "$project_pi/pi" "$node_dir/node"
  cat > "$STUBS/mise" <<EOF
#!/bin/sh
if [ "\$1" = "hook-env" ]; then
  printf 'export PATH="%s:%s:%s:/usr/bin:/bin"\n' "$node_dir" "$TMPDIR/home/.local/share/mise/shims" "$STUBS"
  exit 0
fi
if [ "\$1" = "which" ] && [ "\$2" = "node" ]; then
  echo "$node_dir/node"
  exit 0
fi
exit 1
EOF
  chmod +x "$STUBS/mise"
  printf 'printf "%%s" "$PATH" > "$INSTALLER_PATH"\ntouch "$INSTALLER_RAN"\n' > "$INSTALLER_BODY"
  export INSTALLER_PATH="$TMPDIR/installer-path"

  __MISE_DIFF=x MISE_DATA_DIR="$TMPDIR/home/.local/share/mise" \
    PATH_OVERRIDE="$project_pi:$TMPDIR/home/.local/share/mise/shims:$STUBS:/usr/bin:/bin" run _run_step
  [ "$status" -eq 0 ]
  [ -f "$INSTALLER_RAN" ]
  installer_path="$(cat "$INSTALLER_PATH")"
  [[ ":$installer_path:" == *":$node_dir:"* ]]
  [[ ":$installer_path:" != *":$TMPDIR/home/.local/share/mise/shims:"* ]]
  [[ ":$installer_path:" != *":$project_pi:"* ]]
}

@test "sync leaves a machine with only an unbacked mise shim alone" {
  _write_shim
  mkdir -p "$TMPDIR/home"
  MISE_DATA_DIR="$TMPDIR/home/.local/share/mise" \
    run bash -c '
    HOME="$3"
    . "$2/lib/ui.sh"
    . "$2/ai/pi/steps.sh"
    PATH="$1"
    sync_pi
  ' _ "$TMPDIR/home/.local/share/mise/shims:$STUBS:/usr/bin:/bin" "$REPO_ROOT" "$TMPDIR/home"
  [ "$status" -eq 0 ]
  [[ "$output" == *"pi not found"* ]]
  [ ! -e "$TMPDIR/home/.pi" ]
}

@test "the install step is registered ahead of the config steps" {
  run bash -c '
    . "$1/lib/ui.sh"
    . "$1/ai/pi/steps.sh"
    STEPS=()
    register_pi_steps
    printf "%s\n" "${STEPS[@]}"
  ' _ "$REPO_ROOT"
  [ "$status" -eq 0 ]
  [[ "${lines[0]}" == *"step_install_pi"* ]]
}
