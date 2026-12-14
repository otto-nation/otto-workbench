// prs entry: the board, with a PR's detail shown in the same pane when a card is opened.
import { div } from "gpui-kit";
import { InputState } from "gpui-base";
import { exec, readTextFile, run, notify, spaces, props } from "herdr";
import Board from "./board_view.js";
import { isEscCatcher } from "./_lib/fullscreen.js";
import { renderDetail, renderActionBar, renderOutput, detailOf, renderDescriptionPane, renderExplainPane } from "./detail.js";
import { renderBatchTab } from "./workflows_view.js";
import { renderFileList, renderDiff } from "./files_view.js";
import { MONO, LAYOUT } from "./_lib/tokens.js";
import { actionBarWarn, actionsFor, prArgv, STARTS_REVIEW } from "./_lib/actions.js";
import {
  expandButtonState, expandErrorMessage, focusArgv, focusOutPath,
  initialFocusState, onFocusInputChange, parseExpandResult, resolveLaunchFocus,
} from "./_lib/focus_expand.js";
import {
  explainArgv, explainCachePath, parseExplainResult, explainButtonState,
  explainErrorMessage, lastOutputLine,
} from "./_lib/pr_explain.js";
import { overlayAfter, overlayActionForExit } from "./_lib/board_overlay.js";
import { fixesFor } from "./_lib/pr_fixes.js";
import { readReview, loadFilesIncremental, loadPatch, toolCall, loadDescription } from "./_lib/board_data.js";
import { patchRows, summarize } from "./_lib/diff.js";
import { COPIED_MS } from "./_lib/pr_link.js";
import { switchArgv, parseSwitch, openForReviewState, spaceFor } from "./_lib/worktree.js";
import { hcRunArgv, parseRunReply, outcomeText, terminalCommand } from "./_lib/launch.js";
import { REVIEW_PHASES, RUNS_MODELS, withPhaseModels } from "./_lib/model_overrides.js";
import { ModelPicker, fetchChoices } from "./model_picker.js";
import { actionLabel, writesGitHub } from "./_lib/batch.js";
import { explainTerminalFor, lsArgv, getArgv, terminalsOf } from "./_lib/busy.js";
import { statsText } from "./_lib/pr_status.js";
import { runKey, readingKeyOf, historyRows, toggleHistory, ownRun, runMachine } from "./_lib/history.js";

const MAX_WATCH_MISSES = 5;

function overlayPr(d) {
  return { repoSlug: d.repoSlug ?? d.repo, number: d.number };
}

export default class PrsBoard extends Board {
  init(p, cx) {
    // Overlay copy that exists only to take Esc while full screen. Skip the board.
    if (isEscCatcher(props())) {
      this.escCatcher = true;
      this.escHandle = cx.focus_handle();
      this.escHandle.focus();
      // A window overlay does not keep GPUI focus after a click on the board.
      // Reclaim it so Esc still exits; terminals are hidden for this copy's life.
      cx.timer.every(100, () => {
        if (!this.escHandle.is_focused()) this.escHandle.focus();
      });
      return;
    }
    this.detail = null;
    this.openKey = null;
    this.confirm = null;
    this.launching = false;
    this.live = null;
    this.finishedId = null;
    this.note = null;
    this.output = null;
    // Terminals being followed to their end, whichever PR is open, and the action each ran.
    this.watching = new Set();
    this.actionOf = new Map();
    this.tailOpen = new Set();
    this.reviews = new Map();
    this.descriptions = new Map();
    this.explains = new Map();
    this.tab = "review";
    this.historyOpen = false;
    this.filesByPr = new Map();
    this.patchCacheByPr = new Map();
    this.openFile = null;
    this.diff = null;
    this.opening = false;
    this.copied = null;
    super.init(p, cx);
    // Per-run model overrides for a review launched from the detail; session-only, not saved.
    this.models = new ModelPicker(this.acx, REVIEW_PHASES, "review-models", () => (
      fetchChoices(exec, { on: this.detail?.on ?? null, cwd: this.detail?.cwd })
    ));
    this.focusInput = InputState.new({ placeholder: "Focus" });
    this.focusState = initialFocusState();
    this.focusReqId = 0;
    // The Focus expansion in flight: its request id and, once hc has started it, its terminal.
    this.expansion = null;
    this.focusInput.on("change", () => this.onFocusChange());
    this.onDetailSwitch = (pr) => {
      const prev = this.detail;
      if (prev && (prev.repo !== pr.repoSlug || prev.number !== pr.number)) {
        this.resetDetailState();
      }
    };
    this.workflows.onRun = (cmd) => this.runBatchCommand(cmd);
    this.workflows.onTerminal = () => this.openTerminal();
  }

