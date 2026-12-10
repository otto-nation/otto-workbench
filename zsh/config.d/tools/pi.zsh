# Pi — launch a session in a worktree, never at a bare-repo container
#
# See _worktree_launch.zsh beside this file for what the redirect does and why;
# this file only binds it to `pi`.
#
# Pi files sessions by the directory they started in (docs/sessions.md in the
# Pi 1.0.0 package, the version this was written against: `--continue` opens
# the most recent session for the current working directory, sessions are
# stored grouped by working directory, `--session` takes a path or ID). So
# after the redirect `pi -c` run from a container continues the worktree's
# latest session, not one started at the container before this wrapper
# existed. Those stay reachable with `pi --session <path>` or `command pi -c`.
# Read from Pi's docs, not exercised here; recheck on a Pi upgrade.
#
# ceiling-permanent: `command pi`, `\pi`, and an absolute path to the binary all
# bypass this function, so the redirect is a default rather than a guarantee.
# A PATH shim ahead of the real binary would close it, at the cost of the escape
# hatch a deliberate container-rooted session needs. A bypass is not silent:
# ai/pi/extensions/container-context loads the worktree's context file into
# such a session and says what it could not load.
#
# A repo that pins pi through mise and defines a `pi` task (Maximum) launches
# through that task, which installs the extension dependencies and drops the
# user-scope package that would load the extensions twice. Only from a terminal:
# the task prints to stdout, which would corrupt `pi -p | ...`, and the package
# strip is a side effect a script should not trigger. `command pi` is the escape
# hatch, and always runs the plain pinned binary.
#
# ceiling: only a zsh shell takes the repo launch path. herdr and any other
# launcher that spawns a bare `pi` still get the pinned binary without the
# task's `npm ci` or package strip. Upgrade trigger: when one of those launchers
# needs the repo launch path, move the detection into a script both it and this
# function call.
#
# Install:         https://github.com/earendil-works/pi
# Docs:            docs/architecture.md § Shell (ZSH)
# duplicate-check: ^(alias pi=|pi *\(\)|function pi|wb_launch_exec_pi *\(\)|function wb_launch_exec_pi)
# requires-cmd:    pi

source "${${(%):-%x}:h}/_worktree_launch.zsh"

# wb_launch_exec_pi [ARGS...] — start pi, through the repo's `mise run pi` when
# stdin and stdout are a terminal and the git toplevel's mise config both pins
# pi and defines the task; the plain binary otherwise. Run by wb_launch_exec, in
# the directory the launch settled on.
wb_launch_exec_pi() {
  if [[ -t 0 && -t 1 ]] && (( $+commands[mise] )); then
    local top cfg
    top="$(git rev-parse --show-toplevel 2>/dev/null)" || top=""
    for cfg in "$top/.mise.toml" "$top/mise.toml"; do
      [[ -n "$top" && -f "$cfg" ]] || continue
      if command grep -q '^\[tasks\.pi\]' "$cfg" \
        && command grep -Eq '^[[:space:]]*["'"'"']npm:@earendil-works/pi-coding-agent["'"'"'][[:space:]]*=' "$cfg"; then
        mise run --quiet pi -- "$@"
        return
      fi
    done
  fi
  command pi "$@"
}

pi() {
  wb_launch_in_worktree pi "$@"
}
