#!/usr/bin/env bats
# Tests for the shared filter primitives every Herdr list panel draws.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/_lib/filter_core.js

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
    import * as f from '$REPO_ROOT/ai/herdr/app/mods/_lib/filter_core.js';
    const out = (v) => process.stdout.write(JSON.stringify(v));
    $1
  "
}

@test "matchesText requires every term to hit some field" {
  _js 'out([f.matchesText(["Alpha plan", "feat/x"], "plan"), f.matchesText(["Alpha plan"], "plan gone"), f.matchesText(["A"], "")])'
  [ "$status" -eq 0 ]
  [ "$output" = '[true,false,true]' ]
}

@test "filterBarModel counts query, flags and tags; emptyLabel names the query" {
  _js '
    const tags = [{ text: "r", action: "repo:r", excluded: false }];
    const m = f.filterBarModel({
      facets: [], tags, query: "foo", clearAction: "clear:x", activeFlagCount: 1,
      emptyLabel: "None", matchNoun: "plans",
    });
    const idle = f.filterBarModel({ emptyLabel: "None", matchNoun: "plans" });
    out([m.count, m.clear, m.queryActive, m.emptyLabel, idle.clear, idle.emptyLabel]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[3,"clear:x",true,"No plans match \"foo\"",null,"None"]' ]
}

@test "facetOptions and valueTags pin include then exclude" {
  _js '
    const opts = f.facetOptions("repo", ["A", "B"], ["a"], ["b"]);
    out([opts.map((o) => [o.value, o.state, o.include, o.exclude]), f.valueTags(opts, "not ")]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[[["a","include","repo:a","not-repo:a"],["b","exclude","repo:b","not-repo:b"]],[{"text":"A","action":"repo:a","excluded":false},{"text":"not B","action":"not-repo:b","excluded":true}]]' ]
}

@test "filterBarModel enables clear for active flags only when clearFlags is true" {
  _js '
    const off = f.filterBarModel({ clearAction: "clear:x", activeFlagCount: 1 });
    const on = f.filterBarModel({ clearAction: "clear:x", activeFlagCount: 1, clearFlags: true });
    out([off.clear, on.clear]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[null,"clear:x"]' ]
}

@test "hasChipsRow opens the row when clear is set without tags or query" {
  _js '
    const idle = f.filterBarModel({ emptyLabel: "None" });
    const onlyClear = { tags: [], queryActive: false, clear: "clear:x" };
    out([f.hasChipsRow(idle), f.hasChipsRow(onlyClear)]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[false,true]' ]
}

@test "machineFiltersOf and withMachineFilters scope filter state per machine without cross-host bleed" {
  _js '
    const defaults = { query: "", finished: false };
    const a = f.withMachineFilters({}, "hostA", { query: "x", finished: true });
    const b = f.machineFiltersOf(a, "hostB", defaults);
    const legacy = f.machineFiltersOf({ query: "old", finished: true }, "hostA", defaults);
    out([f.machineFiltersOf(a, "hostA", defaults), b, legacy]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[{"query":"x","finished":true},{"query":"","finished":false},{"query":"","finished":false}]' ]
}

@test "applyFacetAction toggles include and drops the other list" {
  _js '
    const maps = { includeOf: { repo: "repos" }, excludeOf: { "not-repo": "excludeRepos" }, otherOf: { repo: "excludeRepos", "not-repo": "repos" } };
    const a = f.applyFacetAction({ repos: [], excludeRepos: ["x"] }, "repo:x", maps);
    const b = f.applyFacetAction({ repos: ["x"], excludeRepos: [] }, "not-repo:x", maps);
    const c = f.applyFacetAction({ repos: [] }, "query:x", maps);
    out([a, b, c]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[{"repos":["x"],"excludeRepos":[]},{"repos":[],"excludeRepos":["x"]},null]' ]
}
