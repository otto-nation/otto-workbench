#!/usr/bin/env bats
# The two guards that refuse a plan or spec written without valid frontmatter.
#
# The workspace sits at the container, a bare repo with no working tree, so the
# worktree guards in resolve_workspace.bats never see a write there: this suite
# is about the other half, the real workspace. Each guard is asked about the
# same writes, and the last case holds them to one answer and one message —
# a plan refused under one harness and accepted under the other is the failure
# a pair of guards exists to avoid.
#
# The Claude half is ai/claude/bin/claude-edit-guard (stdin JSON, `file_path`,
# `content`); the Pi half is ai/pi/extensions/workspace-guard/detect.ts. Both
# shell out to ai/bin/plans check, which owns the contract.

bats_require_minimum_version 1.5.0

VALID=$'---\nstatus: draft\nbranch: not-created\ncreated: 2026-01-01\n---\n\n# Title\n'
NO_FRONTMATTER=$'# Title\n\nJust prose.\n'

setup() {
  load 'test_helper'
  common_setup
  export NO_COLOR=1

  # Physical path: on macOS mktemp hands back /var/..., which git and the
  # resolver report as /private/var/...
  TMPDIR="$(cd "$BATS_TEST_TMPDIR" && pwd -P)"
  SEED="$TMPDIR/seed"
  CONTAINER="$TMPDIR/container"
  mkdir -p "$SEED"
  printf 'seed\n' > "$SEED/README.md"
  make_container_seed "$SEED"
  make_worktree_container "$CONTAINER" "$SEED"
  git -C "$CONTAINER" worktree add -q "$CONTAINER/feat" feat
  mkdir -p "$CONTAINER/workspace/plans"
}

teardown() {
  common_teardown
}

# _claude_guard TOOL PATH CONTENT — runs the guard; status and stderr are bats'.
_claude_guard() {
  jq -n --arg tool "$1" --arg path "$2" --arg content "$3" \
    '{tool_name: $tool, tool_input: {file_path: $path, content: $content}}' \
    | "$REPO_ROOT/ai/claude/bin/claude-edit-guard"
}

# _pi_guard PATH CONTENT — prints the refusal, exits 2 when there is one.
_pi_guard() {
  node --input-type=module -e "
    import { workspaceDocRefusal } from '$REPO_ROOT/ai/pi/extensions/workspace-guard/detect.ts';
    const reason = workspaceDocRefusal(process.argv[1], process.argv[2]);
    if (reason) { process.stdout.write(reason); process.exit(2); }
  " "$1" "$2"
}

# ─── Claude ─────────────────────────────────────────────────────────────────

@test "claude: a plan with valid frontmatter and <slug>.md filename is written" {
  run -0 _claude_guard Write "$CONTAINER/workspace/plans/x.md" "$VALID"
}

@test "claude: a plan with no frontmatter is refused, and the reason shows a valid block" {
  run -2 --separate-stderr _claude_guard Write "$CONTAINER/workspace/plans/x.md" "$NO_FRONTMATTER"

  # shellcheck disable=SC2154  # stderr is set by bats' run --separate-stderr
  [[ "$stderr" == *"BLOCKED:"*"is a plan"* ]]
  [[ "$stderr" == *"frontmatter:"* ]]
  [[ "$stderr" == *"branch: not-created"* ]]
}

@test "claude: a plan with a date-prefixed or -design/-plan filename is refused" {
  run -2 --separate-stderr _claude_guard Write "$CONTAINER/workspace/plans/2026-01-01-x.md" "$VALID"
  [[ "$stderr" == *"filename:"* ]]

  run -2 --separate-stderr _claude_guard Write "$CONTAINER/workspace/specs/x-design.md" "$VALID"
  [[ "$stderr" == *"filename:"* ]]
}

@test "claude: the first spec, in a specs/ directory that does not exist yet, is still judged" {
  run -2 --separate-stderr _claude_guard Write "$CONTAINER/workspace/specs/x.md" "$NO_FRONTMATTER"

  # shellcheck disable=SC2154
  [[ "$stderr" == *"is a spec"* ]]
}

@test "claude: an Edit of a plan is not judged, because its fragment is not the file" {
  run -0 _claude_guard Edit "$CONTAINER/workspace/plans/x.md" ""
}

