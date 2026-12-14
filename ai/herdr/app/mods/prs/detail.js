import { div } from "gpui-kit";
import { h_flex, v_flex, TextView } from "gpui-base";
import { theme } from "herdr";
import { STARTS_REVIEW } from "./_lib/actions.js";
import { emptyHistoryText, historyRows, listRows, runKey, relativeTime } from "./_lib/history.js";
import { explainButtonState, explainViewState, renderExplainMarkdown } from "./_lib/pr_explain.js";
import { outputModel } from "./_lib/run_output.js";
import { SP, LAYOUT } from "./_lib/tokens.js";
import { prPresentation } from "./_lib/pr_status.js";
import { COPIED_TEXT, copyFields, shortSha, prUrl } from "./_lib/pr_link.js";
import { sessionControl } from "./workflows_view.js";
import {
  button, solidButton, scrollInset, card, placeholder, caption, textInput,
  paneBar, pinned, copyable, selectableCode, scrollBody, pane, type, text, statusText, errorLine, dangerColor, warnColor,
  badgeRow, statsRow, tag, crumbs, spinGlyph,
} from "./_ui/ui.js";

function reviewBody(id, body) {
  if (body == null) return placeholder("Loading…");
  if (body.ok === false) return errorLine(body.error?.message ?? "Could not read the review");
  if (body.text == null) return placeholder("Review file not found — it may have been pruned");
  return TextView.markdown("review-" + id, body.text).selectable();
}

function reviewInset(id, body) {
  return scrollInset("review-box-" + id, reviewBody(id, body)).mt(SP.sm);
}

// Enabled actions as buttons; when none is enabled, the first reason says why. Head-moved still
// leaves Re-run on, so warn is a caption beside the buttons. A post action asks first (confirm),
// because it writes to GitHub.
export function renderActionBar(actions, { confirm, note, warn, starting = false, onAction, onConfirm, onCancel, trailing = null, fixes = [], onFix = () => {}, focusInput = null, focusExpand = null }) {
  const t = theme();
  if (confirm) {
    const c = confirm.confirm;
    const notes = Array.isArray(c.notes) ? c.notes.filter(Boolean).join(" ") : "";
    const msg = c.message
      ?? (c.sha
        ? `${confirm.label} on ${c.pr}? Posts the review of ${c.sha} to GitHub.`
        : `${confirm.label} on ${c.pr}?${notes ? ` ${notes}` : ""}`);
    return paneBar()
      .child(text("body", msg))
      .child(h_flex().gap(SP.sm).child(solidButton("act-confirm", `Confirm: ${confirm.label}`, onConfirm))
        .child(button("act-cancel", "Cancel", onCancel)));
  }
  const on = actions.filter((a) => a.enabled);
  const why = actions.find((a) => !a.enabled && a.id !== "cancel" && a.id !== "watch");
  const showFocus = Boolean(focusInput) && on.some((a) => STARTS_REVIEW.has(a.id));
  const bar = h_flex().flex_none().flex_wrap().gap(SP.sm).items_center().px(SP.lg).py(SP.md)
    .children(fixes.map((f) => button(f.id, f.label, () => onFix(f), { disabled: !f.enabled, reason: f.reason })))
    .children(on.map((a) => button(`act-${a.id}`, a.label, () => onAction(a))))
    .when(!on.length && !fixes.length && Boolean(why), (e) => e.child(caption(why.reason)))
    .when(!starting && on.length > 0 && Boolean(warn), (e) => e.child(caption(warn, warnColor())))
    .when(trailing != null, (e) => e.child(trailing))
    .when(starting, (e) => e.child(caption("Starting…")))
    .when(!starting && Boolean(note), (e) => e.child(caption(note, dangerColor())));
  const fe = focusExpand;
  return v_flex().flex_none().border_b_1().border_color(t.border)
    .when(showFocus, (e) => e.child(
      v_flex().flex_none().px(SP.lg).pt(SP.md).gap(SP.sm)
        .child(
          h_flex().flex_none().gap(SP.sm).items_center()
            .child(textInput(focusInput).flex_1().min_w(0))
            .when(fe != null, (row) => row.child(button(
              "focus-expand", fe.button.label, fe.onExpand,
              { disabled: !fe.button.enabled, reason: fe.button.reason },
            ))),
        )
        .when(fe?.state?.mode === "expanding", (col) => col.child(
          h_flex().gap(SP.sm).items_center().child(spinGlyph("mods/prs/refresh.svg")).child(caption("Expanding…"))))
        .when(fe?.state?.mode === "error" && Boolean(fe.state.error), (col) => col.child(caption(fe.state.error, dangerColor())))
        .when(fe?.state?.mode === "expanded" && Boolean(fe.state.text), (col) => col
          // ceiling: read-only markdown preview; upgrade to a multiline editor once gpui-base exposes a multiline InputState.
          .child(scrollInset("focus-preview", TextView.markdown("focus-preview-md", fe.state.text).selectable()))
          .child(h_flex().gap(SP.sm).items_center()
            .child(button("focus-original", "Use original", fe.onUseOriginal))
            .when(Boolean(fe.state.model), (row) => row.child(caption(`Expanded with ${fe.state.model}`)))))))
    .child(bar);
}

