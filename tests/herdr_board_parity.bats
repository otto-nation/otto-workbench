#!/usr/bin/env bats
# Parity is structural: the mod's and the web's views never compose board pulls, track owed, or
# derive lanes, facets, lane status or lane presets themselves; _lib/board_store.js and
# _lib/board_model.js do, for both. A view asks wantFor(tab) what its tab needs and draws the rest.
#
# Owner: ai/herdr/app/mods/AGENTS.md section Board code lives in _lib. Views only choose targets,
# say what they show, schedule and draw — use the shared store/model in _lib.
#
# Accepted limit: a source scan cannot see computed identifiers (`c['group'+'Columns']`) or
# constructed strings. The guard catches imports, aliases, namespace use, re-exports and
# dynamic import() of banned symbols and files.
#
# Discovery is recursive over ai/herdr/web/** and ai/herdr/app/mods/prs/** (`*.js`).
# Roots default to those trees; PARITY_ROOTS (newline-separated) or extra argv override them
# so a throwaway tree under BATS_TEST_TMPDIR can be scanned the same way.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/prs/*.js ai/herdr/app/mods/_lib/*.js ai/herdr/web/* tests/herdr_board_parity_scan.mjs

setup() {
  load 'test_helper'
  common_setup
  MODS="$REPO_ROOT/ai/herdr/app/mods"
  WEB="$REPO_ROOT/ai/herdr/web"
  SCANNER="$REPO_ROOT/tests/herdr_board_parity_scan.mjs"
  mapfile -t VIEWS < <(views)
}
teardown() { common_teardown; }

OWNER='ai/herdr/app/mods/AGENTS.md section Board code lives in _lib — use the shared store/model in _lib'

scan() {
  local re="$1"
  shift
  WEB="$WEB" MODS="$MODS" REPO_ROOT="$REPO_ROOT" run node "$SCANNER" "$re" "$@"
}

assert_clean() {
  [ "$status" -eq 0 ]
  if [[ -n "$output" ]]; then
    echo "$OWNER:" >&2
    echo "$output" >&2
    return 1
  fi
}

views() {
  find "$WEB" "$MODS/prs" -name '*.js' | LC_ALL=C sort
}

PULLS='pullTarget|pullOwed|loadBoard|docToState|mergeRows|withRunning|loadTerminals|runningFor|representatives|staleKeys|boardState|mergeStates|owedDue|OWED_TTL_MS|owedState|owedError|owedAt|assemble|loadOpenPrs|loadListing|loadLanded|loadRepo|loadUser|loadOwed|loadBatchDoc|loadBusy|board_pull|board_doc|board_data'
# LANE_NEEDS/needStatus: a view never decides which lane waits on what, or its status; it draws
# lane.status/lane.message. wantFor is allowed: a host asks it what its tab needs.
LANES='groupColumns|visibleColumns|facetView|tabList|filterPrs|columnsFor|compactSections|teamColumn|mineColumn|TEAM_COLUMNS|MINE_COLUMNS|columnPreset|filterFacets|filterLabels|filterRepos|LANE_NEEDS|needStatus'
# Batch orchestration: a view never builds a `pr batch` argv, reads a launched terminal's output or
# parses a run; _lib/batch_terminals.js (launch, follow) and _lib/batch_runs.js (list, documents,
# cancel) do, for both views.
BATCH='hcBatchArgv|runArgv|cancelArgv|launchOutcome|listArgv|statusArgv|parseRunList|parseRunDoc|runProgress|groupByRepo'
# The Batch pages build the Batch form's own model (_lib/batch_launch.js), which is drawing, not orchestration.
LANE_EXEMPT='/prs/batch_page.js:|/web/public/batch_page.js:'

@test "parity: no view composes a board pull; only _lib/board_store.js does" {
  scan "$PULLS" "${VIEWS[@]}"
  assert_clean
}

