#!/usr/bin/env bats
# Tests for bin/local/dev-deps: the one declaration of what developing
# otto-workbench needs, installed without root where possible and checked —
# never sudo'd — where not.
#
# The script is sourced and its helpers stubbed afterwards: it loads lib/ui.sh,
# which would replace any stub defined before it. install_package is
# stubbed to record its arguments, so no case installs anything.
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  STUBS="$TMPDIR/stubs"
  mkdir -p "$STUBS"
  export MISE_LOG="$TMPDIR/mise-args"
  cat > "$STUBS/mise" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$MISE_LOG"
EOF
  chmod +x "$STUBS/mise"
}

teardown() {
  common_teardown
}

# _run FN [PATH] [SOURCE_PREFIX] — runs FN from dev-deps with the ui helpers and
# the installer stubbed, on PATH (default: the base system only, so no brew and
# no mise). SOURCE_PREFIX is put in front of PATH while dev-deps is sourced, so a
# stub `uname` there pins the platform its source-time tables are built for.
_run() {
  bash -c '
    PATH="$4${4:+:}$PATH" . "$1/bin/local/dev-deps"
    success() { echo "OK $*"; }
    warn()    { echo "WARN $*"; }
    info()    { echo "INFO $*"; }
    err()     { echo "ERR $*"; }
    install_package() { echo "HELPER $*"; return 0; }
    _cmd_runnable() { command -v "$1" >/dev/null 2>&1; }
    ready="$5"
    _brand_tokens_ready() { return "$ready"; }
    _fetch_brand_tokens() { echo "HELPER brand-tokens"; return 0; }
    PATH="$3"
    "$2"
  ' _ "$REPO_ROOT" "$1" "${2:-/usr/bin:/bin}" "${3:-}" "${DEV_DEPS_BRAND_READY:-0}"
}

# _sc_pin — the CI action's shellcheck pin, read the way the script reads it.
_sc_pin() {
  sed -n 's/^[[:space:]]*SHELLCHECK_VERSION:[[:space:]]*v//p' \
    "$REPO_ROOT/.github/actions/install-shellcheck/action.yml"
}

# _sc_lab VERSION [WITH_MISE] — a PATH with a shellcheck reporting VERSION, and
# mise unless WITH_MISE is "no". Never brew.
_sc_lab() {
  local dir="$TMPDIR/sc-lab-$1-${2:-yes}"
  mkdir -p "$dir"
  [[ "${2:-yes}" == no ]] || ln -sf "$STUBS/mise" "$dir/mise"
  printf '#!/bin/sh\necho "ShellCheck"\necho "version: %s"\n' "$1" > "$dir/shellcheck"
  chmod +x "$dir/shellcheck"
  echo "$dir:/usr/bin:/bin"
}

@test "loads its libraries under an exported GIT_DIR, as the pre-push hook runs it" {
  # Any GIT_DIR makes git skip discovery, so a root found with `git rev-parse
  # --show-toplevel` answers the cwd instead. A scratch repo stands in for the
  # hook's, so nothing here can touch the real one.
  git init -q "$TMPDIR/hook-repo"
  run env GIT_DIR="$TMPDIR/hook-repo/.git" bash -c '
    cd "$2" && . "$1/bin/local/dev-deps" && declare -F dev_deps_install
  ' _ "$REPO_ROOT" "$TMPDIR"
  [ "$status" -eq 0 ]
  [[ "$output" == *"dev_deps_install"* ]]
  # The load failure is not fatal to the caller, so the error text is the only
  # thing that tells a broken load from a working one.
  [[ "$output" != *"No such file"* ]]
}

@test "install covers every declared installable dependency, shellcheck and pytest" {
  run _run dev_deps_install
  [ "$status" -eq 0 ]
  local cmd
  for cmd in bats-core jq yq node; do
    [[ "$output" == *"HELPER $cmd"* ]]
  done
  [[ "$output" == *"HELPER shellcheck --version $(_sc_pin)"* ]]
  [[ "$output" == *"HELPER pytest"* ]]
}


