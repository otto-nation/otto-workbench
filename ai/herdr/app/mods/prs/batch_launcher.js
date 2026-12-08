// The Start form and its scheduling: what is selected, which steps are on, the timer that looks at
// a launched terminal. Starting, following and cancelling a batch is _lib/batch_terminals.js.
import { exec } from "herdr";
import { AI_STEPS } from "./_lib/batch.js";
import { filterForm, presetForm } from "./_lib/batch_launch.js";
import { WATCH_MS, createLaunchTracker, runKey, startBatches } from "./_lib/batch_terminals.js";
import { filterOn } from "./_lib/columns.js";
import { prKey } from "./_lib/launch.js";
import { BATCH_PHASES, phaseModelFlags } from "./_lib/model_overrides.js";
import { ModelPicker, fetchChoices } from "./model_picker.js";

export class BatchLauncher {
  // filters: { get() -> the shared prs.filters, toggle(chip name) }; the board owns the setting.
  constructor(acx, workflows, filters = { get: () => ({}), toggle: () => {} }) {
    this.acx = acx;
    this.workflows = workflows;
    this.filters = filters;
    // Every repo the board has loaded and the label chips it offers; shown() assumes the board
    // sets both before it draws the page (undefined reads a chip as stale, falling back to the PRs given).
    this.loaded = undefined;
    this.knownLabels = undefined;
    this.selected = new Set();
    this.steps = new Set(AI_STEPS);
    this.withAi = new Set();
    this.autoPublish = false;
    this.rebaseBehind = false;
    // Per-run model overrides for the phases a batch runs; session-only, not saved.
    this.models = new ModelPicker(acx, BATCH_PHASES, "batch-models", () => {
      const ctx = (this.workflows.machinesOf?.() ?? [])[0] ?? {};
      return fetchChoices(exec, { on: ctx.on ?? null, cwd: ctx.cwd });
    });
    this.launching = false;
    this.note = null;
    // Launched terminals, and the ones whose run has not said it started yet: their PRs stay
    // selected until it does, and come back with the reason when the terminal ends first.
    this.tracker = createLaunchTracker();
    this.terminals = this.tracker.terminals;
    this.pending = this.tracker.pending;
    this.confirm = null;
  }

  toggle(key) {
    if (this.selected.has(key)) this.selected.delete(key);
    else this.selected.add(key);
    this.acx.notify();
  }

  toggleRepo(keys) {
    const all = keys.length > 0 && keys.every((k) => this.selected.has(k));
    for (const k of keys) {
      if (all) this.selected.delete(k);
      else this.selected.add(k);
    }
    this.acx.notify();
  }

  toggleStep(s) {
    if (this.steps.has(s)) this.steps.delete(s);
    else this.steps.add(s);
    this.acx.notify();
  }

  toggleAi(s) {
    if (this.withAi.has(s)) this.withAi.delete(s);
    else this.withAi.add(s);
    this.acx.notify();
  }

  toggleRebaseBehind() {
    this.rebaseBehind = !this.rebaseBehind;
    this.acx.notify();
  }

  toggleAutoPublish() {
    this.autoPublish = !this.autoPublish;
    this.acx.notify();
  }

  // A Mine column's shortcut: select exactly `keys` and turn on only `preset`'s steps, with AI
  // for those steps as the preset says and every other step's AI left as it was. Starts nothing.
  applyPreset(keys, preset) {
    const form = presetForm({ keys, preset, withAi: [...this.withAi], pending: (k) => this.isPending(k) });
    this.selected = new Set(form.selected);
    this.steps = new Set(form.steps);
    this.withAi = new Set(form.withAi);
    this.rebaseBehind = form.rebaseBehind;
    this.note = null;
    this.acx.notify();
  }

  shown(prs) {
    const f = this.filters.get();
    return filterForm(prs, {
      repos: f.repos, labels: f.labels,
      excludeRepos: f.excludeRepos, excludeLabels: f.excludeLabels,
      drafts: filterOn(f, "mineDrafts"),
      query: f.query,
      loaded: this.loaded, knownLabels: this.knownLabels,
    });
  }

