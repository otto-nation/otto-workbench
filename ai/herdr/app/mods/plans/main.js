// Plans: the plans and specs in each repository's workspace on this machine and each remote —
// status, progress, branch, PR — with Open session, Open plan and Open spec. No polling (T1-a):
// it loads on mount, when the panel comes on screen, on Refresh. Python owns every fact
// (`plans list`); _lib/plans.js words, groups and orders them.
import { View } from "gpui-kit";
import { exec, run, panes, spaces, terminals, layout, shared, setShared } from "herdr";
import { eachByMachine, machineOf } from "./_lib/board_pull.js";
import { LOAD_DELAY_MS } from "./_lib/load_state.js";
import { clearMachine, navStateOf, pageOf, selectMachine } from "./_lib/machine_nav.js";
import { machineTargets } from "./_lib/machines.js";
import { panelOn } from "./_lib/panel_toggle.js";
import { machineFiltersOf, withMachineFilters } from "./_lib/filter_core.js";
import {
  barModel, defaultFilters, docNote, filterAction, homeCards, loadPlans, machinePlans, sessionNote,
} from "./_lib/plans.js";
import { openDoc, openPlanSession } from "./_lib/plans_open.js";
import { refreshSpinning } from "./_lib/queue_lanes.js";
import { ensureOpenState, isFolderOpen, toggleFolder as foldToggle } from "./_lib/sessions.js";
import { FilterBar } from "./_ui/filter_bar.js";
import { renderPlans } from "./view.js";

const PANEL = "plans-panel";
const WATCH_MS = 1000;
const navState = () => navStateOf(shared("plans.machine"));

export default class Plans extends View {
  // Handlers run after the render that built them, so they use the long-lived context init receives.
  init(_props, cx) {
    this.acx = cx;
    this.byOn = new Map();
    this.notes = new Map();
    this.opening = new Set();
    this.inflight = false;
    this.again = false;
    this.refreshSince = null;
    this.shown = panelOn(layout(), PANEL);
    this.filterBar = new FilterBar(cx, { id: "plans", placeholder: "Search plans" });
    // Not a poll: it spawns nothing and reads only the layout, so the panel loads once each time
    // it comes on screen. herdr re-runs no render on a layout click (mods/AGENTS.md § Full screen).
    cx.timer.every(WATCH_MS, (cx) => {
      const shown = panelOn(layout(), PANEL);
      if (shown && !this.shown) this.refresh(cx);
      this.shown = shown;
    });
    this.refresh(cx);
  }

  targets() {
    return machineTargets();
  }

  filtersOf(key) {
    return machineFiltersOf(shared("plans.filters"), key, defaultFilters());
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
        await this.pull();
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

  async pull() {
    const wanted = this.targets();
    const keys = new Set(wanted.map((t) => machineOf(t.on)));
    for (const key of [...this.byOn.keys()]) {
      if (!keys.has(key)) this.byOn.delete(key);
    }
    await eachByMachine(wanted, (t) => t.on, async (t) => {
      const key = machineOf(t.on);
      this.byOn.set(key, await loadPlans(exec, { on: t.on, cwd: t.cwd }));
    });
  }

  toggleFolder(key, groupCount, allKeys) {
    setShared("plans.open", foldToggle(shared("plans.open"), key, groupCount, allKeys));
    this.acx.notify();
  }

  applyFilter(action) {
    const key = navState().machine ?? "";
    const next = filterAction(this.filtersOf(key), action);
    setShared("plans.filters", withMachineFilters(shared("plans.filters"), key, next));
    this.acx.notify();
  }

  openMachine(key) {
    setShared("plans.machine", selectMachine(navState(), key).machine);
    setShared("plans.open", null);
    this.acx.notify();
  }

  back() {
    setShared("plans.machine", clearMachine(navState()).machine);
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
    this.act(row, (cx) => openDoc(this.deps(cx), path, row.on), docNote);
  }

  machines(nowMs, filtersFor) {
    return this.targets().map((t) => {
      const key = machineOf(t.on);
      const filters = filtersFor ? filtersFor(key) : this.filtersOf(key);
      return machinePlans({
        key, on: t.on, title: t.on ?? "This computer", result: this.byOn.get(key), filters,
      }, nowMs);
    });
  }

  render(_cx) {
    const nowMs = Date.now();
    const cards = homeCards(this.machines(nowMs, () => defaultFilters()));
    const machines = this.machines(nowMs);
    const page = pageOf(navState(), machines);
    const groups = page?.groups ?? [];
    const allKeys = groups.map((g) => g.key);
    const open = ensureOpenState(shared("plans.open"), allKeys);
    if (open != null && shared("plans.open") == null) setShared("plans.open", open);
    const filters = this.filtersOf(page?.key ?? navState().machine ?? "");
    this.filterBar.setQuery(filters.query);
    return renderPlans({
      cards,
      page,
      spinning: refreshSpinning(this.refreshSince, nowMs),
      busyOf: (key) => this.opening.has(key),
      noteOf: (key) => this.notes.get(key) ?? null,
      isOpen: (key) => isFolderOpen(open ?? shared("plans.open"), key, groups.length),
      filterBar: this.filterBar,
      filterModel: barModel(filters, { repos: page?.repos ?? [] }),
      onFilter: (action) => this.applyFilter(action),
      onSelectMachine: (key) => this.openMachine(key),
      onBack: () => this.back(),
      onHub: () => run("layout.select", { stack: "panel-body", child: "workbench-panel" }),
      onToggleFolder: (key) => this.toggleFolder(key, groups.length, allKeys),
      onRefresh: () => this.refreshNow(),
      onOpenSession: (row) => this.openSession(row),
      onOpenFile: (row, path) => this.openFile(row, path),
    });
  }
}
