// What every copy of the prs mod shares: the board store (one cache, one set of pulls) and the
// pull bookkeeping that keeps two copies from polling the same thing twice. herdr evaluates this
// module once per mod, so the panel copy and a tab opened with tab.new see the same object. State
// here is per mod directory and resets when the mod reloads; a copy opening then starts cold.
//
// A copy has no close hook, so a redraw callback that throws is dropped rather than kept.
import { createBoardStore } from "./board_store.js";

let board = null;

export function sharedBoard(exec, now = Date.now) {
  if (board) return board;
  const listeners = new Set();
  const inflight = { full: 0, listing: 0 };
  const lastEnd = { full: -Infinity, listing: -Infinity };
  board = {
    store: createBoardStore({ exec, now }),
    // Redraw every copy that registered, not only the one whose pull changed the data.
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    changed() {
      for (const fn of [...listeners]) {
        try { fn(); } catch { listeners.delete(fn); }
      }
    },
    // A pull of `kind` ('full' | 'listing') is about to start. A timer tick (`gapMs` > 0) yields to a
    // pull of that kind already running, or one that finished within `gapMs`; anything else (a
    // manual refresh, a scope change) always runs. Returns the release to call when the pull ends,
    // or null when the tick should be skipped.
    claim(kind, gapMs = 0) {
      if (gapMs > 0 && (inflight[kind] > 0 || now() - lastEnd[kind] < gapMs)) return null;
      inflight[kind] += 1;
      return () => {
        inflight[kind] -= 1;
        lastEnd[kind] = now();
      };
    },
  };
  return board;
}

// For tests: drop the shared board so the next sharedBoard() builds a fresh one.
export function resetSharedBoard() {
  board = null;
}
