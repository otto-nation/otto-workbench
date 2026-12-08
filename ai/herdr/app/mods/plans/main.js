// Plans: the plans and specs in each repository's workspace — status, progress, branch, PR — with Open
// session, Open plan and Open spec. No polling (T1-a): it loads on mount, when the panel comes on
// screen, on Refresh. Python owns every fact (`workspace-list`); _lib/plans.js
// words, groups and orders them.
import { View } from "gpui-kit";
import { exec, run, panes, spaces, terminals, layout, shared, setShared } from "herdr";
import { LOAD_DELAY_MS } from "./_lib/load_state.js";
import { panelOn } from "./_lib/panel_toggle.js";
import { docNote, loadPlans, plansPage, sessionNote } from "./_lib/plans.js";
import { openDoc, openPlanSession } from "./_lib/plans_open.js";
import { refreshSpinning } from "./_lib/queue_lanes.js";
import { ensureOpenState, isFolderOpen, toggleFolder as foldToggle } from "./_lib/sessions.js";
import { renderPlans } from "./view.js";

const PANEL = "plans-panel";
const WATCH_MS = 1000;

export default class Plans extends View {
  // Handlers run after the render that built them, so they use the long-lived context init receives.
  init(_props, cx) {
    this.acx = cx;
    this.result = null;
    this.notes = new Map();
    this.opening = new Set();
    this.inflight = false;
    this.again = false;
    this.refreshSince = null;
    this.shown = panelOn(layout(), PANEL);
    // Not a poll: it spawns nothing and reads only the layout, so the panel loads once each time
    // it comes on screen. herdr re-runs no render on a layout click (mods/AGENTS.md § Full screen).
    cx.timer.every(WATCH_MS, (cx) => {
      const shown = panelOn(layout(), PANEL);
      if (shown && !this.shown) this.refresh(cx);
      this.shown = shown;
    });
    this.refresh(cx);
  }

  refresh(cx) {
    if (this.inflight) {
      this.again = true;
      return;
    }
    this.inflight = true;
    this.refreshSince = Date.now();
    cx.timer.after(LOAD_DELAY_MS, (cx) => { if (this.refreshSince != null) cx.notify(); });
    cx.spawn(async (cx) => {
      try {
        this.result = await loadPlans(exec, { on: null, cwd: null });
      } finally {
        this.inflight = false;
        this.refreshSince = null;
        cx.notify();
        if (this.again) {
          this.again = false;
          this.refresh(cx);
        }
      }
    });
  }

  refreshNow() {
    this.refresh(this.acx);
    this.acx.notify();
  }

  toggleFolder(key, groupCount, allKeys) {
    setShared("plans.open", foldToggle(shared("plans.open"), key, groupCount, allKeys));
    this.acx.notify();
  }

  toggleFinished() {
    setShared("plans.finished", !shared("plans.finished"));
    this.acx.notify();
  }

  deps(cx) {
    return { exec, run, panes, spaces, terminals, sleep: (ms) => cx.sleep(ms) };
  }

  // Run one row action: the row is busy until it settles, and what it says stays beside the row.
  act(row, fn, noteFor = sessionNote) {
    if (this.opening.has(row.key)) return;
    this.notes.delete(row.key);
    this.opening.add(row.key);
    this.acx.spawn(async (cx) => {
      let note;
      try {
        note = noteFor(await fn(cx));
      } catch (err) {
        note = { kind: "fail", message: String(err?.message ?? err) };
      }
      this.opening.delete(row.key);
      if (note != null) this.notes.set(row.key, note);
      cx.notify();
    });
    this.acx.notify();
  }

  openSession(row) {
    this.act(row, (cx) => openPlanSession(this.deps(cx), row));
  }

  openFile(row, path) {
    this.act(row, (cx) => openDoc(this.deps(cx), path), docNote);
  }

  render(_cx) {
    const nowMs = Date.now();
    const showFinished = Boolean(shared("plans.finished"));
    const page = plansPage({ result: this.result, showFinished }, nowMs);
    const allKeys = page.groups.map((g) => g.key);
    const open = ensureOpenState(shared("plans.open"), allKeys);
    if (open != null && shared("plans.open") == null) setShared("plans.open", open);
    return renderPlans({
      page,
      showFinished,
      spinning: refreshSpinning(this.refreshSince, nowMs),
      busyOf: (key) => this.opening.has(key),
      noteOf: (key) => this.notes.get(key) ?? null,
      isOpen: (key) => isFolderOpen(open ?? shared("plans.open"), key, page.groups.length),
      onHub: () => run("layout.select", { stack: "panel-body", child: "workbench-panel" }),
      onToggleFolder: (key) => this.toggleFolder(key, page.groups.length, allKeys),
      onToggleFinished: () => this.toggleFinished(),
      onRefresh: () => this.refreshNow(),
      onOpenSession: (row) => this.openSession(row),
      onOpenFile: (row, path) => this.openFile(row, path),
    });
  }
}
