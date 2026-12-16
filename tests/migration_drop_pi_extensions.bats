#!/usr/bin/env bats
# Tests for ai/pi/migrations/20261216-drop-pi-extensions.sh — removes the
# retired pi-extensions package entry and its local git clone.
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  MIGRATION="$REPO_ROOT/ai/pi/migrations/20261216-drop-pi-extensions.sh"
  AGENT_DIR="$TMPDIR/pi/agent"
  LIVE="$AGENT_DIR/settings.json"
  CLONE="$AGENT_DIR/git/github.com/usemaximum/pi-extensions"
  mkdir -p "$AGENT_DIR"
}

teardown() {
  common_teardown
}

_run_migration() {
  run bash -c '
    success() { echo "OK $*"; }
    warn()    { echo "WARN $*"; }
    WORKBENCH_DIR="$2"
    LIB_SRC_DIR="$2/lib"
    LEGACY_WORKBENCH_ROOT="$3/.unused-legacy"
    PI_AGENT_DIR="$3/pi/agent"
    PI_SETTINGS_FILE="$3/pi/agent/settings.json"
    . "$WORKBENCH_DIR/lib/migrations.sh"
    . "$1"
    migration_20261216_drop_pi_extensions
  ' _ "$MIGRATION" "$REPO_ROOT" "$TMPDIR"
}

@test "removes object pi-extensions entry while keeping other settings" {
  cat > "$LIVE" <<'JSON'
{
  "defaultProvider": "google-vertex-claude",
  "extensions": ["/opt/local/.pi/extensions"],
  "packages": [
    { "source": "git:github.com/usemaximum/pi-extensions", "extensions": ["!extensions/linear/**"] },
    { "source": "git:github.com/obra/superpowers@v6.3.0", "extensions": [] },
    "npm:something-the-operator-added"
  ]
}
JSON

  _run_migration
  [ "$status" -eq 0 ]
  run jq -c '.packages' "$LIVE"
  [ "$output" = '[{"source":"git:github.com/obra/superpowers@v6.3.0","extensions":[]},"npm:something-the-operator-added"]' ]
  run jq -c '.extensions' "$LIVE"
  [ "$output" = '["/opt/local/.pi/extensions"]' ]
  run jq -r '.defaultProvider' "$LIVE"
  [ "$output" = google-vertex-claude ]
}

@test "removes plain and pinned pi-extensions entries" {
  cat > "$LIVE" <<'JSON'
{
  "packages": [
    "git:github.com/usemaximum/pi-extensions",
    "git:github.com/usemaximum/pi-extensions@v1.2.3",
    "git:github.com/obra/superpowers@v6.3.0"
  ]
}
JSON

  _run_migration
  [ "$status" -eq 0 ]
  run jq -c '.packages' "$LIVE"
  [ "$output" = '["git:github.com/obra/superpowers@v6.3.0"]' ]
}

@test "removes the orphaned clone directory and empty org parent" {
  mkdir -p "$CLONE/extensions"
  touch "$CLONE/extensions/index.ts"
  echo '{"packages":["git:github.com/usemaximum/pi-extensions"]}' > "$LIVE"

  _run_migration
  [ "$status" -eq 0 ]
  [ ! -e "$CLONE" ]
  [ ! -e "$(dirname "$CLONE")" ]
}

@test "keeps sibling clones in the same org directory" {
  local sibling="$AGENT_DIR/git/github.com/usemaximum/other-pkg"
  mkdir -p "$CLONE" "$sibling"

  _run_migration
  [ "$status" -eq 0 ]
  [ ! -e "$CLONE" ]
  [ -d "$sibling" ]
}

@test "is idempotent and returns MIGRATION_NOOP on a second run" {
  mkdir -p "$CLONE"
  echo '{"packages":["git:github.com/usemaximum/pi-extensions"]}' > "$LIVE"

  _run_migration
  [ "$status" -eq 0 ]

  _run_migration
  [ "$status" -eq 3 ]
}

@test "is a no-op when pi-extensions is absent from settings and disk" {
  echo '{"packages":[{"source":"git:github.com/obra/superpowers@v6.3.0","extensions":[]}]}' > "$LIVE"
  before=$(cat "$LIVE")

  _run_migration
  [ "$status" -eq 3 ]
  [ "$(cat "$LIVE")" = "$before" ]
}

@test "is a no-op when neither settings file nor clone exists" {
  _run_migration
  [ "$status" -eq 3 ]
  [ ! -e "$LIVE" ]
}

@test "fails and retries on invalid JSON settings" {
  echo '{not json' > "$LIVE"

  _run_migration
  [ "$status" -eq 1 ]
  [[ "$output" == *WARN* ]]
  [ "$(cat "$LIVE")" = '{not json' ]
}

@test "preserves malformed sibling package entries while removing pi-extensions" {
  cat > "$LIVE" <<'JSON'
{"packages":[{"extensions":[]},"git:github.com/usemaximum/pi-extensions",42]}
JSON

  _run_migration
  [ "$status" -eq 0 ]
  run jq -c '.packages' "$LIVE"
  [ "$output" = '[{"extensions":[]},42]' ]
}

@test "the shipped template does not re-add pi-extensions" {
  run jq -e '
    (.packages // [])
    | any((if type == "object" then .source else . end | sub("@[^@/:]+$"; "")) == "git:github.com/usemaximum/pi-extensions")
  ' "$REPO_ROOT/ai/pi/settings.json"
  [ "$status" -ne 0 ]
}