@test "a shellcheck at another version is moved to the CI pin through the repo's mise.toml" {
  [ -n "$(_sc_pin)" ]
  run _run _install_pinned_shellcheck "$(_sc_lab 0.0.1)"
  [ "$status" -eq 0 ]
  # Installs from the repo's declaration; the global mise config is never written.
  [ "$(cat "$MISE_LOG")" = "-C $REPO_ROOT install shellcheck" ]
}

@test "a Homebrew machine with mise is moved to the pin through mise too" {
  local lab
  lab="$(_sc_lab 0.0.1)"
  printf '#!/bin/sh\nexit 0\n' > "$TMPDIR/sc-lab-0.0.1-yes/brew"
  chmod +x "$TMPDIR/sc-lab-0.0.1-yes/brew"
  run _run _install_pinned_shellcheck "$lab"
  [ "$status" -eq 0 ]
  [ "$(cat "$MISE_LOG")" = "-C $REPO_ROOT install shellcheck" ]
  [[ "$output" != *"HELPER"* ]]
}

@test "with mise and no shellcheck on PATH, only mise installs the repo pin" {
  local dir="$TMPDIR/sc-lab-none"
  mkdir -p "$dir"
  ln -sf "$STUBS/mise" "$dir/mise"
  run _run _install_pinned_shellcheck "$dir:/usr/bin:/bin"
  [ "$status" -eq 0 ]
  [[ "$output" != *"HELPER"* ]]
  [ "$(cat "$MISE_LOG")" = "-C $REPO_ROOT install shellcheck" ]
}

@test "a distro shellcheck with no mise is left to the helper rather than run through mise" {
  run _run _install_pinned_shellcheck "$(_sc_lab 0.0.1 no)"
  [[ "$output" != *"mise: command not found"* ]]
  [[ "$output" == *"HELPER shellcheck --version $(_sc_pin)"* ]]
}

@test "a shellcheck already at the CI pin is left alone" {
  run _run _install_pinned_shellcheck "$(_sc_lab "$(_sc_pin)")"
  [ "$status" -eq 0 ]
  [ ! -e "$MISE_LOG" ]
}

@test "check names each missing dependency with its fix and fails" {
  # A PATH with none of the dependencies: only a locale stub, reporting none.
  printf '#!/bin/sh\necho C\necho POSIX\n' > "$STUBS/locale"
  chmod +x "$STUBS/locale"
  for tool in sed tr cat find sort; do ln -sf "$(command -v "$tool")" "$STUBS/$tool"; done
  # Linux, whatever the host: the root hints are chosen when dev-deps is sourced
  # and the locale check asks again when it runs, so both see this uname.
  printf '#!/bin/sh\necho Linux\n' > "$STUBS/uname"
  chmod +x "$STUBS/uname"
  run _run dev_deps_check "$STUBS" "$STUBS"
  [ "$status" -eq 1 ]
  [[ "$output" == *"bats-core — run: bin/local/dev-deps"* ]]
  [[ "$output" == *"GNU parallel (parallel bats runs) — run: sudo apt install parallel"* ]]
  [[ "$output" == *"locale en_US.UTF-8 — run: sudo apt install locales && sudo locale-gen en_US.UTF-8"* ]]
}

@test "check looks a dependency up by the manifest's command, not its package name" {
  # bats-core's manifest entry declares `cmd: bats`; a bats on PATH satisfies it.
  printf '#!/bin/sh\nexit 0\n' > "$STUBS/bats"
  chmod +x "$STUBS/bats"
  printf '#!/bin/sh\necho C\n' > "$STUBS/locale"
  chmod +x "$STUBS/locale"
  for tool in sed tr uname cat find sort; do ln -sf "$(command -v "$tool")" "$STUBS/$tool"; done
  run _run dev_deps_check "$STUBS"
  [ "$status" -eq 1 ]
  [[ "$output" == *"jq — run: bin/local/dev-deps"* ]]
  [[ "$output" != *"bats-core"* ]]
}

@test "check reports a dependency that is in no package manifest" {
  export PACKAGES_DIR="$TMPDIR/no-manifests"
  mkdir -p "$PACKAGES_DIR"
  run _run dev_deps_check
  [ "$status" -eq 1 ]
  [[ "$output" == *"bats-core — in no package manifest under $PACKAGES_DIR"* ]]
}

