#!/usr/bin/env bats
# Tests for ai/herdr/app/mods/_lib/history.js — review history view model.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/_lib/*.js

setup() { load 'test_helper'; common_setup; }
teardown() { common_teardown; }

# $1 = JS expression over history.js exports. Prints JSON.
_js() {
  run node --input-type=module -e "
    const m = await import('$REPO_ROOT/ai/herdr/app/mods/_lib/history.js');
    const { historyRows, relativeTime, formatTokens, runKey, toggleOpen, toggleHistory, primaryRun, listRows, readingKeyOf, emptyHistoryText, ownRun, runMachine, runAt } = m;
    const now = Date.parse('2026-08-18T14:00:00Z');
    const iso = (ms) => new Date(ms).toISOString();
    const run = (over={}) => ({
      stamp: 's1', review_file: '/r.md', structured: true,
      head_sha: 'abcdef1234567890', reviewed_at: '2026-08-18T13:00:00Z',
      verdict: 'approve', findings: {must_fix:2,should_fix:1,nit:3,idiom:0,total:6},
      status: 'complete', cost_usd: 0.42, input_tokens: 20000, output_tokens: 11000,
      post: {event:'comment', posted_at:'', review_id:1, sha_drifted:false}, ...over,
    });
    process.stdout.write(JSON.stringify(eval($(node_body_read 1))));
  " -- "$(node_body "$1")"
}

@test "post labels: pending, comment, approve, requested_changes, dismissed, unposted, unknown, empty" {
  _js 'historyRows([run({post:{event:"pending"}}),run({post:{event:"comment"}}),run({post:{event:"approve"}}),run({post:{event:"requested_changes"}}),run({post:{event:"dismissed"}}),run({post:null}),run({post:{event:"other"}}),run({post:{event:""}})], now).map(r=>r.post.label)'
  [ "$status" -eq 0 ]
  jq -e '.==["draft on GitHub — only you can see it","published as comment","approved","changes requested","dismissed","unposted","posted","posted"]' <<<"$output"
}

@test "structured:false blanks verdict/sha/cost; findingsText is details not recorded" {
  _js 'historyRows([run({structured:false,verdict:"approve",head_sha:"abcdef1",cost_usd:1,findings:{must_fix:1}})], now)[0]'
  [ "$status" -eq 0 ]
  jq -e '.verdict=="" and .shortSha=="" and .costText=="" and .findingsText=="details not recorded" and .structured==false' <<<"$output"
}

@test "zero findings is no findings; counts join with middot; cost and sha" {
  _js '({a:historyRows([run({findings:{must_fix:0,should_fix:0,nit:0,idiom:0}})],now)[0].findingsText,b:historyRows([run()],now)[0]})'
  [ "$status" -eq 0 ]
  jq -e '.a=="no findings" and .b.findingsText=="2 must-fix · 1 should-fix · 3 nit" and .b.costText=="$0.42 · 31k tok" and .b.shortSha=="abcdef1" and .b.reviewFile=="/r.md"' <<<"$output"
}

@test "findingsText: declined findings are named; all, some, none, and a run without the key" {
  _js '({all:historyRows([run({findings:{must_fix:0,should_fix:1,nit:6,idiom:0},declined:{should_fix:1}})],now)[0].findingsText,mixed:historyRows([run({findings:{must_fix:0,should_fix:0,nit:3,idiom:0},declined:{nit:1}})],now)[0].findingsText,none:historyRows([run({findings:{must_fix:1,should_fix:0,nit:0,idiom:0},declined:{must_fix:0,should_fix:0,nit:0,idiom:0}})],now)[0].findingsText,missing:historyRows([run({findings:{should_fix:2}})],now)[0].findingsText,nullKey:historyRows([run({findings:{should_fix:2},declined:null})],now)[0].findingsText})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"all":"1 should-fix (declined) · 6 nit","mixed":"3 nit (1 declined)","none":"1 must-fix","missing":"2 should-fix","nullKey":"2 should-fix"}' ]
}

