#!/usr/bin/env bats
# Tests for herdr-app PRs board action table.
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

# Evaluate EXPR against actions.js as m; print JSON.stringify(EXPR).
_js() {
  run node --input-type=module -e "
    const m = await import('$REPO_ROOT/ai/herdr/app/mods/_lib/actions.js');
    const ctx = (over) => Object.assign({
      repo: 'o/n', number: 7, repoDir: '/w', run: null,
      headMoved: false, batchBusy: false, live: null, finished: null,
      features: ['review-publish', 'full-review'],
    }, over);
    const done = (over) => Object.assign({
      status: 'completed', head_sha: 'abc1234deadbeef', post: null,
    }, over);
    const ids = (over) => m.actionsFor(ctx(over)).filter(a => a.enabled).map(a => a.id);
    const posted = (event) => ids({run: done({post: {event}})});
    const prs = (over) => m.actionsFor(ctx(over)).filter(a => a.id !== 'cancel' && a.id !== 'watch');
    process.stdout.write(JSON.stringify($1));
  "
}

@test "exact argv per id for N=7 D=/w" {
  _js 'm.ACTION_IDS.map(id => m.prArgv(id, 7, "/w"))'
  [ "$status" -eq 0 ]
  [ "$output" = '[["pr","review","--no-post","--pr","7","--repo-dir","/w"],["pr","review","--no-post","--force","--pr","7","--repo-dir","/w"],["pr","review","--no-post","--force-superseded","--full-review","--pr","7","--repo-dir","/w"],["pr","review","--recover","--pr","7","--repo-dir","/w"],["pr","review","--post","--pr","7","--repo-dir","/w"],["pr","review","--post","--publish","comment","--pr","7","--repo-dir","/w"],["pr","review","--post","--publish","approve","--pr","7","--repo-dir","/w"],["pr","review","--post","--publish","request_changes","--pr","7","--repo-dir","/w"],["pr","review","--publish","comment","--pr","7","--repo-dir","/w"],["pr","review","--publish","approve","--pr","7","--repo-dir","/w"],["pr","review","--publish","request_changes","--pr","7","--repo-dir","/w"],["pr","review","--dismiss","--pr","7","--repo-dir","/w"],null,null]' ]
}

@test "no bare 7 unless preceded by --pr" {
  _js 'm.ACTION_IDS.map(id => m.prArgv(id, 7, "/w")).filter(Boolean).every(a => a.every((x, i) => x !== "7" || a[i - 1] === "--pr"))'
  [ "$status" -eq 0 ]
  [ "$output" = 'true' ]
}

@test "prArgv appends --focus for review and rerun when text is non-empty after trim" {
  _js '[m.prArgv("review",7,"/w",{focus:"  auth  "}),m.prArgv("rerun",7,"/w",{focus:"auth"}),m.prArgv("recover",7,"/w",{focus:"auth"}),m.prArgv("dismiss",7,"/w",{focus:"auth"}),m.prArgv("post-draft",7,"/w",{focus:"auth"})]'
  [ "$status" -eq 0 ]
  [ "$output" = '[["pr","review","--no-post","--pr","7","--repo-dir","/w","--focus","auth"],["pr","review","--no-post","--force","--pr","7","--repo-dir","/w","--focus","auth"],["pr","review","--recover","--pr","7","--repo-dir","/w"],["pr","review","--dismiss","--pr","7","--repo-dir","/w"],["pr","review","--post","--pr","7","--repo-dir","/w"]]' ]
}

@test "prArgv appends --expand-focus only for review and rerun with non-empty focus" {
  _js '[m.prArgv("review",7,"/w",{focus:"auth",expandFocus:true}),m.prArgv("rerun",7,"/w",{focus:"auth",expandFocus:true}),m.prArgv("review",7,"/w",{focus:"auth",expandFocus:false}),m.prArgv("review",7,"/w",{focus:"",expandFocus:true}),m.prArgv("recover",7,"/w",{focus:"auth",expandFocus:true})]'
  [ "$status" -eq 0 ]
  [ "$output" = '[["pr","review","--no-post","--pr","7","--repo-dir","/w","--focus","auth","--expand-focus"],["pr","review","--no-post","--force","--pr","7","--repo-dir","/w","--focus","auth","--expand-focus"],["pr","review","--no-post","--pr","7","--repo-dir","/w","--focus","auth"],["pr","review","--no-post","--pr","7","--repo-dir","/w"],["pr","review","--recover","--pr","7","--repo-dir","/w"]]' ]
}