  // Handler-time only: InputState.set_value and notify are illegal during render.
  resetDetailState() {
    this.openKey = null;
    this.confirm = null;
    this.note = null;
    this.live = null;
    this.finishedId = null;
    this.output = null;
    this.tab = "review";
    this.historyOpen = false;
    this.openFile = null;
    this.diff = null;
    this.opening = false;
    this.copied = null;
    this.focusInput?.set_value("");
    this.cancelExpansion();
    this.focusState = initialFocusState();
    this.models.reset();
  }

  runOf(key) {
    return (this.detail.runs ?? []).find((r) => runKey(r) === key);
  }

  cacheKey(run) {
    return `${runMachine(run) ?? ""}\0${run.review_file ?? ""}\0${runKey(run)}`;
  }

  bodyFor(key) {
    const run = this.runOf(key);
    if (!run) return null;
    return this.reviews.get(this.cacheKey(run))?.result ?? null;
  }

  onSelect(key) {
    if (key == null) {
      this.openKey = null;
      this.acx.notify();
      return;
    }
    if (this.openKey === key) return;
    this.openKey = key;
    this.loadReview(key);
    this.acx.notify();
  }

  ensureReadingKey() {
    const rows = historyRows(this.detail.runs ?? [], Date.now());
    const next = readingKeyOf(rows, this.openKey);
    if (next === this.openKey) return;
    this.openKey = next;
  }

  loadReview(key) {
    const run = this.runOf(key);
    if (!run) return;
    const ck = this.cacheKey(run);
    const hit = this.reviews.get(ck);
    if (hit?.fetching) return;
    if (hit && hit.result !== undefined && hit.result.ok !== false) return;
    this.reviews.set(ck, { result: hit?.result, fetching: true });
    this.acx.spawn(async (cx) => {
      let result;
      try {
        result = await readReview(readTextFile, run.review_file, runMachine(run), exec, { timer: cx.timer });
      } catch (err) {
        result = { ok: false, error: { kind: "failed", message: String(err?.message ?? err) } };
      }
      const cur = this.reviews.get(ck);
      if (!cur) return;
      this.reviews.set(ck, { result, fetching: false });
      cx.notify();
    });
  }

  launchFocus() {
    const d = this.detail;
    return resolveLaunchFocus(
      this.focusState, this.focusInput?.value?.() ?? "", d?.features ?? [],
    );
  }

  actions() {
    const d = this.detail;
    const { focus, expandFocus } = this.launchFocus();
    return actionsFor({
      repo: d.repo, number: d.number, repoDir: d.cwd, run: ownRun(d.runs),
      headMoved: d.headMoved, batchBusy: d.batchBusy || this.launching, live: this.launching ? null : (this.live ?? d.live),
      starting: this.launcher.starting && Boolean(this.selectedPr) && this.launcher.involvesPr(this.selectedPr),
      finished: this.finishedId, features: d.features, own: d.own, lock: d.lock,
      focus, expandFocus,
    });
  }

  // Editing the Focus text makes an expansion in flight (and one shown) belong to other text.
  onFocusChange() {
    const next = onFocusInputChange(this.focusState, this.focusInput.value());
    if (next !== this.focusState) this.cancelExpansion();
    this.focusState = next;
    this.acx.notify();
  }

  // Drops the expansion in flight, if any: its terminal is killed and whatever it produces is
  // ignored (the request id no longer matches). The spinner state goes back to the raw text.
  cancelExpansion() {
    const ex = this.expansion;
    this.expansion = null;
    this.focusReqId += 1;
    if (this.focusState?.mode === "expanding") {
      this.focusState = { ...initialFocusState(), source: this.focusState.source };
    }
    if (ex?.terminal) this.killExpansion(ex.terminal);
  }

  killExpansion(terminal) {
    this.watching.delete(terminal);
    const { name, args } = terminalCommand("terminal.kill", terminal);
    run(name, args);
  }