@test "findingsText: negative or NaN declined counts are ignored" {
  _js '({neg:historyRows([run({findings:{should_fix:2},declined:{should_fix:-1}})],now)[0].findingsText,nan:historyRows([run({findings:{should_fix:2},declined:{should_fix:"x"}})],now)[0].findingsText})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"neg":"2 should-fix","nan":"2 should-fix"}' ]
}

@test "formatTokens: 0, 999, 1000, 31k, 1.2M" {
  _js '({a:formatTokens(0),b:formatTokens(999),c:formatTokens(1000),d:formatTokens(31000),e:formatTokens(1200000)})'
  [ "$status" -eq 0 ]
  jq -e '.a=="0" and .b=="999" and .c=="1k" and .d=="31k" and .e=="1.2M"' <<<"$output"
}

@test "relativeTime: 59s, 60s, 59m, 24h, 8d, future, garbage" {
  _js '({a:relativeTime(iso(now-59000),now),b:relativeTime(iso(now-60000),now),c:relativeTime(iso(now-59*60000),now),d:relativeTime(iso(now-24*3600000),now),e:relativeTime(iso(now-8*86400000),now),f:relativeTime(iso(now+60000),now),g:relativeTime("nope",now)})'
  [ "$status" -eq 0 ]
  jq -e '.a=="just now" and .b=="1m ago" and .c=="59m ago" and .d=="1d ago" and .e=="8d ago" and .f=="just now" and .g==""' <<<"$output"
}

@test "unparseable reviewed_at falls back to stamp; newest first; input not mutated" {
  _js '(() => { const r=[run({stamp:"old",reviewed_at:"2026-08-18T10:00:00Z"}),run({stamp:"new",reviewed_at:"2026-08-18T13:00:00Z"})]; const snap=JSON.stringify(r); const rows=historyRows(r,now); const garbage=historyRows([run({stamp:"STAMP",reviewed_at:"nope"})],now); return {order:rows.map(x=>x.stamp),when:garbage[0].when,kept:JSON.stringify(r)===snap}; })()'
  [ "$status" -eq 0 ]
  jq -e '.order==["new","old"] and .when=="STAMP" and .kept' <<<"$output"
}

@test "post status and healthStatus: comment/approve/requested_changes/dismissed/null/other/empty; partial/error/ok" {
  _js '({post:historyRows([run({post:{event:"pending"}}),run({post:{event:"comment"}}),run({post:{event:"approve"}}),run({post:{event:"requested_changes"}}),run({post:{event:"dismissed"}}),run({post:null}),run({post:{event:"other"}}),run({post:{event:""}})], now).map(r=>r.post.status),health:[historyRows([run({status:"partial"})],now)[0].healthStatus,historyRows([run({status:"error"})],now)[0].healthStatus,historyRows([run()],now)[0].healthStatus]})'
  [ "$status" -eq 0 ]
  jq -e '.post==["warn","none","pass","warn","none","none","none","none"] and .health==["warn","fail",null]' <<<"$output"
}

@test "health: Partial, Error, ok; missing post is unposted" {
  _js '({a:historyRows([run({status:"partial"})],now)[0].health,b:historyRows([run({status:"error"})],now)[0].health,c:historyRows([run()],now)[0].health,d:historyRows([run({post:undefined})],now)[0].post.label,e:historyRows([run()],now)[0].when})'
  [ "$status" -eq 0 ]
  jq -e '.a=="Partial" and .b=="Error" and .c=="ok" and .d=="unposted" and .e=="1h ago"' <<<"$output"
}

@test "runKey of a live run is non-empty and changes with reviewed_at; archived is stamp" {
  _js '({live:runKey(run({stamp:"",reviewed_at:"2026-08-18T13:00:00Z"})),later:runKey(run({stamp:"",reviewed_at:"2026-08-18T14:00:00Z"})),none:runKey(run({stamp:"",reviewed_at:"",started_at:""})),started:runKey(run({stamp:"",reviewed_at:"",started_at:"2026-08-18T12:00:00Z"})),archived:runKey(run({stamp:"s1"}))})'
  [ "$status" -eq 0 ]
  jq -e '.live=="live@2026-08-18T13:00:00Z" and .later=="live@2026-08-18T14:00:00Z" and .live!=.later and (.live|length)>0 and .none=="live" and .started=="live@2026-08-18T12:00:00Z" and .archived=="s1"' <<<"$output"
}