@test "actionsFor forwards expandFocus into review argv" {
  _js 'm.actionsFor(ctx({focus:"auth",expandFocus:true})).find(a => a.id==="review").argv'
  [ "$status" -eq 0 ]
  [ "$output" = '["pr","review","--no-post","--pr","7","--repo-dir","/w","--focus","auth","--expand-focus"]' ]
}

@test "prArgv omits --focus when empty, whitespace, or omitted" {
  _js '[m.prArgv("review",7,"/w"),m.prArgv("review",7,"/w",{}),m.prArgv("review",7,"/w",{focus:""}),m.prArgv("review",7,"/w",{focus:"  "}),m.prArgv("rerun",7,"/w",{focus:"\t"})]'
  [ "$status" -eq 0 ]
  [ "$output" = '[["pr","review","--no-post","--pr","7","--repo-dir","/w"],["pr","review","--no-post","--pr","7","--repo-dir","/w"],["pr","review","--no-post","--pr","7","--repo-dir","/w"],["pr","review","--no-post","--pr","7","--repo-dir","/w"],["pr","review","--no-post","--force","--pr","7","--repo-dir","/w"]]' ]
}

@test "run undefined disables all pr actions with Review state unknown" {
  _js 'prs({run:undefined}).map(a => [a.enabled, a.reason])'
  [ "$status" -eq 0 ]
  [ "$output" = '[[false,"Review state unknown"],[false,"Review state unknown"],[false,"Review state unknown"],[false,"Review state unknown"],[false,"Review state unknown"],[false,"Review state unknown"],[false,"Review state unknown"],[false,"Review state unknown"],[false,"Review state unknown"],[false,"Review state unknown"],[false,"Review state unknown"],[false,"Review state unknown"]]' ]
}

@test "missing repoDir disables all pr actions with No checkout for this repo" {
  _js 'prs({repoDir:null,run:done()}).map(a => [a.enabled, a.reason])'
  [ "$status" -eq 0 ]
  [ "$output" = '[[false,"No checkout for this repo"],[false,"No checkout for this repo"],[false,"No checkout for this repo"],[false,"No checkout for this repo"],[false,"No checkout for this repo"],[false,"No checkout for this repo"],[false,"No checkout for this repo"],[false,"No checkout for this repo"],[false,"No checkout for this repo"],[false,"No checkout for this repo"],[false,"No checkout for this repo"],[false,"No checkout for this repo"]]' ]
}

@test "no run enables only review" {
  _js 'ids({})'
  [ "$status" -eq 0 ]
  [ "$output" = '["review","force-review"]' ]
}

@test "unposted with features enables rerun, post-draft, three posts, dismiss" {
  _js 'ids({run:done()})'
  [ "$status" -eq 0 ]
  [ "$output" = '["rerun","force-review","post-draft","post-comment","post-approve","post-request-changes","dismiss"]' ]
}

@test "pending enables rerun and the three publish actions" {
  _js 'ids({run:done({post:{event:"pending"}})})'
  [ "$status" -eq 0 ]
  [ "$output" = '["rerun","force-review","publish-comment","publish-approve","publish-request-changes"]' ]
}

@test "pending with headMoved enables only rerun" {
  _js 'ids({run:done({post:{event:"pending"}}),headMoved:true})'
  [ "$status" -eq 0 ]
  [ "$output" = '["rerun","force-review"]' ]
}

@test "headMoved turns posts off and leaves rerun on" {
  _js 'ids({run:done(),headMoved:true})'
  [ "$status" -eq 0 ]
  [ "$output" = '["rerun","force-review","dismiss"]' ]
}

@test "actionBarWarn is silent when the head has not moved" {
  _js 'm.actionBarWarn(m.actionsFor(ctx({ run: done() })))'
  [ "$status" -eq 0 ]
  [ "$output" = 'null' ]
}

@test "actionBarWarn names the review when headMoved" {
  _js 'm.actionBarWarn(m.actionsFor(ctx({ run: done(), headMoved: true })))'
  [ "$status" -eq 0 ]
  [ "$output" = '"Head moved since the review — re-run"' ]
}

@test "actionBarWarn names the draft when pending and headMoved" {
  _js 'm.actionBarWarn(m.actionsFor(ctx({ run: done({ post: { event: "pending" } }), headMoved: true })))'
  [ "$status" -eq 0 ]
  [ "$output" = '"Head moved since the draft — re-run"' ]
}