  // `pr focus` runs in a background terminal with no deadline (the model may take minutes) and
  // writes its result to a file; the terminal is followed to its end and the file read only
  // after it exited 0. The spinner state is set before anything is started.
  expandFocus() {
    const d = this.detail;
    if (!d) return;
    const text = (this.focusInput?.value?.() ?? "").trim();
    const button = expandButtonState({
      rawInput: text, expanding: false, features: d.features ?? [], repoDir: d.cwd,
      mode: this.focusState.mode,
    });
    if (!button.enabled) return;
    this.cancelExpansion();
    const reqId = ++this.focusReqId;
    this.expansion = { reqId, terminal: null };
    this.focusState = { mode: "expanding", source: text, text: null, model: null, error: null };
    this.acx.notify();
    this.acx.spawn(async (cx) => {
      const fail = (error) => {
        this.expansion = null;
        this.focusState = { mode: "error", source: text, text: null, model: null, error: expandErrorMessage(error) };
        cx.notify();
      };
      // A token no earlier session shares, so a file left behind is never this request's.
      const out = focusOutPath(this.store.reviewsRoot(d.on ?? null), `${Date.now().toString(36)}-${reqId}`);
      if (!out) return fail({ kind: "failed", message: "Could not expand focus: this machine's reviews folder is not known yet." });
      let res;
      try {
        const argv = hcRunArgv({
          repo: d.repo, number: d.number, action: "focus", cwd: d.cwd, on: d.on,
          argv: focusArgv(d.number, d.cwd, text, out),
        });
        res = parseRunReply(await exec("hc", argv, {}));
      } catch (err) {
        res = { ok: false, error: { kind: "failed", message: String(err?.message ?? err) } };
      }
      if (reqId !== this.focusReqId) {
        // Dropped while hc was starting it: nothing else knows the terminal, so stop it here.
        if (res.ok) this.killExpansion(res.terminal);
        return;
      }
      if (!res.ok) return fail(res.error);
      this.expansion.terminal = res.terminal;
      this.watching.add(res.terminal);
      this.watch(cx, res.terminal, d, {
        onEnd: (entry, cx2) => this.settleExpansion({ reqId, text, out, d, terminal: res.terminal, entry }, cx2),
      });
    });
  }

  async settleExpansion({ reqId, text, out, d, terminal, entry }, cx) {
    this.watching.delete(terminal);
    if (reqId !== this.focusReqId) return;
    const exitCode = entry?.exitCode ?? null;
    let next;
    if (exitCode !== 0) {
      let lastLine = "";
      try {
        const ran = await exec("hc", ["read", terminal, "--lines", "5"], {});
        if (ran.code === 0) lastLine = lastOutputLine(ran.stdout);
      } catch { /* the exit code alone still says it failed */ }
      next = { error: { exitCode, lastLine } };
    } else {
      const read = await readReview(readTextFile, out, d.on, exec, { timer: cx.timer });
      if (!read.ok) next = { error: read.error };
      else if (read.text == null) next = { error: { kind: "failed", message: "Expanding focus produced no result." } };
      else {
        const parsed = parseExpandResult(read.text);
        next = parsed.ok ? { parsed } : { error: parsed.error };
      }
    }
    if (reqId !== this.focusReqId) return;
    this.expansion = null;
    this.focusState = next.parsed
      ? { mode: "expanded", source: text, text: next.parsed.focus, model: next.parsed.model, error: null }
      : { mode: "error", source: text, text: null, model: null, error: expandErrorMessage(next.error) };
    cx.notify();
  }

  useOriginalFocus() {
    const text = (this.focusInput?.value?.() ?? "").trim();
    this.focusState = { mode: "original", source: text, text: null, model: null, error: null };
    this.acx.notify();
  }

  // Post actions ask first; everything else runs at once.
  onAction(action, cx) {
    if (action.confirm) this.confirm = action;
    else this.launch(action, cx);
    this.acx.notify();
  }