@test "toggleOpen opens with load, same key closes; rows carry key" {
  _js '({a:toggleOpen(null,"live@t"),b:toggleOpen("live@t","live@t"),c:toggleOpen("a","b"),keys:historyRows([run({stamp:"",reviewed_at:"2026-08-18T13:00:00Z"}),run({stamp:"arch",reviewed_at:"2026-08-17T13:00:00Z"})],now).map(r=>r.key)})'
  [ "$status" -eq 0 ]
  jq -e '.a.open=="live@t" and .a.load==true and .b.open==null and .b.load==false and .c.open=="b" and .c.load==true and .keys==["live@2026-08-18T13:00:00Z","arch"]' <<<"$output"
}

@test "modelsText carries the models a run recorded, blank when none or not structured" {
  _js '({a:historyRows([run({models:"group claude-sonnet-5-5 (medium)"})],now)[0].modelsText,b:historyRows([run()],now)[0].modelsText,c:historyRows([run({structured:false,models:"x"})],now)[0].modelsText})'
  [ "$status" -eq 0 ]
  jq -e '.a=="group claude-sonnet-5-5 (medium)" and .b=="" and .c==""' <<<"$output"
}

@test "toggleHistory opens the stack when leaving files or batch; toggles on review" {
  _js '({files:toggleHistory("files",true),batch:toggleHistory("batch",false),on:toggleHistory("review",false),off:toggleHistory("review",true)})'
  [ "$status" -eq 0 ]
  jq -e '.files.tab=="review" and .files.historyOpen and .batch.tab=="review" and .batch.historyOpen and .on.tab=="review" and .on.historyOpen and .off.tab=="review" and (.off.historyOpen|not)' <<<"$output"
}

@test "toggleHistory from description or explain switches to review with history open" {
  _js '({description:toggleHistory("description",false),explain:toggleHistory("explain",true)})'
  [ "$status" -eq 0 ]
  jq -e '.description.tab=="review" and .description.historyOpen and .explain.tab=="review" and .explain.historyOpen' <<<"$output"
}

@test "primaryRun is the first (newest) row, or null" {
  _js '({a:primaryRun(historyRows([run({stamp:"old",reviewed_at:"2026-08-18T10:00:00Z"}),run({stamp:"new",reviewed_at:"2026-08-18T13:00:00Z"})],now)).stamp,b:primaryRun([]),c:primaryRun(null),d:primaryRun(undefined)})'
  [ "$status" -eq 0 ]
  jq -e '.a=="new" and .b==null and .c==null and .d==null' <<<"$output"
}

@test "listRows: History off is the latest card; History on is the stack; empty stays empty" {
  _js '(() => {
    const old = run({stamp:"old",reviewed_at:"2026-08-18T10:00:00Z"});
    const neu = run({stamp:"new",reviewed_at:"2026-08-18T13:00:00Z"});
    const rows = historyRows([old, neu], now);
    return {
      off: listRows(rows, false).map(r => r.stamp),
      on: listRows(rows, true).map(r => r.stamp),
      empty: listRows([], false),
      none: listRows(null, true),
    };
  })()'
  [ "$status" -eq 0 ]
  jq -e '.off==["new"] and .on==["new","old"] and .empty==[] and .none==[]' <<<"$output"
}

@test "readingKeyOf keeps a live pick only while that key is still a row; missing pick stays closed" {
  _js '(() => {
    const old = run({stamp:"old",reviewed_at:"2026-08-18T10:00:00Z"});
    const live = run({stamp:"",reviewed_at:"2026-08-18T13:00:00Z"});
    const archived = run({stamp:"s1",reviewed_at:"2026-08-18T13:00:00Z"});
    const withLive = historyRows([old, live], now);
    const afterRerun = historyRows([old, archived], now);
    const liveKey = runKey(live);
    return {
      keep: readingKeyOf(withLive, liveKey),
      stale: readingKeyOf(afterRerun, liveKey),
      closed: readingKeyOf(afterRerun, null),
      empty: readingKeyOf([], "s1"),
      none: readingKeyOf(null, null),
    };
  })()'
  [ "$status" -eq 0 ]
  jq -e '.keep=="live@2026-08-18T13:00:00Z" and .stale==null and .closed==null and .empty==null and .none==null' <<<"$output"
}