@test "headMoved post reason matches actionBarWarn" {
  _js '(()=>{const a=m.actionsFor(ctx({run:done(),headMoved:true}));const w=m.actionBarWarn(a);const post=a.find(x=>x.id==="post-approve");return [w,post.reason];})()'
  [ "$status" -eq 0 ]
  [ "$output" = '["Head moved since the review — re-run","Head moved since the review — re-run"]' ]
}

@test "actionBarWarn is silent when posts are disabled for a reason other than headMoved" {
  _js '[m.actionBarWarn(m.actionsFor(ctx({run:done(),headMoved:true,live:"t1"}))),m.actionBarWarn(m.actionsFor(ctx({run:done(),headMoved:true,repoDir:null}))),m.actionBarWarn(m.actionsFor(ctx({run:done({post:{event:"approve"}}),headMoved:true}))),m.actionBarWarn(m.actionsFor(ctx({run:done(),headMoved:true,features:[]}))),m.actionBarWarn(m.actionsFor(ctx({run:undefined,headMoved:true})))]'
  [ "$status" -eq 0 ]
  [ "$output" = '[null,null,null,null,null]' ]
}

@test "published comment/approve and dismissed enable only rerun" {
  _js '[posted("comment"),posted("approve"),posted("dismissed")]'
  [ "$status" -eq 0 ]
  [ "$output" = '[["rerun","force-review"],["rerun","force-review"],["rerun","force-review"]]' ]
}

@test "no review-publish feature disables post and publish with the update reason" {
  _js '(()=>{const a=prs({run:done(),features:[]});const posts=a.filter(x=>x.id.startsWith("post-")||x.id.startsWith("publish-"));return [ids({run:done(),features:[]}),posts.every(x=>!x.enabled),posts[0].reason];})()'
  [ "$status" -eq 0 ]
  [ "$output" = '[["rerun","dismiss"],true,"Update pr on this machine to post (otto-workbench sync)"]' ]
}

@test "partial and error enable recover and turn posts off" {
  _js '[ids({run:done({status:"partial"})}),ids({run:done({status:"error"})})]'
  [ "$status" -eq 0 ]
  [ "$output" = '[["rerun","force-review","recover","dismiss"],["rerun","force-review","recover","dismiss"]]' ]
}

@test "batchBusy disables all pr actions and cancel with Started by pr batch" {
  _js '[ids({batchBusy:true,run:done()}),m.actionsFor(ctx({batchBusy:true})).find(a => a.id === "cancel").reason]'
  [ "$status" -eq 0 ]
  [ "$output" = '[[],"Started by pr batch"]' ]
}

@test "live homelab/t7 disables pr actions; cancel and watch target it" {
  _js '(()=>{const a=m.actionsFor(ctx({live:"homelab/t7",run:done()}));const w=a.find(x=>x.id==="watch");return [a.filter(x=>x.enabled).map(x=>x.id),a.find(x=>x.id==="cancel").command,w.show,w.command];})()'
  [ "$status" -eq 0 ]
  [ "$output" = '[["cancel","watch"],{"name":"terminal.kill","args":{"terminal":"homelab/t7"}},"homelab/t7",null]' ]
}

@test "finished only enables watch; cancel stays off" {
  _js '[ids({finished:"t9"}),m.actionsFor(ctx({finished:"t9"})).find(a => a.id === "cancel").reason,m.actionsFor(ctx({finished:"t9"})).find(a => a.id === "watch").show]'
  [ "$status" -eq 0 ]
  [ "$output" = '[["review","force-review","watch"],"Nothing running","t9"]' ]
}

@test "confirm messages and events per post id" {
  _js 'm.actionsFor(ctx({run:done()})).filter(a => a.confirm).map(a => ({id:a.id,pr:a.confirm.pr,event:a.confirm.event,sha:a.confirm.sha,message:a.confirm.message}))'
  [ "$status" -eq 0 ]
  [ "$output" = '[{"id":"post-draft","pr":"o/n#7","event":null,"sha":"abc1234","message":"Post draft on o/n#7? Puts the review of abc1234 on GitHub as a draft only you can see."},{"id":"post-comment","pr":"o/n#7","event":"comment","sha":"abc1234","message":"Post comment on o/n#7? Publishes the review of abc1234 as a comment."},{"id":"post-approve","pr":"o/n#7","event":"approve","sha":"abc1234","message":"Approve o/n#7? Publishes the review of abc1234 as an approval."},{"id":"post-request-changes","pr":"o/n#7","event":"request_changes","sha":"abc1234","message":"Request changes on o/n#7? Publishes the review of abc1234 as a change request."},{"id":"publish-comment","pr":"o/n#7","event":"comment","sha":"abc1234","message":"Publish draft on o/n#7? Publishes the draft of abc1234 as a comment."},{"id":"publish-approve","pr":"o/n#7","event":"approve","sha":"abc1234","message":"Approve o/n#7? Publishes the draft of abc1234 as an approval."},{"id":"publish-request-changes","pr":"o/n#7","event":"request_changes","sha":"abc1234","message":"Request changes on o/n#7? Publishes the draft of abc1234 as a change request."}]' ]
}

