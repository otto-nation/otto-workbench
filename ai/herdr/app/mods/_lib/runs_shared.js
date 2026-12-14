// What every copy of the prs mod shares about `pr batch` runs: one machine map (the runs and
// documents each pull reads), the redraw subscribers, the timer-tick bookkeeping that keeps two
// copies from polling `pr batch status` twice per interval, and the set of run folders being
// watched. herdr evaluates this module once per mod, so the panel copy and a tab opened with
// tab.new see the same object. State here is per mod directory and resets when the mod reloads;
// a copy opening then starts cold.
//
// Each copy still owns what is its own view: the pin, the open PR and the panels. It joins with
// the targets it reads, the run it pinned, and what to do once a pull lands.
//
// A copy has no close hook, so a redraw callback that throws is dropped rather than kept. A
// joined copy stays joined, so its targets keep counting until the mod reloads.

let runs = null;

export function sharedRuns(now = Date.now) {
  if (runs) return runs;
  const copies = new Set();
  const listeners = new Set();
  let lastTick = -Infinity;
  runs = {
    machines: new Map(),
    // Run folders a copy is watching; a folder is watched once however many copies want it.
    watching: new Set(),
    join(copy) {
      copies.add(copy);
      return copy;
    },
    // Every target any copy reads, so one copy leaving a machine out does not drop it for the rest.
    targets() {
      const wanted = new Map();
      for (const copy of copies) {
        for (const t of copy.machinesOf() ?? []) {
          const key = String(t?.on ?? '');
          if (!wanted.has(key)) wanted.set(key, { on: t.on ?? null, cwd: t.cwd });
        }
      }
      return wanted;
    },
    // Every run any copy pinned, so a pull for one copy keeps the document the other is showing.
    pins() {
      return [...copies].map((copy) => copy.pinned()).filter(Boolean);
    },
    // A pull landed: every copy reacts, not only the one whose pull it was.
    pulled(m) {
      for (const copy of [...copies]) copy.onPulled(m);
    },
    subscribe(fn) {
      listeners.add(fn);
      return () => listeners.delete(fn);
    },
    changed() {
      for (const fn of [...listeners]) {
        try { fn(); } catch { listeners.delete(fn); }
      }
    },
    // A timer tick yields when another copy's tick ran within `gapMs`; returns whether to run.
    tick(gapMs) {
      if (now() - lastTick < gapMs) return false;
      lastTick = now();
      return true;
    },
  };
  return runs;
}

// For tests: drop the shared runs so the next sharedRuns() builds a fresh one.
export function resetSharedRuns() {
  runs = null;
}
