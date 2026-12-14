#!/usr/bin/env bats
# Tests for ai/herdr/app/mods/_lib/compact.js — view mode, rail, compact sections.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/_lib/*.js

setup() { load 'test_helper'; common_setup; }
teardown() { common_teardown; }

# $1 = JS expression over compact.js and groupColumns. Prints JSON.
_js() {
  run node --input-type=module -e "
    const m = await import('$REPO_ROOT/ai/herdr/app/mods/_lib/compact.js');
    const { groupColumns } = await import('$REPO_ROOT/ai/herdr/app/mods/_lib/columns.js');
    const { viewOf, compactSections, shellOf, railMaxW } = m;
    const { LAYOUT } = await import('$REPO_ROOT/ai/herdr/app/mods/_lib/tokens.js');
    process.stdout.write(JSON.stringify(eval($(node_body_read 1))));
  " -- "$(node_body "$1")"
}

@test "viewOf: narrow is compact, wide is board" {
  _js '({a:viewOf(400),b:viewOf(900),c:viewOf(undefined)})'
  [ "$status" -eq 0 ]
  jq -e '.a=="compact" and .b=="board" and .c=="board"' <<<"$output"
}

@test "railMaxW is LAYOUT.colMax so a compact split is not 50/50" {
  _js '({a:railMaxW(), b:LAYOUT.colMax})'
  [ "$status" -eq 0 ]
  jq -e '.a==.b and .a==400' <<<"$output"
}

@test "shellOf: panel fills with detail; fullscreen splits; no PR keeps the list" {
  _js '({a:shellOf(400,false),b:shellOf(400,true),c:shellOf(900,false),d:shellOf(900,true),e:shellOf(400,true,{fullscreen:true}),f:shellOf(900,true,{fullscreen:true}),g:shellOf(undefined,false),h:shellOf(undefined,true)})'
  [ "$status" -eq 0 ]
  jq -e '.a=="rail" and .b=="detail" and .c=="board" and .d=="detail" and .e=="rail" and .f=="board-split" and .g=="board" and .h=="detail"' <<<"$output"
}

@test "shellOf: expanded fullscreen is detail, not a split" {
  _js '({a:shellOf(900,true,{fullscreen:true,expanded:true}),b:shellOf(400,true,{fullscreen:true,expanded:true}),c:shellOf(900,true,{fullscreen:true,expanded:false}),d:shellOf(400,false,{fullscreen:true,expanded:true})})'
  [ "$status" -eq 0 ]
  jq -e '.a=="detail" and .b=="detail" and .c=="board-split" and .d=="rail"' <<<"$output"
}

@test "compactSections: Review Ready, Needs My Review, then Open lead; the rest keep board order; Mine's lanes are untouched" {
  _js '(() => {
    const g = (key) => ({ key, label: key, items: [{ n: 1 }] });
    const team = ["open","needs-my-review","in-queue","in-progress","review-ready","reviewed","landed"].map(g);
    const mine = ["has-conflicts","in-queue","approved","merged"].map(g);
    return { team: compactSections(team).map((s) => s.key), mine: compactSections(mine).map((s) => s.key) };
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '{"team":["review-ready","needs-my-review","open","in-queue","in-progress","reviewed","landed"],"mine":["has-conflicts","in-queue","approved","merged"]}' ]
}

@test "compactSections: drops empty groups" {
  _js 'compactSections([{key:"open",label:"Open",items:[{n:1}]},{key:"landed",label:"Landed",items:[]}])'
  [ "$status" -eq 0 ]
  jq -e 'length==1 and .[0].key=="open" and .[0].count==1 and (.[0].items|length)==1 and .[0].status=="ready" and .[0].batch==null' <<<"$output"
}

@test "compactSections: keeps an empty group that is loading or failed, with its status and message" {
  _js 'compactSections([{key:"has-comments",label:"Has Comments",items:[],status:"loading",message:"Loading comments…",batch:null},{key:"landed",label:"Landed",items:[]}])'
  [ "$status" -eq 0 ]
  [ "$output" = '[{"key":"has-comments","label":"Has Comments","count":0,"items":[],"batch":null,"status":"loading","message":"Loading comments…"}]' ]
}

@test "groupColumns: buckets by colOf and ignores unknown keys" {
  _js 'groupColumns([{n:1},{n:2},{n:3}], (p)=>p.n===1?"open":p.n===2?"landed":"nope", [{key:"open",label:"Open"},{key:"landed",label:"Landed"}])'
  [ "$status" -eq 0 ]
  jq -e 'length==2 and .[0].items[0].n==1 and .[1].items[0].n==2 and ([.[].items[]]|length)==2' <<<"$output"
}
