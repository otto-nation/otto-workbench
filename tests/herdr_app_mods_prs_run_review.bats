#!/usr/bin/env bats
# The PRs mod opens a review run from the machine it ran on: the file is read with the run's own
# machine, and two machines' runs (same stamp, or both live) never share a cached body.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/prs/*.js ai/herdr/app/mods/_lib/*.js ai/herdr/app/mods/_ui/*.js tests/herdr_app_host_helper.bash tests/fixtures/board_document.json

setup() {
  load 'test_helper'
  common_setup
  load 'herdr_app_host_helper'
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  _host_setup
}
teardown() { common_teardown; }

# A board over PR #7 whose detail holds four runs: the same stamp and the same path on this Mac and on
# homelab, and a live run (stamp "") at one time on each. `reads` is every [path, on] herdr read.
RUNS="$(cat <<'RUNS_JS'
const fs = await import("node:fs");
const doc = { ...JSON.parse(fs.readFileSync(FIX, "utf8")), reviews_root: "/rv" };
H.spacesList = [{ active: true, machine: null, folder: "/w/box", tabs: [{ id: "tab0" }] }];
H.panesList = [{ pane: "p0", tab: "tab0", cwd: "/w/box" }];
H.focusedPane = { pane: "p0" };
const { default: PrsBoard } = await import(M + "/main.js");
const reads = [];
H.exec = fakePr(doc);
H.readTextFile = async (path, opts = {}) => { reads.push([path, opts.on ?? null]); return "body of " + (opts.on ?? "mac"); };
const host = fakeCx();
const after = host.cx.timer.after;
host.cx.timer.after = (ms, fn) => { after(ms, fn); return { cancel() {} }; };
const b = new PrsBoard();
b.init({}, host.cx);
await host.settle();
const pr7 = b.stateView().prs.find((p) => p.number === 7);
b.openDetail(pr7, host.cx);
const { detailOf } = await import(M + "/detail.js");
const at = "2026-08-18T13:00:00Z";
const run = (extra) => ({ review_file: "/rv/x/review.md", reviewed_at: at, ...extra });
const runs = [
  run({ stamp: "s1", machine: null }),
  run({ stamp: "s1", machine: "homelab", elsewhere: true }),
  run({ stamp: "", machine: null }),
  run({ stamp: "", machine: "homelab", elsewhere: true }),
];
// The card's primary is the Mac; a run's machine is what decides where its file is read.
b.detail = { ...detailOf(pr7), on: null, runs };
const { runKey } = await import(M + "/_lib/history.js");
const keys = runs.map(runKey);
const open = async (key) => { b.onSelect(key); await host.settle(); };
RUNS_JS
)"

@test "run review: each run is read from its own machine, though the card's primary is another" {
  _host "$RUNS
    await open(keys[1]);
    await open(keys[0]);
    out({ keys, reads, a: b.bodyFor(keys[1])?.text, m: b.bodyFor(keys[0])?.text });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"keys":["s1","homelab:s1","live@2026-08-18T13:00:00Z","homelab:live@2026-08-18T13:00:00Z"],"reads":[["/rv/x/review.md","homelab"],["/rv/x/review.md",null]],"a":"body of homelab","m":"body of mac"}' ]
}

@test "run review: two live runs at one time on two machines keep separate bodies" {
  _host "$RUNS
    await open(keys[2]);
    await open(keys[3]);
    out({ reads, mac: b.bodyFor(keys[2])?.text, lab: b.bodyFor(keys[3])?.text, cached: b.reviews.size });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"reads":[["/rv/x/review.md",null],["/rv/x/review.md","homelab"]],"mac":"body of mac","lab":"body of homelab","cached":2}' ]
}

@test "run review: a card whose primary is homelab still reads this Mac's run on this Mac" {
  _host "$RUNS
    b.detail = { ...b.detail, on: 'homelab' };
    await open(keys[0]);
    out({ reads, body: b.bodyFor(keys[0])?.text });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"reads":[["/rv/x/review.md",null]],"body":"body of mac"}' ]
}

@test "run review: a run's cached body is keyed by the run's machine, not the card's primary" {
  _host "$RUNS
    b.detail = { ...b.detail, on: 'homelab' };
    await open(keys[0]);
    const before = b.bodyFor(keys[0])?.text;
    b.detail = { ...b.detail, on: 'studio' };
    out({ before, after: b.bodyFor(keys[0])?.text, cached: b.reviews.size, reads: reads.length });"
  [ "$status" -eq 0 ]
  [ "$output" = '{"before":"body of mac","after":"body of mac","cached":1,"reads":1}' ]
}

@test "finish: an approve that exits 0 pulls in full; a failed one and a comment read the listing" {
  _host "$RUNS
    const seen = [];
    b.refresh = (cx, opts) => seen.push(opts);
    const end = (action, exitCode) => {
      const id = 't-' + seen.length;
      b.actionOf.set(id, { action, exitCode: null });
      b.finish(id, { exitCode }, b.detail, host.cx);
    };
    end('post-approve', 0);
    end('post-approve', 1);
    end('publish-request-changes', 0);
    end('post-comment', 0);
    out(seen);"
  [ "$status" -eq 0 ]
  [ "$output" = '[{"listingOnly":false},{"listingOnly":true},{"listingOnly":false},{"listingOnly":true}]' ]
}
