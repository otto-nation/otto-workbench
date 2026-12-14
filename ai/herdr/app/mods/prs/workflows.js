// Workflows: `pr batch` runs on every machine the board reads, shown from the Batch button and a PR's
// Batch tab. The runs themselves (list, documents, owner, pin, cancel) are _lib/batch_runs.js; this
// holds the timers, the local folder watch, and the panels' log, preview and session loads.
import { exec, watchFolder, run, panes, spaces, terminals } from "herdr";
import {
  reportArgv, logTailArgv, parseSessions, stateChanged, laneOf, STEP_ORDER, trailArgv,
} from "./_lib/batch.js";
import { createRunStore, prParse } from "./_lib/batch_runs.js";
import { invoke } from "./_lib/board_data.js";
import { createGateMap } from "./_lib/load_backoff.js";
import { sharedRuns } from "./_lib/runs_shared.js";
import { keepStarted, notShownText, parseRunReply } from "./_lib/launch.js";
import {
  openSession as openKindSession, sessionGate,
} from "./_lib/run_session.js";

const TARGET = "target";

// A timer tick yields to one another copy ran within this long: half the poll interval, so two
// copies ticking out of step still poll once per interval.
const POLL_MS = 15000;
const TICK_GAP_MS = POLL_MS / 2;

function k(on) { return String(on ?? ""); }

function sessionKey(kind, on, id) {
  return `${kind}\0${k(on)}\0${id}`;
}

export class Workflows {
  // Handlers run after the render that built them; a redraw or task requested through that render's
  // cx is dropped or delayed, so they go through the long-lived context init receives.
  constructor(cx, machinesOf) {
    this.acx = cx;
    this.machinesOf = machinesOf;
    // Every copy of the mod reads one set of runs: a copy that opens draws from what another read,
    // and the poll below runs once per interval however many copies are open.
    this.shared = sharedRuns();
    this.runs = createRunStore({
      exec,
      machinesOf,
      shared: this.shared,
      acx: cx,
      onPulled: (cx, m) => {
        this.ensureSession(cx);
        if (m.ctx.on != null) return;
        for (const r of m.runs) {
          if (r.active && r.runDir) this.startWatch(cx, r.runDir);
        }
      },
    });
    this.keys = null;
    this.visible = false;
    this.pinned = null;
    this.openKey = this.step = this.log = null;
    this.sessionStamp = null;
    this.sessionMap = null;
    this.sessionLoading = false;
    this.sessionError = null;
    this.onRun = null;
    this.onTerminal = null;
    this.trailError = null;
    // Which machine's `pr` can open run sessions; board_view sets it from the board's features.
    this.featuresOf = () => null;
    // Per target (machine and PR): {opening, error} for Open session.
    this.sessionUi = new Map();
    // The log path being read, so a slow tail is not doubled by the 3 s timer; another step's
    // click still starts its own read.
    this.logInflight = null;
    this.preview = null;
    this.previewInflight = null;
    this.watching = this.shared.watching;
    this.gateMap = createGateMap(exec);
    this.shared.subscribe(() => cx.notify());
    cx.timer.every(POLL_MS, (cx) => {
      if (this.visible && this.shared.tick(TICK_GAP_MS)) this.refresh(cx, { gated: true });
    });
    cx.timer.every(3000, (cx) => {
      if (!this.visible || !this.openKey) return;
      if (this.step && this.stepStatus() === "running") this.loadLog(cx);
      this.loadPreview(cx);
    });
  }

  get machines() { return this.runs.machines; }
  get pinned() { return this.runs.pinned; }
  set pinned(next) { this.runs.pinned = next; }

  targets() { return this.runs.targets(); }

  show() {
    this.visible = true;
    const keys = [...this.targets().keys()].sort().join("\0");
    if (this.keys == null || this.keys !== keys) {
      this.keys = keys;
      // Another copy read these runs a moment ago: draw them rather than ask `pr` again.
      if (this.warm()) return;
      // Render is already drawing this frame; skip the empty-set notify (herdr throws).
      this.refresh(this.acx, { fromShow: true });
    }
  }

  // True when every target already has runs pulled within one poll interval.
  warm() {
    const wanted = this.targets();
    const now = Date.now();
    return wanted.size > 0 && [...wanted.keys()].every((key) => {
      const m = this.machines.get(key);
      return m?.loaded && now - m.pulledAt < POLL_MS;
    });
  }

  hide() { this.visible = false; }

  /** Share the board's per-machine load readers so one host is probed once per period. */
  useLoadReaders(readers) { this.gateMap = createGateMap(exec, readers); }

  refresh(cx, opts = {}) {
    const wanted = this.runs.prune();
    if (!wanted.size && !opts.fromShow) cx.notify();
    for (const [key, ctx] of wanted) {
      if (opts.gated && !this.gateMap.get(ctx.on).pass()) continue;
      this.refreshOne(cx, key, ctx);
    }
  }