// What the detail view needs from a board card.
export function detailOf(pr, { item = null } = {}) {
  return {
    repo: pr.repoSlug, host: pr.host, number: pr.number, title: pr.title, author: pr.author,
    branch: pr.branch, additions: pr.additions,
    deletions: pr.deletions, files: pr.changedFiles, changedFiles: pr.changedFiles, url: pr.url, on: pr.on ?? null,
    runs: (pr.reviewRuns ?? []).map((r) => r.run),
    myReviewState: pr.myReviewState ?? null,
    cwd: pr.cwd ?? null, headMoved: Boolean(pr.hasNewChangesSinceReview),
    batchBusy: Boolean(pr.busy), live: pr.reviewTerminal ?? null, sha: pr.headSha ?? "",
    features: pr.features ?? [],
    own: Boolean(pr.isMine), lock: pr.lock ?? null,
    link: prUrl(pr), copy: copyFields(pr),
    presentation: prPresentation(pr, { item }),
  };
}

// One paneBar: status row with the outline cluster, one summary line, tail only while open.
export function renderOutput(output, { onHide, onTab, onToggleTail, onViewReview, maxH }) {
  const rec = output.rec ?? {};
  const nowMs = output.nowMs ?? Date.now();
  const model = outputModel({
    action: rec.action,
    terminal: {
      state: output.live ? "live" : "finished",
      exitCode: rec.exitCode ?? null,
    },
    startedMs: rec.startedMs,
    endedMs: rec.endedMs,
    nowMs,
    text: output.text,
    runs: output.runs,
  });
  const lines = model.lines;
  const tailOpen = Boolean(output.tailOpen);
  const hasOutput = lines.length > 0;
  const lineColor = model.lineKind === "danger" ? dangerColor() : undefined;
  return paneBar()
    .child(h_flex().gap(SP.sm).flex_wrap().items_center().justify_between()
      .child(h_flex().gap(SP.sm).flex_wrap().items_center().min_w(0)
        .child(statusText(model.status, model.title))
        .when(Boolean(model.elapsed), (e) => e.child(caption(model.elapsed)))
        .when(model.status === "fail" && rec.exitCode != null, (e) =>
          e.child(caption(`exit ${rec.exitCode}`, dangerColor()))))
      .child(h_flex().gap(SP.sm).flex_wrap()
        .when(hasOutput, (e) => e.child(
          button("out-tail", tailOpen ? "Hide output" : "Show output", onToggleTail)))
        .when(Boolean(model.landed), (e) => e.child(
          button("out-review", "View review", () => onViewReview(runKey(model.landed)))))
        .child(button("out-tab", "Open as tab", onTab))
        .child(button("out-hide", "Hide", onHide))))
    .when(Boolean(model.line), (e) => e.child(
      text("body", model.line, lineColor).min_w(0).truncate()))
    .when(output.text == null, (e) => e.child(placeholder("Loading…")))
    .when(tailOpen && hasOutput, (e) => e.child(
      type(scrollInset("output-box", selectableCode("output", lines), { maxH }), "code")));
}

