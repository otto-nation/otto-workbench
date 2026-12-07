#!/usr/bin/env bats
# Tests for _herdr_app_install_mods — copy herdr-app mods with a per-file manifest.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/mods_install.sh ai/herdr/steps.sh ai/herdr/app/mods/_lib/*.js ai/herdr/app/mods/_ui/*.js ai/herdr/app/mods/prs/* ai/herdr/app/mods/queue/* ai/herdr/app/mods/hosts/* ai/herdr/app/mods/sessions/* ai/herdr/app/mods/plans/* ai/herdr/app/mods/workbench/* ai/herdr/app/mods/workbench-button/* ai/herdr/app/mods/settings/* lib/constants.sh lib/files.sh

setup() {
  load 'test_helper'
  common_setup
  . "$REPO_ROOT/lib/portable.sh"
  export HOME="$TMPDIR/home"
  mkdir -p "$HOME"
  APP="$HOME/.config/herdr-app"
  SRC="$BATS_TEST_TMPDIR/mods-src"
  cp -R "$REPO_ROOT/ai/herdr/app/mods" "$SRC"
  unset HERDR_ENV HERDR_PANE_ID
  narrow_path_to bash
  BIN="$BATS_TEST_TMPDIR/narrow-bin"
  UNTRUSTED="$BATS_TEST_TMPDIR/untrusted-app"
}

teardown() {
  common_teardown
}

_run() {
  bash -c '
    set -e
    export NO_COLOR=1
    WORKBENCH_DIR="$1"
    export WORKBENCH_STABLE_DIR="$1"
    . "$1/lib/ui.sh"
    . "$1/ai/herdr/steps.sh"
    HERDR_APP_MODS_SRC_DIR="$3"
    _herdr_app_install_mods "$2"
  ' _ "$REPO_ROOT" "$APP" "$SRC"
}

_stub_app() {
  printf '#!/usr/bin/env bash\nexit 0\n' > "$BIN/herdr-app"
  chmod +x "$BIN/herdr-app"
}

_run_step() {
  bash -c '
    set -e
    export NO_COLOR=1
    WORKBENCH_DIR="$1"
    export WORKBENCH_STABLE_DIR="$1"
    . "$1/lib/ui.sh"
    . "$1/ai/herdr/steps.sh"
    HERDR_APP_MODS_SRC_DIR="$2"
    HERDR_UNTRUSTED_APP_DIR="$3"
    step_herdr_app_mods
  ' _ "$REPO_ROOT" "$SRC" "$UNTRUSTED"
}

_cksum() {
  cksum "$1" | awk '{print $1}'
}

@test "fresh install copies mod files and _lib and writes manifest" {
  run _run
  [ "$status" -eq 0 ]
  [ -f "$APP/mods/prs/main.js" ]
  [ -f "$APP/mods/prs/mod.json" ]
  [ -f "$APP/mods/prs/_lib/location.js" ]
  [ -f "$APP/mods/prs/.workbench-install" ]
  cmp -s "$SRC/prs/main.js" "$APP/mods/prs/main.js"
  cmp -s "$SRC/prs/mod.json" "$APP/mods/prs/mod.json"
  cmp -s "$SRC/_lib/location.js" "$APP/mods/prs/_lib/location.js"
  # tokens.js imports the generated brand module, so it has to ship beside it.
  cmp -s "$SRC/_lib/brand.generated.js" "$APP/mods/prs/_lib/brand.generated.js"
  grep -qx $'main.js\t'"$(_cksum "$APP/mods/prs/main.js")" "$APP/mods/prs/.workbench-install"
  grep -qx $'mod.json\t'"$(_cksum "$APP/mods/prs/mod.json")" "$APP/mods/prs/.workbench-install"
  grep -qx $'_lib/location.js\t'"$(_cksum "$APP/mods/prs/_lib/location.js")" "$APP/mods/prs/.workbench-install"
  [[ "$output" == *"herdr-app mod prs"* ]]
  [ -f "$APP/mods/queue/main.js" ]
  [ -f "$APP/mods/queue/mod.json" ]
  [ -f "$APP/mods/queue/view.js" ]
  [ -f "$APP/mods/queue/_lib/queue.js" ]
  cmp -s "$SRC/queue/main.js" "$APP/mods/queue/main.js"
  cmp -s "$SRC/queue/mod.json" "$APP/mods/queue/mod.json"
  cmp -s "$SRC/_lib/queue.js" "$APP/mods/queue/_lib/queue.js"
  [ -f "$APP/mods/hosts/main.js" ]
  [ -f "$APP/mods/hosts/view.js" ]
  [ -f "$APP/mods/hosts/_lib/hosts.js" ]
  cmp -s "$SRC/hosts/main.js" "$APP/mods/hosts/main.js"
  [ -f "$APP/mods/sessions/main.js" ]
  [ -f "$APP/mods/sessions/view.js" ]
  [ -f "$APP/mods/sessions/_lib/sessions.js" ]
  [ -f "$APP/mods/sessions/_lib/sessions_open.js" ]
  cmp -s "$SRC/sessions/main.js" "$APP/mods/sessions/main.js"
  [ -f "$APP/mods/plans/main.js" ]
  [ -f "$APP/mods/plans/view.js" ]
  [ -f "$APP/mods/plans/_lib/plans.js" ]
  [ -f "$APP/mods/plans/_lib/plans_open.js" ]
  cmp -s "$SRC/plans/main.js" "$APP/mods/plans/main.js"
  [ -f "$APP/mods/workbench/main.js" ]
  cmp -s "$SRC/workbench/main.js" "$APP/mods/workbench/main.js"
  [ -f "$APP/mods/workbench-button/main.js" ]
  cmp -s "$SRC/workbench-button/main.js" "$APP/mods/workbench-button/main.js"
  [ -f "$APP/mods/settings/main.js" ]
  cmp -s "$SRC/settings/main.js" "$APP/mods/settings/main.js"
}

