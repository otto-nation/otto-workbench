#!/usr/bin/env bats
# Web server routes: GET /api/description, GET /api/explain, POST /api/explain.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/web/server/*.js ai/herdr/app/mods/_lib/pr_explain.js

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
}
teardown() { common_teardown; }

@test "GET /api/description caches per PR, supports refresh=1, and 404s off-board PRs" {
  run node --input-type=module -e "
    const { createDescription } = await import('$REPO_ROOT/ai/herdr/web/server/description.js');
    const { createApp } = await import('$REPO_ROOT/ai/herdr/web/server/app.js');
    let calls = 0;
    const exec = async () => { calls++; return { code: 0, stdout: JSON.stringify({ body: 'v' + calls }), stderr: '' }; };
    const pr = { repoSlug: 'o/r', number: 7, headSha: 'aaa', cwd: '/wt', on: null, features: ['pr-explain'] };
    const board = {
      snapshot: () => ({ prs: [pr] }),
      findPr: (r, n) => (r === 'o/r' && n === 7 ? pr : null),
      reviewsRootFor: () => '/rev',
      refresh: () => {},
    };
    const app = createApp({
      config: { origin: 'http://localhost', token: 'tok' },
      board, hub: { subscribe: () => new Response('') },
      files: { files: async () => ({ ok: true, files: [] }), patch: async () => ({ ok: true, patch: null }) },
      description: createDescription({ exec }),
      readTextFile: async () => null, statics: new Map(),
      pages: { index: '', login: () => '', loginCss: '', themeCss: '', tokensCss: '' },
      version: 'test',
    });
    const hdr = { authorization: 'Bearer tok' };
    const r1 = await (await app.fetch(new Request('http://localhost/api/description?repo=o/r&number=7', { headers: hdr }))).json();
    const r2 = await (await app.fetch(new Request('http://localhost/api/description?repo=o/r&number=7', { headers: hdr }))).json();
    const r3 = await (await app.fetch(new Request('http://localhost/api/description?repo=o/r&number=7&refresh=1', { headers: hdr }))).json();
    const r4 = await app.fetch(new Request('http://localhost/api/description?repo=o/r&number=99', { headers: hdr }));
    process.stdout.write(JSON.stringify({ r1, r2, r3, s4: r4.status, calls }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"r1":{"ok":true,"body":"v1"},"r2":{"ok":true,"body":"v1"},"r3":{"ok":true,"body":"v2"},"s4":404,"calls":2}' ]
}

@test "description LRU refresh keeps an in-flight force fetch off the eviction list" {
  run node --input-type=module -e "
    const { createDescription } = await import('$REPO_ROOT/ai/herdr/web/server/description.js');
    let calls = 0;
    let release;
    const held = new Promise((r) => { release = r; });
    const exec = async () => {
      calls += 1;
      const id = calls;
      if (id === 3) await held;
      return { code: 0, stdout: JSON.stringify({ body: 'v' + id }), stderr: '' };
    };
    const api = createDescription({ exec, max: 2 });
    const pr = (number) => ({ repoSlug: 'o/r', number, cwd: '/wt', on: null });
    await api.description(pr(1));
    await api.description(pr(2));
    const inflight = api.description(pr(1), { force: true });
    await api.description(pr(3));
    await api.description(pr(4));
    release();
    const after = await inflight;
    const cached = await api.description(pr(1));
    process.stdout.write(JSON.stringify({ after: after.body, cached: cached.body, calls }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"after":"v3","cached":"v3","calls":5}' ]
}

@test "GET/POST /api/explain reads cached doc, gates on pr-explain, and launches hc run --bg" {
  run node --input-type=module -e "
    const { createExplain } = await import('$REPO_ROOT/ai/herdr/web/server/explain.js');
    const { createApp } = await import('$REPO_ROOT/ai/herdr/web/server/app.js');
    const seen = [];
    const exec = async (cmd, args) => {
      seen.push([cmd, args]);
      if (args[0] === 'run') return { code: 0, stdout: JSON.stringify({ address: 'term-9' }), stderr: '' };
      if (args[0] === 'ls') return { code: 0, stdout: '[]', stderr: '' };
      return { code: 0, stdout: '', stderr: '' };
    };
    const pr = { repoSlug: 'o/r', number: 7, headSha: 'abc1234', cwd: '/wt', on: null, features: ['pr-explain'] };
    const oldPr = { repoSlug: 'o/r', number: 8, headSha: 'abc1234', cwd: '/wt', on: null, features: [] };
    const board = {
      snapshot: () => ({ prs: [pr, oldPr] }),
      findPr: (r, n) => (r === 'o/r' && n === 7 ? pr : r === 'o/r' && n === 8 ? oldPr : null),
      reviewsRootFor: () => '/rev',
      refresh: () => {},
    };
    const doc = JSON.stringify({
      schema: 1, repo: 'o/r', number: 7, head_sha: 'abc1234', model: 'xai/grok-4.6',
      generated_at: '2026-12-14T12:00:00Z', tldr: 'Locks refresh.', before: ['Raced.'], after: ['Locked.'],
    });
    const readTextFile = async (p) => (p === '/rev/explain-o--r-7/explain.json' ? doc : null);
    const app = createApp({
      config: { origin: 'http://localhost', token: 'tok' },
      board, hub: { subscribe: () => new Response('') },
      files: { files: async () => ({ ok: true, files: [] }), patch: async () => ({ ok: true, patch: null }) },
      explain: createExplain({ board, exec, readTextFile }),
      readTextFile, statics: new Map(),
      pages: { index: '', login: () => '', loginCss: '', themeCss: '', tokensCss: '' },
      version: 'test',
    });
    const hdr = { authorization: 'Bearer tok', origin: 'http://localhost', 'content-type': 'application/json' };
    const got = await (await app.fetch(new Request('http://localhost/api/explain?repo=o/r&number=7', { headers: hdr }))).json();
    const missing = await (await app.fetch(new Request('http://localhost/api/explain?repo=o/r&number=8', { headers: hdr }))).json();
    const refused = await app.fetch(new Request('http://localhost/api/explain', { method: 'POST', headers: hdr, body: JSON.stringify({ repo: 'o/r', number: 8 }) }));
    const started = await app.fetch(new Request('http://localhost/api/explain', { method: 'POST', headers: hdr, body: JSON.stringify({ repo: 'o/r', number: 7 }) }));
    process.stdout.write(JSON.stringify({
      gotTldr: got.doc?.tldr,
      missingDoc: missing.doc,
      refusedStatus: refused.status,
      startedStatus: started.status,
      startedBody: await started.json(),
      ranHc: seen.some(([c, a]) => c === 'hc' && a[0] === 'run' && a.includes('otto.action=explain')),
    }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"gotTldr":"Locks refresh.","missingDoc":null,"refusedStatus":409,"startedStatus":202,"startedBody":{"ok":true,"terminal":"term-9"},"ranHc":true}' ]
}

@test "GET /api/description and /api/explain without a token are 401" {
  run node --input-type=module -e "
    const { createDescription } = await import('$REPO_ROOT/ai/herdr/web/server/description.js');
    const { createExplain } = await import('$REPO_ROOT/ai/herdr/web/server/explain.js');
    const { createApp } = await import('$REPO_ROOT/ai/herdr/web/server/app.js');
    const pr = { repoSlug: 'o/r', number: 7, headSha: 'aaa', cwd: '/wt', on: null, features: ['pr-explain'] };
    const board = {
      snapshot: () => ({ prs: [pr] }),
      findPr: (r, n) => (r === 'o/r' && n === 7 ? pr : null),
      reviewsRootFor: () => '/rev',
      refresh: () => {},
    };
    const exec = async () => ({ code: 0, stdout: JSON.stringify({ body: 'x' }), stderr: '' });
    const readTextFile = async () => null;
    const app = createApp({
      config: { origin: 'http://localhost', token: 'tok' },
      board, hub: { subscribe: () => new Response('') },
      files: { files: async () => ({ ok: true, files: [] }), patch: async () => ({ ok: true, patch: null }) },
      description: createDescription({ exec }),
      explain: createExplain({ board, exec, readTextFile }),
      readTextFile, statics: new Map(),
      pages: { index: '', login: () => '', loginCss: '', themeCss: '', tokensCss: '' },
      version: 'test',
    });
    const d = await app.fetch(new Request('http://localhost/api/description?repo=o/r&number=7'));
    const e = await app.fetch(new Request('http://localhost/api/explain?repo=o/r&number=7'));
    process.stdout.write(JSON.stringify({
      ds: d.status, db: await d.json(), es: e.status, eb: await e.json(),
    }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"ds":401,"db":{"error":"token_required"},"es":401,"eb":{"error":"token_required"}}' ]
}

@test "POST /api/explain is 403 across origins and 404 off-board; GET off-board is 404" {
  run node --input-type=module -e "
    const { createExplain } = await import('$REPO_ROOT/ai/herdr/web/server/explain.js');
    const { createApp } = await import('$REPO_ROOT/ai/herdr/web/server/app.js');
    const pr = { repoSlug: 'o/r', number: 7, headSha: 'aaa', cwd: '/wt', on: null, features: ['pr-explain'] };
    const board = {
      snapshot: () => ({ prs: [pr] }),
      findPr: (r, n) => (r === 'o/r' && n === 7 ? pr : null),
      reviewsRootFor: () => '/rev',
      refresh: () => {},
    };
    const exec = async () => ({ code: 0, stdout: '', stderr: '' });
    const readTextFile = async () => null;
    const app = createApp({
      config: { origin: 'http://localhost', token: 'tok' },
      board, hub: { subscribe: () => new Response('') },
      files: { files: async () => ({ ok: true, files: [] }), patch: async () => ({ ok: true, patch: null }) },
      explain: createExplain({ board, exec, readTextFile }),
      readTextFile, statics: new Map(),
      pages: { index: '', login: () => '', loginCss: '', themeCss: '', tokensCss: '' },
      version: 'test',
    });
    const hdr = { authorization: 'Bearer tok', origin: 'http://localhost', 'content-type': 'application/json' };
    const cross = await app.fetch(new Request('http://localhost/api/explain', {
      method: 'POST',
      headers: { authorization: 'Bearer tok', origin: 'https://evil.example', 'content-type': 'application/json' },
      body: JSON.stringify({ repo: 'o/r', number: 7 }),
    }));
    const getOff = await app.fetch(new Request('http://localhost/api/explain?repo=o/r&number=99', { headers: hdr }));
    const postOff = await app.fetch(new Request('http://localhost/api/explain', {
      method: 'POST', headers: hdr, body: JSON.stringify({ repo: 'o/r', number: 99 }),
    }));
    process.stdout.write(JSON.stringify({
      cs: cross.status, cb: await cross.json(),
      gs: getOff.status, gb: await getOff.json(),
      ps: postOff.status, pb: await postOff.json(),
    }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"cs":403,"cb":{"error":"forbidden"},"gs":404,"gb":{"error":"not_found"},"ps":404,"pb":{"error":"not_found"}}' ]
}

@test "failed explain terminal reports error with last line and keeps cached doc" {
  run node --input-type=module -e "
    const { createExplain } = await import('$REPO_ROOT/ai/herdr/web/server/explain.js');
    const { createApp } = await import('$REPO_ROOT/ai/herdr/web/server/app.js');
    const exec = async (cmd, args) => {
      if (args[0] === 'run') return { code: 0, stdout: JSON.stringify({ address: 'term-9' }), stderr: '' };
      if (args[0] === 'ls') return { code: 0, stdout: '[]', stderr: '' };
      if (args[0] === 'get') {
        return { code: 0, stdout: JSON.stringify({ address: 'term-9', state: 'finished', exit_code: 1 }), stderr: '' };
      }
      if (args[0] === 'read') return { code: 0, stdout: 'generating...\\nmodel refused: boom\\n', stderr: '' };
      return { code: 0, stdout: '', stderr: '' };
    };
    const pr = { repoSlug: 'o/r', number: 7, headSha: 'abc1234', cwd: '/wt', on: null, features: ['pr-explain'] };
    const board = {
      snapshot: () => ({ prs: [pr] }),
      findPr: (r, n) => (r === 'o/r' && n === 7 ? pr : null),
      reviewsRootFor: () => '/rev',
      refresh: () => {},
    };
    const doc = JSON.stringify({
      schema: 1, repo: 'o/r', number: 7, head_sha: 'abc1234', model: 'xai/grok-4.6',
      generated_at: '2026-12-14T12:00:00Z', tldr: 'Locks refresh.', before: ['Raced.'], after: ['Locked.'],
    });
    const readTextFile = async (p) => (p === '/rev/explain-o--r-7/explain.json' ? doc : null);
    const app = createApp({
      config: { origin: 'http://localhost', token: 'tok' },
      board, hub: { subscribe: () => new Response('') },
      files: { files: async () => ({ ok: true, files: [] }), patch: async () => ({ ok: true, patch: null }) },
      explain: createExplain({ board, exec, readTextFile }),
      readTextFile, statics: new Map(),
      pages: { index: '', login: () => '', loginCss: '', themeCss: '', tokensCss: '' },
      version: 'test',
    });
    const hdr = { authorization: 'Bearer tok', origin: 'http://localhost', 'content-type': 'application/json' };
    const started = await app.fetch(new Request('http://localhost/api/explain', {
      method: 'POST', headers: hdr, body: JSON.stringify({ repo: 'o/r', number: 7 }),
    }));
    const got = await (await app.fetch(new Request('http://localhost/api/explain?repo=o/r&number=7', { headers: hdr }))).json();
    process.stdout.write(JSON.stringify({
      startedStatus: started.status,
      tldr: got.doc?.tldr,
      running: got.running,
      error: got.error,
    }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"startedStatus":202,"tldr":"Locks refresh.","running":false,"error":"Explaining PR failed (exit 1): model refused: boom"}' ]
}


@test "GET /api/explain reports running true for a live explain terminal" {
  run node --input-type=module -e "
    const { createExplain } = await import('$REPO_ROOT/ai/herdr/web/server/explain.js');
    const { createApp } = await import('$REPO_ROOT/ai/herdr/web/server/app.js');
    const exec = async (cmd, args) => {
      if (args[0] === 'ls') return { code: 0, stdout: JSON.stringify([{ address: 'term-9', state: 'live' }]), stderr: '' };
      if (args[0] === 'get') {
        return {
          code: 0,
          stdout: JSON.stringify({
            address: 'term-9', state: 'live',
            labels: { 'otto.action': 'explain', 'otto.pr': 'o/r#7' },
          }),
          stderr: '',
        };
      }
      return { code: 0, stdout: '', stderr: '' };
    };
    const pr = { repoSlug: 'o/r', number: 7, headSha: 'abc1234', cwd: '/wt', on: null, features: ['pr-explain'] };
    const board = {
      snapshot: () => ({ prs: [pr] }),
      findPr: (r, n) => (r === 'o/r' && n === 7 ? pr : null),
      reviewsRootFor: () => '/rev',
      refresh: () => {},
    };
    const readTextFile = async () => null;
    const app = createApp({
      config: { origin: 'http://localhost', token: 'tok' },
      board, hub: { subscribe: () => new Response('') },
      files: { files: async () => ({ ok: true, files: [] }), patch: async () => ({ ok: true, patch: null }) },
      explain: createExplain({ board, exec, readTextFile }),
      readTextFile, statics: new Map(),
      pages: { index: '', login: () => '', loginCss: '', themeCss: '', tokensCss: '' },
      version: 'test',
    });
    const hdr = { authorization: 'Bearer tok' };
    const got = await (await app.fetch(new Request('http://localhost/api/explain?repo=o/r&number=7', { headers: hdr }))).json();
    process.stdout.write(JSON.stringify({ running: got.running, terminal: got.terminal, error: got.error }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"running":true,"terminal":"term-9","error":null}' ]
}

@test "POST /api/explain without a checkout is 409 No checkout for this repo" {
  run node --input-type=module -e "
    const { createExplain } = await import('$REPO_ROOT/ai/herdr/web/server/explain.js');
    const { createApp } = await import('$REPO_ROOT/ai/herdr/web/server/app.js');
    const exec = async () => ({ code: 0, stdout: '[]', stderr: '' });
    const pr = { repoSlug: 'o/r', number: 7, headSha: 'abc1234', cwd: null, on: null, features: ['pr-explain'] };
    const board = {
      snapshot: () => ({ prs: [pr] }),
      findPr: (r, n) => (r === 'o/r' && n === 7 ? pr : null),
      reviewsRootFor: () => '/rev',
      refresh: () => {},
    };
    const readTextFile = async () => null;
    const app = createApp({
      config: { origin: 'http://localhost', token: 'tok' },
      board, hub: { subscribe: () => new Response('') },
      files: { files: async () => ({ ok: true, files: [] }), patch: async () => ({ ok: true, patch: null }) },
      explain: createExplain({ board, exec, readTextFile }),
      readTextFile, statics: new Map(),
      pages: { index: '', login: () => '', loginCss: '', themeCss: '', tokensCss: '' },
      version: 'test',
    });
    const hdr = { authorization: 'Bearer tok', origin: 'http://localhost', 'content-type': 'application/json' };
    const refused = await app.fetch(new Request('http://localhost/api/explain', {
      method: 'POST', headers: hdr, body: JSON.stringify({ repo: 'o/r', number: 7 }),
    }));
    process.stdout.write(JSON.stringify({ status: refused.status, body: await refused.json() }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"status":409,"body":{"error":"refused","reason":"No checkout for this repo"}}' ]
}

@test "concurrent POST /api/explain returns 409 for the second and launches hc run once" {
  run node --input-type=module -e "
    const { createExplain } = await import('$REPO_ROOT/ai/herdr/web/server/explain.js');
    const { createApp } = await import('$REPO_ROOT/ai/herdr/web/server/app.js');
    let releaseRun;
    const heldRun = new Promise((r) => { releaseRun = r; });
    let runs = 0;
    const exec = async (cmd, args) => {
      if (args[0] === 'ls') return { code: 0, stdout: '[]', stderr: '' };
      if (args[0] === 'run') {
        runs += 1;
        await heldRun;
        return { code: 0, stdout: JSON.stringify({ address: 'term-9' }), stderr: '' };
      }
      return { code: 0, stdout: '', stderr: '' };
    };
    const pr = { repoSlug: 'o/r', number: 7, headSha: 'abc1234', cwd: '/wt', on: null, features: ['pr-explain'] };
    const board = {
      snapshot: () => ({ prs: [pr] }),
      findPr: (r, n) => (r === 'o/r' && n === 7 ? pr : null),
      reviewsRootFor: () => '/rev',
      refresh: () => {},
    };
    const readTextFile = async () => null;
    const app = createApp({
      config: { origin: 'http://localhost', token: 'tok' },
      board, hub: { subscribe: () => new Response('') },
      files: { files: async () => ({ ok: true, files: [] }), patch: async () => ({ ok: true, patch: null }) },
      explain: createExplain({ board, exec, readTextFile }),
      readTextFile, statics: new Map(),
      pages: { index: '', login: () => '', loginCss: '', themeCss: '', tokensCss: '' },
      version: 'test',
    });
    const hdr = { authorization: 'Bearer tok', origin: 'http://localhost', 'content-type': 'application/json' };
    const req = () => app.fetch(new Request('http://localhost/api/explain', {
      method: 'POST', headers: hdr, body: JSON.stringify({ repo: 'o/r', number: 7 }),
    }));
    const p1 = req();
    for (let i = 0; i < 200 && runs === 0; i++) await Promise.resolve();
    if (runs === 0) throw new Error('first POST never reached hc run');
    const r2 = await req();
    const b2 = await r2.json();
    releaseRun();
    const r1 = await p1;
    process.stdout.write(JSON.stringify({ s1: r1.status, s2: r2.status, b2, runs }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"s1":202,"s2":409,"b2":{"error":"refused","reason":"Already generating"},"runs":1}' ]
}

@test "explainTerminalFor on isolates live terminals across machines" {
  run node --input-type=module -e "
    const { createExplain } = await import('$REPO_ROOT/ai/herdr/web/server/explain.js');
    const exec = async (cmd, args) => {
      if (args[0] === 'ls') {
        return { code: 0, stdout: JSON.stringify([{ address: 'homelab/t9', state: 'live' }]), stderr: '' };
      }
      if (args[0] === 'get') {
        return {
          code: 0,
          stdout: JSON.stringify({
            address: 'homelab/t9', state: 'live',
            labels: { 'otto.action': 'explain', 'otto.pr': 'o/r#7' },
          }),
          stderr: '',
        };
      }
      return { code: 0, stdout: '', stderr: '' };
    };
    const board = { reviewsRootFor: () => '/rev' };
    const api = createExplain({ board, exec, readTextFile: async () => null });
    const local = await api.read({ repoSlug: 'o/r', number: 7, on: null, cwd: '/wt', features: ['pr-explain'] });
    const remote = await api.read({ repoSlug: 'o/r', number: 7, on: 'homelab', cwd: '/wt', features: ['pr-explain'] });
    process.stdout.write(JSON.stringify({
      localRunning: local.running, localTerm: local.terminal,
      remoteRunning: remote.running, remoteTerm: remote.terminal,
    }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"localRunning":false,"localTerm":null,"remoteRunning":true,"remoteTerm":"homelab/t9"}' ]
}

@test "checkActive retries transient hc get failures before settling explain as ended" {
  run node --input-type=module -e "
    const { createExplain } = await import('$REPO_ROOT/ai/herdr/web/server/explain.js');
    let mode = 'live';
    const exec = async (cmd, args) => {
      if (args[0] === 'run') return { code: 0, stdout: JSON.stringify({ address: 'term-9' }), stderr: '' };
      if (args[0] === 'ls') return { code: 0, stdout: '[]', stderr: '' };
      if (args[0] === 'get') {
        if (mode === 'nz') return { code: 1, stdout: '', stderr: 'fail' };
        if (mode === 'bad') return { code: 0, stdout: 'not-json', stderr: '' };
        if (mode === 'throw') throw new Error('boom');
        if (mode === 'live') return { code: 0, stdout: JSON.stringify({ address: 'term-9', state: 'live' }), stderr: '' };
        if (mode === 'dead') return { code: 0, stdout: JSON.stringify({ address: 'term-9', state: 'finished', exit_code: 0 }), stderr: '' };
      }
      if (args[0] === 'read') return { code: 0, stdout: '', stderr: '' };
      return { code: 0, stdout: '', stderr: '' };
    };
    const pr = { repoSlug: 'o/r', number: 7, headSha: 'abc1234', cwd: '/wt', on: null, features: ['pr-explain'] };
    const board = { reviewsRootFor: () => '/rev' };
    const api = createExplain({ board, exec, readTextFile: async () => null, maxUnreadable: 5 });
    const started = await api.start(pr);
    mode = 'nz';
    const nz = await api.read(pr);
    mode = 'bad';
    const bad = await api.read(pr);
    mode = 'throw';
    const thr = await api.read(pr);
    mode = 'live';
    const recovered = await api.read(pr);
    mode = 'nz';
    const misses = [];
    for (let i = 0; i < 4; i++) misses.push(await api.read(pr));
    const last = await api.read(pr);
    process.stdout.write(JSON.stringify({
      started: started.status,
      nz: { running: nz.running, error: nz.error },
      bad: { running: bad.running, error: bad.error },
      thr: { running: thr.running, error: thr.error },
      recovered: { running: recovered.running, error: recovered.error },
      beforeCap: { running: misses[3].running, error: misses[3].error },
      last: { running: last.running, error: last.error },
    }));
  "
  [ "$status" -eq 0 ]
  [ "$output" = '{"started":202,"nz":{"running":true,"error":null},"bad":{"running":true,"error":null},"thr":{"running":true,"error":null},"recovered":{"running":true,"error":null},"beforeCap":{"running":true,"error":null},"last":{"running":false,"error":"Explaining PR ended unexpectedly."}}' ]
}
