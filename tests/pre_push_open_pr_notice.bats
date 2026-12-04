#!/usr/bin/env bats
# Tests for the pre-push notice that a branch already has an open PR.
#
# The function is sourced out of the workbench hook and run against a stub `gh`,
# rather than by pushing to a real remote: what is under test is how it reads
# `gh pr view`'s answer, and a real forge would make that answer the one thing
# the test cannot vary.
#
# The notice must never refuse a push. Pushing to a branch under review is
# routine — review findings, CI fixes — and a gate here would be answered with
# --no-verify instead of thought.
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup

  HOOK="$REPO_ROOT/git/hooks/pre-push-workbench"
  RUN_BOUNDED_SH="$REPO_ROOT/lib/run_bounded.sh"
  # shellcheck source=../lib/run_bounded.sh
  . "$RUN_BOUNDED_SH"

  # The function reads REPO_ROOT to find the branch, so it points at the
  # fixture repo for the duration — not at this checkout.
  FIXTURE="$TMPDIR/repo"
  mkdir -p "$FIXTURE"
  git -C "$FIXTURE" init -q -b feat/thing .
  git -C "$FIXTURE" config user.email test@example.com
  git -C "$FIXTURE" config user.name Test
  git -C "$FIXTURE" commit -q --allow-empty -m "x"
  export REPO_ROOT="$FIXTURE"
  export GIT_REMOTE=origin

  STUB_BIN="$TMPDIR/stub"
  mkdir -p "$STUB_BIN"
  PATH="$STUB_BIN:$PATH"

  warn() { printf 'WARN: %s\n' "$*"; }
  export -f warn
  eval "$(sed -n '/^_run_briefly()/,/^}/p' "$HOOK")"
  eval "$(sed -n '/^_warn_if_pr_is_open()/,/^}/p' "$HOOK")"
}

teardown() {
  common_teardown
}

# stub_gh ISDRAFT — a `gh` answering `pr list --jq` with one TSV line.
#
# The real query passes --state open, so the server returns nothing for a merged
# or closed PR. stub_gh_empty is that case; there is no state field to fake.
stub_gh() {
  cat > "$STUB_BIN/gh" <<EOF
#!/usr/bin/env bash
printf '%s\t%s\n' "$1" "https://example.test/pull/1"
EOF
  chmod +x "$STUB_BIN/gh"
}

# stub_gh_empty — a `gh` finding no open PR for the branch, which is what
# --state open returns once one is merged or closed.
stub_gh_empty() {
  printf '#!/usr/bin/env bash\nprintf \x27\\n\x27\n' > "$STUB_BIN/gh"
  chmod +x "$STUB_BIN/gh"
}

@test "an open PR marked ready says so" {
  stub_gh false
  run _warn_if_pr_is_open
  [ "$status" -eq 0 ]
  [[ "$output" == *"open PR"* ]]
  [[ "$output" == *"ready for review"* ]]
  [[ "$output" != *"say on the PR"* ]]
  [[ "$output" == *"records the push on the PR timeline"* ]]
  [[ "$output" != *"the rewrite"* ]]
}

@test "an open draft is reported without the ready line" {
  stub_gh true
  run _warn_if_pr_is_open
  [ "$status" -eq 0 ]
  [[ "$output" == *"open PR"* ]]
  [[ "$output" != *"ready for review"* ]]
}

