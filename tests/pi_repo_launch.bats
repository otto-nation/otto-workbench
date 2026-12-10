#!/usr/bin/env bats
# Tests for the repo launch path in zsh/config.d/tools/pi.zsh: an interactive
# `pi` in a repo that pins pi through mise and defines a `pi` task starts through
# `mise run pi`, and every other launch runs the plain binary. The container
# redirect that runs first is covered by tests/worktree_launch.bats.
#
# A tty case runs zsh under a pty (python3's pty module), because the gate is
# `[[ -t 0 && -t 1 ]]` and nothing under bats is a terminal.

bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  export NO_COLOR=1

  SNIPPET_DIR="$REPO_ROOT/zsh/config.d/tools"
  # Physical path: on macOS mktemp hands back /var/..., git reports /private/var/...
  TMPDIR="$(cd "$BATS_TEST_TMPDIR" && pwd -P)"
  REPO="$TMPDIR/repo"
  FAKE_BIN="$TMPDIR/bin"
  mkdir -p "$FAKE_BIN"

  # The binary that `command pi` reaches, and the mise the task launch calls.
  # Both report what they were asked and where, so a case can tell them apart.
  cat > "$FAKE_BIN/pi" <<'SCRIPT'
#!/usr/bin/env bash
printf 'PLAIN_PI ARGS=%s IN=%s\n' "$*" "$(pwd -P)"
SCRIPT
  cat > "$FAKE_BIN/mise" <<'SCRIPT'
#!/usr/bin/env bash
printf 'MISE ARGS=%s IN=%s\n' "$*" "$(pwd -P)"
SCRIPT
  chmod +x "$FAKE_BIN/pi" "$FAKE_BIN/mise"
}

teardown() {
  common_teardown
}

# _make_repo DIR CONFIG_NAME TOML — a one-commit repo whose mise config is TOML.
_make_repo() {
  local dir="$1" name="$2" toml="$3"
  git init -q --initial-branch=main "$dir"
  git -C "$dir" config user.email test@example.com
  git -C "$dir" config user.name Test
  printf '%s\n' "$toml" > "$dir/$name"
  git -C "$dir" add -A
  git -C "$dir" commit -qm init
}

PINNED_WITH_TASK='[tools]
"npm:@earendil-works/pi-coding-agent" = "1.6.1"

[tasks.pi]
run = "true"'

# _pi_script DIR ARGS — the zsh a case runs: pi sourced and called in DIR.
_pi_script() {
  printf "cd '%s'\nsource '%s/pi.zsh'\npi %s\n" "$1" "$SNIPPET_DIR" "$2"
}

# _pi_tty DIR [ARGS] — pi called in DIR with a terminal on stdin and stdout.
_pi_tty() {
  _pi_script "$1" "${2:-}" > "$TMPDIR/script.zsh"
  PATH="${PATH_OVERRIDE:-$FAKE_BIN:$REPO_ROOT/bin:$PATH}" run python3 -c '
import os, pty, sys
sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[1:])))
' zsh "$TMPDIR/script.zsh" < /dev/null
}

# _pi_pipe DIR [ARGS] — pi called in DIR with output captured, as in `pi -p | ...`.
_pi_pipe() {
  _pi_script "$1" "${2:-}" > "$TMPDIR/script.zsh"
  PATH="$FAKE_BIN:$REPO_ROOT/bin:$PATH" run zsh "$TMPDIR/script.zsh"
}

@test "a pinned repo with a pi task launches through mise run pi" {
  _make_repo "$REPO" .mise.toml "$PINNED_WITH_TASK"

  _pi_tty "$REPO" hello
  [ "$status" -eq 0 ]
  [[ "$output" == *"MISE ARGS=run --quiet pi -- hello IN=$REPO"* ]]
  [[ "$output" != *"PLAIN_PI"* ]]
}

@test "a mise.toml without the dot is read the same way" {
  _make_repo "$REPO" mise.toml "$PINNED_WITH_TASK"

  _pi_tty "$REPO"
  [ "$status" -eq 0 ]
  [[ "$output" == *"MISE ARGS=run --quiet pi -- IN=$REPO"* ]]
}

@test "the task is found from a subdirectory of the repo" {
  _make_repo "$REPO" .mise.toml "$PINNED_WITH_TASK"
  mkdir -p "$REPO/sub/dir"

  _pi_tty "$REPO/sub/dir" -p
  [ "$status" -eq 0 ]
  [[ "$output" == *"MISE ARGS=run --quiet pi -- -p"* ]]
}

@test "a commented-out pin or task-body mention runs the plain binary" {
  _make_repo "$REPO" .mise.toml '[tools]
# "npm:@earendil-works/pi-coding-agent" = "1.6.1"

[tasks.pi]
run = "echo npm:@earendil-works/pi-coding-agent"'

  _pi_tty "$REPO"
  [ "$status" -eq 0 ]
  [[ "$output" == *"PLAIN_PI"* ]]
  [[ "$output" != *"MISE"* ]]
}

@test "a single-quoted pin key still launches through mise" {
  _make_repo "$REPO" .mise.toml "[tools]
'npm:@earendil-works/pi-coding-agent' = \"1.6.1\"

[tasks.pi]
run = \"true\""

  _pi_tty "$REPO" hello
  [ "$status" -eq 0 ]
  [[ "$output" == *"MISE ARGS=run --quiet pi -- hello IN=$REPO"* ]]
  [[ "$output" != *"PLAIN_PI"* ]]
}