@test "on Darwin the root deps hint brew install, not sudo apt install" {
  mkdir -p "$STUBS/darwin-uname"
  printf '#!/bin/sh\necho Darwin\n' > "$STUBS/darwin-uname/uname"
  chmod +x "$STUBS/darwin-uname/uname"
  run bash -c 'PATH="$1:$PATH"; . "$2/bin/local/dev-deps"; printf "%s\n" "${DEV_DEPS_ROOT[@]}"' \
    _ "$STUBS/darwin-uname" "$REPO_ROOT"
  [ "$status" -eq 0 ]
  [[ "$output" == *"zsh|zsh|brew install zsh"* ]]
  [[ "$output" == *"GNU parallel (parallel bats runs)|brew install parallel"* ]]
  [[ "$output" != *"sudo apt install"* ]]
}

@test "the glibc utf8 spelling of the locale counts as present" {
  printf '#!/bin/sh\necho C.utf8\necho en_US.utf8\n' > "$STUBS/locale"
  chmod +x "$STUBS/locale"
  run bash -c '. "$1/bin/local/dev-deps"; PATH="$2:/usr/bin:/bin"; _has_locale en_US.UTF-8' _ "$REPO_ROOT" "$STUBS"
  [ "$status" -eq 0 ]
}

@test "a locale list without it reads as missing" {
  printf '#!/bin/sh\necho C\necho C.utf8\necho POSIX\n' > "$STUBS/locale"
  chmod +x "$STUBS/locale"
  run bash -c '. "$1/bin/local/dev-deps"; PATH="$2:/usr/bin:/bin"; _has_locale en_US.UTF-8' _ "$REPO_ROOT" "$STUBS"
  [ "$status" -eq 1 ]
}

@test "the locale hint installs the locales package when locale-gen is missing" {
  run bash -c '. "$1"; PATH="$2"; _locale_hint' _ "$REPO_ROOT/bin/local/dev-deps" "$STUBS"
  [ "$status" -eq 0 ]
  [ "$output" = "sudo apt install locales && sudo locale-gen en_US.UTF-8" ]
}

@test "the locale hint is locale-gen alone when it is present" {
  printf '#!/bin/sh\nexit 0\n' > "$STUBS/locale-gen"
  chmod +x "$STUBS/locale-gen"
  run bash -c '. "$1"; PATH="$2"; _locale_hint' _ "$REPO_ROOT/bin/local/dev-deps" "$STUBS"
  [ "$status" -eq 0 ]
  [ "$output" = "sudo locale-gen en_US.UTF-8" ]
}

@test "check reports brand tokens when the ready helper fails" {
  DEV_DEPS_BRAND_READY=1
  run _run dev_deps_check
  [ "$status" -eq 1 ]
  [[ "$output" == *"otto brand tokens (herdr-app theme) — run: bin/local/dev-deps (or: npm --prefix site ci)"* ]]
}

@test "check does not report brand tokens when the ready helper succeeds" {
  run _run dev_deps_check
  [[ "$output" != *"otto brand tokens"* ]]
}

@test "install fetches brand tokens" {
  run _run dev_deps_install
  [ "$status" -eq 0 ]
  [[ "$output" == *"HELPER brand-tokens"* ]]
}

@test "check reports a shellcheck version mismatch on PATH with dev-deps hint on mise" {
  local lab="$TMPDIR/sc-mise-mismatch"
  mkdir -p "$lab"
  printf '#!/bin/sh\necho "ShellCheck"\necho "version: 0.10.0"\n' > "$lab/shellcheck"
  chmod +x "$lab/shellcheck"
  printf '#!/bin/sh\nexit 1\n' > "$lab/mise"
  chmod +x "$lab/mise"
  run _run dev_deps_check "$lab:/usr/bin:/bin"
  [ "$status" -eq 1 ]
  [[ "$output" == *"shellcheck 0.10.0 on PATH, CI pins $(_sc_pin) — run: bin/local/dev-deps"* ]]
}

@test "check reports a non-looping shellcheck mismatch hint when mise is absent" {
  run _run dev_deps_check "$(_sc_lab 0.10.0 no)"
  [ "$status" -eq 1 ]
  [[ "$output" == *"shellcheck 0.10.0 on PATH, CI pins $(_sc_pin) — install shellcheck $(_sc_pin)"* ]]
  [[ "$output" != *"shellcheck 0.10.0"*"run: bin/local/dev-deps"* ]]
}

