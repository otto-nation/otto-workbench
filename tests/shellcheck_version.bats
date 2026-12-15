#!/usr/bin/env bats
# The ShellCheck the pre-push gate runs and the one CI runs must be the same
# version, or a green gate is not a prediction about CI.
#
# What prompted this: the gate passed a branch whose bats file used `$stderr`
# after `run --separate-stderr`, and CI failed it on SC2154. ubuntu-24.04 ships
# 0.9, which does not know bats assigns that variable; brew had 0.11, which
# does. The finding was real for 0.9 and unreproducible locally, and it cost a
# round trip on an already-merged PR to discover why.
#
# The pin lives in .github/actions/install-shellcheck/action.yml. mise.toml
# (installed by bin/local/dev-deps) mirrors it locally, so this compares the pin
# against whatever is actually on PATH — the mise build locally and the pinned
# build in CI. Either one drifting from
# the pin fails here.
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  ACTION="$REPO_ROOT/.github/actions/install-shellcheck/action.yml"
}

teardown() {
  common_teardown
}

# _pinned — the version the CI action installs, as `v0.11.0`.
_pinned() {
  grep -E '^\s+SHELLCHECK_VERSION:' "$ACTION" | awk '{print $2}'
}

@test "the CI action pins a concrete version" {
  local pinned
  pinned="$(_pinned)"
  [[ -n "$pinned" ]]
  # A tag, not a branch or `latest`: the point of the pin is that the version
  # moves when a person moves it.
  [[ "$pinned" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]
}

@test "the shellcheck the gate lints with is the version CI pins" {
  # Scoped to where the answer means something. This asks whether the binary
  # that lints the tree matches the pin, and only two environments lint: a
  # developer machine running the pre-push hook, and the CI ShellCheck job,
  # which installs the pin before it runs.
  #
  # The bats shards are neither. They never invoke the linter, so the 0.9 the
  # runner image ships is not the version anything will lint with — asserting
  # against it there fails a job over a binary it does not use, which is what
  # the first push of this branch did.
  #
  # Failed rather than skipped where the tool is absent: it is a declared
  # development dependency (bin/local/dev-deps), and a skip would let a
  # machine without it report this suite green.
  #
  # (A comment line starting with the tool's own name parses as a directive,
  # which is SC1072 — hence the rewording.)
  [[ -z "${CI:-}" ]] || skip "CI installs the pin in the lint job; shards do not lint"
  # A declared dependency (bin/local/dev-deps) wherever the gate lints, so its
  # absence is a failure naming the fix, not a skip.
  command -v shellcheck >/dev/null 2>&1 || {
    echo "shellcheck is not installed — run: bin/local/dev-deps"
    return 1
  }

  local pinned installed
  pinned="$(_pinned)"
  installed="v$(shellcheck --version | awk '/^version:/ {print $2}')"

  [[ "$installed" == "$pinned" ]] || {
    echo "shellcheck on PATH is $installed, CI pins $pinned" >&2
    echo "Bump SHELLCHECK_VERSION in $ACTION and fix whatever the new" >&2
    echo "version finds, or re-run bin/local/dev-deps to restore the pin. A gate on one version cannot" >&2
    echo "predict a CI job on another." >&2
    return 1
  }
}

@test "mise.toml declares the version the CI action pins" {
  # The repo's mise.toml is what the pre-push hook and dev-deps resolve a pinned
  # shellcheck from, and the action is the one owner of the version (it also holds
  # the download's digest). Two spellings of one fact: they must not drift.
  local declared
  declared="$(sed -n 's/^shellcheck = "\(.*\)"$/v\1/p' "$REPO_ROOT/mise.toml")"
  [[ -n "$declared" ]]
  [[ "$declared" == "$(_pinned)" ]]
}

@test "the download is checksum-verified against a pinned digest" {
  # Every other binary this repo pulls into CI is verified — install-worktrunk
  # checks a published .sha256, and the release workflow checksums its own
  # artifacts. ShellCheck publishes no digest beside its assets, so this one is
  # recorded in the action; the point of the test is that it cannot quietly go
  # missing, leaving CI to run whatever the download returned.
  local digest
  digest="$(grep -E '^\s+SHELLCHECK_SHA256:' "$ACTION" | awk '{print $2}')"
  [[ "$digest" =~ ^[0-9a-f]{64}$ ]]

  # And it has to actually be checked, not merely declared.
  grep -q 'sha256sum -c' "$ACTION"
  # Before the archive is unpacked: verifying after extraction is theatre.
  local check_at extract_at
  check_at="$(grep -n 'sha256sum -c' "$ACTION" | head -1 | cut -d: -f1)"
  extract_at="$(grep -n 'tar -xJf' "$ACTION" | head -1 | cut -d: -f1)"
  [[ "$check_at" -lt "$extract_at" ]]
}

@test "the CI job installs shellcheck before running it" {
  # The pin is inert if the job never uses the action: the runner's own 0.9
  # stays on PATH and the two diverge again silently.
  local workflow="$REPO_ROOT/.github/workflows/ci.yml"
  # From the job's own key to the next one at the same indent. NR>1 on the end
  # pattern is what stops `shellcheck:` terminating its own range.
  local job
  job="$(awk '/^  shellcheck:/{f=1} f && /^  [a-z_-]+:$/ && ++n>1{exit} f' "$workflow")"

  [[ "$job" == *"uses: ./.github/actions/install-shellcheck"* ]]
  # And the install has to come before the lint step that depends on it.
  local install_at lint_at
  install_at="$(printf '%s\n' "$job" | grep -n "install-shellcheck" | head -1 | cut -d: -f1)"
  lint_at="$(printf '%s\n' "$job" | grep -n "lint_shell_scripts" | head -1 | cut -d: -f1)"
  [[ -n "$install_at" && -n "$lint_at" ]]
  [[ "$install_at" -lt "$lint_at" ]]
}

@test "pre-push hook switches a shadowed shellcheck on PATH to the repo's pinned mise install" {
  local pin fixture old_bin pinned_bin seen_ver
  pin="$(_pinned)"
  pin="${pin#v}"
  fixture="$TMPDIR/hook-fixture"
  old_bin="$TMPDIR/old-bin"
  pinned_bin="$TMPDIR/pinned-bin"
  seen_ver="$TMPDIR/seen-ver"

  git init -q -b main "$fixture"
  ln -s "$REPO_ROOT/lib" "$fixture/lib"
  mkdir -p "$fixture/.github/actions/install-shellcheck" "$fixture/bin/local" "$old_bin" "$pinned_bin"
  cp "$ACTION" "$fixture/.github/actions/install-shellcheck/action.yml"

  printf '#!/bin/sh\nexit 0\n' > "$old_bin/gitleaks"
  chmod +x "$old_bin/gitleaks"
  printf '#!/bin/sh\necho "ShellCheck"\necho "version: 0.10.0"\n' > "$old_bin/shellcheck"
  chmod +x "$old_bin/shellcheck"
  printf '#!/bin/sh\necho "ShellCheck"\necho "version: %s"\n' "$pin" > "$pinned_bin/shellcheck"
  chmod +x "$pinned_bin/shellcheck"
  cat > "$old_bin/mise" <<EOF
#!/usr/bin/env bash
if [[ "\$1" == "which" && "\$2" == "-C" && "\$4" == "shellcheck" ]]; then
  echo "$pinned_bin/shellcheck"
  exit 0
fi
exit 1
EOF
  chmod +x "$old_bin/mise"

  printf '#!/bin/sh\nexit 0\n' > "$fixture/bin/local/generate-herdr-app-themes"
  chmod +x "$fixture/bin/local/generate-herdr-app-themes"
  cat > "$fixture/bin/local/dev-deps" <<EOF
#!/usr/bin/env bash
shellcheck --version | sed -n 's/^version: //p' > "$seen_ver"
exit 1
EOF
  chmod +x "$fixture/bin/local/dev-deps"

  PATH="$old_bin:$PATH" run bash -c 'cd "$1" && exec "$2"' _ "$fixture" "$REPO_ROOT/git/hooks/pre-push-workbench"
  [ "$status" -ne 0 ]
  [ "$(cat "$seen_ver")" = "$pin" ]
}
