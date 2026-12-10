#!/usr/bin/env bats
# Tests for herdr-app PRs board focus-expand helpers.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/_lib/*.js

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
}

teardown() {
  common_teardown
}

_js() {
  run node --input-type=module -e "
    const m = await import('$REPO_ROOT/ai/herdr/app/mods/_lib/focus_expand.js');
    process.stdout.write(JSON.stringify($1));
  "
}

@test "focusArgv trims text and pins --pr before the subcommand" {
  _js 'm.focusArgv(7, "/w", "  auth races  ")'
  [ "$status" -eq 0 ]
  [ "$output" = '["pr","--repo-dir","/w","--pr","7","focus","--focus","auth races","--json"]' ]
}

@test "focusArgv appends --out with the given path last" {
  _js 'm.focusArgv(7, "/w", "auth", "/r/focus-3/focus.json")'
  [ "$status" -eq 0 ]
  [ "$output" = '["pr","--repo-dir","/w","--pr","7","focus","--focus","auth","--json","--out","/r/focus-3/focus.json"]' ]
}

@test "focusArgv leaves --out off when no path is given" {
  _js '[m.focusArgv(7, "/w", "auth"), m.focusArgv(7, "/w", "auth", "")].map((a) => a.includes("--out"))'
  [ "$status" -eq 0 ]
  [ "$output" = '[false,false]' ]
}

@test "focusOutPath puts one directory per request under the reviews root" {
  _js '[m.focusOutPath("/home/u/.local/state/reviews", 3), m.focusOutPath("/r/", "7"), m.focusOutPath("/r", 3) === m.focusOutPath("/r", 4)]'
  [ "$status" -eq 0 ]
  [ "$output" = '["/home/u/.local/state/reviews/focus-3/focus.json","/r/focus-7/focus.json",false]' ]
}

@test "focusOutPath is null for an unknown root or an unsafe request id" {
  _js '[m.focusOutPath("", 1), m.focusOutPath(null, 1), m.focusOutPath("relative/r", 1), m.focusOutPath("/r", "../x"), m.focusOutPath("/r", ""), m.focusOutPath("/r", undefined)]'
  [ "$status" -eq 0 ]
  [ "$output" = '[null,null,null,null,null,null]' ]
}

@test "expandErrorMessage reports a terminal's exit code and last output line" {
  _js '[m.expandErrorMessage({exitCode:1,lastLine:"pr focus: model returned nothing"}), m.expandErrorMessage({exitCode:2,lastLine:"  "}), m.expandErrorMessage({exitCode:null,lastLine:""})]'
  [ "$status" -eq 0 ]
  [ "$output" = '["Expanding focus failed (exit 1): pr focus: model returned nothing","Expanding focus failed (exit 2).","Expanding focus ended unexpectedly."]' ]
}

@test "expandErrorMessage maps an old pr to the update hint" {
  _js '[m.expandErrorMessage({kind:"outdated"}), m.expandErrorMessage({exitCode:2,lastLine:"pr: error: argument cmd: invalid choice: \"focus\""}), m.expandErrorMessage({exitCode:2,lastLine:"pr focus: error: unrecognized arguments: --out /x"})]'
  [ "$status" -eq 0 ]
  [ "$output" = '["Update pr on this machine to expand focus (otto-workbench sync).","Update pr on this machine to expand focus (otto-workbench sync).","Update pr on this machine to expand focus (otto-workbench sync)."]' ]
}

@test "expandErrorMessage passes a parse or read failure through" {
  _js '[m.expandErrorMessage({kind:"bad-json",message:"missing focus"}), m.expandErrorMessage({kind:"exec",message:"cat exited 1"}), m.expandErrorMessage(null)]'
  [ "$status" -eq 0 ]
  [ "$output" = '["missing focus","cat exited 1","Could not expand focus."]' ]
}

@test "there is no expansion deadline: no timeout export and no timed-out message" {
  _js '[Object.keys(m).filter((k) => /timeout/i.test(k)), m.expandErrorMessage({kind:"timeout"}), m.expandErrorMessage({kind:"timeout",message:"x"})]'
  [ "$status" -eq 0 ]
  [ "$output" = '[[],"Could not expand focus.","x"]' ]
  run grep -rn "EXPAND_TIMEOUT_MS" "$REPO_ROOT/ai/herdr"
  [ "$status" -eq 1 ]
  run grep -in "timed out" "$REPO_ROOT/ai/herdr/app/mods/_lib/focus_expand.js"
  [ "$status" -eq 1 ]
}

@test "parseExpandResult accepts schema 1 focus and model" {
  _js 'm.parseExpandResult(JSON.stringify({schema:1,focus:"Auth races\\nCheck.",model:"opus"}))'
  [ "$status" -eq 0 ]
  [ "$output" = '{"ok":true,"focus":"Auth races\\nCheck.","model":"opus"}' ]
}

@test "parseExpandResult rejects bad schema, missing focus, and non-JSON" {
  _js '[m.parseExpandResult(JSON.stringify({schema:2,focus:"x"})).ok,m.parseExpandResult(JSON.stringify({schema:1})).ok,m.parseExpandResult("not-json").ok]'
  [ "$status" -eq 0 ]
  [ "$output" = '[false,false,false]' ]
}