  refreshOne(cx, key, ctx) { this.runs.refreshOne(cx, key, ctx); }

  localActive(runDir) {
    const m = this.machines.get("");
    return Boolean(m?.runs.some((r) => r.active && r.runDir === runDir));
  }

  startWatch(cx, runDir) {
    if (!runDir || this.watching.has(runDir)) return;
    this.watching.add(runDir);
    cx.spawn(async (cx) => {
      try {
        while (this.watching.has(runDir) && this.localActive(runDir)) {
          const paths = await watchFolder(runDir);
          if (!this.localActive(runDir)) break;
          if (!Array.isArray(paths) || stateChanged(paths, runDir)) {
            const local = this.machines.get("");
            if (local) this.refreshOne(cx, "", local.ctx);
          }
        }
      } catch {
        // watchFolder rejected; the next pull restarts the loop if the run is still active.
      }
      this.watching.delete(runDir);
    });
  }

  docFor(slug, number) { return this.runs.docFor(slug, number); }
  itemFor(slug, number) { return this.runs.itemFor(slug, number); }
  ownerOf(key) { return this.runs.ownerOf(key); }
  allRuns() { return this.runs.allRuns(); }
  activeRuns() { return this.runs.activeRuns(); }

  setPin(next) {
    if (this.runs.isPinned(next)) return this.acx.notify();
    this.pinned = next;
    this.openKey = this.step = this.log = null;
    this.refresh(this.acx);
    this.acx.notify();
  }

  pin(on, id) { this.setPin({ on, id }); }
  unpin() { this.setPin(null); }

  // A run row toggles: picking the pinned run again unpins it.
  pickRun(run) {
    this.trailError = null;
    this.setPin(this.runs.pickPin(run));
  }

  docOf(on, id) { return this.runs.docOf(on, id); }

  async cancel(on, runId, { kill } = {}) {
    const res = await this.runs.cancel(on, runId, { kill });
    this.refresh(this.acx);
    return res;
  }

  barState() {
    const { runs, run, doc } = this.runs.barRun();
    return {
      on: run?.on ?? null,
      runs,
      runId: this.pinned?.id ?? null,
      pinnedOn: this.pinned?.on ?? null,
      doc,
      error: this.runs.firstError(),
      loading: this.keys == null || (this.machines.size > 0 && !this.runs.anyLoaded()),
      nowMs: Date.now(),
      onPickRun: (r) => this.pickRun(r),
      trailError: this.trailError,
      onOpenTrail: (r) => this.openTrail(r),
    };
  }

  openTrail(entry) {
    const m = this.machines.get(k(entry.on));
    const doc = m?.docs.get(entry.id);
    const argv = trailArgv({
      ...entry,
      trailRoot: doc?.run?.trailRoot ?? entry.trailRoot,
      cwd: m?.ctx?.cwd ?? entry.cwd ?? entry.runDir,
      repo: entry.repo ?? entry.repos?.[0],
    });
    if (!argv) return;
    this.acx.spawn(async (cx) => {
      // A throwing host call (exec, terminals) is reported as the trail error, not dropped.
      try {
        const res = parseRunReply(await exec("hc", argv, {}));
        const kept = res.ok && await keepStarted({ run, terminals, sleep: (ms) => cx.sleep(ms) }, res.terminal);
        this.trailError = res.ok ? (kept ? null : notShownText(res.terminal)) : (res.error?.message ?? "failed");
      } catch (err) {
        this.trailError = String(err?.message ?? err);
      }
      cx.notify();
    });
  }

  // Open session: focus the terminal already running its pi session, or start one.
  startSession(kind, key, target) {
    if (this.sessionUi.get(key)?.opening) return;
    this.sessionUi.set(key, { opening: true, error: null });
    this.acx.spawn(async (cx) => {
      let res;
      try {
        res = await openKindSession({ exec, run, panes, spaces, terminals, sleep: (ms) => cx.sleep(ms) }, kind, target);
      } catch (err) {
        // openSession never rejects; a throwing host call still ends "Opening".
        res = { ok: false, message: String(err?.message ?? err) };
      }
      this.sessionUi.set(key, { opening: false, error: res.ok ? null : res.message });
      cx.notify();
    });
    this.acx.notify();
  }

  targetSession(on, d) {
    const key = sessionKey(TARGET, on, `${d.repo}#${d.number}`);
    const ui = this.sessionUi.get(key) ?? {};
    const branch = d.presentation?.branch;
    return {
      gate: sessionGate(this.featuresOf(on), TARGET),
      opening: Boolean(ui.opening),
      error: ui.error ?? null,
      waiting: null,
      onOpen: () => {
        // A row with no branch cannot name its target; asking `pr` would target "undefined".
        if (!branch) {
          this.sessionUi.set(key, { opening: false, error: "This PR's branch is not known yet" });
          this.acx.notify();
          return;
        }
        const ctx = this.runs.ctxOf(on);
        this.startSession(TARGET, key, {
          on,
          cwd: d.cwd ?? ctx.cwd ?? null,
          branch,
          repo: d.repo,
          features: this.featuresOf(on),
        });
      },
    };
  }