@test "check points a Homebrew machine with mise at dev-deps, which can move it to the pin" {
  local lab="$TMPDIR/sc-brew-mise"
  mkdir -p "$lab"
  printf '#!/bin/sh\necho "ShellCheck"\necho "version: 0.12.0"\n' > "$lab/shellcheck"
  printf '#!/bin/sh\nexit 1\n' > "$lab/mise"
  printf '#!/bin/sh\nexit 0\n' > "$lab/brew"
  chmod +x "$lab/shellcheck" "$lab/mise" "$lab/brew"
  run _run dev_deps_check "$lab:/usr/bin:/bin"
  [ "$status" -eq 1 ]
  [[ "$output" == *"shellcheck 0.12.0 on PATH, CI pins $(_sc_pin) — run: bin/local/dev-deps"* ]]
}

@test "check notes when a mismatched shellcheck on PATH shadows a mise-installed pin" {
  local pinned_dir="$TMPDIR/mise-pinned"
  mkdir -p "$pinned_dir"
  printf '#!/bin/sh\necho "ShellCheck"\necho "version: %s"\n' "$(_sc_pin)" > "$pinned_dir/shellcheck"
  chmod +x "$pinned_dir/shellcheck"

  local lab="$TMPDIR/sc-shadow"
  mkdir -p "$lab"
  printf '#!/bin/sh\necho "ShellCheck"\necho "version: 0.10.0"\n' > "$lab/shellcheck"
  chmod +x "$lab/shellcheck"
  cat > "$lab/mise" <<EOF
#!/usr/bin/env bash
if [[ "\$1" == "which" && "\$2" == "-C" && "\$4" == "shellcheck" ]]; then
  echo "$pinned_dir/shellcheck"
  exit 0
fi
exit 1
EOF
  chmod +x "$lab/mise"

  run _run dev_deps_check "$lab:/usr/bin:/bin"
  [[ "$output" == *"WARN shellcheck 0.10.0 on PATH shadows CI pin $(_sc_pin) (installed at $pinned_dir/shellcheck)"* ]]
  [[ "$output" != *"ERR"*"shellcheck"* ]]
}

_sc_shadow_lab() {
  local pinned_dir="$TMPDIR/mise-pinned-$1" lab="$TMPDIR/sc-lab-shadow-$1"
  mkdir -p "$pinned_dir" "$lab"
  printf '#!/bin/sh\necho "ShellCheck"\necho "version: %s"\n' "$(_sc_pin)" > "$pinned_dir/shellcheck"
  chmod +x "$pinned_dir/shellcheck"
  if [[ "$1" == shadow ]]; then
    printf '#!/bin/sh\necho "ShellCheck"\necho "version: 0.10.0"\n' > "$lab/shellcheck"
    chmod +x "$lab/shellcheck"
  fi
  cat > "$lab/mise" <<EOF
#!/usr/bin/env bash
if [[ "\$1" == "which" && "\$2" == "-C" && "\$4" == "shellcheck" ]]; then
  echo "$pinned_dir/shellcheck"
fi
exit 0
EOF
  chmod +x "$lab/mise"
  echo "$lab:/usr/bin:/bin"
}

@test "dev_deps_install followed by dev_deps_check succeeds when Homebrew shellcheck shadows the mise pin" {
  local p
  p="$(_sc_shadow_lab shadow)"
  run _run dev_deps_install "$p"
  run _run dev_deps_check "$p"
  [[ "$output" != *"shellcheck — run"* ]]
  [[ "$output" != *"ERR"*"shellcheck"* ]]
  [[ "$output" == *"WARN shellcheck 0.10.0"*"shadows"* ]]
}

@test "check accepts a mise-resolved repo pin when no shellcheck is on PATH" {
  run _run dev_deps_check "$(_sc_shadow_lab none)"
  [[ "$output" != *"shellcheck — run"* ]]
}

@test "check does not report a shellcheck version mismatch when PATH matches the CI pin" {
  run _run dev_deps_check "$(_sc_lab "$(_sc_pin)" no)"
  [[ "$output" != *"shellcheck"*"CI pins"* ]]
  [[ "$output" != *"shellcheck"*"shadows"* ]]
}
