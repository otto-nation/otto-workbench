#!/usr/bin/env bash
# Helpers shared by the pi_settings and pi_models suites: the sandboxed agent
# dir, the managed template, a stubbed gh and pi, and the step runner.

# pi_settings_setup — call from setup() after common_setup, which pins TMPDIR.
# The pin stays in each suite's own setup() because validate-tmpdir-isolation
# reads it there.
pi_settings_setup() {
  unset __MISE_DIFF
  AGENT_DIR="$TMPDIR/pi/agent"
  # Read by the suites that load this helper, not by anything in it.
  # shellcheck disable=SC2034
  LIVE="$AGENT_DIR/settings.json"
  TEMPLATE="$TMPDIR/template.json"
  BIN="$TMPDIR/bin"
  mkdir -p "$BIN"
  # The step reads its models from the machine-wide config.yml. Sandboxed so a
  # case never reads the developer's own, and empty until _seed_config writes it.
  export WORKBENCH_CONFIG_DIR="$TMPDIR/config"
  # What step_pi_compaction records writing; read by the suites that load this.
  export COMPACTION_RECORD_FILE="$TMPDIR/state/compaction.written.json"
  # Shadow the host `pi` so this suite never calls `pi --list-models` against
  # the developer's install. Tests that cover the check overwrite $BIN/pi;
  # tests that need it absent delete it and narrow PATH.
  cat > "$BIN/pi" << 'EOF'
#!/usr/bin/env bash
exit 1
EOF
  chmod +x "$BIN/pi"
  PATH="$BIN:$PATH"
  ORG="usemaximum"
  REPO="$ORG/pi-extensions"
  PKG="git:github.com/$REPO"
  _write_template "$(jq -nc --arg p "$PKG" '[$p]')"
}

# _write_template PACKAGES_JSON — the managed template the step reads.
_write_template() {
  cat > "$TEMPLATE" << JSON
{
  "defaultProvider": "google-vertex-claude",
  "defaultModel": "claude-opus-4-6",
  "packages": $1
}
JSON
}

# _seed_config LINE... — writes the sandbox's machine-wide config.yml.
_seed_config() {
  mkdir -p "$WORKBENCH_CONFIG_DIR"
  printf '%s\n' "$@" > "$WORKBENCH_CONFIG_DIR/config.yml"
}

# _write_live JSON — the settings file Pi and the operator already wrote.
_write_live() {
  mkdir -p "$AGENT_DIR"
  printf '%s\n' "$1" > "$LIVE"
}

# _stub_gh BODY — a gh on PATH whose whole behaviour is BODY.
_stub_gh() {
  cat > "$BIN/gh" << SCRIPT
#!/usr/bin/env bash
$1
SCRIPT
  chmod +x "$BIN/gh"
  PATH="$BIN:$PATH"
}

# _run_step [STEP] — runs STEP (default step_pi_settings; pi_models.bats passes
# step_pi_models) from $PI_STEPS against the sandbox with the ui helpers
# stubbed. Runs in its own bash so the step's skip() does not displace bats'.
#
# Each suite sets PI_STEPS in its own setup rather than this helper naming the
# file: bin/local/select-tests maps a suite to its sources by the path literals
# in the .bats file itself, and does not follow a load into a helper.
_run_step() {
  bash -c '
    set -e
    LIB_SRC_DIR="$1/lib"
    # lib/config.sh is what the step asks for its models; it checks only that
    # the config constants are loaded, and reads nothing from this one.
    WORKBENCH_DIR="$1"
    WORKBENCH_CONFIG_HEADER="# test"
    _test_compaction="${COMPACTION_RECORD_FILE:-}"
    . "$1/lib/constants.sh"
    . "$1/lib/setup.sh"
    [[ -n "$_test_compaction" ]] && COMPACTION_RECORD_FILE="$_test_compaction"
    success() { echo "OK $*"; }
    warn()    { echo "WARN $*"; }
    err()     { echo "ERR $*"; }
    skip()    { echo "SKIP $*"; }
    PI_AGENT_DIR="$2"
    PI_SETTINGS_FILE="$2/settings.json"
    PI_SETTINGS_SRC="$3"
    PI_SYNC_SETTINGS_JQ="$1/ai/pi/sync-settings.jq"
    . "$1/lib/config.sh"
    . "$5"
    "$4"
  ' _ "$REPO_ROOT" "$AGENT_DIR" "$TEMPLATE" "${1:-step_pi_settings}" "$PI_STEPS"
}

# _real_bin CMD — the binary CMD actually runs: the first non-shim on PATH, else
# what mise names behind its shim. Linking a mise shim instead would break once
# PATH is narrowed, since a shim with no global version only works by falling
# back to a system binary later on PATH.
_real_bin() {
  local candidate
  while IFS= read -r candidate; do
    [[ "$candidate" == */mise/shims/* ]] || { printf '%s\n' "$candidate"; return 0; }
  done < <(type -ap "$1")
  mise which "$1"
}

# _unbacked_pi_shim — a mise pi shim with no backing version, and PATH
# narrowed so _cmd_runnable cannot fall through to a host binary.
_unbacked_pi_shim() {
  mkdir -p "$TMPDIR/home/.local/share/mise/shims"
  printf '#!/bin/sh\necho SHIM_RAN >> "%s"\nexit 1\n' "$TMPDIR/shim-ran" \
    > "$TMPDIR/home/.local/share/mise/shims/pi"
  chmod +x "$TMPDIR/home/.local/share/mise/shims/pi"
  export HOME="$TMPDIR/home"
  export MISE_DATA_DIR="$TMPDIR/home/.local/share/mise"
  # Drop the suite's stub pi so _cmd_runnable does not treat it as the
  # non-shim fallback a working system binary would be. Narrow PATH so a
  # developer-shell mise cannot `mise which pi` the host binary either.
  rm -f "$BIN/pi"
  ln -sf "$BASH" "$BIN/bash"
  ln -sf "$(_real_bin jq)" "$BIN/jq"
  ln -sf "$(_real_bin python3)" "$BIN/python3"
  PATH="$TMPDIR/home/.local/share/mise/shims:$BIN:/usr/bin:/bin"
}

# _hide_pi — take pi off PATH and leave every other tool where it was.
# Drops only the PATH entries holding a pi, rather than rebuilding PATH from a
# fixed list: a version manager's shim (mise, asdf) is a symlink that resolves
# its tool by searching PATH, so a shim relinked into a narrowed PATH can no
# longer find the binary it stands in for and fails in place of the tool.
_hide_pi() {
  unset __MISE_DIFF
  rm -f "$BIN/pi"
  local dir kept="" entries
  IFS=: read -ra entries <<< "$PATH"
  # Assumes pi never shares a directory with another tool this suite needs
  # (jq, yq, bash): dropping a whole directory for one executable in it would
  # take the others down too. Pi installs through its own installer rather
  # than a version manager (ai/pi/steps.sh step_install_pi), so in practice
  # it lives in a directory of its own.
  for dir in "${entries[@]}"; do
    [[ -x "$dir/pi" ]] || kept+="${kept:+:}$dir"
  done
  PATH="$kept"
  ! command -v pi
}