# herdr docks a mod the first time it sees the folder, reading mod.json for where;
# a folder that exists while its files are still being copied gets the default.
@test "a fresh install never shows the mod folder without its mod.json" {
  local log="$BATS_TEST_TMPDIR/cp-saw-dest"
  printf '%s\n' '#!/usr/bin/env bash' \
    "[[ -e \"$APP/mods/prs\" && ! -e \"$APP/mods/prs/mod.json\" ]] && echo seen >> \"$log\"" \
    'PATH=/usr/bin:/bin exec cp "$@"' > "$BIN/cp"
  chmod +x "$BIN/cp"
  run _run
  [ "$status" -eq 0 ]
  [ -f "$APP/mods/prs/mod.json" ]
  [ ! -s "$log" ]
  run ls -A "$APP"
  [[ "$output" != *".workbench-mod."* ]]
}

@test "a fresh install whose copy fails leaves no mod folder behind" {
  chmod 000 "$SRC/prs/main.js"
  run _run
  chmod 644 "$SRC/prs/main.js"
  [ "$status" -eq 0 ]
  [[ "$output" == *"herdr-app mod prs: could not stage every file"* ]]
  [ ! -e "$APP/mods/prs" ]
  run ls -A "$APP"
  [[ "$output" != *".workbench-mod."* ]]
}

@test "vanished workbench-installed mods are removed; user folders stay" {
  run _run
  [ "$status" -eq 0 ]
  mkdir -p "$APP/mods/prs-button" "$APP/mods/KEEP"
  printf '%s\n' 'main.js\t0' > "$APP/mods/prs-button/.workbench-install"
  printf '%s\n' keep > "$APP/mods/KEEP/file"
  run _run
  [ "$status" -eq 0 ]
  [ ! -e "$APP/mods/prs-button" ]
  [ -f "$APP/mods/KEEP/file" ]
  [[ "$output" == *"herdr-app mod prs-button: removed (no longer in source)"* ]]
}