  // Kill and watch are core commands; the rest start a labelled background terminal through hc
  // (its --bg reply is immediate, so the 30 s exec limit never applies to the pr run itself).
  // Optional action.cwd / action.on override the open PR's checkout and machine (batch-fix).
  launch(action, cx) {
    if (action.show) {
      // Watch toggles the in-pane output; a second click hides it.
      this.output = this.output?.terminal === action.show ? null : { terminal: action.show, text: null };
      if (this.output) this.readOutput(action.show);
      this.acx.notify();
      return;
    }
    if (action.command) {
      run(action.command.name, action.command.args);
      return;
    }
    const d = this.detail;
    const cwd = action.cwd ?? d.cwd;
    const on = "on" in action ? action.on : d.on;
    // A review expands the Focus itself: an expansion still running would leave a terminal behind and
    // its late result would overwrite the state this launch resolves from.
    if (STARTS_REVIEW.has(action.id)) this.cancelExpansion();
    this.launching = true;
    this.note = null;
    this.acx.spawn(async (cx) => {
      let res;
      try {
        const { focus, expandFocus } = this.launchFocus();
        const rawArgv = STARTS_REVIEW.has(action.id)
          ? prArgv(action.id, d.number, cwd, { focus, expandFocus })
          : action.argv;
        const argv = hcRunArgv({
          repo: d.repo, number: d.number, action: action.id, cwd, on,
          argv: RUNS_MODELS.has(action.id)
            ? withPhaseModels(rawArgv, this.models.values(), REVIEW_PHASES) : rawArgv,
        });
        res = parseRunReply(await exec("hc", argv, {}));
      } catch (err) {
        res = { ok: false, error: { message: String(err?.message ?? err) } };
      }
      this.launching = false;
      if (!res.ok) {
        this.note = res.error.message;
        overlayAfter({ overlay: this.overlay, action: "fail", pr: overlayPr(d) });
      } else {
        // The run is followed to its end even if another PR was opened meanwhile; only the
        // open PR's own controls track it.
        this.actionOf.set(res.terminal, {
          action: action.id, startedMs: Date.now(), exitCode: null, endedMs: null,
        });
        this.output = { terminal: res.terminal, text: null };
        this.readOutput(res.terminal);
        if (this.detail?.repo === d.repo && this.detail?.number === d.number) {
          this.live = res.terminal;
          this.finishedId = null;
        }
        if (!this.watching.has(res.terminal)) {
          this.watching.add(res.terminal);
          this.watch(cx, res.terminal, d);
        }
        if (STARTS_REVIEW.has(action.id)) {
          overlayAfter({ overlay: this.overlay, action: "start", pr: overlayPr(d) });
        }
        // listingOnly reconciles the overlay once the document lane catches up.
        this.refresh(cx, { listingOnly: true });
      }
      cx.notify();
    });
    this.acx.notify();
  }

  batchLaunch(cmd) {
    const d = this.detail;
    const hit = this.workflows.ownerOf(this.workflows.openKey);
    const session = this.workflows.sessionOf(this.workflows.openKey);
    return {
      id: "batch-fix",
      label: actionLabel(cmd),
      argv: cmd.argv,
      cwd: session?.worktree || d.cwd,
      on: hit?.on,
    };
  }

  runBatchCommand(cmd) {
    const action = this.batchLaunch(cmd);
    if (writesGitHub(cmd)) {
      const d = this.detail;
      const session = this.workflows.sessionOf(this.workflows.openKey);
      action.confirm = { pr: `${d.repo}#${d.number}`, notes: session?.notes ?? [] };
      this.confirm = action;
      this.acx.notify();
      return;
    }
    this.launch(action, this.acx);
  }

  closeDetail(cx) {
    this.cancelExpansion();
    super.closeDetail(cx);
  }

  openTerminal() {
    const d = this.detail;
    const hit = this.workflows.ownerOf(this.workflows.openKey);
    if (hit?.on != null) return;
    const session = this.workflows.sessionOf(this.workflows.openKey);
    const folder = session?.worktree || hit?.item?.worktree || d?.cwd;
    if (!folder) return;
    run("terminal.open", { folder, place: "tab" });
  }

  readOutput(id) {
    this.acx.spawn(async () => {
      let text = null;
      try {
        const ran = await exec("hc", ["read", id, "--lines", "80"], {});
        text = ran.code === 0 ? ran.stdout : "";
      } catch { text = ""; }
      if (this.output?.terminal !== id) return;
      this.output = { terminal: id, text };
      this.acx.notify();
    });
  }

  // Until the terminal leaves "live", look again every 3 s: bounded by the run, and only while
  // this window is open. The chain is tied to the terminal it was started for.
  // `onEnd(entry, cx)` replaces `finish` for a terminal that is not a PR action (the Focus
  // expansion): it ends the same way, but never reads the board.
  watch(cx, id, pr, { onEnd = null, misses = 0 } = {}) {
    cx.timer.after(3000, async (cx) => {
      if (!this.watching.has(id)) return;
      let entry = null;
      try {
        const ran = await exec("hc", getArgv(id), {});
        entry = terminalsOf(ran.code === 0 ? [JSON.parse(ran.stdout)] : null)[0] ?? null;
      } catch { entry = null; }
      if (this.output?.terminal === id) this.readOutput(id);
      if (entry == null) {
        if (misses + 1 < MAX_WATCH_MISSES) {
          this.watch(cx, id, pr, { onEnd, misses: misses + 1 });
          return;
        }
      } else if (entry.state === "live") {
        // A cache re-read, no GitHub call: the lane follows the run's queued → running step.
        if (!onEnd) this.refresh(cx, { listingOnly: true });
        this.watch(cx, id, pr, { onEnd, misses: 0 });
        return;
      }
      if (onEnd) return onEnd(entry, cx);
      this.finish(id, entry, pr, cx);
    });
  }

