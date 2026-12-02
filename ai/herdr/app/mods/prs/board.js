import { div } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { theme } from "herdr";
import { prPresentation } from "./_lib/pr_status.js";
import { cardId } from "./_lib/scope.js";
import { SP, RADIUS, LAYOUT, FILL } from "./_lib/tokens.js";
import {
  button, checkbox, badgeRow, statsRow, card, placeholder, scrollBody,
  laneTitle, tag, text, type, errorLine,
} from "./_ui/ui.js";
import { skeletonLanes } from "./load_status.js";

const { colMin: COL_MIN, colMax: COL_MAX } = LAYOUT;

function column(col, opts) {
  const t = theme();
  const empty = !col.items.length;
  const waiting = col.status !== "ready" && col.status != null;
  return v_flex().id(`col-${col.key}`).h_full().min_h(0).rounded(RADIUS.card).bg(`${t.raised}${FILL.lane}`)
    .flex_1().min_w(COL_MIN).max_w(COL_MAX)
    .child(laneTitle(col.label, col.items.length, laneSelect(col, opts.select), { status: col.status, message: col.message }))
    .child(scrollBody().p(SP.sm).gap(SP.sm)
      // The lane's own state first: an empty lane still loading never reads as "None".
      .when(col.status === "error", (e) => e.child(errorLine(col.message).px(SP.md)))
      .when(empty && col.status === "loading", (e) => e.child(placeholder(col.message).px(SP.md)))
      .when(empty && !waiting, (e) => e.child(placeholder("None").px(SP.md)))
      .children(col.items.map((pr) => renderCard(pr, opts))));
}

// While PRs are being selected for a batch, a lane offers to select (or clear) all of its PRs that
// can be batched. `select` is board_view.js's selection: { can(pr), on(pr), toggle(pr), toggleAll(prs) }.
export function laneSelect(lane, select) {
  if (!select) return null;
  const prs = lane.items.filter((p) => select.can(p));
  if (!prs.length) return null;
  const all = prs.every((p) => select.on(p));
  return button(`select-${lane.key}`, all ? "Clear" : "Select all", () => select.toggleAll(prs));
}

// `columns` and `spec` are _lib/board_model.js boardModel's shown lanes and lane order.
export function renderBoard({ columns, spec, loading, onOpen, select, workflowOf, emptyLabel, selectedId }) {
  const t = theme();
  const board = type(h_flex().id("prs-board").flex_1().h_full().min_h(0).min_w(0).gap(SP.sm).px(SP.lg).py(SP.sm)
    .bg(t.background).text_color(t.foreground).overflow_x_scrollbar(), "body");
  if (loading) return board.children(skeletonLanes(spec));
  if (!columns.length) {
    return board.child(placeholder(emptyLabel ?? "No pull requests").p(SP.lg));
  }
  return board.children(columns.map((c) => column(c, { onOpen, workflowOf, select, selectedId })));
}

export function renderCard(pr, { onOpen, workflowOf, select, selectedId }) {
  const t = theme();
  const p = prPresentation(pr, { item: workflowOf?.(pr) ?? null });
  const pick = select?.can(pr);
  return card(cardId(pr), { selected: cardId(pr) === selectedId }).gap(SP.sm).on_click(() => (pick ? select.toggle(pr) : (select ? null : onOpen(pr))))
    .child(h_flex().gap(SP.sm).items_start()
      .when(pick, (e) => e.child(checkbox(select.on(pr))))
      .child(type(div().flex_1().min_w(0).max_h(LAYOUT.cardTitleMaxH).overflow_hidden(), "title").child(p.title))
      .children(p.tags.map(tag)))
    .child(h_flex().gap(SP.sm).items_center()
      .child(text("meta", p.ref, t.muted).flex_none())
      .child(text("meta", p.author, t.muted).min_w(0).truncate())
      .child(type(div().flex_1().min_w(0).truncate(), "code").text_color(t.muted).child(p.branch)))
    .child(statsRow(p.stats))
    .when(p.badges.length > 0, (e) => e.child(badgeRow(p.badges)));
}