@test "starting disables pr actions with A batch is starting" {
  _js 'prs({starting: true})[0].reason'
  [ "$status" -eq 0 ]
  [ "$output" = '"A batch is starting"' ]
}

@test "blockReason: starting, then busy or live, then lock" {
  _js "[m.blockReason({starting: true, busy: true, lock: 'L'}), m.blockReason({busy: true, lock: 'L'}), m.blockReason({live: 't', lock: 'L'}), m.blockReason({lock: 'Locked · pr review'}), m.blockReason({})]"
  [ "$status" -eq 0 ]
  [ "$output" = '["A batch is starting","A review or batch is running on this PR","A review or batch is running on this PR","Locked · pr review",null]' ]
}

@test "a lock disables every pr action with its label" {
  _js "prs({lock: 'Locked · Pi session'}).map(a => [a.enabled, a.reason]).filter(([e]) => e).length + ':' + prs({lock: 'Locked · Pi session'})[0].reason"
  [ "$status" -eq 0 ]
  [ "$output" = '"0:Locked · Pi session"' ]
}

@test "actionsFor follows ACTION_IDS order" {
  _js '[m.ACTION_IDS,m.actionsFor(ctx()).map(a => a.id)]'
  [ "$status" -eq 0 ]
  [ "$output" = '[["review","rerun","force-review","recover","post-draft","post-comment","post-approve","post-request-changes","publish-comment","publish-approve","publish-request-changes","dismiss","cancel","watch"],["review","rerun","force-review","recover","post-draft","post-comment","post-approve","post-request-changes","publish-comment","publish-approve","publish-request-changes","dismiss","cancel","watch"]]' ]
}

@test "force-review argv is review --no-post --force-superseded --full-review, with the review focus rules" {
  _js '[m.prArgv("force-review",7,"/w"),m.prArgv("force-review",7,"/w",{focus:"  auth  "}),m.prArgv("force-review",7,"/w",{focus:"auth",expandFocus:true}),m.prArgv("force-review",7,"/w",{focus:"  ",expandFocus:true})]'
  [ "$status" -eq 0 ]
  [ "$output" = '[["pr","review","--no-post","--force-superseded","--full-review","--pr","7","--repo-dir","/w"],["pr","review","--no-post","--force-superseded","--full-review","--pr","7","--repo-dir","/w","--focus","auth"],["pr","review","--no-post","--force-superseded","--full-review","--pr","7","--repo-dir","/w","--focus","auth","--expand-focus"],["pr","review","--no-post","--force-superseded","--full-review","--pr","7","--repo-dir","/w"]]' ]
}

@test "rerun argv is unchanged by force-review: still --force and no --full-review" {
  _js 'm.prArgv("rerun",7,"/w")'
  [ "$status" -eq 0 ]
  [ "$output" = '["pr","review","--no-post","--force","--pr","7","--repo-dir","/w"]' ]
}

@test "force-review is labelled and offered with no run, after a review, and when already reviewed" {
  _js '[m.actionsFor(ctx()).find(a => a.id==="force-review").label, ids({}), ids({run:done()}), ids({run:done({post:{event:"pending"}}),headMoved:true})]'
  [ "$status" -eq 0 ]
  [ "$output" = '["Force review",["review","force-review"],["rerun","force-review","post-draft","post-comment","post-approve","post-request-changes","dismiss"],["rerun","force-review"]]' ]
}

@test "force-review is blocked only by block reason, unknown state and a missing checkout" {
  _js 'Object.fromEntries([["live",{live:"t1",run:done()}],["batch",{batchBusy:true,run:done()}],["lock",{lock:"Locked · Pi session",run:done()}],["starting",{starting:true}],["unknown",{run:undefined}],["bare",{repoDir:null,run:done()}],["failed",{run:done({status:"error"})}]].map(([k,o]) => { const a = m.actionsFor(ctx(o)).find(x => x.id==="force-review"); return [k,[a.enabled,a.reason]]; }))'
  [ "$status" -eq 0 ]
  [ "$output" = '{"live":[false,"A review or batch is running on this PR"],"batch":[false,"A review or batch is running on this PR"],"lock":[false,"Locked · Pi session"],"starting":[false,"A batch is starting"],"unknown":[false,"Review state unknown"],"bare":[false,"No checkout for this repo"],"failed":[true,null]}' ]
}

