#!/usr/bin/env bats
# Tests for herdr-app PR board local lane overlay.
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

_ov() {
  run node --input-type=module -e "
    const m = await import('$REPO_ROOT/ai/herdr/app/mods/_lib/board_overlay.js');
    process.stdout.write(JSON.stringify($1));
  "
}

@test "overlayKey is repoSlug#number" {
  _ov 'm.overlayKey({ repoSlug: "Acme/R", number: 12 })'
  [ "$status" -eq 0 ]
  [ "$output" = '"Acme/R#12"' ]
}

@test "overlayAfter start sets team in-progress, mine in-review, reviewing true" {
  _ov '(() => {
    const overlay = {};
    const pr = { repoSlug: "o/r", number: 7 };
    m.overlayAfter({ overlay, action: "start", pr, tab: "team" });
    return overlay;
  })()'
  [ "$status" -eq 0 ]
  jq -e '.[ "o/r#7" ].pendingLane.team == "in-progress" and .[ "o/r#7" ].pendingLane.mine == "in-review" and .[ "o/r#7" ].reviewing == true' <<<"$output"
}

@test "overlayAfter finishUnposted sets team review-ready, clears reviewing, does not set mine" {
  _ov '(() => {
    const overlay = {};
    const pr = { repoSlug: "o/r", number: 7 };
    m.overlayAfter({ overlay, action: "start", pr, tab: "team" });
    m.overlayAfter({ overlay, action: "finishUnposted", pr, tab: "team" });
    return overlay["o/r#7"];
  })()'
  [ "$status" -eq 0 ]
  jq -e '.pendingLane.team == "review-ready" and (.pendingLane | has("mine") | not) and .reviewing == false' <<<"$output"
}

@test "overlayActionForExit fails review/rerun/force-review on non-zero or missing exit" {
  _ov '({
    ok: m.overlayActionForExit("review", 0),
    rerunOk: m.overlayActionForExit("rerun", 0),
    forceOk: m.overlayActionForExit("force-review", 0),
    forceFail: m.overlayActionForExit("force-review", 2),
    fail: m.overlayActionForExit("review", 1),
    missing: m.overlayActionForExit("rerun", null),
    other: m.overlayActionForExit("approve", 0),
  })'
  [ "$status" -eq 0 ]
  jq -e '.ok=="finishUnposted" and .rerunOk=="finishUnposted" and .forceOk=="finishUnposted" and .forceFail=="fail" and .fail=="fail" and .missing=="fail" and .other==null' <<<"$output"
}

@test "overlayAfter fail deletes the entry" {
  _ov '(() => {
    const overlay = {};
    const pr = { repoSlug: "o/r", number: 7 };
    m.overlayAfter({ overlay, action: "start", pr, tab: "mine" });
    m.overlayAfter({ overlay, action: "fail", pr, tab: "mine" });
    return overlay;
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '{}' ]
}

@test "applyOverlay copies pendingLane and reviewing onto the matching PR only" {
  _ov '(() => {
    const prs = [
      { repoSlug: "o/r", number: 7, title: "a", lanes: { team: "open" } },
      { repoSlug: "o/r", number: 8, title: "b" },
    ];
    const overlay = {};
    m.overlayAfter({ overlay, action: "start", pr: prs[0], tab: "team" });
    const out = m.applyOverlay(prs, overlay);
    return {
      first: { pendingLane: out[0].pendingLane, reviewing: out[0].reviewing, title: out[0].title },
      second: { pendingLane: out[1].pendingLane, reviewing: out[1].reviewing },
      orig: prs[0].pendingLane ?? null,
    };
  })()'
  [ "$status" -eq 0 ]
  jq -e '.first.pendingLane.team == "in-progress" and .first.pendingLane.mine == "in-review" and .first.reviewing == true and .first.title == "a" and .second.pendingLane == null and .second.reviewing == null and .orig == null' <<<"$output"
}