  // Launching, or waiting on a launched terminal to start its run.
  get starting() {
    return this.launching || this.pending.size > 0;
  }

  // True when the launch in flight, its pending runs or its note concern this PR (a detail view's scope).
  involvesPr(pr) {
    const key = prKey(pr.repoSlug, pr.number);
    return this.isPending(key) || Boolean(this.scope?.has(key));
  }

  isPending(key) {
    return this.tracker.isPending(key);
  }

  addNote(message) {
    this.note = this.note ? `${this.note}; ${message}` : message;
  }

  // Drops every selected PR not already launching; notifies nothing, so a render may call it.
  clearSelection() {
    for (const k of [...this.selected]) if (!this.isPending(k)) this.selected.delete(k);
  }

  reset() {
    this.clearSelection();
    if (!this.starting) this.note = null;
    this.acx.notify();
  }

  // True when reset() would drop a non-pending selection or a note.
  canClear() {
    const hasClearable = [...this.selected].some((k) => !this.isPending(k));
    return hasClearable || (Boolean(this.note) && !this.starting);
  }

  // The batch to start for the selection, from the Start form; `only` (a Set of keys) starts those PRs
  // with `form` instead, ignoring the selection and the filters.
  launch(prs, { form = this.currentForm(), only = null } = {}) {
    if (this.starting) return;
    this.launching = true;
    this.scope = only;
    this.note = null;
    this.acx.notify();
    this.acx.spawn(async (cx) => {
      const errors = [];
      try {
        const chosen = only ?? this.selected;
        const selectedPrs = (only ? prs : this.shown(prs)).filter((p) => {
          const key = prKey(p.repoSlug, p.number);
          return chosen.has(key) && !this.isPending(key);
        });
        const res = await startBatches({
          exec,
          prs: selectedPrs,
          form,
          phaseModels: phaseModelFlags(this.models.values(), BATCH_PHASES),
          onStarted: (started) => {
            this.tracker.add(started);
            this.watchLaunch(cx, started.tk);
          },
        });
        errors.push(...res.errors);
      } finally {
        this.launching = false;
      }
      if (errors.length) this.addNote(errors.join("; "));
      cx.notify();
    });
  }

  currentForm() {
    return {
      steps: [...this.steps], withAi: [...this.withAi],
      autoPublish: this.autoPublish, rebaseBehind: this.rebaseBehind,
    };
  }

  // A fix button: one step for one PR (`fix` is _lib/pr_fixes.js fixesFor's), started at once. The Batch
  // page's own form is left as it was. Returns false when a launch is already going.
  fixOne(pr, fix) {
    if (this.starting) return false;
    this.launch([pr], {
      form: { steps: fix.steps, withAi: fix.ai ? fix.steps : [], autoPublish: false, rebaseBehind: false },
      only: new Set([prKey(pr.repoSlug, pr.number)]),
    });
    return true;
  }

  // A terminal starting is not the batch starting: `pr batch run` can still fail on GitHub or on
  // another run holding the repo. Its PRs leave the selection only once the run says it started.
  watchLaunch(cx, tk) {
    cx.timer.after(WATCH_MS, async (cx) => {
      const seen = await this.tracker.look(exec, tk);
      if (!seen) return;
      if (seen.again) { this.watchLaunch(cx, tk); return; }
      if (seen.note) this.addNote(seen.note);
      if (seen.started) {
        for (const key of seen.keys) this.selected.delete(key);
        this.workflows.refresh(this.acx);
      }
      cx.notify();
    });
  }

  askCancel(on, id, kill) {
    this.confirm = { key: runKey(on, id), kill };
    this.acx.notify();
  }

  dismissCancel() {
    this.confirm = null;
    this.acx.notify();
  }

  async cancel(on, id) {
    const kill = this.confirm?.kill;
    this.confirm = null;
    const result = await this.workflows.cancel(on, id, { kill });
    if (!result.ok) this.note = result.message;
    this.acx.notify();
  }

  terminalFor(on, repo) {
    return this.tracker.terminalFor(on, repo);
  }
}