export function renderDetailHeader(d, { onClose, onHub, onOpenUrl, onReview, reviewState, targetSession, copied = null, onCopy = () => {}, headerTrailing = null, showTrail = false }) {
  const t = theme();
  const copy = Object.fromEntries(d.copy.map((f) => [f.key, f]));
  const copyOf = (key, shown) => (copy[key] ? copyable(`copy-${key}`, copy[key], shown, { copied: copied === key, onCopy }) : shown);
  const p = d.presentation;
  const marks = [p.ci, p.decision, ...p.detail_issues, p.review, p.busy].filter(Boolean);
  return paneBar().p(SP.lg)
    .child(h_flex().items_center().gap(SP.sm).min_w(0)
      .when(showTrail, (e) => e.child(div().flex_1().min_w(0).child(crumbs([
        { id: "crumb-hub", label: "Workbench", onClick: onHub },
        { id: "crumb-prs", label: "PRs", onClick: onClose },
        { id: "crumb-pr", label: p.ref },
      ]))))
      .when(!showTrail, (e) => e.child(div().flex_1().min_w(0)))
      .when(Boolean(headerTrailing), (e) => e.child(headerTrailing)))
    .child(h_flex().gap(SP.sm).flex_wrap().items_center()
      .child(button("detail-review", "Session", () => onReview(), { disabled: !reviewState.enabled, reason: reviewState.reason }))
      .child(button("detail-open", "View on GitHub", () => onOpenUrl(d.link)))
      .when(Boolean(copy.link), (e) => e.child(button("copy-link", copied === "link" ? COPIED_TEXT : "Copy link", () => onCopy(copy.link))))
      .when(Boolean(targetSession), (e) => e.child(sessionControl("open-session-target", targetSession))))
    .child(h_flex().gap(SP.xs).items_start().min_w(0)
      .child(copyOf("ref", text("body", p.ref, t.muted).flex_none()))
      .child(type(div().flex_1().min_w(0).max_h(LAYOUT.titleMaxH).overflow_hidden(), "title").child(p.title))
      .children(p.tags.map(tag)))
    .child(h_flex().gap_x(SP.md).gap_y(SP.xs).flex_wrap().items_center()
      .child(text("body", p.author, t.muted))
      .child(copyOf("branch", type(div().truncate(), "code").text_color(t.muted).child(p.branch)))
      .when(Boolean(p.base_branch), (e) => e.child(type(div().truncate(), "code").text_color(t.muted).child(`→ ${p.base_branch}`)))
      .when(Boolean(copy.sha), (e) => e.child(copyOf("sha", type(div(), "code").text_color(t.muted).child(shortSha(copy.sha.value)))))
      .child(statsRow(p.stats))
      .when(d.generated > 0, (e) => e.child(text("meta", `excl. ${d.generated} generated`, t.muted))))
    .when(marks.length > 0, (e) => e.child(badgeRow(marks)));
}

function runCard(r, { onSelect }) {
  return card(`run-${r.key}`).gap(SP.xs)
    .on_click(() => onSelect(r.key))
    .child(h_flex().gap(SP.sm).items_center()
      .child(text("body", r.verdict || "review"))
      .when(Boolean(r.machine), (e) => e.child(tag(r.machine)))
      .child(caption(r.when))
      .child(type(div(), "code").child(r.shortSha)))
    .child(text("body", r.findingsText))
    .child(h_flex().gap(SP.sm).items_center().child(statusText(r.post.status, r.post.label))
      .when(Boolean(r.healthStatus), (e) => e.child(statusText(r.healthStatus, r.health)))
      .when(Boolean(r.costText), (e) => e.child(caption(r.costText))))
    .when(Boolean(r.modelsText), (e) => e.child(caption(r.modelsText)));
}


function paneSlug(key) {
  return String(key ?? "").replaceAll("\0", "-");
}

export function renderDescriptionPane(desc, { key, onRefresh }) {
  const id = paneSlug(key);
  const loading = desc == null || desc.loading;
  const body = loading ? placeholder("Loading description…")
    : desc.ok === false ? errorLine(desc.error?.message ?? "Could not load PR description")
    : !desc.body.trim() ? placeholder("No description provided.")
    : scrollInset(`desc-box-${id}`, TextView.markdown(`desc-md-${id}`, desc.body).selectable());
  return scrollBody().id("prs-description").px(SP.lg).pb(SP.lg).pt(SP.sm).gap(SP.sm)
    .child(h_flex().gap(SP.sm).items_center()
      .child(button("desc-refresh", "Refresh", onRefresh, { disabled: loading })))
    .child(body);
}