@test "a merged PR is silent" {
  stub_gh_empty
  run _warn_if_pr_is_open
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "a closed PR is silent" {
  stub_gh_empty
  run _warn_if_pr_is_open
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "a branch with no PR is silent" {
  printf '#!/usr/bin/env bash\nexit 1\n' > "$STUB_BIN/gh"
  chmod +x "$STUB_BIN/gh"
  run _warn_if_pr_is_open
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "no gh installed leaves the push alone" {
  # A machine without the CLI must push exactly as it did before.
  # This inner shell does not inherit setup's sourced functions, and CI's gh
  # lives on /usr/bin — so command -v succeeds and _run_briefly runs. Source
  # the same lib setup does, or run_bounded is missing only on that path.
  run env PATH="/usr/bin:/bin" bash -c "
    warn() { printf 'WARN: %s\n' \"\$*\"; }
    REPO_ROOT='$REPO_ROOT'; GIT_REMOTE=origin
    . '$RUN_BOUNDED_SH'
    $(sed -n '/^_run_briefly()/,/^}/p' "$HOOK")
    $(sed -n '/^_warn_if_pr_is_open()/,/^}/p' "$HOOK")
    _warn_if_pr_is_open"
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "a detached HEAD is silent" {
  # No branch to ask about, and `gh pr view ''` would answer for whatever the
  # default branch is.
  git -C "$REPO_ROOT" checkout -q --detach
  stub_gh false
  run _warn_if_pr_is_open
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "a slow gh still lets the push finish" {
  # The notice is best-effort, so a forge that answers slowly must not be the
  # reason a push stalls. Asserted on elapsed time rather than an exit code:
  # what matters is that the function returned, not how.
  cat > "$STUB_BIN/gh" <<'EOF'
#!/usr/bin/env bash
sleep 2
printf 'OPEN\tfalse\thttps://example.test/pull/1\n'
EOF
  chmod +x "$STUB_BIN/gh"

  local before after
  before=$SECONDS
  run _warn_if_pr_is_open
  after=$SECONDS
  [ "$status" -eq 0 ]
  # It waits for the answer it asked for, and no longer.
  [ "$((after - before))" -lt 10 ]
}

@test "a hung gh is abandoned rather than waited on" {
  # The case the deadline exists for: not a slow answer, but no answer. A dead
  # TLS handshake is not an error gh returns from — it is one it sits on.
  cat > "$STUB_BIN/gh" <<'EOF'
#!/usr/bin/env bash
sleep 300
EOF
  chmod +x "$STUB_BIN/gh"

  local before after
  before=$SECONDS
  run _warn_if_pr_is_open
  after=$SECONDS
  [ "$status" -eq 0 ]
  [ -z "$output" ]
  # Bounded at 5s by _run_briefly; the slack is for a loaded machine.
  [ "$((after - before))" -lt 20 ]
}

@test "the deadline kills the whole process tree it gave up on" {
  # Signalling the child alone reaps it and leaves its own children running,
  # reparented to init — the push returns but the work behind it does not stop.
  # So the assertion is on the grandchild, not on the helper's exit status:
  # the earlier version of this test passed against code that leaked one.
  cat > "$STUB_BIN/gh" <<EOF
#!/usr/bin/env bash
sleep 300 &
echo \$! > "$TMPDIR/grandchild.pid"
wait
EOF
  chmod +x "$STUB_BIN/gh"

  # Long enough for the stub to start and fork before the deadline fires. On a
  # loaded machine — the full suite under the pre-push gate — two seconds was
  # not: the stub was killed before writing the pid file, and the test failed
  # on a missing file rather than on a leaked grandchild.
  run _run_briefly 5 gh pr list
  [ "$status" -ne 0 ]
  [ -z "$output" ]

  local grandchild
  grandchild="$(cat "$TMPDIR/grandchild.pid")"
  [ -n "$grandchild" ]
  # Polled rather than slept: the deadline has already fired by the time
  # _run_briefly returns, so the grandchild is normally gone within
  # milliseconds and a flat second is a second the suite spends either way.
  # The loop still allows a full second before it gives up, so a slow machine
  # is no more likely to fail here than it was.
  local waited=0
  while kill -0 "$grandchild" 2> /dev/null && [[ $waited -lt 20 ]]; do
    sleep 0.05
    waited=$(( waited + 1 ))
  done
  if kill -0 "$grandchild" 2> /dev/null; then
    kill -9 "$grandchild" 2> /dev/null
    printf 'grandchild %s survived the deadline\n' "$grandchild" >&2
    return 1
  fi
}