@test "parity: no view derives lanes, facets or lane presets; only _lib/board_model.js does" {
  scan "$LANES" "${VIEWS[@]}"
  [ "$status" -eq 0 ]
  run bash -c "printf '%s\n' \"\$1\" | grep -vE '$LANE_EXEMPT' | grep ." _ "$output"
  if [[ "$status" -ne 1 ]]; then
    echo "$OWNER:" >&2
    echo "$output" >&2
    return 1
  fi
}

@test "parity: within _lib only board_store.js reaches pullTarget, and only board_pull.js reaches loadBoard" {
  local libs
  mapfile -t libs < <(find "$MODS"/_lib -name '*.js' | grep -vE '/(board_store|board_pull)\.js$' | LC_ALL=C sort)
  scan 'pullTarget|board_pull' "${libs[@]}"
  assert_clean
  mapfile -t libs < <(find "$MODS"/_lib -name '*.js' | grep -vE '/(board_pull|board_data)\.js$' | LC_ALL=C sort)
  scan 'loadBoard' "${libs[@]}"
  assert_clean
}

@test "parity: both views use the shared store and model, and ask the model what their tab wants" {
  grep -q 'sharedBoard' "$MODS/prs/board_view.js"
  grep -q 'createBoardStore' "$MODS/_lib/board_shared.js"
  grep -q 'createBoardStore' "$WEB/server/board.js"
  grep -q 'boardModel' "$MODS/prs/board_view.js"
  grep -q "from '../../app/mods/_lib/board_model.js'" "$WEB/lib/view.js"
  grep -q 'wantFor(tabOf())' "$MODS/prs/board_view.js"
  grep -q 'wantFor(v).owed' "$WEB/server/main.js"
}

@test "parity: the empty-history wording lives in _lib/history.js; both views call emptyHistoryText" {
  run grep -nE 'No reviews yet|Reviewed on GitHub' "${VIEWS[@]}"
  [ "$status" -eq 1 ]
  grep -q 'emptyHistoryText' "$MODS/prs/detail.js"
  grep -q 'emptyHistoryText' "$WEB/public/detail_view.js"
  grep -q 'No reviews yet' "$MODS/_lib/history.js"
}

@test "parity: the board host's name is one constant in _lib/scope.js; views pass or default it, never spell it" {
  run grep -nE "[\"']this Mac[\"']" "${VIEWS[@]}"
  [ "$status" -eq 1 ]
  grep -qF "OWN_HOST = 'this Mac'" "$MODS/_lib/scope.js"
  grep -qF "from './scope.js'" "$MODS/_lib/history.js"
  grep -qF 'state.name' "$WEB/public/detail_view.js"
  grep -qF 'name: S.snap?.name' "$WEB/public/app.js"
  grep -qF 'tag(r.machine)' "$MODS/prs/detail.js"
  grep -qF 'tag(r.machine)' "$WEB/public/detail_view.js"
}

@test "parity: no view decides owed from the tab name itself" {
  # `.mine.` is 'mine' or "mine" in either quote; a line comparing a tab to it and naming owed fails.
  run grep -nE 'owed.*==+ *.mine.|.mine. *==+.*owed' "${VIEWS[@]}"
  [ "$status" -eq 1 ]
}

@test "parity: a nested file with a banned import is reported" {
  local root="$BATS_TEST_TMPDIR/parity"
  mkdir -p "$root/web/nested"
  printf '%s\n' "import { groupColumns } from './x.js';" > "$root/web/nested/deep.js"
  scan "$LANES" "$root"
  [ "$status" -eq 0 ]
  [[ "$output" == *nested/deep.js:groupColumns* ]]
}

@test "parity: a banned identifier only inside a comment or a string is not reported" {
  local root="$BATS_TEST_TMPDIR/parity"
  mkdir -p "$root/web"
  printf '%s\n' \
    "// groupColumns" \
    "/* groupColumns */" \
    "const a = 'groupColumns';" \
    'const b = "groupColumns";' \
    "const c = \`groupColumns\`;" \
    'const u = "http://groupColumns";' \
    > "$root/web/words.js"
  scan "$LANES" "$root"
  assert_clean
}