@test "claude: non-document writes inside the workspace are refused and directed to /tmp/workbench" {
  mkdir -p "$CONTAINER/workspace/archive" "$CONTAINER/workspace/plans/sub"

  run -2 --separate-stderr _claude_guard Write "$CONTAINER/workspace/archive/old.md" "$NO_FRONTMATTER"
  [[ "$stderr" == *"/tmp/workbench/"* ]]
  run -2 --separate-stderr _claude_guard Write "$CONTAINER/workspace/plans/sub/x.md" "$NO_FRONTMATTER"
  [[ "$stderr" == *"/tmp/workbench/"* ]]
  run -2 --separate-stderr _claude_guard Write "$CONTAINER/workspace/plans/notes.txt" "$NO_FRONTMATTER"
  [[ "$stderr" == *"/tmp/workbench/"* ]]
  run -2 --separate-stderr _claude_guard Write "$CONTAINER/workspace/pr-body.md" "$NO_FRONTMATTER"
  [[ "$stderr" == *"/tmp/workbench/"* ]]
}

@test "claude: a plans/ directory elsewhere in the repo is not the workspace's" {
  run -0 _claude_guard Write "$CONTAINER/feat/plans/x.md" "$NO_FRONTMATTER"
}

# ─── Pi ─────────────────────────────────────────────────────────────────────

@test "pi: a plan with valid frontmatter and <slug>.md filename is written" {
  run -0 _pi_guard "$CONTAINER/workspace/plans/x.md" "$VALID"
}

@test "pi: a plan with no frontmatter is refused, and the reason shows a valid block" {
  run -2 _pi_guard "$CONTAINER/workspace/plans/x.md" "$NO_FRONTMATTER"

  [[ "$output" == *"is a plan"* ]]
  [[ "$output" == *"branch: not-created"* ]]
}

@test "pi: the first spec, in a specs/ directory that does not exist yet, is still judged" {
  run -2 _pi_guard "$CONTAINER/workspace/specs/x.md" "$NO_FRONTMATTER"
}

@test "pi: non-document writes inside the workspace are refused and outside plans/ is allowed" {
  mkdir -p "$CONTAINER/workspace/archive" "$CONTAINER/workspace/plans/sub"

  run -2 _pi_guard "$CONTAINER/workspace/archive/old.md" "$NO_FRONTMATTER"
  [[ "$output" == *"/tmp/workbench/"* ]]
  run -2 _pi_guard "$CONTAINER/workspace/plans/sub/x.md" "$NO_FRONTMATTER"
  run -2 _pi_guard "$CONTAINER/workspace/plans/notes.txt" "$NO_FRONTMATTER"
  run -0 _pi_guard "$CONTAINER/feat/plans/x.md" "$NO_FRONTMATTER"
  mkdir -p "$CONTAINER/feat/x/workspace"
  # Absolute path contains /workspace/ (Claude */workspace/*, Pi /workspace/)
  # but is a worktree file, not the container workspace, and not worktree-relative
  # workspace/* (that is the checkout-location guard, not this suite).
  run -0 _pi_guard "$CONTAINER/feat/x/workspace/notes.md" "$NO_FRONTMATTER"
  run -0 _claude_guard Write "$CONTAINER/feat/x/workspace/notes.md" "$NO_FRONTMATTER"
}

@test "both guards accept a prototype file at prototypes/<topic>/v<N>/ and refuse one anywhere else under prototypes/" {
  run -0 _claude_guard Write "$CONTAINER/workspace/prototypes/loan-screen/v1/index.html" "$NO_FRONTMATTER"
  run -0 _pi_guard "$CONTAINER/workspace/prototypes/loan-screen/v1/index.html" "$NO_FRONTMATTER"
  run -0 _pi_guard "$CONTAINER/workspace/prototypes/loan-screen/v2/css/app.css" "a { color: red }"

  run -2 _claude_guard Write "$CONTAINER/workspace/prototypes/loan-screen/index.html" "$NO_FRONTMATTER"
  [[ "$output" == *"prototype new"* ]]
  run -2 _pi_guard "$CONTAINER/workspace/prototypes/loan-screen/index.html" "$NO_FRONTMATTER"
  [[ "$output" == *"prototype new"* ]]
  run -2 _pi_guard "$CONTAINER/workspace/prototypes/Loan_Screen/v1/index.html" "$NO_FRONTMATTER"
}

