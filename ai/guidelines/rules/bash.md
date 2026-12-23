# Bash / Shell

## Shebang & Invocation
- `#!/usr/bin/env bash` (not `#!/bin/bash`) — picks up Homebrew's modern bash on macOS. Bash 4.3+ required (namerefs, associative arrays)
- Run scripts directly (`./script.sh`, `"$path/script.sh"`), never `bash script.sh` — honour the shebang

## Code Style
- `set -e` in all scripts; `[[` not `[`; quote all variables (`"$VAR"`); meaningful argument names, not `$1`/`$2`
- Guard clauses and early returns over nested `if`
- A loop variable that is not read (retry/wait loops) is `for _ in ...` — ShellCheck SC2034 rejects the unused name, and pre-push runs ShellCheck at severity warning over every shell script and `.bats` file (`local i; for i in` is refused too)

## Best Practices
- Scripts in `bin/` document what, usage, env vars, side effects. Validate required arguments
- A value-taking flag checks its value before `shift 2`: `[[ -n "${2:-}" ]] || { echo "Error: $1 requires an argument" >&2; exit 2; }` — otherwise `shift 2` fails and `set -e` exits 1 with no diagnostic
- Use functions for reusable logic. Scripts are quiet on success (one status line or nothing); on failure, full diagnostics
- Under `set -e`, commands that return non-zero on no-match (grep, find, diff) need `|| true` or an `if`/`while`
- `while read ...; done < <(cmd)` does not propagate `cmd`'s failure — a failing `cmd` is empty input and the script exits 0 having done nothing. Capture into a variable or file first
- `while IFS= read -r line; do ...; done < "$file"` drops a final line with no trailing newline: write `while IFS= read -r line || [[ -n "$line" ]]`
- Register every `mktemp` file or directory with the `EXIT` trap when it is created, not an `rm` at the end of the success path. Likewise any temporary state a script grants itself (an elevated database role, a disabled guard, a stashed config): register the teardown on `EXIT` when taken (and `trap - EXIT` after an explicit teardown). This holds for scripts embedded in templates (Helm, Ansible, CI YAML) too
- **Function-last-statement pitfall**: `[[ condition ]] && cmd` as a function's final statement returns 1 when the condition is false and triggers `set -e` in the caller. End with `return 0` or use `if/then/fi`
- Return values via `local -n __out=$1` (nameref), never `printf -v "$var"`, which writes to a same-named `local` in the current scope
- Scripts source `lib/ui.sh` via `git rev-parse --show-toplevel` (depth-independent, no `../`). A bin script that may be symlinked resolves with `readlink` first, then `git -C` on the resolved directory
- Setup scripts, sync functions, and migrations are idempotent

## Portability
- Target macOS BSD userland — no GNU-only flags: `sed -i ''` (or `sed ... > tmp && mv tmp file`), `find . -perm +111` (or `test -x`), `grep -E` not `grep -P`; `date -u` for UTC, no GNU-only formats
- Never call `stat` with a format flag (`-c`, `-f`, `--format`, `--printf`) — use `file_mtime`, `file_birth`, or `file_mode` from `lib/portable.sh` (GNU reads `-f` as `--file-system` and prints a report before failing). Enforced by `bin/local/validate-stat-portability`
- On macOS `/tmp` and `/var` symlink to `/private/...`, and `git rev-parse --show-toplevel` / `realpath` return the `/private` form. Resolve both sides before comparing paths