@test "parity: aliased, namespace and re-export board_data uses are reported" {
  local root="$BATS_TEST_TMPDIR/parity"
  mkdir -p "$root/web"
  printf '%s\n' "import { loadBoard as lb } from './x.js';" > "$root/web/alias.js"
  printf '%s\n' "import * as bd from './x.js'; bd.loadBoard();" > "$root/web/ns.js"
  printf '%s\n' "export * from './board_data.js';" > "$root/web/reexport.js"
  scan "$PULLS" "$root"
  [ "$status" -eq 0 ]
  [[ "$output" == *alias.js:loadBoard* ]]
  [[ "$output" == *ns.js:loadBoard* ]]
  [[ "$output" == *reexport.js:board_data* ]]
}

@test "parity: a crashed scanner fails the test" {
  scan "$PULLS" "$BATS_TEST_TMPDIR/no-such-parity-root"
  [ "$status" -ne 0 ]
}

@test "parity: both views list cards through listRows and open a run only through readingKeyOf" {
  grep -qF 'listRows(rows, historyOpen)' "$MODS/prs/detail.js"
  grep -qF 'Boolean(openKey) && rows.length > 0' "$MODS/prs/detail.js"
  grep -qF 'listRows(rows, state.historyOpen)' "$WEB/public/detail_view.js"
  grep -qF 'readingKeyOf(rows, this.openKey)' "$MODS/prs/main.js"
  grep -qF 'readingKeyOf(rows, S.detail.openKey)' "$WEB/public/app.js"
  run grep -nF 'openRunKey' "$MODS/prs/main.js" "$WEB/public/app.js"
  [ "$status" -eq 1 ]
  run grep -nE 'if \(this\.openStamp\)|!S\.detail\.openStamp|if \(this\.openKey\)|!S\.detail\.openKey' \
    "$MODS/prs/main.js" "$WEB/public/app.js"
  [ "$status" -eq 1 ]
}

@test "parity: no view builds a batch argv, reads a launched terminal or parses a run; only the shared batch modules do" {
  scan "$BATCH" "${VIEWS[@]}"
  assert_clean
}

@test "parity: the mod starts, follows and cancels batches through the shared launch tracker and run store" {
  grep -qF 'startBatches' "$MODS/prs/batch_launcher.js"
  grep -qF 'createLaunchTracker' "$MODS/prs/batch_launcher.js"
  grep -qF 'tracker.look(exec, tk)' "$MODS/prs/batch_launcher.js"
  grep -qF 'createRunStore' "$MODS/prs/workflows.js"
  grep -qF 'this.runs.cancel(' "$MODS/prs/workflows.js"
}

@test "parity: a view that parses a run or builds a batch argv is reported" {
  local root="$BATS_TEST_TMPDIR/parity"
  mkdir -p "$root/web"
  printf '%s\n' "import { runArgv, parseRunList } from './x.js'; runArgv({});" > "$root/web/batch.js"
  scan "$BATCH" "$root"
  [ "$status" -eq 0 ]
  [[ "$output" == *batch.js:runArgv* ]]
  [[ "$output" == *batch.js:parseRunList* ]]
}

@test "parity: the two batch_page.js exemptions still hold" {
  [[ "$LANE_EXEMPT" == *"/prs/batch_page.js:"* ]]
  [[ "$LANE_EXEMPT" == *"/web/public/batch_page.js:"* ]]
  scan "$LANES" "${VIEWS[@]}"
  [ "$status" -eq 0 ]
  [[ "$output" == *"/prs/batch_page.js:"* ]]
  run bash -c "printf '%s\n' \"\$1\" | grep -vE '$LANE_EXEMPT' | grep ." _ "$output"
  if [[ "$status" -ne 1 ]]; then
    echo "$OWNER:" >&2
    echo "$output" >&2
    return 1
  fi
}