  sessionOf(key) {
    return this.sessionMap?.get(String(key ?? "").toLowerCase()) ?? null;
  }

  tabState() {
    const hit = this.ownerOf(this.openKey);
    const local = hit != null && hit.on == null;
    return {
      step: this.step,
      log: this.log,
      preview: this.preview,
      nowMs: Date.now(),
      onStep: (s) => this.selectStep(s),
      doc: hit?.doc ?? null,
      session: this.sessionOf(this.openKey),
      sessionLoading: this.sessionLoading,
      sessionError: this.sessionError,
      onRun: this.onRun,
      onTerminal: local ? this.onTerminal : null,
    };
  }

  ensureSession(cx) {
    const key = this.openKey;
    const hit = key ? this.ownerOf(key) : null;
    if (!hit || !hit.run?.id || laneOf(hit.item) !== "attention") {
      this.sessionStamp = null;
      this.sessionMap = null;
      this.sessionLoading = false;
      this.sessionError = null;
      return;
    }
    // Findings length is a cheap staleness proxy: a re-run changes status or the
    // count; in-place content edits within one run are not tracked.
    const stamp = `${k(hit.on)}\0${hit.run.id}\0${key}\0${hit.item.status}\0${(hit.item.findings ?? []).length}`;
    if (this.sessionStamp === stamp) return;
    this.sessionStamp = stamp;
    this.sessionLoading = true;
    this.sessionError = null;
    this.sessionMap = null;
    const ctx = this.runs.ctxOf(hit.on);
    const runId = hit.run.id;
    cx.spawn(async (cx) => {
      const parsed = await prParse(exec, ctx, reportArgv(runId), parseSessions);
      if (this.sessionStamp !== stamp) return;
      this.sessionLoading = false;
      if (!parsed.ok) {
        this.sessionError = parsed.error?.message ?? "Could not read session";
        this.sessionMap = null;
      } else {
        this.sessionError = null;
        this.sessionMap = parsed.sessions;
      }
      cx.notify();
    });
  }

  stepStatus() {
    return this.openKey && this.step
      ? (this.ownerOf(this.openKey)?.item?.steps?.[this.step]?.status ?? null)
      : null;
  }

  openItem(key) {
    if (this.openKey === key) {
      this.ensureSession(this.acx);
      this.loadPreview(this.acx);
      return;
    }
    this.openKey = key;
    this.step = this.log = this.preview = null;
    this.ensureSession(this.acx);
    this.loadPreview(this.acx);
    this.acx.notify();
  }

  selectStep(step) {
    if (this.step === step) {
      this.step = this.log = null;
      this.acx.notify();
      return;
    }
    this.step = step;
    this.log = null;
    this.loadLog(this.acx);
    this.acx.notify();
  }

  loadPreview(cx) {
    const key = this.openKey;
    if (!key) return;
    const hit = this.ownerOf(key);
    const item = hit?.item;
    const name = STEP_ORDER.find((s) => item?.steps?.[s]?.status === "running") ?? null;
    if (!name) {
      if (this.preview) {
        this.preview = null;
        cx.notify();
      }
      return;
    }
    if (this.step === name) return;
    const path = item.steps[name].logPath;
    if (!path) {
      this.preview = { step: name, text: "" };
      cx.notify();
      return;
    }
    if (this.previewInflight === path) return;
    const argv = logTailArgv(path, 20);
    const ctx = this.runs.ctxOf(hit.on);
    this.previewInflight = path;
    cx.spawn(async (cx) => {
      let ran;
      try { ran = await invoke(exec, ctx, argv[0], argv.slice(1)); }
      finally { if (this.previewInflight === path) this.previewInflight = null; }
      if (this.openKey !== key) return;
      this.preview = ran.ok ? { step: name, text: ran.stdout ?? "" } : { step: name, text: "" };
      cx.notify();
    });
  }

  loadLog(cx) {
    const key = this.openKey;
    const step = this.step;
    if (!key || !step) return;
    const hit = this.ownerOf(key);
    const path = hit?.item?.steps?.[step]?.logPath;
    if (!path) {
      this.log = { error: "No log for this step" };
      cx.notify();
      return;
    }
    if (this.logInflight === path) return;
    const argv = logTailArgv(path);
    const ctx = this.runs.ctxOf(hit.on);
    this.logInflight = path;
    cx.spawn(async (cx) => {
      let ran;
      try { ran = await invoke(exec, ctx, argv[0], argv.slice(1)); }
      finally { if (this.logInflight === path) this.logInflight = null; }
      if (this.openKey !== key || this.step !== step) return;
      this.log = ran.ok ? { text: ran.stdout ?? "" } : { error: ran.error.message };
      cx.notify();
    });
  }
}
