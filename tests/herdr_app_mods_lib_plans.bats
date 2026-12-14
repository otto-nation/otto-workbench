#!/usr/bin/env bats
# Tests for the Plans panel's model (pure: list argv/parse/load, pairing, rows, groups, page).
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/_lib/plans.js ai/herdr/app/mods/_lib/board_data.js ai/herdr/app/mods/_lib/sessions.js

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
}

teardown() {
  common_teardown
}

# _js BODY — runs BODY with p (plans.js), out(v), NOW, plan(over) and spec(over) in scope.
# BODY must not contain dollar-brace or backticks: bash substitutes it once.
_js() {
  run node --input-type=module -e "
    import * as p from '$REPO_ROOT/ai/herdr/app/mods/_lib/plans.js';
    import { peel } from '$REPO_ROOT/tests/herdr_peel.mjs';
    const out = (v) => process.stdout.write(JSON.stringify(v));
    const NOW = 1_800_000_000_000;
    const doc = (kind, over) => Object.assign({ repo: 'r', kind, name: 'a.md', path: '/w/' + kind + 's/a.md',
      mtime: 1_800_000_000 - 7200, date: '2026-12-01', title: 'A title', tasks: { done: 0, total: 0 },
      status: 'draft', branch: 'not-created', spec: null, pr: null, worktree: null, spec_exists: null,
      linked_plans: [], problems: [] }, over);
    const plan = (over = {}) => doc('plan', over);
    const spec = (over = {}) => doc('spec', over);
    $1
  "
}

@test "listArgv asks every registered repository for JSON" {
  _js 'out(p.listArgv())'
  [ "$status" -eq 0 ]
  [ "$output" = '["list","--all","--json"]' ]
}

@test "parseList: schema 1 with docs and errors is ok; anything else is outdated" {
  _js 'out([p.parseList({ schema: 1, docs: [], errors: [] }).ok, p.parseList({ schema: 2, docs: [], errors: [] }).error.kind,
    p.parseList({ schema: 1, docs: [] }).error.message])'
  [ "$status" -eq 0 ]
  [ "$output" = '[true,"outdated","Update this machine to list plans (otto-workbench sync)"]' ]
}

@test "loadPlans: runs plans list and parses; a missing tool reads as outdated" {
  _js '
    const seen = [];
    const ok = async (cmd, args) => { ({ cmd, args } = peel(cmd, args)); seen.push([cmd].concat(args)); return { code: 0, stdout: JSON.stringify({ schema: 1, docs: [], errors: [] }), stderr: "" }; };
    const missing = async () => ({ code: 127, stdout: "", stderr: "plans: command not found" });
    const garbled = async () => ({ code: 0, stdout: "nope", stderr: "" });
    const a = await p.loadPlans(ok, { on: null, cwd: null });
    const b = await p.loadPlans(missing, { on: null, cwd: null });
    const c = await p.loadPlans(garbled, { on: null, cwd: null });
    out([a.ok, seen[0], b.error.kind, c.error.kind]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[true,["plans","list","--all","--json"],"outdated","bad-json"]' ]
}

@test "itemsOf: a plan carries the spec it names; a spec no plan links stands alone" {
  _js '
    const s1 = spec({ name: "s1.md", linked_plans: ["a.md"] });
    const s2 = spec({ name: "s2.md" });
    const items = p.itemsOf([plan({ spec: "s1.md", spec_exists: true }), s1, s2]);
    out(items.map((i) => [i.plan?.name ?? null, i.spec?.name ?? null]));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[["a.md","s1.md"],[null,"s2.md"]]' ]
}

@test "itemsOf: a spec the plan names but that is missing, and a spec in another repo, are not paired (the spec shows alone)" {
  _js '
    const items = p.itemsOf([plan({ spec: "gone.md", spec_exists: false }),
      plan({ repo: "q", name: "b.md", spec: "s.md", spec_exists: true }), spec({ repo: "r", name: "s.md", linked_plans: ["b.md"] })]);
    out(items.map((i) => [i.plan?.name ?? null, i.spec?.name ?? null]));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[["a.md",null],["b.md",null],[null,"s.md"]]' ]
}

@test "sessionBlock: a branch with a worktree can open; the other cases say why not" {
  _js 'out([p.sessionBlock(plan({ branch: "feat/x", worktree: "/w/x" })), p.sessionBlock(plan({ branch: "feat/x" })),
    p.sessionBlock(plan()), p.sessionBlock(plan({ branch: "n/a" })), p.sessionBlock(plan({ branch: null }))])'
  [ "$status" -eq 0 ]
  [ "$output" = '[null,"no worktree holds feat/x","set a branch in the frontmatter","this document has no branch","set a branch in the frontmatter"]' ]
}