@test "re-run is a quiet no-op with WORKBENCH_SYNC=true" {
  run _run
  [ "$status" -eq 0 ]
  WORKBENCH_SYNC=true run _run
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "changed source file rewrites that file only" {
  run _run
  [ "$status" -eq 0 ]
  orig_mod=$(cat "$APP/mods/prs/mod.json")
  orig_lib=$(cat "$APP/mods/prs/_lib/location.js")
  printf '%s\n' 'export default class PrsBoard {}' > "$SRC/prs/main.js"
  run _run
  [ "$status" -eq 0 ]
  cmp -s "$SRC/prs/main.js" "$APP/mods/prs/main.js"
  [ "$(cat "$APP/mods/prs/mod.json")" = "$orig_mod" ]
  [ "$(cat "$APP/mods/prs/_lib/location.js")" = "$orig_lib" ]
}

@test "target jsconfig.json and gpui-kit.d.ts then re-run is a quiet no-op" {
  run _run
  [ "$status" -eq 0 ]
  printf '%s\n' '{"compilerOptions":{}}' > "$APP/mods/prs/jsconfig.json"
  printf '%s\n' 'declare const kit: unknown;' > "$APP/mods/prs/gpui-kit.d.ts"
  WORKBENCH_SYNC=true run _run
  [ "$status" -eq 0 ]
  [ -z "$output" ]
  [ -f "$APP/mods/prs/jsconfig.json" ]
  [ -f "$APP/mods/prs/gpui-kit.d.ts" ]
}

@test "hand-edited file is warned and kept" {
  run _run
  [ "$status" -eq 0 ]
  printf '%s\n' 'edited' > "$APP/mods/prs/main.js"
  run _run
  [ "$status" -eq 0 ]
  [ "$(cat "$APP/mods/prs/main.js")" = "edited" ]
  [[ "$output" == *"left as is"* ]]
  grep -qx $'main.js\t'"$(_cksum "$SRC/prs/main.js")" "$APP/mods/prs/.workbench-install"
}

@test "_lib dir is not installed as a mod of its own" {
  run _run
  [ "$status" -eq 0 ]
  [ ! -e "$APP/mods/_lib" ]
}

@test "every shared _* dir is copied into each mod and none is installed as a mod" {
  mkdir -p "$SRC/_extra"
  printf 'export const x = 1;\n' > "$SRC/_extra/x.js"
  run _run
  [ "$status" -eq 0 ]
  cmp -s "$SRC/_ui/ui.js" "$APP/mods/prs/_ui/ui.js"
  cmp -s "$SRC/_extra/x.js" "$APP/mods/prs/_extra/x.js"
  grep -q $'^_ui/ui.js\t' "$APP/mods/prs/.workbench-install"
  [ ! -e "$APP/mods/_ui" ]
  [ ! -e "$APP/mods/_extra" ]
}

@test "source file deleted upstream is removed from the target" {
  run _run
  [ "$status" -eq 0 ]
  rm -f "$SRC/prs/mod.json"
  run _run
  [ "$status" -eq 0 ]
  [ ! -e "$APP/mods/prs/mod.json" ]
  [ -f "$APP/mods/prs/main.js" ]
  run grep $'^mod.json\t' "$APP/mods/prs/.workbench-install"
  [ "$status" -ne 0 ]
}

@test "manifest-less identical target is adopted without rewrite" {
  mkdir -p "$APP/mods"
  cp -R "$SRC/prs" "$APP/mods/prs"
  cp -R "$SRC/_lib" "$APP/mods/prs/_lib"
  cp -R "$SRC/_ui" "$APP/mods/prs/_ui"
  before_main=$(_cksum "$APP/mods/prs/main.js")
  run _run
  [ "$status" -eq 0 ]
  [ -f "$APP/mods/prs/.workbench-install" ]
  [ "$(_cksum "$APP/mods/prs/main.js")" = "$before_main" ]
  grep -qx $'main.js\t'"$before_main" "$APP/mods/prs/.workbench-install"
  [[ "$output" == *"herdr-app mod prs"* ]]
  [[ "$output" != *"left as is"* ]]
}

@test "manifest-less different target is left alone with a warning" {
  mkdir -p "$APP/mods/prs"
  printf '%s\n' 'mine' > "$APP/mods/prs/main.js"
  run _run
  [ "$status" -eq 0 ]
  [ "$(cat "$APP/mods/prs/main.js")" = "mine" ]
  [ ! -e "$APP/mods/prs/.workbench-install" ]
  [[ "$output" == *"left as is"* ]]
}

@test "symlinked target is left alone with a warning" {
  mkdir -p "$BATS_TEST_TMPDIR/elsewhere" "$APP/mods"
  ln -s "$BATS_TEST_TMPDIR/elsewhere" "$APP/mods/prs"
  run _run
  [ "$status" -eq 0 ]
  [ -L "$APP/mods/prs" ]
  [ "$(readlink "$APP/mods/prs")" = "$BATS_TEST_TMPDIR/elsewhere" ]
  [[ "$output" == *"symlink"* ]]
  [[ "$output" == *"left as is"* ]]
}

@test "installer never copies gpui-kit.d.ts or jsconfig.json from source" {
  printf '%s\n' 'declare const kit: unknown;' > "$SRC/prs/gpui-kit.d.ts"
  printf '%s\n' '{"compilerOptions":{}}' > "$SRC/prs/jsconfig.json"
  run _run
  [ "$status" -eq 0 ]
  [ ! -e "$APP/mods/prs/gpui-kit.d.ts" ]
  [ ! -e "$APP/mods/prs/jsconfig.json" ]
  run grep 'gpui-kit.d.ts' "$APP/mods/prs/.workbench-install"
  [ "$status" -ne 0 ]
  run grep 'jsconfig.json' "$APP/mods/prs/.workbench-install"
  [ "$status" -ne 0 ]
}

@test "step is a no-op when herdr-app is absent" {
  run _run_step
  [ "$status" -eq 0 ]
  [ -z "$output" ]
  [ ! -e "$APP" ]
}

@test "step installs the same mods into an existing untrusted app dir" {
  _stub_app
  mkdir -p "$UNTRUSTED/mods"
  printf '%s\n' keep > "$UNTRUSTED/mods/KEEP"
  run _run_step
  [ "$status" -eq 0 ]
  [ "$(cat "$UNTRUSTED/mods/KEEP")" = keep ]
  [ -f "$UNTRUSTED/mods/prs/.workbench-install" ]
  cmp "$APP/mods/prs/main.js" "$UNTRUSTED/mods/prs/main.js"
}

@test "step does not create the untrusted app dir" {
  _stub_app
  run _run_step
  [ "$status" -eq 0 ]
  [ ! -e "$UNTRUSTED" ]
}

@test "WORKBENCH_SYNC=true re-run of the step prints nothing" {
  _stub_app
  run _run_step
  [ "$status" -eq 0 ]
  WORKBENCH_SYNC=true run _run_step
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}