  finish(id, entry, d, cx) {
    const rec = this.actionOf.get(id);
    if (rec) {
      rec.exitCode = entry?.exitCode ?? null;
      rec.endedMs = Date.now();
    }
    const outcome = outcomeText(rec?.action, rec?.exitCode ?? null);
    this.watching.delete(id);
    if (this.live === id) {
      this.finishedId = id;
      this.live = null;
    }
    if (this.output?.terminal === id) this.readOutput(id);
    const overlayAct = overlayActionForExit(rec?.action, rec?.exitCode ?? null);
    if (overlayAct) overlayAfter({ overlay: this.overlay, action: overlayAct, pr: overlayPr(d) });
    notify({ title: outcome.title, body: `#${d.number} ${d.title ?? ""}`, level: outcome.level });
    // The card, its runs and the head-moved flag come from the board's own refresh.
    this.refresh(cx, { listingOnly: true });
    cx.notify();
  }

  prCacheKey(d) {
    return `${d.on ?? ""}\0${d.repo}#${d.number}`;
  }

  ensureDescription(d, { force = false, notify = true } = {}) {
    if (!d) return;
    const key = this.prCacheKey(d);
    const hit = this.descriptions.get(key);
    if (!force && hit && hit.ok !== false) return;
    this.descriptions.set(key, { loading: true });
    if (notify) this.acx.notify();
    this.acx.spawn(async (cx) => {
      let result;
      try {
        result = await loadDescription(exec, { cwd: d.cwd, on: d.on }, d.repo, d.number);
      } catch (err) {
        result = { ok: false, error: { kind: "failed", message: String(err?.message ?? err) } };
      }
      this.descriptions.set(key, { ...result, loading: false });
      cx.notify();
    });
  }

  attachExplainWatch(cx, terminal, d, key, out) {
    if (!terminal || this.watching.has(terminal)) return;
    this.watching.add(terminal);
    this.watch(cx, terminal, d, {
      onEnd: (entry, cx2) => this.settleExplain({ key, out, d, terminal, entry }, cx2),
    });
  }

  async probeExplainTerminal(d) {
    try {
      const ls = await exec("hc", lsArgv(), {});
      if (ls.code !== 0) return null;
      let parsed;
      try { parsed = JSON.parse(ls.stdout ?? ""); } catch { return null; }
      const ids = terminalsOf(parsed).map((e) => e.id);
      const got = await Promise.all(ids.map(async (id) => {
        const r = await exec("hc", getArgv(id), {});
        if (r.code !== 0) return null;
        try { return JSON.parse(r.stdout); } catch { return null; }
      }));
      return explainTerminalFor(terminalsOf(got.filter(Boolean)), d.repo, d.number, d.on ?? null);
    } catch {
      return null;
    }
  }

  ensureExplain(d, { force = false, notify = true } = {}) {
    if (!d) return;
    const key = this.prCacheKey(d);
    const entry = this.explains.get(key);
    const out = explainCachePath(this.store.reviewsRoot(d.on ?? null), d.repo, d.number);
    if (entry?.running) {
      this.acx.spawn((cx) => this.attachExplainWatch(cx, entry.terminal, d, key, out));
      return;
    }
    if (entry?.loading && !force) return;
    if (!force && entry && !entry.loading && !entry.error && entry.checkedOut === out) return;
    this.explains.set(key, { ...(entry ?? {}), loading: true, error: null });
    if (notify) this.acx.notify();
    this.acx.spawn(async (cx) => {
      let doc = entry?.doc ?? null;
      let error = null;
      if (out) {
        const read = await readReview(readTextFile, out, d.on, exec, { timer: cx.timer });
        if (!read.ok) {
          error = explainErrorMessage(read.error);
        } else if (read.text != null) {
          const parsed = parseExplainResult(read.text);
          if (parsed.ok) doc = parsed.doc;
          else error = explainErrorMessage(parsed.error);
        }
      }
      const live = await this.probeExplainTerminal(d);
      const cur = this.explains.get(key);
      const prevDoc = entry?.doc ?? null;
      const nextDoc = cur?.doc && cur.doc !== prevDoc ? cur.doc : doc;
      this.explains.set(key, {
        loading: false, doc: nextDoc,
        running: Boolean(cur?.running || live),
        terminal: cur?.terminal ?? live,
        error: (cur?.running || live) ? null : error,
        checkedOut: out,
      });
      if (live) this.attachExplainWatch(cx, live, d, key, out);
      cx.notify();
    });
  }