@test "emptyHistoryText: none and absent say no reviews yet" {
  _js '[emptyHistoryText(null), emptyHistoryText(undefined), emptyHistoryText("")]'
  [ "$status" -eq 0 ]
  jq -e '.==["No reviews yet","No reviews yet","No reviews yet"]' <<<"$output"
}

@test "emptyHistoryText: a GitHub review state says it was reviewed elsewhere, in words" {
  _js '["APPROVED","CHANGES_REQUESTED","COMMENTED"].map(emptyHistoryText)'
  [ "$status" -eq 0 ]
  jq -e '.==["Reviewed on GitHub or another machine (approved)","Reviewed on GitHub or another machine (changes requested)","Reviewed on GitHub or another machine (commented)"]' <<<"$output"
}

@test "emptyHistoryText: an unknown state is not guessed at" {
  _js 'emptyHistoryText("SOMETHING_NEW")'
  [ "$status" -eq 0 ]
  jq -e '.=="Reviewed on GitHub or another machine"' <<<"$output"
}

@test "ownRun: the first run read on the card's own machine; runs merged from another machine are skipped; none is null" {
  _js '({own:ownRun([run({stamp:"a",elsewhere:true}),run({stamp:"b"}),run({stamp:"c"})]).stamp,onlyElsewhere:ownRun([run({elsewhere:true})]),empty:ownRun([]),absent:ownRun(undefined),withNull:ownRun([null,run({stamp:"d"})]).stamp})'
  [ "$status" -eq 0 ]
  [ "$output" = '{"own":"b","onlyElsewhere":null,"empty":null,"absent":null,"withNull":"d"}' ]
}

@test "runKey: a run on a named machine is keyed under it; the board's own host keeps the bare key" {
  _js '({bare:runKey(run({stamp:"s1"})),own:runKey(run({stamp:"s1",machine:null})),named:runKey(run({stamp:"s1",machine:"homelab"})),liveOwn:runKey(run({stamp:"",machine:null})),liveNamed:runKey(run({stamp:"",machine:"homelab"}))})'
  [ "$status" -eq 0 ]
  jq -e '.bare=="s1" and .own=="s1" and .named=="homelab:s1" and .liveOwn=="live@2026-08-18T13:00:00Z" and .liveNamed=="homelab:live@2026-08-18T13:00:00Z"' <<<"$output"
}

@test "runKey: two live runs (stamp \"\") with the same time on two machines never share a key" {
  _js '(() => {
    const at = {stamp:"",reviewed_at:"2026-08-18T13:00:00Z"};
    const rows = historyRows([run({...at,machine:null}),run({...at,machine:"homelab",elsewhere:true}),run({...at,machine:"studio",elsewhere:true})], now);
    return {keys:rows.map(r=>r.key),unique:new Set(rows.map(r=>r.key)).size,noTime:[runKey({stamp:"",machine:null}),runKey({stamp:"",machine:"homelab"})]};
  })()'
  [ "$status" -eq 0 ]
  jq -e '.unique==3 and (.keys|length)==3 and .noTime[0]!=.noTime[1]' <<<"$output"
}

@test "historyRows: the machine shows only on a run from a machine other than the primary's; the board's own host is named by the caller" {
  _js '(() => {
    const runs = [run({stamp:"a",machine:null,reviewed_at:"2026-08-18T13:00:00Z"}),run({stamp:"b",machine:"homelab",elsewhere:true,reviewed_at:"2026-08-18T12:00:00Z"}),run({stamp:"c",machine:null,elsewhere:true,reviewed_at:"2026-08-18T11:00:00Z"}),run({stamp:"d",reviewed_at:"2026-08-18T10:00:00Z"})];
    const by = (rows) => Object.fromEntries(rows.map(r=>[r.stamp,r.machine]));
    return {mod:by(historyRows(runs,now)),web:by(historyRows(runs,now,"studio-box"))};
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '{"mod":{"a":"","b":"homelab","c":"this Mac","d":""},"web":{"a":"","b":"homelab","c":"studio-box","d":""}}' ]
}

