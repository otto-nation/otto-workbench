// Hosts: this machine's host-health and each remote's, polled while this pane is shown.
import { View } from "gpui-kit";
import { exec, shared, setShared, layout, run } from "herdr";
import { eachByMachine, machineOf } from "./_lib/board_pull.js";
import { filterBarModel, matchesText } from "./_lib/filter_core.js";
import { hostPage, hostsModel } from "./_lib/hosts.js";
import { loadHealth } from "./_lib/hosts_load.js";
import { LOAD_DELAY_MS } from "./_lib/load_state.js";
import { clearMachine, navStateOf, pageOf, selectMachine } from "./_lib/machine_nav.js";
import { panelOn } from "./_lib/panel_toggle.js";
import { machineTargets } from "./_lib/machines.js";
import { refreshSpinning } from "./_lib/queue_lanes.js";
import { FilterBar } from "./_ui/filter_bar.js";
import { renderHosts } from "./view.js";

const navState = () => navStateOf(shared("hosts.machine"));

export default class Hosts extends View {
  // Handlers run after the render that built them; a redraw or task requested through that render's
  // cx is dropped or delayed, so they go through the long-lived context init receives.
  init(_props, cx) {
    this.acx = cx;
    this.byOn = new Map();
    this.inflight = false;
    this.again = false;
    this.refreshSince = null;
    this.by = "cpu";
    this.filterBar = new FilterBar(cx, { id: "hosts", placeholder: "Search processes" });
    cx.timer.every(15000, (cx) => { if (panelOn(layout(), "hosts-panel")) this.refresh(cx); });
    this.refresh(cx);
  }

  targets() {
    return machineTargets();
  }

  queryOf() {
    const raw = shared("hosts.filters");
    return typeof raw?.query === "string" ? raw.query : "";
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
      const prev = this.byOn.get(key);
      const result = await loadHealth(exec, t);
      const at = result.ok ? Date.now() : prev?.at;
      const health = result.ok ? result.health : prev?.health;
      this.byOn.set(key, { result, at, health });
    });
  }

  openMachine(key) {
    setShared("hosts.machine", selectMachine(navState(), key).machine);
    this.acx.notify();
  }

  closeMachine() {
    setShared("hosts.machine", clearMachine(navState()).machine);
    this.acx.notify();
  }

  setBy(by) {
    this.by = by;
    this.acx.notify();
  }

  applyFilter(action) {
    const name = String(action ?? "");
    if (name.startsWith("query:")) {
      setShared("hosts.filters", { query: name.slice(6) });
    } else if (name === "clear:hosts") {
      setShared("hosts.filters", { query: "" });
    }
    this.acx.notify();
  }

  entries() {
    return this.targets().map((t) => {
      const key = machineOf(t.on);
      const rec = this.byOn.get(key);
      return {
        on: t.on,
        key,
        title: t.on ?? "This computer",
        result: rec?.result,
        at: rec?.at,
        health: rec?.health,
      };
    });
  }

  model(nowMs) {
    const entries = this.entries();
    const current = pageOf(navState(), entries);
    const page = current == null ? null : hostPage(current, nowMs, this.by);
    const query = this.queryOf();
    if (page != null && query) {
      page.processes = (page.processes ?? []).filter((p) => matchesText([p.command, p.meta], query));
    }
    return {
      cards: hostsModel(entries, nowMs),
      page,
      key: current == null ? "" : current.key,
    };
  }

  render(_cx) {
    const nowMs = Date.now();
    const model = this.model(nowMs);
    const query = this.queryOf();
    this.filterBar.setQuery(query);
    return renderHosts({
      ...model,
      by: this.by,
      spinning: refreshSpinning(this.refreshSince, nowMs),
      filterBar: this.filterBar,
      filterModel: filterBarModel({
        query,
        clearAction: "clear:hosts",
        emptyLabel: "No process data",
        matchNoun: "processes",
      }),
      onFilter: (action) => this.applyFilter(action),
      onSelectMachine: (key) => this.openMachine(key),
      onBack: () => this.closeMachine(),
      onHub: () => run("layout.select", { stack: "panel-body", child: "workbench-panel" }),
      onBy: (by) => this.setBy(by),
      onRefresh: () => this.refreshNow(),
    });
  }
}