  runExplain(d) {
    if (!d) return;
    const key = this.prCacheKey(d);
    const entry = this.explains.get(key) ?? {};
    const btn = explainButtonState({
      features: d.features ?? [], repoDir: d.cwd, running: Boolean(entry.running), hasDoc: Boolean(entry.doc),
    });
    const out = explainCachePath(this.store.reviewsRoot(d.on ?? null), d.repo, d.number);
    if (!btn.enabled) return;
    if (!out) {
      this.explains.set(key, {
        ...entry, running: false,
        error: "Could not explain PR: this machine's reviews folder is not known yet.",
      });
      this.acx.notify();
      return;
    }
    this.explains.set(key, { ...entry, running: true, error: null });
    this.acx.notify();
    this.acx.spawn(async (cx) => {
      let res;
      try {
        const argv = hcRunArgv({
          repo: d.repo, number: d.number, action: "explain", cwd: d.cwd, on: d.on,
          argv: explainArgv(d.number, d.cwd, out),
        });
        res = parseRunReply(await exec("hc", argv, {}));
      } catch (err) {
        res = { ok: false, error: { kind: "failed", message: String(err?.message ?? err) } };
      }
      const cur = this.explains.get(key) ?? entry;
      if (!res.ok) {
        this.explains.set(key, {
          ...cur, running: false, terminal: null, error: explainErrorMessage(res.error),
        });
        cx.notify();
        return;
      }
      this.explains.set(key, { ...cur, running: true, terminal: res.terminal, error: null });
      this.attachExplainWatch(cx, res.terminal, d, key, out);
      cx.notify();
    });
  }

  async settleExplain({ key, out, d, terminal, entry }, cx) {
    this.watching.delete(terminal);
    const prev = this.explains.get(key) ?? {};
    const exitCode = entry?.exitCode ?? null;
    if (exitCode !== 0) {
      let lastLine = "";
      try {
        const ran = await exec("hc", ["read", terminal, "--lines", "5"], {});
        if (ran.code === 0) lastLine = lastOutputLine(ran.stdout);
      } catch { /* the exit code alone still says it failed */ }
      this.explains.set(key, {
        ...prev, running: false, terminal: null,
        error: explainErrorMessage({ exitCode, lastLine }),
      });
      cx.notify();
      return;
    }
    const path = out ?? explainCachePath(this.store.reviewsRoot(d.on ?? null), d.repo, d.number);
    if (!path) {
      this.explains.set(key, {
        ...prev, running: false, terminal: null,
        error: "Could not explain PR: this machine's reviews folder is not known yet.",
      });
      cx.notify();
      return;
    }
    const read = await readReview(readTextFile, path, d.on, exec, { timer: cx.timer });
    let next;
    if (!read.ok) {
      next = { error: explainErrorMessage(read.error), doc: prev.doc ?? null };
    } else if (read.text == null) {
      next = {
        error: explainErrorMessage({ kind: "failed", message: "Explaining PR produced no result." }),
        doc: prev.doc ?? null,
      };
    } else {
      const parsed = parseExplainResult(read.text);
      next = parsed.ok
        ? { doc: parsed.doc, error: null }
        : { error: explainErrorMessage(parsed.error), doc: prev.doc ?? null };
    }
    this.explains.set(key, { ...prev, ...next, running: false, terminal: null, loading: false });
    cx.notify();
  }

  filesKey(d) {
    return `${d.on ?? ""}\0${d.repo}#${d.number}@${d.sha}`;
  }

  // Loaded once per PR head; a new head is a new key.
  ensureFiles(d) {
    const key = this.filesKey(d);
    if (this.filesByPr.has(key)) return this.filesByPr.get(key);
    if (this.filesByPr.size >= 10) {
      const drop = this.filesByPr.keys().next().value;
      this.filesByPr.delete(drop);
      this.patchCacheByPr.delete(drop);
    }
    this.filesByPr.set(key, null);
    // detailView overwrites `d.files` with summarize() once a page lands; capture the listing
    // count first so later pages still know how many to fetch.
    const total = d.changedFiles ?? d.files;
    this.acx.spawn(async (cx) => {
      try {
        await loadFilesIncremental(exec, { cwd: d.cwd, on: d.on }, d.repo, d.number, total, (result) => {
          this.filesByPr.set(key, result);
          cx.notify();
        });
      } catch (err) {
        this.filesByPr.set(key, { ok: false, error: { message: String(err?.message ?? err) } });
        cx.notify();
      }
    });
    return null;
  }

