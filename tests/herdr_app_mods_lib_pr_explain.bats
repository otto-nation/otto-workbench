#!/usr/bin/env bats
# Pure unit tests for _lib/pr_explain.js.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/_lib/pr_explain.js ai/herdr/app/mods/_lib/focus_expand.js

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
}
teardown() { common_teardown; }

_js() {
  run node --input-type=module -e "
    const m = await import('$REPO_ROOT/ai/herdr/app/mods/_lib/pr_explain.js');
    process.stdout.write(JSON.stringify($1));
  "
}

@test "explainArgv builds the pr explain --json --out command" {
  _js 'm.explainArgv(42, "/wt/repo", "/rev/explain-o--r-42/explain.json")'
  [ "$status" -eq 0 ]
  [ "$output" = '["pr","--repo-dir","/wt/repo","--pr","42","explain","--json","--out","/rev/explain-o--r-42/explain.json"]' ]
}

@test "explainCachePath builds deterministic path and rejects traversal or invalid inputs" {
  _js '[
    m.explainCachePath("/home/u/.local/state/workbench/reviews/", "otto-nation/demo.app", 42),
    m.explainCachePath("relative/root", "o/r", 42),
    m.explainCachePath("/rev", "../evil", 42),
    m.explainCachePath("/rev", "o/..", 42),
    m.explainCachePath("/rev", "o/r", 0),
    m.explainCachePath("/rev", "o/r", "abc"),
    m.explainCachePath("/rev", "o/r", true)
  ]'
  [ "$status" -eq 0 ]
  [ "$output" = '["/home/u/.local/state/workbench/reviews/explain-otto-nation--demo.app-42/explain.json",null,null,null,null,null,null]' ]
}

@test "parseExplainResult accepts valid schema-1 JSON and rejects malformed payloads" {
  _js '(() => {
    const good = JSON.stringify({
      schema: 1, repo: "o/r", number: 42, head_sha: "abc1234", model: "xai/grok-4.6",
      generated_at: "2026-12-14T12:00:00Z", tldr: "One sentence.",
      before: ["Old flow."], after: ["New flow."],
    });
    const badSchema = JSON.stringify({ schema: 2, tldr: "x", before: ["a"], after: ["b"] });
    const emptyBullets = JSON.stringify({ schema: 1, tldr: "x", before: [], after: ["b"] });
    const tooMany = JSON.stringify({
      schema: 1, tldr: "x", before: ["a","b","c","d","e","f"], after: ["b"],
    });
    const blankBullet = JSON.stringify({ schema: 1, tldr: "x", before: ["  "], after: ["b"] });
    return [
      m.parseExplainResult(good),
      m.parseExplainResult(badSchema).ok,
      m.parseExplainResult(emptyBullets).ok,
      m.parseExplainResult("{").ok,
      m.parseExplainResult(tooMany).ok,
      m.parseExplainResult(blankBullet).ok,
    ];
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '[{"ok":true,"doc":{"schema":1,"repo":"o/r","number":42,"head_sha":"abc1234","model":"xai/grok-4.6","generated_at":"2026-12-14T12:00:00Z","tldr":"One sentence.","before":["Old flow."],"after":["New flow."]}},false,false,false,false,false]' ]
}

@test "explainViewState distinguishes empty, fresh, and stale head_sha" {
  _js '(() => {
    const doc = { head_sha: "aaaa11112222", tldr: "T", before: ["B"], after: ["A"] };
    return [
      m.explainViewState({ doc: null, headSha: "aaaa11112222" }).kind,
      m.explainViewState({ doc, headSha: "aaaa11112222" }).kind,
      m.explainViewState({ doc, headSha: "bbbb33334444" }),
    ];
  })()'
  [ "$status" -eq 0 ]
  [[ "$output" == '["empty","fresh",{"kind":"stale"'* ]]
  [[ "$output" == *'aaaa111'* ]]
  [[ "$output" == *'bbbb333'* ]]
}

@test "explainButtonState gates on pr-explain feature, checkout, and running state with action-only labels" {
  _js '[
    m.explainButtonState({ features: [], repoDir: "/wt", running: false, hasDoc: false }),
    m.explainButtonState({ features: ["pr-explain"], repoDir: null, running: false, hasDoc: false }),
    m.explainButtonState({ features: ["pr-explain"], repoDir: "/wt", running: true, hasDoc: false }),
    m.explainButtonState({ features: ["pr-explain"], repoDir: "/wt", running: false, hasDoc: false }),
    m.explainButtonState({ features: ["pr-explain"], repoDir: "/wt", running: false, hasDoc: true })
  ]'
  [ "$status" -eq 0 ]
  [[ "$output" == *'"enabled":false,"label":"Generate","reason":"Update pr on this machine to explain PRs (otto-workbench sync)"'* ]]
  [[ "$output" == *'"enabled":false,"label":"Generate","reason":"No checkout for this repo"'* ]]
  [[ "$output" == *'"enabled":false,"label":"Generate","reason":null'* ]]
  [[ "$output" == *'"enabled":true,"label":"Generate","reason":null'* ]]
  [[ "$output" == *'"enabled":true,"label":"Regenerate","reason":null'* ]]
}

@test "renderExplainMarkdown renders TL;DR, Before, and After sections" {
  _js 'm.renderExplainMarkdown({ tldr: "Locks refresh.", before: ["Raced."], after: ["Serialized."] })'
  [ "$status" -eq 0 ]
  [[ "$output" == *'Locks refresh.'* ]]
  [[ "$output" == *'**Before**'* ]]
  [[ "$output" == *'- Raced.'* ]]
  [[ "$output" == *'**After**'* ]]
  [[ "$output" == *'- Serialized.'* ]]
}

@test "explainErrorMessage maps outdated, non-zero exit with and without lastLine, and fallback" {
  _js '[
    m.explainErrorMessage({kind:"outdated"}),
    m.explainErrorMessage({exitCode:2,lastLine:"pr: error: argument cmd: invalid choice: \"explain\""}),
    m.explainErrorMessage({exitCode:1,lastLine:"pr explain: model returned nothing"}),
    m.explainErrorMessage({exitCode:2,lastLine:"  "}),
    m.explainErrorMessage({exitCode:null,lastLine:""}),
    m.explainErrorMessage({kind:"bad-json",message:"incomplete explanation"}),
    m.explainErrorMessage(null)
  ]'
  [ "$status" -eq 0 ]
  [ "$output" = '["Update pr on this machine to explain PRs (otto-workbench sync).","Update pr on this machine to explain PRs (otto-workbench sync).","Explaining PR failed (exit 1): pr explain: model returned nothing","Explaining PR failed (exit 2).","Explaining PR ended unexpectedly.","incomplete explanation","Could not explain PR."]' ]
}
