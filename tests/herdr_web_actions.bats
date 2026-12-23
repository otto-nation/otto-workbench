#!/usr/bin/env bats
# Tests for ai/herdr/web/server/actions.js and POST /api/action — what the page may start (spec § 5.5).
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/web/* ai/herdr/app/mods/_lib/*.js

setup() {
  load 'test_helper'
  common_setup
  load 'herdr_web_helper'
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
}
teardown() { common_teardown; }

ACT='const { createApp } = await import(W + "/server/app.js");
const { createActions } = await import(W + "/server/actions.js");
const { createHub } = await import(W + "/server/sse.js");
const auth = await import(W + "/server/auth.js");
const TOK = "0123456789abcdef0123456789abcdef";
const done = { status: "done", head_sha: "0123456789abcdef", post: null };
let cur = null;
const board = { snapshot: () => ({ prs: [] }), findPr: (r, n) => (cur && r === "acme/box" && n === cur.number ? cur : null),
  refresh: (o) => { board.asked = o; return Promise.resolve(); }, reviewsRootFor: () => "/r" };
const mk = (over = {}) => ({ repoSlug: "acme/box", number: 3, cwd: "/w/box", on: null, reviewRuns: [], features: ["review-publish"], ...over });
const build = (exec, maxPolls) => createApp({ config: { token: TOK, origin: null }, board, hub: createHub({ every: () => 0, stopEvery: () => {} }),
  files: {}, readTextFile: async () => "", statics: new Map(), version: "v1", sleep: async () => {},
  pages: { index: "", login: () => "", loginCss: "", themeCss: "", tokensCss: "" }, actions: createActions({ board, exec, sleep: async () => {}, maxPolls }) });
const HC_OK = [{ prefix: "hc run", stdout: "{\"address\":\"t1\"}" }];
const H = "http://127.0.0.1:7330";
const cookie = { cookie: "pr_board_session=" + auth.sessionValue(TOK) };
const send = (app, body, extra = {}) => app.fetch(new Request(H + "/api/action", { method: "POST",
  headers: { ...cookie, host: "127.0.0.1:7330", origin: H, "content-type": "application/json", ...extra }, body: JSON.stringify(body) }))
  .then(async (r) => ({ s: r.status, b: await r.json().catch(() => null) }));
const tail = (args) => args.slice(args.indexOf("--") + 1);'

@test "action: needs the session, a same-origin Origin and JSON, like every mutating POST" {
  _web "$ACT cur = mk(); const app = build(fakeExec(HC_OK)); const ref = { repo: 'acme/box', number: 3, id: 'review' };
        const anon = await app.fetch(new Request(H + '/api/action', { method: 'POST', headers: { host: '127.0.0.1:7330', origin: H, 'content-type': 'application/json' }, body: JSON.stringify(ref) }));
        const cross = await send(app, ref, { origin: 'https://evil.example' });
        const plain = await send(app, ref, { 'content-type': 'text/plain' });
        out([anon.status, cross.s, plain.s, calls.length]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[401,403,403,0]' ]
}

@test "action: review starts one labelled hc run from the board's record; request extras never reach it" {
  _web "$ACT cur = mk(); const app = build(fakeExec(HC_OK));
        const r = await send(app, { repo: 'acme/box', number: 3, id: 'review', argv: ['rm', '-rf', '/'], cwd: '/etc', on: 'evil', repoDir: '/etc' });
        out([r.s, r.b, calls.length, calls[0].cmd, calls[0].args, board.asked]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[202,{"ok":true,"terminal":"t1"},1,"hc",["run","--bg","--json","--cwd","/w/box","--label","otto.pr=acme/box#3","--label","otto.action=review","--label","otto.app=pr","--","pr","review","--no-post","--pr","3","--repo-dir","/w/box"],{"listingOnly":true}]' ]
}

@test "action: review focus is trimmed onto argv; request argv extras still never reach it" {
  _web "$ACT cur = mk(); const app = build(fakeExec(HC_OK));
        const r = await send(app, { repo: 'acme/box', number: 3, id: 'review', focus: '  auth  ', argv: ['rm', '-rf', '/'] });
        out([r.s, tail(calls[0].args)]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[202,["pr","review","--no-post","--pr","3","--repo-dir","/w/box","--focus","auth"]]' ]
}

@test "action: what the mod's rule refuses is refused with its reason, and nothing starts" {
  _web "$ACT const app = build(fakeExec(HC_OK));
        cur = mk({ reviewRuns: [{ run: done }] }); const again = await send(app, { repo: 'acme/box', number: 3, id: 'review' });
        cur = mk({ cwd: null }); const bare = await send(app, { repo: 'acme/box', number: 3, id: 'review' });
        cur = mk({ reviewRuns: [{ run: done }], reviewTerminal: 'term-9' }); const live = await send(app, { repo: 'acme/box', number: 3, id: 'rerun' });
        out([again.s, again.b, bare.b, live.b, calls.length]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[409,{"error":"refused","reason":"Already reviewed — use Re-run"},{"error":"refused","reason":"No checkout for this repo"},{"error":"refused","reason":"A review or batch is running on this PR"},0]' ]
}

@test "action: force-review runs a full review of an already-reviewed PR, focus trimmed, no confirm" {
  _web "$ACT cur = mk({ reviewRuns: [{ run: done }], features: ['full-review'] }); const app = build(fakeExec(HC_OK));
        const r = await send(app, { repo: 'acme/box', number: 3, id: 'force-review', focus: '  auth  ' });
        out([r.s, calls[0].args.filter((x) => x.startsWith('otto.action')), tail(calls[0].args)]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[202,["otto.action=force-review"],["pr","review","--no-post","--force-superseded","--full-review","--pr","3","--repo-dir","/w/box","--focus","auth"]]' ]
}

@test "action: force-review on a pr without the full-review feature is refused with the update reason" {
  _web "$ACT cur = mk({ reviewRuns: [{ run: done }] }); const app = build(fakeExec(HC_OK));
        const r = await send(app, { repo: 'acme/box', number: 3, id: 'force-review' });
        out([r.s, r.b, calls.length]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[409,{"error":"refused","reason":"Update pr on this machine to force a review"},0]' ]
}

@test "action: a post writes to GitHub only with confirmed true, then runs the publish argv" {
  _web "$ACT cur = mk({ reviewRuns: [{ run: done }] }); const app = build(fakeExec(HC_OK));
        const ask = await send(app, { repo: 'acme/box', number: 3, id: 'post-comment' });
        const no = await send(app, { repo: 'acme/box', number: 3, id: 'post-comment', confirmed: 'yes' });
        const asked = calls.length;
        const ok = await send(app, { repo: 'acme/box', number: 3, id: 'post-comment', confirmed: true });
        out([ask.s, ask.b, no.s, asked, ok.s, tail(calls[0].args)]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[409,{"error":"confirm_required","message":"Post comment on acme/box#3? Publishes the review of 0123456 as a comment."},409,0,202,["pr","review","--post","--publish","comment","--pr","3","--repo-dir","/w/box"]]' ]
}

# A post's follow polls `hc get` until the terminal leaves "live", then asks for the refresh the mod's finish() asks for.
FOLLOW='const gets = (...states) => { let i = 0; return { prefix: "hc get", get stdout() { return JSON.stringify(states[Math.min(i++, states.length - 1)]); } }; };
const settle = () => new Promise((r) => setTimeout(r, 30));
const asked = [];
board.refresh = (o) => { asked.push(o); return Promise.resolve(); };'

@test "action: an approve that exits 0 refreshes in full once the terminal ends; a failed one reads the listing" {
  _web "$ACT $FOLLOW cur = mk({ reviewRuns: [{ run: done }] });
        const live = { address: 't1', state: 'live' };
        const ok = build(fakeExec([...HC_OK, gets(live, live, { address: 't1', state: 'finished', exit_code: 0 })]));
        await send(ok, { repo: 'acme/box', number: 3, id: 'post-approve', confirmed: true });
        await settle();
        const first = asked.splice(0);
        const bad = build(fakeExec([...HC_OK, gets({ address: 't1', state: 'finished', exit_code: 1 })]));
        await send(bad, { repo: 'acme/box', number: 3, id: 'post-request-changes', confirmed: true });
        await settle();
        out([first, asked]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[[{"listingOnly":true},{"listingOnly":false}],[{"listingOnly":true},{"listingOnly":true}]]' ]
}

@test "action: a comment post is not followed; an unreadable terminal is given up on without a refresh" {
  _web "$ACT $FOLLOW cur = mk({ reviewRuns: [{ run: done }] });
        const c = build(fakeExec([...HC_OK, gets({ address: 't1', state: 'finished', exit_code: 0 })]));
        await send(c, { repo: 'acme/box', number: 3, id: 'post-comment', confirmed: true });
        await settle();
        const gone = build(fakeExec([...HC_OK, { prefix: 'hc get', code: 1, stderr: 'no such terminal' }]));
        await send(gone, { repo: 'acme/box', number: 3, id: 'post-approve', confirmed: true });
        await settle();
        out([asked, calls.filter((x) => x.args[0] === 'get').length]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[[{"listingOnly":true},{"listingOnly":true}],5]' ]
}

@test "action: a post whose terminal stays live stops polling at maxPolls without refreshing" {
  _web "$ACT $FOLLOW cur = mk({ reviewRuns: [{ run: done }] });
        const app = build(fakeExec([...HC_OK, gets({ address: 't1', state: 'live' })]), 3);
        await send(app, { repo: 'acme/box', number: 3, id: 'post-approve', confirmed: true });
        await settle();
        out([asked, calls.filter((x) => x.args[0] === 'get').length]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[[{"listingOnly":true}],3]' ]
}

@test "action: an own PR is not offered approve; unknown ids, bad refs and unknown PRs are refused" {
  _web "$ACT cur = mk({ reviewRuns: [{ run: done }], isMine: true }); const app = build(fakeExec(HC_OK));
        const own = await send(app, { repo: 'acme/box', number: 3, id: 'post-approve', confirmed: true });
        const bad = [];
        for (const body of [{ id: 'cancel' }, { id: 'watch' }, { id: 'nope' }, { id: 5 }, { id: 'review', repo: '../x' }, { id: 'review', number: 0 }, { id: 'review', number: '3x' }]) {
          bad.push((await send(app, { repo: 'acme/box', number: 3, ...body })).s);
        }
        const unknown = await send(app, { repo: 'acme/box', number: 9, id: 'review' });
        out([own.s, own.b, bad, unknown.s, calls.length]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[409,{"error":"refused","reason":"Not offered on your own PR"},[400,400,400,400,400,400,400],404,0]' ]
}

@test "action: a second click while the first launch is starting is refused, not run twice" {
  _web "$ACT cur = mk(); let release; const held = new Promise((r) => { release = r; });
        const app = build(async (cmd, args) => { calls.push({ cmd, args }); await held; return { code: 0, stdout: '{\"address\":\"t1\"}', stderr: '' }; });
        const first = send(app, { repo: 'acme/box', number: 3, id: 'review' });
        await new Promise((r) => setTimeout(r, 30));
        const second = await send(app, { repo: 'acme/box', number: 3, id: 'review' });
        release(); const one = await first;
        out([second.s, second.b, one.s, calls.length]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[409,{"error":"refused","reason":"A review or batch is running on this PR"},202,1]' ]
}

@test "action: a launch hc cannot make answers 502 with its words" {
  _web "$ACT cur = mk(); const app = build(fakeExec([{ prefix: 'hc run', code: 1, stderr: 'core is not running' }]));
        const r = await send(app, { repo: 'acme/box', number: 3, id: 'review' });
        out([r.s, r.b.error, typeof r.b.reason, board.asked ?? null]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[502,"failed","string",null]' ]
}

# actions_view.js draws with dom.js h(), which needs only these few members of a document.
DOM='globalThis.Node = class {};
globalThis.document = {
  createElement: (tag) => Object.assign(new Node(), { tag, kids: [], attrs: {}, className: "", dataset: {}, on: {},
    setAttribute(k, v) { this.attrs[k] = v; }, addEventListener(t, f) { this.on[t] = f; }, append(...k) { this.kids.push(...k); } }),
  createTextNode: (s) => Object.assign(new Node(), { text: String(s) }) };
const text = (n) => n.text ?? n.kids.map(text).join("");
const { actionSlots, pageActions, freshAct } = await import(W + "/public/actions_view.js");
const done = { status: "done", head_sha: "0123456789abcdef", post: null };
const pr = (over = {}) => ({ repoSlug: "acme/box", number: 3, hasCheckout: true, reviewRuns: [{ run: done }], features: ["review-publish", "full-review"], ...over });
const seen = [];
const handlers = { onRun: (a) => seen.push(["run", a.id]), onConfirm: (a) => seen.push(["confirm", a.id]), onCancel: () => seen.push(["cancel"]) };'

@test "client: a reviewed PR offers its next actions; with no checkout the first reason says why" {
  _web "$DOM const on = pageActions(pr(), freshAct()); const bare = pageActions(pr({ hasCheckout: false }), freshAct());
        const live = pageActions(pr({ reviewing: true }), freshAct()); const busy = pageActions(pr(), { ...freshAct(), busy: true });
        out([on.on.map((a) => a.id), on.why.id, bare.on.length, bare.why.reason, live.on.length, live.why.reason, busy.on.length]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[["rerun","force-review","post-draft","post-comment","post-approve","post-request-changes","dismiss"],"review",0,"No checkout for this repo",0,"A review or batch is running on this PR",0]' ]
}

@test "client: a run read on another machine never makes the PR read as reviewed here; the primary's own run still decides" {
  _web "$DOM const elsewhere = { ...done, machine: 'homelab', elsewhere: true };
        const other = pageActions(pr({ reviewRuns: [{ run: elsewhere }] }), freshAct());
        const both = pageActions(pr({ reviewRuns: [{ run: elsewhere }, { run: { ...done, machine: null } }] }), freshAct());
        out([other.on.map((a) => a.id), both.on.map((a) => a.id).slice(0, 2)]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[["review","force-review"],["rerun","force-review"]]' ]
}

@test "action: the server judges a PR by its own machine's run, not a run merged in from another machine" {
  _web "$ACT cur = mk({ reviewRuns: [{ run: { ...done, machine: 'homelab', elsewhere: true } }] }); const app = build(fakeExec(HC_OK));
        const r = await send(app, { repo: 'acme/box', number: 3, id: 'review' });
        out([r.s, calls.length]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[202,1]' ]
}

@test "client: one action bar at every width; the first enabled review action is solid and the caption sits last" {
  _web "$DOM const s = actionSlots(pr({ hasNewChangesSinceReview: true }), freshAct(), handlers); const bar = s.actionBar;
        const btns = bar.kids.filter((k) => k.tag === 'button'); btns[0].on.click(); btns[1].on.click();
        const last = bar.kids[bar.kids.length - 1];
        out([Object.keys(s), bar.className, bar.kids[0].tag, btns.map((b) => [text(b), b.className]), last.tag, last.className, text(last), seen]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[["actionBar"],"actions","input",[["Re-run","btn solid"],["Force review","btn"],["Dismiss","btn"]],"span","meta-text","Head moved since the review — re-run",[["run","rerun"],["run","force-review"]]]' ]
}

@test "client: a PR never reviewed leads with a solid Review; a busy bar has no buttons and captions Starting" {
  _web "$DOM const fresh = actionSlots(pr({ reviewRuns: [] }), freshAct(), handlers).actionBar;
        const busy = actionSlots(pr(), { ...freshAct(), busy: true }, handlers).actionBar;
        out([fresh.kids.filter((k) => k.tag === 'button').map((b) => [text(b), b.className]),
             busy.kids.filter((k) => k.tag === 'button').length, text(busy.kids[busy.kids.length - 1])]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[[["Review","btn solid"],["Force review","btn"]],0,"Starting…"]' ]
}

@test "client: a post asks first; confirm and cancel reach their handlers" {
  _web "$DOM const act = { ...freshAct(), confirm: pageActions(pr(), freshAct()).on.find((a) => a.id === 'post-comment') };
        const s = actionSlots(pr(), act, handlers);
        const desk = s.actionBar.kids.map(text);
        s.actionBar.kids[1].on.click(); s.actionBar.kids[2].on.click();
        out([Object.keys(s), desk, seen]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[["actionBar"],["Post comment on acme/box#3? Publishes the review of 0123456 as a comment.","Confirm: Post comment","Cancel"],[["confirm","post-comment"],["cancel"]]]' ]
}

@test "client: with nothing to offer the bar says why instead of drawing an empty bar" {
  _web "$DOM const s = actionSlots(pr({ hasCheckout: false }), freshAct(), handlers);
        out([s.actionBar.kids.map(text)]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[["No checkout for this repo"]]' ]
}

@test "client: head moved since review warns on the action bar while rerun stays" {
  _web "$DOM const p = pr({ hasNewChangesSinceReview: true });
        const a = pageActions(p, freshAct());
        const s = actionSlots(p, freshAct(), handlers);
        out([a.on.map((x) => x.id), a.warn, s.actionBar.kids.map((k) => k.tag === 'input' ? k.attrs.placeholder : text(k))]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[["rerun","force-review","dismiss"],"Head moved since the review — re-run",["Focus","Re-run","Force review","Dismiss","Head moved since the review — re-run"]]' ]
}

@test "client: head moved does not warn when posts are already blocked" {
  _web "$DOM const live = pageActions(pr({ hasNewChangesSinceReview: true, reviewing: true }), freshAct());
        const posted = pageActions(pr({ hasNewChangesSinceReview: true, reviewRuns: [{ run: { ...done, post: { event: 'approve' } } }] }), freshAct());
        out([live.warn, posted.warn]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[null,null]' ]
}

@test "action and client: coverage gaps refuse approve and warn how to proceed; partial warns recover or re-run" {
  _web "$ACT cur = mk({ reviewRuns: [{ run: { ...done, coverage_gaps: 4 } }] }); const app = build(fakeExec(HC_OK));
        const blocked = await send(app, { repo: 'acme/box', number: 3, id: 'post-approve', confirmed: true });
        const comment = await send(app, { repo: 'acme/box', number: 3, id: 'post-comment', confirmed: true });
        out([blocked.s, blocked.b, comment.s]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[409,{"error":"refused","reason":"Incomplete coverage — Approve withheld; re-run or force review"},202]' ]
  _web "$DOM const gaps = pr({ reviewRuns: [{ run: { ...done, coverage_gaps: 4 } }] });
        const partial = pr({ reviewRuns: [{ run: { ...done, status: 'partial' } }] });
        const gb = actionSlots(gaps, freshAct(), handlers).actionBar;
        const pb = actionSlots(partial, freshAct(), handlers).actionBar;
        out([pageActions(gaps, freshAct()).on.map((x) => x.id), text(gb.kids[gb.kids.length - 1]),
             pageActions(partial, freshAct()).on.map((x) => x.id), text(pb.kids[pb.kids.length - 1])]);"
  [ "$status" -eq 0 ]
  [ "$output" = '[["rerun","force-review","post-draft","post-comment","post-request-changes","dismiss"],"Incomplete coverage — Approve withheld; re-run or force review",["rerun","force-review","recover","dismiss"],"Review incomplete — recover or re-run before posting"]' ]
}
