// Settings: models.session and models.{deep,standard,light} over `otto-workbench config`,
// plus explicit `otto-workbench ai sync`, per machine. No polling (loads on mount, when
// the panel comes on screen, and on Refresh).
import { View } from "gpui-kit";
import { InputState } from "gpui-base";
import { exec, layout, run, shared, setShared } from "herdr";
import { eachByMachine, machineOf } from "./_lib/board_pull.js";
import { LOAD_DELAY_MS } from "./_lib/load_state.js";
import { clearMachine, navStateOf, pageOf, selectMachine } from "./_lib/machine_nav.js";
import { machineTargets } from "./_lib/machines.js";
import { panelOn } from "./_lib/panel_toggle.js";
import { refreshSpinning } from "./_lib/queue_lanes.js";
import {
  SETTINGS_TARGETS, createMachineBusy, loadConfigModels, loadModelChoices, machineSummary,
  runAiSync, saveTarget,
} from "./_lib/settings.js";
import { renderSettings } from "./view.js";

const PANEL = "settings-panel";
const WATCH_MS = 1000;
const navState = () => navStateOf(shared("settings.machine"));

export default class Settings extends View {
  // Handlers run after the render that built them, so they use the long-lived context init receives.
  init(_props, cx) {
    this.acx = cx;
    this.byOn = new Map();
    this.dirtyByOn = new Set();
    this.noteByOn = new Map();
    this.writesByOn = new Map();
    this.machineBusy = createMachineBusy();
    this.openTarget = null;
    this.customOpen = null;
    this.query = "";
    this.inflight = false;
    this.again = false;
    this.refreshSince = null;
    this.shown = panelOn(layout(), PANEL);

    this.search = InputState.new({ placeholder: "Search" });
    this.search.on("change", () => {
      this.query = this.search.value();
      this.acx.notify();
    });
    this.customInputs = new Map(SETTINGS_TARGETS.map((target) => {
      const state = InputState.new({ placeholder: "provider/model[:level]" });
      state.on("change", () => this.acx.notify());
      return [target, state];
    }));

    // Not a poll: it spawns nothing and reads only the layout, so the panel loads once each time
    // it comes on screen.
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

  currentKey() {
    const page = pageOf(navState(), this.entries());
    return page == null ? null : page.key;
  }

  currentCtx() {
    const page = pageOf(navState(), this.entries());
    return page == null ? null : { on: page.on, cwd: page.cwd };
  }

  recOf(key) {
    return this.byOn.get(key) ?? { models: null, choices: null };
  }

  refresh(cx) {
    if (this.inflight) {
      this.again = true;
      return;
    }
    this.inflight = true;
    const started = new Map(this.writesByOn);
    this.refreshSince = Date.now();
    cx.timer.after(LOAD_DELAY_MS, (cx) => { if (this.refreshSince != null) cx.notify(); });
    cx.spawn(async (cx) => {
      try {
        await this.pull(started);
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
    const key = this.currentKey();
    if (key != null) this.noteByOn.delete(key);
    this.refresh(this.acx);
    this.acx.notify();
  }

  async pull(started) {
    const wanted = this.targets();
    const keys = new Set(wanted.map((t) => machineOf(t.on)));
    for (const key of [...this.byOn.keys()]) {
      if (!keys.has(key)) this.byOn.delete(key);
    }
    await eachByMachine(wanted, (t) => t.on, async (t) => {
      const key = machineOf(t.on);
      const [models, choices] = await Promise.all([
        loadConfigModels(exec, t),
        loadModelChoices(exec, t),
      ]);
      if ((started.get(key) ?? 0) !== (this.writesByOn.get(key) ?? 0)) {
        this.again = true;
        return;
      }
      const prev = this.recOf(key);
      this.byOn.set(key, {
        models,
        choices: choices.ok || prev.choices == null ? choices : prev.choices,
      });
    });
  }

  entries() {
    return this.targets().map((t) => {
      const key = machineOf(t.on);
      return { ...t, key, title: t.on ?? "This computer" };
    });
  }

  cards() {
    return this.entries().map((e) => {
      const rec = this.recOf(e.key);
      const summary = machineSummary(rec.models);
      return {
        key: e.key,
        title: e.title,
        counts: this.dirtyByOn.has(e.key)
          ? [summary.counts, "unsynced"].filter(Boolean).join(" · ")
          : summary.counts,
        status: summary.status,
      };
    });
  }

  openMachine(key) {
    this.openTarget = null;
    this.customOpen = null;
    setShared("settings.machine", selectMachine(navState(), key).machine);
    this.acx.notify();
  }

  back() {
    this.openTarget = null;
    this.customOpen = null;
    setShared("settings.machine", clearMachine(navState()).machine);
    this.acx.notify();
  }

  toggleTarget(target, open, current) {
    if (open) {
      this.openTarget = target;
      this.customOpen = null;
      this.query = "";
      this.search.set_value("");
      this.customInputs.get(target)?.set_value(current || "");
      const key = this.currentKey();
      if (key != null && this.recOf(key).choices == null && !this.machineBusy.choicesLoading(key)) this.pullChoices();
    } else if (this.openTarget === target) {
      this.openTarget = null;
      this.customOpen = null;
    }
    this.acx.notify();
  }

  pullChoices() {
    const ctx = this.currentCtx();
    const key = this.currentKey();
    if (ctx == null || key == null) return;
    this.machineBusy.setChoicesLoading(key, true);
    this.acx.spawn(async (cx) => {
      try {
        const choices = await loadModelChoices(exec, ctx);
        const prev = this.recOf(key);
        this.byOn.set(key, { ...prev, choices });
      } finally {
        this.machineBusy.setChoicesLoading(key, false);
        cx.notify();
      }
    });
  }

  openCustom(target) {
    this.customOpen = target;
    this.acx.notify();
  }

  writeValue(target, value) {
    const ctx = this.currentCtx();
    const key = this.currentKey();
    if (ctx == null || key == null || this.machineBusy.busy(key)) return;
    this.machineBusy.setSaving(key, true);
    this.noteByOn.delete(key);
    this.openTarget = null;
    this.customOpen = null;
    this.acx.notify();
    this.acx.spawn(async (cx) => {
      try {
        const saved = await saveTarget(exec, target, value, ctx);
        if (!saved.ok) {
          this.noteByOn.set(key, saved.error?.message ?? "Could not update setting");
          return;
        }
        this.dirtyByOn.add(key);
        this.writesByOn.set(key, (this.writesByOn.get(key) ?? 0) + 1);
        const [models, choices] = await Promise.all([
          loadConfigModels(exec, ctx),
          loadModelChoices(exec, ctx),
        ]);
        const prev = this.recOf(key);
        if (models.ok) {
          this.byOn.set(key, { models, choices: choices.ok || prev.choices == null ? choices : prev.choices });
        } else {
          this.noteByOn.set(key, models.error?.message ?? "Config incomplete");
          this.byOn.set(key, { ...prev, choices: choices.ok || prev.choices == null ? choices : prev.choices });
        }
      } finally {
        this.machineBusy.setSaving(key, false);
        cx.notify();
      }
    });
  }

  saveCustom(target) {
    const val = this.customInputs.get(target)?.value() ?? "";
    this.writeValue(target, val);
  }

  syncNow() {
    const ctx = this.currentCtx();
    const key = this.currentKey();
    if (ctx == null || key == null || !this.dirtyByOn.has(key) || this.machineBusy.busy(key)) return;
    this.machineBusy.setSyncing(key, true);
    this.noteByOn.delete(key);
    this.acx.notify();
    this.acx.spawn(async (cx) => {
      try {
        const ran = await runAiSync(exec, ctx);
        if (!ran.ok) {
          this.noteByOn.set(key, ran.error?.message ?? "Sync failed");
          return;
        }
        this.dirtyByOn.delete(key);
        const models = await loadConfigModels(exec, ctx);
        const prev = this.recOf(key);
        if (models.ok) {
          this.byOn.set(key, { ...prev, models });
        } else {
          this.noteByOn.set(key, models.error?.message ?? "Synced, but could not reload settings");
        }
      } finally {
        this.machineBusy.setSyncing(key, false);
        cx.notify();
      }
    });
  }

  render(_cx) {
    const page = pageOf(navState(), this.entries());
    const rec = page == null ? null : this.recOf(page.key);
    return renderSettings({
      cards: this.cards(),
      page,
      models: rec?.models ?? null,
      choices: rec?.choices ?? null,
      openTarget: this.openTarget,
      customOpen: this.customOpen,
      query: this.query,
      search: this.search,
      customInputs: this.customInputs,
      dirty: page != null && this.dirtyByOn.has(page.key),
      saving: page != null && this.machineBusy.saving(page.key),
      syncing: page != null && this.machineBusy.syncing(page.key),
      busy: page != null && this.machineBusy.busy(page.key),
      note: page == null ? null : (this.noteByOn.get(page.key) ?? null),
      spinning: refreshSpinning(this.refreshSince, Date.now()),
      onRefresh: () => this.refreshNow(),
      onSelectMachine: (key) => this.openMachine(key),
      onBack: () => this.back(),
      onHub: () => run("layout.select", { stack: "panel-body", child: "workbench-panel" }),
      onToggleTarget: (target, open, current) => this.toggleTarget(target, open, current),
      onPick: (target, ref) => this.writeValue(target, ref),
      onOpenCustom: (target) => this.openCustom(target),
      onSaveCustom: (target) => this.saveCustom(target),
      onSync: () => this.syncNow(),
    });
  }
}