@test "force-review needs the full-review feature, and says to update pr" {
  _js '[features => m.actionsFor(ctx({run:done(),features})).find(a => a.id==="force-review")].map(f => [f([]),f(["review-publish"]),f(["full-review"])].map(a => [a.enabled,a.reason]))[0]'
  [ "$status" -eq 0 ]
  [ "$output" = '[[false,"Update pr on this machine to force a review"],[false,"Update pr on this machine to force a review"],[true,null]]' ]
}

@test "force-review is offered on your own PR and carries no confirm" {
  _js '(()=>{const a=m.actionsFor(ctx({own:true,run:done()})).find(x => x.id==="force-review");return [a.enabled,"confirm" in a];})()'
  [ "$status" -eq 0 ]
  [ "$output" = '[true,false]' ]
}

@test "coverage gaps withhold approve, keep other posts and rerun, and warn on the action bar" {
  _js '(()=>{
    const actions = m.actionsFor(ctx({run:done({coverage_gaps:4})}));
    const pending = m.actionsFor(ctx({run:done({coverage_gaps:2,post:{event:"pending"}})}));
    const posted = m.actionsFor(ctx({run:done({coverage_gaps:2,post:{event:"comment"}})}));
    const moved = m.actionsFor(ctx({run:done({coverage_gaps:2}),headMoved:true}));
    return {
      enabled: actions.filter(a=>a.enabled).map(a=>a.id),
      approveReason: actions.find(a=>a.id==="post-approve").reason,
      warn: m.actionBarWarn(actions),
      pendingEnabled: pending.filter(a=>a.enabled).map(a=>a.id),
      pendingWarn: m.actionBarWarn(pending),
      postedWarn: m.actionBarWarn(posted),
      movedWarn: m.actionBarWarn(moved),
    };
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '{"enabled":["rerun","force-review","post-draft","post-comment","post-request-changes","dismiss"],"approveReason":"Incomplete coverage — Approve withheld; re-run or force review","warn":"Incomplete coverage — Approve withheld; re-run or force review","pendingEnabled":["rerun","force-review","publish-comment","publish-request-changes"],"pendingWarn":"Incomplete coverage — Approve withheld; re-run or force review","postedWarn":null,"movedWarn":"Head moved since the review — re-run"}' ]
}

@test "partial and error runs warn on the action bar with recovery instructions" {
  _js '[m.actionBarWarn(m.actionsFor(ctx({run:done({status:"partial"})}))), m.actionBarWarn(m.actionsFor(ctx({run:done({status:"error"})})))]'
  [ "$status" -eq 0 ]
  [ "$output" = '["Review incomplete — recover or re-run before posting","Review failed — recover or re-run before posting"]' ]
}

@test "refreshAfter: a post that changes the review decision pulls in full only on exit 0" {
  _js '["post-approve","post-request-changes","publish-approve","publish-request-changes"].map(id => [m.refreshAfter(id, 0), m.refreshAfter(id, 1), m.refreshAfter(id, null)])'
  [ "$status" -eq 0 ]
  [ "$output" = '[[{"listingOnly":false},{"listingOnly":true},{"listingOnly":true}],[{"listingOnly":false},{"listingOnly":true},{"listingOnly":true}],[{"listingOnly":false},{"listingOnly":true},{"listingOnly":true}],[{"listingOnly":false},{"listingOnly":true},{"listingOnly":true}]]' ]
}

@test "refreshAfter: every other action stays a listing read" {
  _js '["review","rerun","force-review","recover","post-draft","post-comment","publish-comment","dismiss","focus",undefined].map(id => m.refreshAfter(id, 0).listingOnly)'
  [ "$status" -eq 0 ]
  [ "$output" = '[true,true,true,true,true,true,true,true,true,true]' ]
}

@test "CHANGES_REVIEW_DECISION is exactly the approve and request-changes posts" {
  _js '[...m.CHANGES_REVIEW_DECISION].sort()'
  [ "$status" -eq 0 ]
  [ "$output" = '["post-approve","post-request-changes","publish-approve","publish-request-changes"]' ]
}