@test "applyOverlay copies reviewing false from finishUnposted" {
  _ov '(() => {
    const pr = { repoSlug: "o/r", number: 7, reviewing: true };
    const overlay = {};
    m.overlayAfter({ overlay, action: "finishUnposted", pr, tab: "team" });
    return m.applyOverlay([pr], overlay)[0].reviewing;
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = 'false' ]
}

@test "reconcileOverlay drops an entry whose document lane already matches" {
  _ov '(() => {
    const overlay = {};
    const pr = { repoSlug: "o/r", number: 7, lanes: { team: "review-ready", mine: "in-review" } };
    m.overlayAfter({ overlay, action: "finishUnposted", pr, tab: "team" });
    m.reconcileOverlay(overlay, [pr]);
    return overlay;
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '{}' ]
}

@test "reconcileOverlay keeps an entry whose document lane has not caught up" {
  _ov '(() => {
    const overlay = {};
    const pr = { repoSlug: "o/r", number: 7, lanes: { team: "open", mine: "awaiting-review" } };
    m.overlayAfter({ overlay, action: "start", pr, tab: "team" });
    m.reconcileOverlay(overlay, [pr]);
    return Object.keys(overlay);
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '["o/r#7"]' ]
}

@test "reconcileOverlay drops when a running queue ticket already matches start" {
  _ov '(() => {
    const overlay = {};
    const pr = {
      repoSlug: "o/r", number: 7, queue: { state: "running" },
      lanes: { team: "open", mine: "awaiting-review", team_reviewing: "in-progress", mine_reviewing: "in-review" },
    };
    m.overlayAfter({ overlay, action: "start", pr, tab: "team" });
    m.reconcileOverlay(overlay, [pr]);
    return overlay;
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '{}' ]
}

@test "reconcileOverlay drops when live reviewing already matches start" {
  _ov '(() => {
    const overlay = {};
    const pr = {
      repoSlug: "o/r", number: 7, reviewing: true,
      lanes: { team: "open", mine: "awaiting-review", team_reviewing: "in-progress", mine_reviewing: "in-review" },
    };
    m.overlayAfter({ overlay, action: "start", pr, tab: "team" });
    m.reconcileOverlay(overlay, [pr]);
    return overlay;
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '{}' ]
}

@test "reconcileOverlay compares document lanes, not overlaid laneOf" {
  _ov '(() => {
    const overlay = {};
    const pr = { repoSlug: "o/r", number: 7, lanes: { team: "open", mine: "awaiting-review" } };
    m.overlayAfter({ overlay, action: "finishUnposted", pr, tab: "team" });
    const painted = m.applyOverlay([pr], overlay);
    m.reconcileOverlay(overlay, painted);
    return Object.keys(overlay);
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '["o/r#7"]' ]
}

@test "reconcileOverlay deletes an entry when the PR is gone" {
  _ov '(() => {
    const overlay = {};
    const pr = { repoSlug: "o/r", number: 7, lanes: { team: "open" } };
    m.overlayAfter({ overlay, action: "start", pr, tab: "team" });
    m.reconcileOverlay(overlay, []);
    return overlay;
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '{}' ]
}

@test "reconcileOverlay deletes an entry with empty pendingLane" {
  _ov '(() => {
    const overlay = { "o/r#7": { pendingLane: {}, reviewing: true } };
    const pr = { repoSlug: "o/r", number: 7, lanes: { team: "open" } };
    m.reconcileOverlay(overlay, [pr]);
    return overlay;
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '{}' ]
}

@test "reconcileOverlay keeps start when painted reviewing would otherwise match" {
  _ov '(() => {
    const overlay = {};
    const pr = {
      repoSlug: "o/r", number: 7,
      lanes: { team: "open", mine: "awaiting-review", team_reviewing: "in-progress", mine_reviewing: "in-review" },
    };
    m.overlayAfter({ overlay, action: "start", pr, tab: "team" });
    const painted = m.applyOverlay([pr], overlay);
    m.reconcileOverlay(overlay, painted);
    return Object.keys(overlay);
  })()'
  [ "$status" -eq 0 ]
  [ "$output" = '["o/r#7"]' ]
}
