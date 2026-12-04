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

@test "expandButtonState disables without a checkout" {
  _js 'm.expandButtonState({rawInput:"auth",features:["focus-expand"],repoDir:null})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"enabled":false,"label":"Expand","reason":"No checkout for this repo"}' ]
}

@test "expandButtonState disables on empty input" {
  _js 'm.expandButtonState({rawInput:"  ",features:["focus-expand"],repoDir:"/w"})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"enabled":false,"label":"Expand","reason":null}' ]
}

@test "expandButtonState disables while expanding with an action-only label" {
  _js 'm.expandButtonState({rawInput:"auth",expanding:true,features:["focus-expand"],repoDir:"/w",mode:"expanding"})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"enabled":false,"label":"Expand","reason":null}' ]
}

@test "expandButtonState labels Re-expand when already expanded" {
  _js 'm.expandButtonState({rawInput:"auth",features:["focus-expand"],repoDir:"/w",mode:"expanded"})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"enabled":true,"label":"Re-expand","reason":null}' ]
}

@test "expandButtonState enables Expand on raw non-empty text" {
  _js 'm.expandButtonState({rawInput:"auth",features:["focus-expand"],repoDir:"/w",mode:"raw"})'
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