export function renderExplainPane(exp, { key, headSha, features, repoDir, nowMs, onGenerate }) {
  const id = paneSlug(key);
  const loading = exp == null || exp.loading;
  const running = Boolean(exp?.running);
  const doc = exp?.doc ?? null;
  const view = explainViewState({ doc, headSha });
  const btn = explainButtonState({ features, repoDir, running, hasDoc: Boolean(doc) });
  const metaParts = doc ? [
    doc.model || null,
    doc.head_sha ? shortSha(doc.head_sha) : null,
    doc.generated_at ? relativeTime(doc.generated_at, nowMs) : null,
  ].filter(Boolean) : [];
  return scrollBody().id("prs-explain").px(SP.lg).pb(SP.lg).pt(SP.sm).gap(SP.sm)
    .child(h_flex().gap(SP.sm).flex_wrap().items_center()
      .child(button("explain-generate", btn.label, onGenerate, { disabled: loading || !btn.enabled, reason: btn.reason }))
      .when(running, (e) => e.child(h_flex().gap(SP.xs).items_center()
        .child(spinGlyph("mods/prs/refresh.svg")).child(caption("Generating…"))))
      .when(!running && Boolean(exp?.error), (e) => e.child(caption(exp.error, dangerColor())))
      .when(view.kind === "stale" && Boolean(view.staleNote), (e) => e.child(caption(view.staleNote, warnColor()))))
    .when(loading && !doc, (e) => e.child(placeholder("Loading explanation…")))
    .when(!loading && !doc && !running, (e) => e.child(placeholder("No explanation yet — click Generate to summarize before/after changes.")))
    .when(Boolean(doc), (e) => e
      .child(scrollInset(`explain-box-${id}`, TextView.markdown(`explain-md-${id}`, renderExplainMarkdown(doc)).selectable()))
      .when(metaParts.length > 0, (x) => x.child(caption(metaParts.join(" · ")))));
}

export function renderDetail(d, {
  onClose, onHub, onOpenUrl, onReview, reviewState, nowMs, openKey, bodyFor, onSelect, onBack, actionBar, outputPanel,
  tab, onTab, historyOpen, onToggleHistory, filesBody, batchBody, descriptionBody, explainBody, targetSession, copied, onCopy,
  headerTrailing = null, showTrail = false,
}) {
  const rows = historyRows(d.runs ?? [], nowMs);
  const filesOn = tab === "files";
  const batchOn = tab === "batch";
  const descOn = tab === "description";
  const explainOn = tab === "explain";
  const reading = !filesOn && !batchOn && !descOn && !explainOn && Boolean(openKey) && rows.length > 0;
  return pane("prs-detail")
    .child(renderDetailHeader(d, { onClose, onHub, onOpenUrl, onReview, reviewState, targetSession, copied, onCopy, headerTrailing, showTrail }))
    .child(actionBar)
    .when(Boolean(outputPanel), (e) => e.child(outputPanel))
    .when(!reading, (e) => e.child(pinned(h_flex().px(SP.lg).py(SP.md).gap(SP.sm)
      .child(button("detail-history", "History", () => onToggleHistory(), { selected: historyOpen && !filesOn && !batchOn && !descOn && !explainOn }))
      .child(button("detail-files", "Files", () => onTab(filesOn ? "review" : "files"), { selected: filesOn }))
      .child(button("detail-description", "Description", () => onTab(descOn ? "review" : "description"), { selected: descOn }))
      .child(button("detail-explain", "Explain", () => onTab(explainOn ? "review" : "explain"), { selected: explainOn }))
      .when(batchBody != null, (x) => x.child(
        button("detail-batch", "Batch", () => onTab(batchOn ? "review" : "batch"), { selected: batchOn }))))))
    .when(filesOn, (e) => e.child(filesBody))
    .when(batchOn, (e) => e.child(batchBody))
    .when(descOn, (e) => e.child(descriptionBody))
    .when(explainOn, (e) => e.child(explainBody))
    .when(!filesOn && !batchOn && !descOn && !explainOn, (e) => e.child(scrollBody().px(SP.lg).pb(SP.lg)
      .pt(SP.sm).gap(SP.sm)
      .when(!rows.length, (x) => x.child(placeholder(emptyHistoryText(d.myReviewState))))
      .when(reading, (x) => x
        .child(h_flex().child(button("review-back", "← Reviews", onBack)))
        .child(reviewInset(openKey, bodyFor(openKey))))
      .when(!reading && rows.length > 0, (x) => x.children(listRows(rows, historyOpen).map((r) => runCard(r, { onSelect }))))));
}
