// Plans pane: one folder per repository, each plan or spec a card — title, kind and status tags,
// task progress, branch, PR, when it changed, what is wrong with it — and Open session / Open plan /
// Open spec. Draws only.
import { div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { theme } from "herdr";
import { SP } from "./_lib/tokens.js";
import {
  pane, paneHeader, scrollBody, card, text, type, tag, hoverRow,
  button, statusText, placeholder, caption, crumbs,
} from "./_ui/ui.js";

function renderActions(row, props) {
  const busy = props.busyOf(row.key);
  const blocked = row.sessionBlock != null;
  return h_flex().gap(SP.xs).items_center()
    .child(button(`plans-session-${row.key}`, "Open session", () => props.onOpenSession(row), {
      disabled: busy || blocked, reason: busy ? null : row.sessionBlock,
    }))
    .when(row.planPath != null, (e) => e.child(button(`plans-plan-${row.key}`, "Open plan",
      () => props.onOpenFile(row, row.planPath), { disabled: busy })))
    .when(row.specPath != null, (e) => e.child(button(`plans-spec-${row.key}`, "Open spec",
      () => props.onOpenFile(row, row.specPath), { disabled: busy })));
}

function factsLine(row) {
  return [row.progress, row.branch, row.pr, row.date, row.updated].filter((s) => s).join(" · ");
}

function renderRow(row, props) {
  const t = props.t;
  const note = props.noteOf(row.key);
  return card(`plans-row-${row.key}`, { linked: false }).gap(SP.xs)
    .child(h_flex().gap(SP.sm).items_center().min_w(0)
      .child(type(div().min_w(0).flex_1().truncate(), "body").text_color(t.foreground).child(row.title))
      .child(tag(row.kind))
      .when(row.status != null, (e) => e.child(tag(row.status))))
    .when(row.specStatus != null, (e) => e.child(text("meta", `spec ${row.specStatus}`, t.muted)))
    .child(text("meta", factsLine(row), t.muted))
    .children(row.problems.map((p) => statusText("warn", p)))
    .child(renderActions(row, props))
    .when(note != null, (e) => e.child(note.kind === "fail"
      ? statusText("fail", note.message)
      : text("meta", note.message, t.muted)));
}

function renderFolder(group, props) {
  const t = props.t;
  const open = props.isOpen(group.key);
  const el = card(`plans-folder-${group.key}`, { linked: false }).gap(SP.xs)
    .child(hoverRow(`plans-folder-toggle-${group.key}`).min_w(0)
      .on_click(() => props.onToggleFolder(group.key))
      .child(h_flex().gap(SP.sm).items_center().min_w(0)
        .child(text("meta", open ? "▾" : "▸", t.muted))
        .child(type(div().min_w(0).flex_1().truncate(), "body").text_color(t.foreground).child(group.key))
        .child(text("meta", `${group.rows.length}`, t.muted))));
  if (open) el.children(group.rows.map((row) => renderRow(row, props)));
  return el;
}

function renderPage(props) {
  const page = props.page;
  if (page.status === "loading") return scrollBody().p(SP.md).gap(SP.md).child(placeholder("Loading…"));
  if (page.status === "error") return scrollBody().p(SP.md).gap(SP.md).child(statusText("fail", page.error));
  const body = scrollBody().p(SP.md).gap(SP.md);
  body.children(page.errors.map((e) => statusText("fail", e)));
  if (!page.groups.length) body.child(placeholder(props.showFinished ? "No plans or specs" : "No plans or specs in progress"));
  body.children(page.groups.map((group) => renderFolder(group, props)));
  return body.child(h_flex().gap(SP.sm).items_center()
    .child(button("plans-finished", props.showFinished ? "Hide finished" : "Show finished", () => props.onToggleFinished()))
    .when(!props.showFinished && page.finished > 0, (e) => e.child(caption(`${page.finished} finished hidden`))));
}

export function renderPlans(props) {
  const opts = { ...props, t: theme() };
  const trail = crumbs([
    { id: "crumb-hub", label: "Workbench", onClick: props.onHub },
    { id: "crumb-plans", label: "Plans" },
  ]);
  return pane("plans")
    .child(paneHeader("Plans", { spinning: props.spinning, onRefresh: () => props.onRefresh(), id: "plans-refresh", trail }))
    .child(renderPage(opts));
}