@test "resolveLaunchFocus: empty input never expands" {
  _js 'm.resolveLaunchFocus(m.initialFocusState(), "  ", ["focus-expand"])'
  [ "$status" -eq 0 ]
  [ "$output" = '{"focus":"","expandFocus":false}' ]
}

@test "resolveLaunchFocus: raw with the feature auto-expands" {
  _js 'm.resolveLaunchFocus({mode:"raw",source:"auth"}, "auth", ["focus-expand"])'
  [ "$status" -eq 0 ]
  [ "$output" = '{"focus":"auth","expandFocus":true}' ]
}

@test "resolveLaunchFocus: raw without the feature stays verbatim" {
  _js 'm.resolveLaunchFocus({mode:"raw",source:"auth"}, "auth", [])'
  [ "$status" -eq 0 ]
  [ "$output" = '{"focus":"auth","expandFocus":false}' ]
}

@test "resolveLaunchFocus: expanded matching source uses expanded text" {
  _js 'm.resolveLaunchFocus({mode:"expanded",source:"auth",text:"Auth races\\nCheck."}, "auth", ["focus-expand"])'
  [ "$status" -eq 0 ]
  [ "$output" = '{"focus":"Auth races\\nCheck.","expandFocus":false}' ]
}

@test "resolveLaunchFocus: expanded with stale source falls back to raw" {
  _js 'm.resolveLaunchFocus({mode:"expanded",source:"auth",text:"old"}, "locks", ["focus-expand"])'
  [ "$status" -eq 0 ]
  [ "$output" = '{"focus":"locks","expandFocus":true}' ]
}

@test "resolveLaunchFocus: original matching source skips expansion" {
  _js 'm.resolveLaunchFocus({mode:"original",source:"auth"}, "auth", ["focus-expand"])'
  [ "$status" -eq 0 ]
  [ "$output" = '{"focus":"auth","expandFocus":false}' ]
}

@test "expandButtonState disables without the feature" {
  _js 'm.expandButtonState({rawInput:"auth",features:[],repoDir:"/w"})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"enabled":false,"label":"Expand","reason":"Update pr on this machine to expand focus (otto-workbench sync)"}' ]
}

@test "expandButtonState disables when either focus feature is missing" {
  _js '[["focus-expand"],["focus-out"]].map((f) => m.expandButtonState({rawInput:"auth",features:f,repoDir:"/w"}))'
  [ "$status" -eq 0 ]
  [ "$output" = '[{"enabled":false,"label":"Expand","reason":"Update pr on this machine to expand focus (otto-workbench sync)"},{"enabled":false,"label":"Expand","reason":"Update pr on this machine to expand focus (otto-workbench sync)"}]' ]
}

@test "expandButtonState disables without a checkout" {
  _js 'm.expandButtonState({rawInput:"auth",features:["focus-expand","focus-out"],repoDir:null})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"enabled":false,"label":"Expand","reason":"No checkout for this repo"}' ]
}

@test "expandButtonState disables on empty input" {
  _js 'm.expandButtonState({rawInput:"  ",features:["focus-expand","focus-out"],repoDir:"/w"})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"enabled":false,"label":"Expand","reason":null}' ]
}

@test "expandButtonState is disabled and reads Expanding… while expanding" {
  _js 'm.expandButtonState({rawInput:"auth",expanding:true,features:["focus-expand","focus-out"],repoDir:"/w",mode:"expanding"})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"enabled":false,"label":"Expanding…","reason":null}' ]
}

@test "lastOutputLine is the last non-blank line, trimmed" {
  _js '[m.lastOutputLine("a\n  pr focus: boom  \n\n"),m.lastOutputLine("\n \n"),m.lastOutputLine(null)]'
  [ "$status" -eq 0 ]
  [ "$output" = '["pr focus: boom","",""]' ]
}

@test "expandButtonState labels Re-expand when already expanded" {
  _js 'm.expandButtonState({rawInput:"auth",features:["focus-expand","focus-out"],repoDir:"/w",mode:"expanded"})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"enabled":true,"label":"Re-expand","reason":null}' ]
}

@test "expandButtonState enables Expand on raw non-empty text" {
  _js 'm.expandButtonState({rawInput:"auth",features:["focus-expand","focus-out"],repoDir:"/w",mode:"raw"})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"enabled":true,"label":"Expand","reason":null}' ]
}

@test "onFocusInputChange clears expanded state when the text changes" {
  _js 'm.onFocusInputChange({mode:"expanded",source:"auth",text:"Auth",model:"opus",error:null}, "locks")'
  [ "$status" -eq 0 ]
  [ "$output" = '{"mode":"raw","source":"locks","text":null,"model":null,"error":null}' ]
}

@test "resolveLaunchFocus treats a non-string input as empty" {
  _js 'm.resolveLaunchFocus(m.initialFocusState(), Object.create(null), ["focus-expand"])'
  [ "$status" -eq 0 ]
  [ "$output" = '{"focus":"","expandFocus":false}' ]
}

@test "onFocusInputChange keeps expanded state when the text is unchanged" {
  _js 'm.onFocusInputChange({mode:"expanded",source:"auth",text:"Auth",model:"opus",error:null}, " auth ")'
  [ "$status" -eq 0 ]
  [ "$output" = '{"mode":"expanded","source":"auth","text":"Auth","model":"opus","error":null}' ]
}