@test "both guards refuse a .. traversal out of a round and judge a symlink inside one alike" {
  mkdir -p "$CONTAINER/workspace/prototypes/t/v1" "$CONTAINER/elsewhere/t/v1"
  run -2 _claude_guard Write "$CONTAINER/workspace/prototypes/t/v1/../../x.md" "$NO_FRONTMATTER"
  run -2 _pi_guard "$CONTAINER/workspace/prototypes/t/v1/../../x.md" "$NO_FRONTMATTER"

  ln -s "$CONTAINER/elsewhere" "$CONTAINER/workspace/prototypes/t/v1/link"
  local claude_rc=0 pi_rc=0
  _claude_guard Write "$CONTAINER/workspace/prototypes/t/v1/link/t/v1/x.md" "$NO_FRONTMATTER" >/dev/null 2>&1 || claude_rc=$?
  _pi_guard "$CONTAINER/workspace/prototypes/t/v1/link/t/v1/x.md" "$NO_FRONTMATTER" >/dev/null 2>&1 || pi_rc=$?
  [ "$claude_rc" -eq "$pi_rc" ]
}

# ─── Content and path shapes both halves must read alike ────────────────────

@test "both guards accept a BOM-prefixed and a CRLF plan" {
  local bom=$'\xef\xbb\xbf'"$VALID" crlf=${VALID//$'\n'/$'\r\n'}
  run -0 _claude_guard Write "$CONTAINER/workspace/plans/bom.md" "$bom"
  run -0 _pi_guard "$CONTAINER/workspace/plans/bom.md" "$bom"
  run -0 _claude_guard Write "$CONTAINER/workspace/plans/crlf.md" "$crlf"
  run -0 _pi_guard "$CONTAINER/workspace/plans/crlf.md" "$crlf"
}

@test "both guards judge a path with .. after a directory that does not exist" {
  run -2 _claude_guard Write "$CONTAINER/workspace/plans/nope/../x.md" "$NO_FRONTMATTER"
  run -2 _pi_guard "$CONTAINER/workspace/plans/nope/../x.md" "$NO_FRONTMATTER"
}

@test "pi: a relative path is resolved against the cwd and judged" {
  cd "$CONTAINER/workspace"
  run -2 _pi_guard "plans/x.md" "$NO_FRONTMATTER"
}

# ─── Both halves, one answer ────────────────────────────────────────────────

@test "the guards refuse the same writes with the same message" {
  local -a docs=(
    "plans/a.md|$NO_FRONTMATTER"
    "plans/b.md|$VALID"
    "plans/2026-01-01-b.md|$VALID"
    "specs/c-design.md|$VALID"
    "specs/c.md|---"$'\n'"status: shipped"$'\n'"branch: not-created"$'\n'"created: 2026-01-01"$'\n'"---"$'\n'
    "plans/d.md|---"$'\n'"status: nope"$'\n'"---"$'\n'
    "archive/e.md|$NO_FRONTMATTER"
    "plans/notes.txt|$NO_FRONTMATTER"
    "pr-body.md|$NO_FRONTMATTER"
    "plans/archive/f.md|$NO_FRONTMATTER"
    "specs/archive/g.md|$NO_FRONTMATTER"
  )
  local entry rel content claude_rc pi_rc claude_msg pi_msg
  for entry in "${docs[@]}"; do
    rel="${entry%%|*}"
    content="${entry#*|}"

    claude_rc=0
    claude_msg=$(_claude_guard Write "$CONTAINER/workspace/$rel" "$content" 2>&1 >/dev/null) || claude_rc=$?
    pi_rc=0
    pi_msg=$(_pi_guard "$CONTAINER/workspace/$rel" "$content") || pi_rc=$?

    [ "$claude_rc" -eq "$pi_rc" ] || { echo "$rel: claude exit $claude_rc, pi exit $pi_rc"; return 1; }
    if [ "$claude_rc" -eq 2 ]; then
      [ "${claude_msg#BLOCKED: }" = "$pi_msg" ] || { printf '%s: messages differ\nclaude: %s\npi: %s\n' "$rel" "$claude_msg" "$pi_msg"; return 1; }
    fi
  done
}
