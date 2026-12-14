// PRs board. Scope key `prs.scope`: "this" reads the focused checkout, "all" reads every
// open space's start folder. One fetch per repo on each machine (scope.js machineRepoKey), one listing per machine, one watch per reviews
// root; spaces outside a repo are skipped in All spaces.
import { View, div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import {
  exec, spaces, panes, focused, shared, setShared, watchFolder, theme, run, props, layout,
} from "herdr";
import { locate } from "./_lib/location.js";
import { fullscreenState, isPanelCopy, panelShown, shouldExitOnKey } from "./_lib/fullscreen.js";
import { enterFullscreen, exitFullscreen } from "./_lib/fullscreen_run.js";
import { cardId, friendlyError, spaceTargets } from "./_lib/scope.js";
import { LOAD_DELAY_MS, loadState, errorsStatus } from "./_lib/load_state.js";
import { runStatus } from "./_lib/batch.js";
import { batchReason, selectionPreset } from "./_lib/batch_launch.js";
import { ctxKey, NO_WANT, FULL_PULL_MS } from "./_lib/board_store.js";
import { sharedBoard } from "./_lib/board_shared.js";
import { applyOverlay, reconcileOverlay } from "./_lib/board_overlay.js";
import { createGateMap, createReaders } from "./_lib/load_backoff.js";
import { boardModel, mineOpen, wantFor } from "./_lib/board_model.js";
import { normalizeFilters, filterAction, refreshTargets } from "./_lib/filters.js";
import { railMaxW, shellOf } from "./_lib/compact.js";
import { renderBoard } from "./board.js";
import { loadPlaceholder, renderLoadLine, renderLoadProgress, renderLoadStrip } from "./load_status.js";
import { renderCompact } from "./compact.js";
import { Workflows } from "./workflows.js";
import { BatchLauncher } from "./batch_launcher.js";
import { renderBatchPage } from "./batch_page.js";
import { FilterBar } from "./filter_bar.js";
import { prKey } from "./_lib/launch.js";
import { machineFeatures } from "./_lib/run_session.js";
import { WORKBENCH_HUB } from "./_lib/workbench.js";
import { SP, LAYOUT, RADIUS } from "./_lib/tokens.js";
import { crumbs, segment, segmented, emptyPane, pinned, pane, button, solidButton, iconButton, tag, text, type, statusText, badge, placeholder, errorLine } from "./_ui/ui.js";

function ctxOf() {
  return locate(spaces(), panes(), focused());
}

function scopeOf() {
  return shared("prs.scope") === "all" ? "all" : "this";
}

// The checkouts the board reads: the focused one, or every open space's.
function targetsOf() {
  if (scopeOf() === "all") {
    const all = spaceTargets(spaces(), panes());
    if (all.length) return all;
  }
  const c = ctxOf();
  return [{ on: c.on, cwd: c.cwd }];
}

function filtersOf() {
  return normalizeFilters(shared("prs.filters"));
}

// List stays mounted; an open PR is a sibling pane, not a replacement.
// Compact rail is capped; board-width columns still share the row.
// The detail is the window layer (DESIGN.md Elevation): a surface-filled, outline-edged,
// rounded frame inset from the pane edge, on a list side tinted with the hover fill.
function splitBody(list, detail, { rail = false } = {}) {
  if (!detail) return list;
  const t = theme();
  const left = (rail
    ? list.flex_none().max_w(railMaxW()).min_w(0).min_h(0)
    : list.flex_1().min_w(LAYOUT.colMin).min_h(0)).bg(t.hover);
  // h_flex centers on the cross axis; without h_full the frame is only as tall as
  // its content and sits in the middle of the row. The list already has h_full.
  return h_flex().flex_1().min_h(0).min_w(0)
    .child(left)
    .child(v_flex().flex_1().min_w(0).min_h(0).h_full().p(SP.sm)
      .child(v_flex().id("prs-detail-frame").flex_1().min_w(0).min_h(0).overflow_hidden()
        .bg(t.surface).border_1().border_color(t.input).rounded(RADIUS.card)
        .child(detail.flex_1().min_w(0).min_h(0).bg(t.surface))));
}

function tabOf() {
  return shared("prs.tab") === "mine" ? "mine" : "team";
}


export default class PrsBoard extends View {
  // Handlers run after the render that built them; a redraw or task requested through that render's
  // cx is dropped or delayed, so they go through the long-lived context init receives.
  init(_props, cx) {
    this.acx = cx;
    // The copy mounted in the side panel (not its width) decides whether it offers Full screen.
    this.inPanel = isPanelCopy(props());
    this.fsState = null;
    this.prExpanded = false;
    this.expandedEnteredFs = false;
    this.wasShown = this.shown();
    if (this.inPanel) {
      cx.timer.every(1000, (cx) => {
        const s = fullscreenState(layout());
        if (s !== this.fsState) {
          if (this.fsState === "on" && s !== "on") {
            this.prExpanded = false;
            this.expandedEnteredFs = false;
          }
          this.fsState = s;
          cx.notify();
        }
        // Coming on screen on Mine is entering Mine: a comments-only refresh, as showMine does.
        const on = this.shown();
        if (on && !this.wasShown && this.want().owed) this.refresh(cx, { listingOnly: true });
        this.wasShown = on;
      });
    }
    this.workflows = new Workflows(cx, () => this.activeTargets());
    // A run's machine can open sessions when its `pr board` features say so (_lib/run_session.js).
    this.workflows.featuresOf = (on) => machineFeatures(this.stateView().prs, on);
    // The Batch form's Drafts chip is the Mine tab's: one setting, so the list and the form agree.
    // The Batch form's chips are the board's: one prs.filters, so a view and the form agree.
    this.launcher = new BatchLauncher(cx, this.workflows, {
      get: () => filtersOf(),
      toggle: (name) => this.toggleChip(name, this.acx),
    });
    this.filterBar = new FilterBar(cx, { id: "prs", placeholder: "Search PRs", query: filtersOf().query });
    this.batchOpen = false;
    // PRs are being picked for a batch on Mine (the boxes and the selection bar show).
    this.selecting = false;
    // Every pull goes through the shared store (_lib/board_store.js); this view only schedules and draws.
    // The store and the pull bookkeeping are shared by every copy of this mod (board_shared.js), so
    // a copy that opens draws from what another already loaded, and ticks do not repeat each other.
    this.board = sharedBoard(exec, () => Date.now());
    this.store = this.board.store;
    this.board.subscribe(() => this.acx.notify());
    this.overlay = {};
    this.inflight = this.again = this.againListing = false;
    this.watchRoot = this.key = null;
    this.pollListing = false;
    this.manual = false;
    const readers = createReaders(exec);
    const fullGates = createGateMap(exec, readers);
    const listingGates = createGateMap(exec, readers);
    this.workflows.useLoadReaders(readers);
    cx.timer.every(FULL_PULL_MS, (cx) => {
      const targets = fullGates.filter(this.activeTargets());
      if (targets.length) this.refresh(cx, { targets, tickGapMs: FULL_PULL_MS / 2 });
    });
    cx.timer.every(15000, (cx) => {
      const needed = this.activeTargets().filter((c) => c.on != null || this.pollListing);
      const targets = listingGates.filter(needed);
      if (targets.length) this.refresh(cx, { listingOnly: true, targets, tickGapMs: 7500 });
    });
    this.refresh(cx);
  }

  refresh(cx, opts = {}) {
    const listingOnly = Boolean(opts.listingOnly);
    if (this.inflight) {
      // A gated timer tick is periodic: drop it rather than queue a replay that widens to every target.
      if (opts.targets) return;
      if (!this.again) this.againListing = listingOnly;
      else if (!listingOnly) this.againListing = false;
      this.again = true;
      return;
    }
    this.inflight = true;
    cx.spawn(async (cx) => {
      try { await this.pull(cx, listingOnly, opts.targets, opts.tickGapMs); }
      finally {
        this.inflight = false;
        // Clear only on a full pull with no other full pull queued behind it.
        if (!listingOnly && !(this.again && !this.againListing)) this.manual = false;
        cx.notify();
        if (this.again) {
          const next = this.againListing;
          this.again = this.againListing = false;
          this.refresh(cx, { listingOnly: next });
        }
      }
    });
  }

  // The header's Refresh: a full pull now. `manual` labels it until the pull it asked for lands.
  refreshNow() {
    this.manual = true;
    // A manual refresh asks for every row, not for what the stamps say changed.
    this.freshNext = true;
    this.refresh(this.acx);
    this.acx.notify();
  }

  refreshButton() {
    return iconButton("refresh", "mods/prs/refresh.svg", this.manual ? "Refreshing…" : "Refresh", () => this.refreshNow(), { disabled: this.manual, spinning: this.manual });
  }

  activeTargets() {
    const all = targetsOf();
    if (scopeOf() !== "all") return all;
    return this.store.active(all);
  }

  same(key) { return this.activeTargets().some((c) => ctxKey(c) === key); }

  // Whether this copy is on screen: the panel copy while the panel shows the PRs board; a copy opened
  // as a tab has no visibility signal herdr gives a mod (Task 1 ruling), so it counts as shown.
  shown() { return !this.inPanel || panelShown(layout()); }

  // What on-demand data this copy shows now (owed: Mine's Has Comments, only while on screen).
  want() { return this.shown() ? wantFor(tabOf()) : NO_WANT; }

  stateView() {
    const v = this.store.view(this.activeTargets(), scopeOf());
    return { ...v, prs: applyOverlay(v.prs, this.overlay) };
  }

  async pull(cx, listingOnly, targets, tickGapMs = 0) {
    // A timer tick yields to a pull another copy already ran or is running (board_shared.js claim).
    const release = this.board.claim(listingOnly ? "listing" : "full", tickGapMs);
    if (!release) return;
    try { await this.pullClaimed(cx, listingOnly, targets); } finally { release(); }
  }

  async pullClaimed(cx, listingOnly, targets) {
    const fresh = !listingOnly && this.freshNext;
    if (!listingOnly) this.freshNext = false;
    this.pullStartedAt = Date.now();
    cx.timer.after(LOAD_DELAY_MS, (cx) => cx.notify());
    // A manual Refresh reads only the repos the Repo filter leaves showing; the timers read them all.
    const wanted = targets ?? this.activeTargets();
    await this.store.pull({
      targets: fresh ? refreshTargets(wanted, filtersOf(), (c) => this.store.stateOf(c).repo?.slug) : wanted,
      listingOnly, fresh,
      want: () => this.want(),
      isCurrent: (key) => this.same(key),
      keep: () => [ctxOf(), ...spaceTargets(spaces(), panes())],
    }, {
      onChange: () => { cx.notify(); this.board.changed(); },
      // The watch follows the machine's reviews root, not a checkout.
      onCommit: (state, ctx) => { if (ctx.on == null) this.startWatch(cx, state.reviewsRoot); },
    });
    reconcileOverlay(this.overlay, this.store.view(this.activeTargets(), scopeOf()).prs);
  }

  // Entering Mine reads what each PR is owed (when the last read is a minute old): a comments-only
  // refresh. Leaving it needs nothing: want() turns false, so no owed read starts and one in flight is dropped.
  showMine() {
    setShared("prs.tab", "mine");
    this.refresh(this.acx, { listingOnly: true });
  }


  startWatch(cx, root) {
    if (!root || this.watchRoot === root) return;
    this.watchRoot = root;
    this.pollListing = false;
    cx.spawn(async (cx) => {
      try {
        while (this.watchRoot === root && this.activeTargets().some((c) => c.on == null)) {
          await watchFolder(root);
          if (this.watchRoot === root && this.activeTargets().some((c) => c.on == null)) {
            this.refresh(cx, { listingOnly: true });
          }
        }
      } catch { if (this.watchRoot === root) this.pollListing = true; }
    });
  }

  toggleChip(name, cx) {
    const before = filtersOf();
    const f = filterAction(before, name);
    if (f === before) return;
    setShared("prs.filters", f);
  }

  render(cx) {
    if (this.escCatcher) {
      return div().id("prs-fs-esc").w(1).h(1)
        .track_focus(this.escHandle)
        .on_key_down((e, cx) => {
          if (!shouldExitOnKey(fullscreenState(layout()), e.key)) return;
          cx.stop_propagation();
          exitFullscreen();
        });
    }
    if (tabOf() !== "mine" && this.selecting) this.endSelecting();
    this.workflows.show();
    const t = theme();
    const targets = this.activeTargets();
    const scopeKey = scopeOf() + JSON.stringify(targets.map(ctxKey));
    if (this.key !== scopeKey) {
      this.key = scopeKey; this.refresh(cx, { listingOnly: true });
    }
    const scope = scopeOf();
    const view = this.stateView();
    const load = loadState(view.repoStates, { since: this.pullStartedAt ?? null, now: Date.now() });
    const errLine = (e) => {
      const base = String(e.cwd).split("/").filter(Boolean).pop();
      return `${base ?? ""}${e.on != null ? " on " + e.on : ""}: ${friendlyError(e.error, e.on, scope)}`;
    };
    const picked = this.selectedId
      ? (view.prs.find((p) => cardId(p) === this.selectedId) ?? this.selectedPr) : null;
    const open = picked ? this.detailView(picked, cx) : null;
    const fullscreen = !this.inPanel || fullscreenState(layout()) === "on";
    const shell = shellOf(this.size?.width, Boolean(open), { fullscreen, expanded: this.prExpanded });
    const note = (e) => e.on_size_change((size, cx2) => this.onSize(size, cx2));
    if (shell === "detail") return note(open);
    if (this.batchOpen && tabOf() === "mine" && !open) {
      this.launcher.loaded = view.repoSlugs;
      this.launcher.knownLabels = this.model(view, "mine").options.labels;
      return note(renderBatchPage({
        launcher: this.launcher,
        workflows: this.workflows,
        prs: mineOpen(view.prs, view.me ?? ""),
        allPrs: view.prs,
        filterBar: this.filterBar,
        onOpenPr: (pr) => this.openDetail(pr, cx, "batch"),
        onBack: () => { this.batchOpen = false; this.acx.notify(); },
        run,
        load,
      }));
    }
    if (view.repos === 0 && view.errors.length && !view.loading) {
      return note(emptyPane())
        .children(view.errors.slice(0, 3).map((e) => errorLine(errLine(e)).max_w(LAYOUT.msgMaxW)))
        .child(button("refresh-retry", "Retry", () => this.refreshNow()))
        .child(this.scopeToggle());
    }
    if (scope === "all" && view.repos === 0 && !view.errors.length && !view.loading) {
      return note(emptyPane())
        .child(placeholder("No open space is in a GitHub repository").max_w(LAYOUT.msgMaxW))
        .child(this.scopeToggle());
    }
    if (shell === "rail") return this.compactView(view, t, cx, load, open);
    return this.boardView(cx, targets[0], view, t, load, open);
  }

  model(view, tab = tabOf()) {
    return boardModel(view, { tab, filters: filtersOf(), scope: scopeOf() });
  }

  // The herdr panel fills with detail unless fullscreen (then the list stays beside it).
  // Expanded fullscreen is the PR alone. Close and the PRs crumb clear selectedId. The card is
  // looked up in the live state on every render, so its runs and
  // busy state follow refreshes; the clicked copy only stands in if the PR drops out of the list.
  // `tab` names the detail tab to open on; omitted, the detail keeps its current tab.
  openDetail(pr, cx, tab = null) {
    this.onDetailSwitch?.(pr);
    this.selectedId = cardId(pr);
    this.selectedPr = pr;
    if (tab) this.tab = tab;
    if (tab === "batch") {
      const item = this.workflows.itemFor(pr.repoSlug, pr.number);
      if (item) this.workflows.openItem(item.key);
    }
    this.acx.notify();
  }

  closeDetail(cx) {
    this.selectedId = this.selectedPr = null;
    const leaveFs = this.expandedEnteredFs;
    this.prExpanded = false;
    this.expandedEnteredFs = false;
    if (leaveFs) exitFullscreen();
    this.acx.notify();
  }

  toggleDetailExpand() {
    if (this.prExpanded) {
      this.prExpanded = false;
      if (this.expandedEnteredFs) {
        this.expandedEnteredFs = false;
        exitFullscreen();
      }
      this.acx.notify();
      return;
    }
    this.prExpanded = true;
    if (this.inPanel && fullscreenState(layout()) !== "on") {
      this.expandedEnteredFs = true;
      enterFullscreen();
    }
    this.acx.notify();
  }

  // The selector (main.js) supplies the view; the plain board has none.
  detailView() { return null; }

  // Selecting PRs for a batch: Mine's boxes and lane "Select all", then Continue opens the Batch page
  // with them selected. Only an open PR that is not already in a launch and that batchReason does
  // not block can be picked.
  selection() {
    if (!this.selecting) return null;
    const key = (p) => prKey(p.repoSlug, p.number);
    return {
      can: (p) => p.state === "OPEN" && !this.launcher.isPending(key(p)) && batchReason(p) == null,
      on: (p) => this.launcher.selected.has(key(p)),
      toggle: (p) => this.launcher.toggle(key(p)),
      toggleAll: (prs) => this.launcher.toggleRepo(prs.map(key)),
    };
  }

  startSelecting() {
    this.launcher.clearSelection();
    this.selecting = true;
    this.acx.notify();
  }

  // Leaves selecting and drops what was picked; notifies nothing, so render may call it.
  endSelecting() {
    this.launcher.clearSelection();
    this.selecting = false;
  }

  stopSelecting() {
    this.endSelecting();
    this.acx.notify();
  }

  // Opens the Batch page with the selection that is still on the board (a PR a filter has since hidden
  // is dropped, not sent unseen); one lane's step set carries over when the selection is that lane's.
  continueBatch(lanes) {
    const key = (p) => prKey(p.repoSlug, p.number);
    const onBoard = new Set(lanes.flatMap((l) => l.items.map(key)));
    const keys = [...this.launcher.selected].filter((k) => onBoard.has(k));
    this.launcher.selected = new Set(keys);
    const preset = selectionPreset(lanes, keys, key);
    if (preset) this.launcher.applyPreset(keys, preset);
    this.selecting = false;
    this.batchOpen = true;
    this.acx.notify();
  }

  // The bar under the header while selecting: what is selected, and the way out either side.
  selectionBar(lanes) {
    if (!this.selecting) return null;
    const n = this.launcher.selected.size;
    return pinned(h_flex().gap(SP.sm).items_center().flex_wrap().px(SP.lg).py(SP.sm)
      .child(text("meta", n === 0 ? "Select PRs to batch" : `${n} selected`, theme().muted))
      .child(div().flex_1())
      .child(button("select-clear", "Clear", () => { this.launcher.clearSelection(); this.acx.notify(); }, { disabled: n === 0 }))
      .child(button("select-cancel", "Cancel", () => this.stopSelecting()))
      .child(solidButton("select-continue", "Continue", () => this.continueBatch(lanes), { disabled: n === 0 })));
  }

  // The label names the action only; that runs are going shows beside it, not inside it.
  batchControl() {
    const running = this.workflows.activeRuns().length > 0;
    return h_flex().gap(SP.sm).items_center()
      .child(button("batch", "Batch", () => { this.batchOpen = true; this.acx.notify(); }))
      .child(button("select-batch", "Select for batch", () => this.startSelecting(), { disabled: this.selecting }))
      .when(running, (e) => e.child(badge(runStatus("running"))));
  }

  onSize(size, cx) { this.size = size; cx.notify(); }

  errorStatus(state) {
    const s = errorsStatus(state.errors, Date.now());
    if (!s) return null;
    const first = state.errors[0];
    return h_flex().min_w(0).gap(SP.sm).items_center().child(badge(s))
      .child(text("meta", friendlyError(first.error, first.on, scopeOf()), theme().muted).min_w(0).truncate());
  }

  statusRow(load, err) {
    if (!load.shown && !err) return null;
    return v_flex().gap(SP.sm)
      .when(Boolean(load.shown), (e) => e.child(renderLoadLine(load)))
      .when(Boolean(err), (e) => e.child(err));
  }

  goHub() {
    run("layout.select", { stack: "panel-body", child: WORKBENCH_HUB });
  }

  prTrail(here) {
    return crumbs([
      { id: "crumb-hub", label: "Workbench", onClick: () => this.goHub() },
      here,
    ]);
  }

  compactHeader(state, tab, load) {
    const err = this.errorStatus(state);
    const status = this.statusRow(load, err);
    return pinned(v_flex().px(SP.md).py(SP.sm).gap(SP.sm)
      .child(this.prTrail({ id: "crumb-prs", label: "PRs" }))
      .child(h_flex().items_center()
        .child(this.scopeToggle())
        .child(div().flex_1())
        .child(this.refreshButton()))
      .child(h_flex().items_center().justify_between()
        .child(segmented([
          segment("tab-team", "Team", tab === "team", () => setShared("prs.tab", "team")),
          segment("tab-mine", "Mine", tab === "mine", () => this.showMine()),
        ]))
        .child(h_flex().gap(SP.md).items_center()
          .when(tab === "mine", (e) => e.child(this.batchControl()))
          .when(this.inPanel, (e) => e.child(this.fullscreenButton()))))
      .when(Boolean(status), (e) => e.child(status)));
  }

  fullscreenButton() {
    const state = fullscreenState(layout());
    return iconButton("fullscreen", "mods/prs/fullscreen.svg", state === "off" ? "Full screen" : "Exit full screen", () => {
      if (state === "on" || state === "stranded") {
        exitFullscreen();
        return;
      }
      enterFullscreen();
    }, { selected: state === "on" });
  }

  expandDetailButton() {
    return iconButton("detail-expand", "mods/prs/fullscreen.svg", this.prExpanded ? "Exit full screen" : "Full screen", () => this.toggleDetailExpand(), { selected: this.prExpanded });
  }

  closeDetailButton() {
    return iconButton("detail-close", "mods/prs/close.svg", "Close", () => this.closeDetail());
  }

  detailChrome() {
    return h_flex().gap(SP.sm).items_center()
      .child(this.expandDetailButton())
      .child(this.closeDetailButton());
  }

  detailShowTrail() {
    const fullscreen = !this.inPanel || fullscreenState(layout()) === "on";
    return this.prExpanded || !fullscreen;
  }

  compactView(state, t, cx, load, detail) {
    const tab = tabOf(), mine = tab === "mine";
    const model = this.model(state, tab);
    const empty = state.loading && !state.repos ? loadPlaceholder(load) : placeholder(model.bar.emptyLabel);
    return pane("prs")
      .on_size_change((size, cx) => this.onSize(size, cx))
      .child(this.compactHeader(state, tab, load))
      .child(this.filterBar.render(model.bar, (a) => this.toggleChip(a, this.acx)))
      .when(Boolean(load.shown), (e) => e.child(renderLoadProgress(load)))
      .when(mine && this.selecting, (e) => e.child(this.selectionBar(model.sections)))
      .child(splitBody(renderCompact({
        sections: model.sections, onOpen: (pr) => this.openDetail(pr, cx),
        width: this.size?.width, select: mine ? this.selection() : null,
        empty,
        workflowOf: (pr) => this.workflows.itemFor(pr.repoSlug, pr.number),
        selectedId: this.selectedId,
      }), detail, { rail: true }));
  }

  scopeToggle() {
    const scope = scopeOf();
    return segmented([
      segment("scope-this", "This space", scope === "this", () => setShared("prs.scope", "this")),
      segment("scope-all", "All spaces", scope === "all", () => setShared("prs.scope", "all")),
    ]);
  }

  boardView(cx, ctx, state, t, load, detail) {
    const tab = tabOf();
    const model = this.model(state, tab);
    return pane("prs")
      .on_size_change((size, cx) => this.onSize(size, cx))
      .child(this.header(ctx, state, tab, t, load))
      .when(Boolean(load.shown), (e) => e.child(renderLoadProgress(load)))
      .child(this.filterBar.render(model.bar, (a) => this.toggleChip(a, this.acx)))
      .when(load.strip.length > 0, (e) => e.child(renderLoadStrip(load)))
      .when(tab === "mine" && this.selecting, (e) => e.child(this.selectionBar(model.columns)))
      .child(splitBody(renderBoard({
        columns: model.columns, spec: model.spec,
        onOpen: (pr) => this.openDetail(pr, cx),
        select: tab === "mine" ? this.selection() : null,
        loading: Boolean(state.loading && !state.repos),
        workflowOf: (pr) => this.workflows.itemFor(pr.repoSlug, pr.number),
        emptyLabel: model.bar.emptyLabel,
        selectedId: this.selectedId,
      }), detail));
  }

  header(ctx, state, tab, t, load) {
    const loading = state.loading && !state.repos;
    const err = this.errorStatus(state);
    const status = this.statusRow(load, err);
    const all = scopeOf() === "all";
    const title = all ? "All spaces" : (loading ? "Loading…" : (state.slug ?? "No repo"));
    const note = all && !load.shown ? (loading ? "Loading…" : `${state.repos} repos`) : null;
    // Title on the left names the subject (the repo); the controls that filter it sit on the right.
    // Load line and error sit on their own row so they cannot shrink the title into the controls.
    return pinned(v_flex().id("prs-header").px(SP.lg).py(SP.sm).gap(SP.sm)
      .child(this.prTrail({ id: "crumb-prs", label: "PRs" }))
      .child(h_flex().min_h(LAYOUT.headerH).flex_wrap().gap(SP.md).items_center()
        .child(h_flex().flex_1().min_w(0).gap(SP.sm).items_center()
          .child(type(div().min_w(0).truncate(), "title").child(title))
          .when(Boolean(note), (e) => e.child(text("meta", note, t.muted).flex_none()))
          .when(!all && ctx?.on != null, (e) => e.child(tag(String(ctx.on)))))
        .when(tab === "mine", (e) => e.child(this.batchControl()))
        .child(this.scopeToggle())
        .child(segmented([
          segment("tab-team", "Team", tab === "team", () => setShared("prs.tab", "team")),
          segment("tab-mine", "Mine", tab === "mine", () => this.showMine()),
        ]))
        .when(this.inPanel, (e) => e.child(this.fullscreenButton()))
        .child(this.refreshButton()))
      .when(Boolean(status), (e) => e.child(status)));
  }
}