  // The list carries no patches (a big PR's would pass herdr's exec cap); fetch the opened one.
  pickFile(path) {
    this.openFile = path;
    const f = this.filesByPr.get(this.filesKey(this.detail))?.files?.find((x) => x.path === path);
    this.diff = f && (f.patch != null || !f.hasPatch) ? patchRows(f.patch, MONO.charPx) : null;
    if (f && f.patch == null && f.hasPatch && !f.loadingPatch) this.fetchPatch(f, path);
    this.acx.notify();
  }

  fetchPatch(f, path) {
    const d = this.detail;
    const key = this.filesKey(d);
    if (!this.patchCacheByPr.has(key)) this.patchCacheByPr.set(key, new Map());
    const cache = this.patchCacheByPr.get(key);
    f.patchError = null;
    f.loadingPatch = true;
    this.acx.spawn(async (cx) => {
      const r = await loadPatch(exec, { cwd: d.cwd, on: d.on }, d.repo, d.number, f, cache);
      f.loadingPatch = false;
      if (r.ok) { f.patch = r.patch; f.hasPatch = r.patch != null; } else f.patchError = r.error?.message ?? "Could not load the diff";
      if (this.openFile === path) this.diff = patchRows(f.patch, MONO.charPx);
      cx.notify();
    });
  }

  // Puts a header value on the clipboard and reads "Copied" for COPIED_MS.
  copyField(field) {
    this.acx.write_to_clipboard(field.value);
    this.copied = field.key;
    this.acx.timer.after(COPIED_MS, (cx) => {
      if (this.copied !== field.key) return;
      this.copied = null;
      cx.notify();
    });
    this.acx.notify();
  }

  // Check the PR out with the workbench's wt, then land in a space on that worktree.
  openForReview() {
    const d = this.detail;
    if (this.opening || !openForReviewState(d).enabled) return;
    this.opening = true;
    this.note = "Checking out…";
    this.acx.spawn(async (cx) => {
      let note = null;
      try {
        const call = toolCall({ cwd: d.cwd }, "wt", switchArgv(d.number));
        const ran = await exec(call.cmd, call.args, { cwd: d.cwd });
        const got = ran.code === 0
          ? parseSwitch(ran.stdout ?? "")
          : { ok: false, message: (ran.stderr ?? "").trim().split("\n").pop() || "wt failed" };
        if (!got.ok) {
          note = got.message;
        } else {
          const id = spaceFor(spaces(), got.path);
          if (id) run("space.select", { id });
          else run("space.new", { folder: got.path, name: `#${d.number}`, argv: ["pi"] });
        }
      } catch (err) {
        note = String(err?.message ?? err);
      }
      if (this.detail?.repo !== d.repo || this.detail?.number !== d.number) return cx.notify();
      this.opening = false;
      this.note = note;
      cx.notify();
    });
    this.acx.notify();
  }