@test "a grep alias does not hide the pin or the task" {
  _make_repo "$REPO" .mise.toml "$PINNED_WITH_TASK"
  printf "alias grep='false'\ncd '%s'\nsource '%s/pi.zsh'\npi hello\n" "$REPO" "$SNIPPET_DIR" > "$TMPDIR/script.zsh"

  PATH="${PATH_OVERRIDE:-$FAKE_BIN:$REPO_ROOT/bin:$PATH}" run python3 -c '
import os, pty, sys
sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[1:])))
' zsh "$TMPDIR/script.zsh" < /dev/null
  [ "$status" -eq 0 ]
  [[ "$output" == *"MISE ARGS=run --quiet pi -- hello IN=$REPO"* ]]
  [[ "$output" != *"PLAIN_PI"* ]]
}

@test "piping stdout or stdin from a terminal runs the plain binary" {
  _make_repo "$REPO" .mise.toml "$PINNED_WITH_TASK"

  printf "cd '%s'\nsource '%s/pi.zsh'\npi -p | cat\n" "$REPO" "$SNIPPET_DIR" > "$TMPDIR/script.zsh"
  PATH="$FAKE_BIN:$REPO_ROOT/bin:$PATH" run python3 -c '
import os, pty, sys
sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[1:])))
' zsh "$TMPDIR/script.zsh" < /dev/null
  [ "$status" -eq 0 ]
  [[ "$output" == *"PLAIN_PI ARGS=-p"* ]]
  [[ "$output" != *"MISE"* ]]

  printf "cd '%s'\nsource '%s/pi.zsh'\nprintf '' | pi -p\n" "$REPO" "$SNIPPET_DIR" > "$TMPDIR/script.zsh"
  PATH="$FAKE_BIN:$REPO_ROOT/bin:$PATH" run python3 -c '
import os, pty, sys
sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[1:])))
' zsh "$TMPDIR/script.zsh" < /dev/null
  [ "$status" -eq 0 ]
  [[ "$output" == *"PLAIN_PI ARGS=-p"* ]]
  [[ "$output" != *"MISE"* ]]
}

@test "without a terminal the plain binary runs, so pi -p | cmd stays clean" {
  _make_repo "$REPO" .mise.toml "$PINNED_WITH_TASK"

  _pi_pipe "$REPO" -p
  [ "$status" -eq 0 ]
  [[ "$output" == *"PLAIN_PI ARGS=-p"* ]]
  [[ "$output" != *"MISE"* ]]
}

@test "a pin without a pi task runs the plain binary" {
  _make_repo "$REPO" .mise.toml '[tools]
"npm:@earendil-works/pi-coding-agent" = "1.6.1"'

  _pi_tty "$REPO"
  [ "$status" -eq 0 ]
  [[ "$output" == *"PLAIN_PI"* ]]
  [[ "$output" != *"MISE"* ]]
}

@test "a pi task without the pin runs the plain binary" {
  _make_repo "$REPO" .mise.toml '[tasks.pi]
run = "true"'

  _pi_tty "$REPO"
  [ "$status" -eq 0 ]
  [[ "$output" == *"PLAIN_PI"* ]]
  [[ "$output" != *"MISE"* ]]
}

@test "outside any repo the plain binary runs" {
  mkdir -p "$TMPDIR/plain"

  _pi_tty "$TMPDIR/plain"
  [ "$status" -eq 0 ]
  [[ "$output" == *"PLAIN_PI"* ]]
  [[ "$output" != *"MISE"* ]]
}

@test "without mise installed the plain binary runs" {
  _make_repo "$REPO" .mise.toml "$PINNED_WITH_TASK"
  rm "$FAKE_BIN/mise"

  # A PATH that holds the fake pi and the system tools only: the developer's own
  # mise would otherwise be found once the fake is gone.
  PATH_OVERRIDE="$FAKE_BIN:$REPO_ROOT/bin:/usr/bin:/bin" _pi_tty "$REPO"
  [ "$status" -eq 0 ]
  [[ "$output" == *"PLAIN_PI"* ]]
}

@test "command pi stays the escape hatch inside a pinned repo" {
  _make_repo "$REPO" .mise.toml "$PINNED_WITH_TASK"
  printf "cd '%s'\nsource '%s/pi.zsh'\ncommand pi hello\n" "$REPO" "$SNIPPET_DIR" > "$TMPDIR/script.zsh"

  PATH="$FAKE_BIN:$REPO_ROOT/bin:$PATH" run python3 -c '
import os, pty, sys
sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[1:])))
' zsh "$TMPDIR/script.zsh" < /dev/null
  [ "$status" -eq 0 ]
  [[ "$output" == *"PLAIN_PI ARGS=hello"* ]]
  [[ "$output" != *"MISE"* ]]
}

@test "a container redirects into its worktree, then takes the task from there" {
  local seed="$TMPDIR/seed" container="$TMPDIR/container"
  _make_repo "$seed" .mise.toml "$PINNED_WITH_TASK"
  mkdir -p "$container"
  git clone -q --bare "$seed" "$container/.git"
  git -C "$container" worktree add -q "$container/main" main

  _pi_tty "$container" hello
  [ "$status" -eq 0 ]
  [[ "$output" == *"launching in $container/main"* ]]
  [[ "$output" == *"MISE ARGS=run --quiet pi -- hello IN=$container/main"* ]]
}

@test "the exit status of the task launch is the wrapper's" {
  _make_repo "$REPO" .mise.toml "$PINNED_WITH_TASK"
  printf '#!/usr/bin/env bash\nexit 7\n' > "$FAKE_BIN/mise"

  _pi_tty "$REPO"
  [ "$status" -eq 7 ]
}