@test "rowModel: progress, branch, PR, date and age; a note-only branch is not shown" {
  _js '
    const row = p.rowModel({ plan: plan({ status: "in-progress", branch: "feat/x", worktree: "/w/x", pr: 7, tasks: { done: 3, total: 10 } }), spec: null }, NOW);
    const multi = p.rowModel({ plan: plan({ status: "in-progress", branch: "feat/a, feat/b", worktree: "/w/a", pr: "7, 8" }), spec: null }, NOW);
    const none = p.rowModel({ plan: plan({ branch: "n/a" }), spec: null }, NOW);
    out([row.progress, row.branch, row.pr, row.date, row.updated, row.sessionBlock, row.worktree, multi.branch, multi.pr, none.branch, none.progress, none.pr]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '["3 of 10 tasks","feat/x","#7","2026-12-01","updated 2 h ago",null,"/w/x","feat/a, feat/b","#7, #8",null,"",null]' ]
}

@test "rowModel: a plan with a spec carries both paths and shows the spec's status only when it differs" {
  _js '
    const pl = plan({ status: "in-progress", spec: "s.md", spec_exists: true });
    const same = p.rowModel({ plan: pl, spec: spec({ name: "s.md", path: "/w/specs/s.md", status: "in-progress" }) }, NOW);
    const differs = p.rowModel({ plan: pl, spec: spec({ name: "s.md", path: "/w/specs/s.md", status: "approved" }) }, NOW);
    const alone = p.rowModel({ plan: null, spec: spec({ name: "s.md", path: "/w/specs/s.md", status: "approved" }) }, NOW);
    out([same.specStatus, differs.specStatus, differs.planPath, differs.specPath, alone.kind, alone.planPath, alone.specPath, alone.specStatus]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[null,"approved","/w/plans/a.md","/w/specs/s.md","spec",null,"/w/specs/s.md",null]' ]
}

@test "rowModel: a document with no status is listed with its problems, named by file" {
  _js '
    const row = p.rowModel({ plan: plan({ status: null, branch: null, problems: [{ field: "frontmatter", message: "no frontmatter" }] }), spec: null }, NOW);
    out([row.status, row.finished, row.problems]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[null,false,["a.md: no frontmatter"]]' ]
}

@test "rowModel: a plan naming a spec the workspace does not hold says so; one whose spec exists does not" {
  _js '
    const lost = p.rowModel({ plan: plan({ status: "approved", branch: "n/a", spec: "gone.md", spec_exists: false }), spec: null }, NOW);
    const found = p.rowModel({ plan: plan({ status: "approved", branch: "n/a", spec: "s.md", spec_exists: true }), spec: spec({ name: "s.md" }) }, NOW);
    const none = p.rowModel({ plan: plan({ status: "approved", branch: "n/a" }), spec: null }, NOW);
    out([lost.problems, lost.specPath, found.problems, none.problems]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[["a.md: spec gone.md is not in the workspace"],null,[],[]]' ]
}

@test "groupsOf: invalid first, then in-progress, approved, draft, parked; newest first within a status" {
  _js '
    const docs = [
      plan({ name: "draft.md", status: "draft" }),
      plan({ name: "old.md", status: "in-progress", mtime: 100 }),
      plan({ name: "new.md", status: "in-progress", mtime: 200 }),
      plan({ name: "park.md", status: "parked" }),
      plan({ name: "ok.md", status: "approved" }),
      plan({ name: "bad.md", status: null, problems: [{ field: "f", message: "m" }] }),
    ];
    out(p.groupsOf(docs, {}, NOW).groups[0].rows.map((r) => r.name));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '["bad.md","new.md","old.md","ok.md","draft.md","park.md"]' ]
}

@test "groupsOf: finished rows are hidden and counted unless asked for" {
  _js '
    const docs = [plan({ name: "a.md", status: "in-progress" }), plan({ name: "b.md", status: "shipped" }), plan({ name: "c.md", status: "superseded" })];
    const hidden = p.groupsOf(docs, {}, NOW);
    const shown = p.groupsOf(docs, { showFinished: true }, NOW);
    out([hidden.groups[0].rows.length, hidden.finished, shown.groups[0].rows.map((r) => r.status), shown.finished]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[1,2,["in-progress","shipped","superseded"],0]' ]
}

@test "groupsOf: a repository with only finished rows disappears while they are hidden; repos order by their top row" {
  _js '
    const docs = [plan({ repo: "done", name: "a.md", status: "shipped" }), plan({ repo: "late", name: "b.md", status: "draft" }),
      plan({ repo: "busy", name: "c.md", status: "in-progress" })];
    out([p.groupsOf(docs, {}, NOW).groups.map((g) => g.key), p.groupsOf(docs, { showFinished: true }, NOW).groups.map((g) => g.key)]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[["busy","late"],["busy","late","done"]]' ]
}

@test "plansPage: loading before a result, the message on a failure, errors worded with their path" {
  _js '
    const loading = p.plansPage({ result: null }, NOW);
    const failed = p.plansPage({ result: { ok: false, error: { message: "boom" } } }, NOW);
    const ready = p.plansPage({ result: { ok: true, doc: { schema: 1, docs: [], errors: [{ path: "/w/plans", message: "denied" }] } } }, NOW);
    out([loading.status, failed.status, failed.error, ready.status, ready.errors, ready.groups]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '["loading","error","boom","ready",["/w/plans: denied"],[]]' ]
}

@test "sessionNote: a started session says nothing; a brought-forward one says the documents are not attached; a refusal fails" {
  _js 'out([p.sessionNote({ ok: true, opened: "started" }), p.sessionNote({ ok: true, opened: "focused" }).kind,
    p.sessionNote({ ok: true, opened: "adopted" }).message, p.sessionNote({ ok: false, message: "no" })])'
  [ "$status" -eq 0 ]
  [ "$output" = '[null,"info","Brought forward the open session — the documents are not attached to it",{"kind":"fail","message":"no"}]' ]
}

@test "groupsOf: a spec linked only by a hidden finished plan stays visible alone; a finished spec goes with it" {
  _js '
    const docs = [plan({ name: "a.md", status: "shipped", spec: "s.md" }), spec({ name: "s.md", status: "draft", linked_plans: ["a.md"] }),
      plan({ name: "b.md", status: "shipped", spec: "t.md" }), spec({ name: "t.md", status: "shipped", linked_plans: ["b.md"] })];
    const g = p.groupsOf(docs, {}, NOW);
    out([g.groups[0].rows.map((r) => [r.kind, r.status]), g.finished]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[[["spec","draft"]],2]' ]
}

@test "itemsOf: a spec whose linked_plans match no plan shows alone; two plans naming one spec attach it once" {
  _js '
    const docs = [plan({ name: "a.md", spec: "s.md" }), plan({ name: "b.md", spec: "s.md" }), spec({ name: "s.md", linked_plans: ["a.md", "b.md"] }),
      spec({ name: "o.md", linked_plans: ["gone.md"] })];
    out(p.itemsOf(docs).map((i) => [i.plan?.name ?? null, i.spec?.name ?? null]));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[["a.md","s.md"],["b.md",null],[null,"o.md"]]' ]
}

@test "groupsOf: an unrecognised status ranks with invalid rows, ahead of in-progress" {
  _js '
    const docs = [plan({ name: "a.md", status: "in-progress" }), plan({ name: "b.md", status: "weird" })];
    out(p.groupsOf(docs, {}, NOW).groups[0].rows.map((r) => [r.name, r.problems]));
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[["b.md",[]],["a.md",[]]]' ]
}

@test "docNote: opening a document says nothing on success (focused, started, pending) and fails with its message" {
  _js 'out([p.docNote({ ok: true, opened: "focused" }), p.docNote({ ok: true, opened: "started" }), p.docNote({ ok: false, message: "no" })])'
  [ "$status" -eq 0 ]
  [ "$output" = '[null,null,{"kind":"fail","message":"no"}]' ]
}

@test "rowModel keys include the machine; a query hides non-matching rows" {
  _js '
    const row = p.rowModel({ plan: plan({ name: "a.md" }), spec: null }, NOW, "box");
    const docs = [plan({ name: "keep.md", title: "Keep me" }), plan({ name: "drop.md", title: "Other" })];
    const g = p.groupsOf(docs, { query: "keep" }, NOW, "box");
    out([row.key, row.on, g.groups[0].rows.map((r) => r.name)]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '["box:r:plan:a.md","box",["keep.md"]]' ]
}

@test "filterAction and barModel: Finished is a Show flag; clear resets query" {
  _js '
    const next = p.filterAction(p.defaultFilters(), "finished");
    const q = p.filterAction(next, "query:x");
    const bar = p.barModel(q, { repos: ["r", "s"] });
    const cleared = p.filterAction(q, "clear:plans");
    out([next.finished, q.query, bar.facets.map((f) => f.key), bar.queryActive, cleared]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '[true,"x",["show","repos"],true,{"query":"","finished":false,"repos":[],"excludeRepos":[]}]' ]
}

@test "barModel enables clear when only Finished is active" {
  _js 'out(p.barModel({ finished: true }).clear)'
  [ "$status" -eq 0 ]
  [ "$output" = '"clear:plans"' ]
}

@test "machinePlans and homeCards: loading, error, ready with counts" {
  _js '
    const loading = p.machinePlans({ key: "", on: null, title: "This computer", result: undefined, filters: p.defaultFilters() }, NOW);
    const failed = p.machinePlans({ key: "h", on: "h", title: "box", result: { ok: false, error: { message: "boom" } }, filters: p.defaultFilters() }, NOW);
    const ready = p.machinePlans({ key: "", on: null, title: "This computer", result: { ok: true, doc: { schema: 1, docs: [plan({ status: "in-progress" })], errors: [] } }, filters: p.defaultFilters() }, NOW);
    out([loading.status, failed.status, failed.error, ready.status, p.homeCards([ready, failed]).map((c) => [c.key, c.counts, c.status ?? null])]);
  '
  [ "$status" -eq 0 ]
  [ "$output" = '["loading","error","boom","ready",[["","1 document",null],["h","",{"kind":"fail","word":"error"}]]]' ]
}