@test "primaryRun: History off shows the latest row even from another machine, with its tag; ownRun still picks the card's own run" {
  _js '(() => {
    const runs = [run({stamp:"mine",machine:null,reviewed_at:"2026-08-18T10:00:00Z"}),run({stamp:"theirs",machine:"homelab",elsewhere:true,reviewed_at:"2026-08-18T13:00:00Z"})];
    const rows = historyRows(runs, now);
    const top = listRows(rows, false);
    return {top:top.map(r=>[r.stamp,r.machine]),own:ownRun(runs).stamp};
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '{"top":[["theirs","homelab"]],"own":"mine"}' ]
}

@test "runAt: the run for (machine, stamp); one machine's stamp is never answered from another's; unknown is null" {
  _js '(() => { const rs = [run({stamp:"s1",machine:null,review_file:"/mac/a"}),run({stamp:"s1",machine:"homelab",review_file:"/lab/a"}),run({stamp:"",machine:null,review_file:"/mac/live"}),run({stamp:"",machine:"homelab",review_file:"/lab/live"}),run({stamp:"s9",machine:"homelab",review_file:"/lab/only"})];
    const f = (m, s) => runAt(rs, m, s)?.review_file ?? null;
    return { own: f(null,"s1"), ownBlank: f("","s1"), ownAbsent: f(undefined,"s1"), lab: f("homelab","s1"), liveOwn: f("","" ), liveLab: f("homelab",""), onlyLab: f("homelab","s9"), onlyLabAsOwn: f("","s9"), unknown: f("studio","s1"), none: runAt(undefined,"","s1"), machineOf: [runMachine(rs[0]), runMachine(rs[1]), runMachine({}), runMachine(null), runMachine({machine:""})] }; })()'
  [ "$status" -eq 0 ]
  [ "$output" = '{"own":"/mac/a","ownBlank":"/mac/a","ownAbsent":"/mac/a","lab":"/lab/a","liveOwn":"/mac/live","liveLab":"/lab/live","onlyLab":"/lab/only","onlyLabAsOwn":null,"unknown":null,"none":null,"machineOf":[null,"homelab",null,null,null]}' ]
}

@test "coverage gaps and incomplete runs report health and No verdict label" {
  _js '(() => {
    const pick = (r) => ({verdict: r.verdict, verdictLabel: r.verdictLabel, health: r.health, healthStatus: r.healthStatus});
    return {
      gapsNoVerdict: pick(historyRows([run({verdict:"",coverage_gaps:4})], now)[0]),
      gapsBlocking: pick(historyRows([run({verdict:"changes_requested",coverage_gaps:2})], now)[0]),
      partialNoVerdict: pick(historyRows([run({verdict:"",status:"partial"})], now)[0]),
      errorNoVerdict: pick(historyRows([run({verdict:"",status:"error"})], now)[0]),
      cleanNoVerdict: pick(historyRows([run({verdict:""})], now)[0]),
      unstructured: pick(historyRows([run({structured:false,verdict:"",coverage_gaps:4})], now)[0]),
    };
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '{"gapsNoVerdict":{"verdict":"","verdictLabel":"No verdict","health":"Incomplete coverage","healthStatus":"warn"},"gapsBlocking":{"verdict":"changes_requested","verdictLabel":"changes_requested","health":"Incomplete coverage","healthStatus":"warn"},"partialNoVerdict":{"verdict":"","verdictLabel":"No verdict","health":"Partial","healthStatus":"warn"},"errorNoVerdict":{"verdict":"","verdictLabel":"No verdict","health":"Error","healthStatus":"fail"},"cleanNoVerdict":{"verdict":"","verdictLabel":"review","health":"ok","healthStatus":null},"unstructured":{"verdict":"","verdictLabel":"review","health":"ok","healthStatus":null}}' ]
}