  // Assigns this.detail (pure data). PR switches reset in openDetail, not here.
  detailView(pr, cx) {
    const item = this.workflows.itemFor(pr.repoSlug, pr.number);
    this.detail = detailOf(pr, { item });
    this.ensureReadingKey();
    const files = this.ensureFiles(this.detail);
    // The header counts what people wrote: once the files are known, generated ones drop out.
    if (files?.ok) {
      const sum = summarize(files.files);
      Object.assign(this.detail, { files: sum.files, additions: sum.add, deletions: sum.del, generated: sum.generated });
      this.detail.presentation = {
        ...this.detail.presentation,
        stats: statsText({ additions: sum.add, deletions: sum.del, files: sum.files }),
      };
    }
    const file = this.openFile && files?.files?.find((f) => f.path === this.openFile);
    if (!item && this.tab === "batch") this.tab = "review";
    if (item && this.tab === "batch" && this.workflows.openKey !== item.key) {
      const key = item.key;
      this.acx.spawn(async () => { this.workflows.openItem(key); });
    }
    const mine = this.launcher.involvesPr(pr);
    const cacheKey = this.prCacheKey(this.detail);
    if (this.tab === "description" && !this.descriptions.get(cacheKey)) {
      this.ensureDescription(this.detail, { notify: false });
    }
    if (this.tab === "explain") {
      const exp = this.explains.get(cacheKey);
      if (!exp || (exp.running && exp.terminal && !this.watching.has(exp.terminal))) {
        this.ensureExplain(this.detail, { notify: false });
      }
    }
    return renderDetail(this.detail, {
      nowMs: Date.now(),
      openKey: this.openKey,
      bodyFor: (key) => this.bodyFor(key),
      onSelect: (key) => this.onSelect(key),
      onBack: () => this.onSelect(null),
      actionBar: renderActionBar(this.actions(), {
        confirm: this.confirm,
        starting: this.launching || (mine && this.launcher.starting),
        note: this.note ?? (mine ? this.launcher.note : null),
        warn: actionBarWarn(this.actions()),
        fixes: fixesFor(pr, { starting: this.launcher.starting, busy: this.detail.batchBusy || this.launching, live: this.live }),
        onFix: (f) => this.launcher.fixOne(pr, f),
        onAction: (a) => this.onAction(a, cx),
        onConfirm: () => { const a = this.confirm; this.confirm = null; this.launch(a, cx); this.acx.notify(); },
        onCancel: () => { this.confirm = null; this.acx.notify(); },
        trailing: this.models.render(),
        focusInput: this.focusInput,
        focusExpand: {
          button: expandButtonState({
            rawInput: this.focusInput?.value?.() ?? "",
            expanding: this.focusState?.mode === "expanding",
            features: this.detail?.features ?? [],
            repoDir: this.detail?.cwd,
            mode: this.focusState?.mode ?? "raw",
          }),
          state: this.focusState,
          onExpand: () => this.expandFocus(),
          onUseOriginal: () => this.useOriginalFocus(),
        },
      }),
      outputPanel: this.output && renderOutput({
        ...this.output,
        live: this.live === this.output.terminal,
        rec: this.actionOf.get(this.output.terminal) ?? {},
        runs: this.detail.runs,
        nowMs: Date.now(),
        tailOpen: this.tailOpen.has(this.output.terminal),
      }, {
        onHide: () => { this.output = null; this.acx.notify(); },
        onTab: () => run("terminal.keep", { terminal: this.output.terminal }),
        onToggleTail: () => {
          const id = this.output.terminal;
          if (this.tailOpen.has(id)) this.tailOpen.delete(id);
          else this.tailOpen.add(id);
          this.acx.notify();
        },
        onViewReview: (key) => {
          this.tab = "review";
          if (this.openKey !== key) this.onSelect(key);
          else this.acx.notify();
        },
        // The run output grows with the window: 40% of its height, never under the fixed token.
        maxH: Math.max(LAYOUT.bodyMaxH, Math.round((this.size?.height ?? 0) * 0.4)),
      }),
      tab: this.tab,
      historyOpen: this.historyOpen,
      onToggleHistory: () => {
        const next = toggleHistory(this.tab, this.historyOpen);
        this.tab = next.tab;
        this.historyOpen = next.historyOpen;
        this.acx.notify();
      },
      onTab: (tab) => {
        this.tab = tab;
        this.openFile = null;
        this.diff = null;
        if (tab === "batch" && item) this.workflows.openItem(item.key);
        if (tab === "description") this.ensureDescription(this.detail);
        if (tab === "explain") this.ensureExplain(this.detail);
        this.acx.notify();
      },
      filesBody: file && (this.diff || file.loadingPatch)
        ? renderDiff(file, this.diff, { onBack: () => { this.openFile = null; this.diff = null; this.acx.notify(); } })
        : renderFileList(files, { onPick: (path) => this.pickFile(path) }),
      batchBody: item ? (this.tab === "batch" ? renderBatchTab(item, this.workflows.tabState()) : div()) : null,
      descriptionBody: renderDescriptionPane(this.descriptions.get(cacheKey), {
        key: cacheKey,
        onRefresh: () => this.ensureDescription(this.detail, { force: true }),
      }),
      explainBody: renderExplainPane(this.explains.get(cacheKey), {
        key: cacheKey,
        headSha: this.detail.sha,
        features: this.detail.features,
        repoDir: this.detail.cwd,
        nowMs: Date.now(),
        onGenerate: () => this.runExplain(this.detail),
      }),
      reviewState: openForReviewState(this.detail),
      targetSession: this.detail.own ? this.workflows.targetSession(this.detail.on, this.detail) : null,
      onReview: () => this.openForReview(),
      copied: this.copied,
      onCopy: (field) => this.copyField(field),
      onClose: () => this.closeDetail(cx),
      onHub: () => this.goHub(),
      headerTrailing: this.detailChrome(),
      showTrail: this.detailShowTrail(),
      // The browser is on this Mac even when the PR's repo is on a remote machine.
      onOpenUrl: (url) => exec("open", [url]),
    });
  }
}
