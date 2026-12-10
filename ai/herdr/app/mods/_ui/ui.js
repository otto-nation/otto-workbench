// Shared pieces for the mods, each one a DESIGN.md component: buttons (outline, solid,
// icon), checkbox, checkRow, popover surface, tag, status glyph, section label, segmented control,
// card, list row, keyValue, meter, machine card, pane header. Sizes come from _lib/tokens.js; colours come from the active theme, never from here.
import { div, svg } from "gpui-kit";
import { h_flex, v_flex, TextView, Checkbox, Input, Scrollbar } from "gpui-base";
import { theme, settings } from "herdr";
import { SP, TYPE, RADIUS, CONTROL, LAYOUT, ROW_H, METER } from "../_lib/tokens.js";
import { STATUS, DIFF, statusOf } from "../_lib/status.js";
import { COPIED_TEXT } from "../_lib/pr_link.js";

export function mono() {
  return settings().font_family ?? "Menlo";
}

// Applies a DESIGN.md typography role (TYPE key) to an element. The line height goes in as a px
// string: a bare number is read as a multiple of the font size.
export function type(el, role) {
  const r = TYPE[role] ?? TYPE.body;
  let out = el.text_size(r.size).line_height(`${r.lh}px`);
  out = out.font_weight(r.weight);
  return r.mono ? out.font_family(mono()) : out;
}

// A line of text in a role and colour; ink unless a colour is given.
export function text(role, content, color) {
  return type(div(), role).text_color(color ?? theme().foreground).child(content);
}

// The brand's input: outline border, rounded-md, body type, control height. `Input.new` alone
// draws in the framework's default size, which does not match the labels around it, so every
// field goes through here. `width` is for a field in a flex_none row, which has none of its own.
export function textInput(state, { width = null } = {}) {
  const t = theme();
  const el = type(Input.new(state), "body").h(CONTROL.h).px(SP.sm).rounded(RADIUS.control)
    .border_1().border_color(t.input).bg(t.background);
  return width == null ? el : el.w(width);
}

// Controls stop the press so only the bare header drags the window.
function control(id, { disabled, onClick }) {
  const el = h_flex().id(id).flex_none().h(CONTROL.h).items_center().justify_center().rounded(RADIUS.control);
  if (disabled) return el;
  return el.cursor_pointer()
    .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
    .on_click(() => onClick());
}

// button-outline: hairline border on canvas, ink label; hover fills, the border stays.
// Disabled: muted label, no hover.
export function button(id, label, onClick, { disabled = false, reason = null, selected = false } = {}) {
  const t = theme();
  return type(control(id, { disabled, onClick }), "label").px(CONTROL.px)
    .border_1().border_color(t.border)
    .text_color(disabled ? t.muted : t.foreground)
    .when(selected, (e) => e.bg(t.hover))
    .when(!disabled && !selected, (e) => e.hover((s) => s.bg(t.hover)))
    .when(disabled && Boolean(reason), (e) => e.tooltip(reason))
    .child(label);
}

// button-solid, the one primary action: ink fill, canvas label. Disabled keeps the fill at half
// opacity, since a muted label on ink does not read.
export function solidButton(id, label, onClick, { disabled = false, reason = null } = {}) {
  const t = theme();
  return type(control(id, { disabled, onClick }), "label").px(CONTROL.px)
    .bg(t.solid).text_color(t.solid_foreground)
    .when(disabled, (e) => e.opacity(0.5))
    .when(disabled && Boolean(reason), (e) => e.tooltip(reason))
    .child(label);
}

// button-danger: destructive confirm only. Danger fill, canvas label. No hover, no pressed.
export function dangerButton(id, label, onClick) {
  const t = theme();
  return type(control(id, { onClick }), "label").px(CONTROL.px)
    .bg(dangerColor()).text_color(t.background)
    .child(label);
}

// A turning icon: the one place a spin is drawn (the refresh button and the Focus expansion).
// ceiling: spins unconditionally at 900 ms, following the refresh icon; gpui-kit has no
// reduce-motion hook. Upgrade trigger: once gpui-kit exposes one, skip the spin when it is set.
export function spinGlyph(icon) {
  return svg(icon).size(LAYOUT.iconSize).spin(900);
}

// A square icon-only button holding an svg (tinted with the text colour). `label` is its tooltip and
// accessible name; `spinning` turns the icon while work runs. `selected` is icon-button-selected:
// solid fill, solid_foreground glyph, no hover fill.
export function iconButton(id, icon, label, onClick, { disabled = false, spinning = false, selected = false } = {}) {
  const t = theme();
  return control(id, { disabled, onClick }).w(CONTROL.h)
    .border_1().border_color(t.input)
    .when(selected, (e) => e.bg(t.solid).text_color(t.solid_foreground))
    .when(!selected, (e) => e.text_color(disabled ? t.muted : t.foreground))
    .tooltip(label).accessibility_label(label)
    .when(!disabled && !selected, (e) => e.hover((s) => s.bg(t.hover)))
    .child(spinning ? spinGlyph(icon) : svg(icon).size(LAYOUT.iconSize));
}

// tag: a label that needs a container (PR labels, a machine name). Hairline, no fill, muted.
export function tag(content) {
  const t = theme();
  return type(div(), "label").flex_none().px(SP.xs).rounded(RADIUS.tag).border_1().border_color(t.border)
    .text_color(t.muted).child(content);
}

// A value that copies on click: the shown element reads "Copied" for a moment after (the caller owns
// when, via `copied`, so a redraw cannot lose it). `field` is _lib/pr_link.js copyFields' entry.
export function copyable(id, field, shown, { copied = false, onCopy }) {
  if (copied) return statusText("pass", COPIED_TEXT);
  return h_flex().id(id).flex_none().cursor_pointer().rounded(RADIUS.control)
    .tooltip(`Copy ${field.label.toLowerCase()}`)
    .hover((e) => e.bg(theme().hover))
    .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
    .on_click(() => onCopy(field))
    .child(shown);
}

// Status is coloured text plus a glyph, never a pill. Without `label` the glyph stands alone and
// `aria` names it.
export function statusText(kind, label, { role = "meta", aria, gap = SP.xxs } = {}) {
  const s = statusOf(kind);
  const color = theme()[s.field];
  const row = type(h_flex(), role).flex_none().gap(gap).items_center().text_color(color)
    .child(div().child(s.glyph));
  if (label) return row.child(div().child(label));
  return row.accessibility_label(aria ?? kind);
}

// The count slot of a lane or section heading: the count, or while the lane's data is still loading
// or failed, DESIGN.md's static status glyph (… running, × fail) named by the message.
function countSlot(count, { status = 'ready', message = null } = {}) {
  if (status === 'loading') return statusText('running', null, { aria: message ?? 'Loading' });
  if (status === 'error') return statusText('fail', null, { aria: message ?? 'Failed' });
  return count == null ? null : text('meta', String(count), theme().muted);
}

// section-label: sentence case, muted; a count beside it is meta.
export function sectionLabel(label, count = null, state = {}) {
  const t = theme();
  const slot = countSlot(count, state);
  return h_flex().flex_none().gap(SP.sm).items_center()
    .child(text("section", label, t.muted))
    .when(slot != null, (e) => e.child(slot));
}

// A page's section heading: the title role in ink, where sectionLabel is a muted 11px label.
// Trialled on the Batch page, where sections are the page's structure rather than labels.
export function sectionHeading(label, count = null) {
  const t = theme();
  return h_flex().flex_none().gap(SP.sm).items_center().pb(SP.xs).border_b_1().border_color(t.border)
    .child(text("title", label))
    .when(count != null, (e) => e.child(text("meta", String(count), t.muted)));
}

// A bordered box for short static content (a landed-run summary). Long text that must
// scroll goes through scrollInset, which keeps the border off the scroller.
export function inset() {
  const t = theme();
  return div().p(SP.md).rounded(RADIUS.control).border_1().border_color(t.border);
}

// A scroller that is as tall as its content up to maxH, then scrolls, with a bar. The one owner
// of that shape: overflow_y_scrollbar() wraps its element in a root sized 100% of its parent, which
// is never definite under an auto-height parent, so the box clipped at maxH and nothing scrolled.
// A plain overflow_y_scroll honours max_h itself; the bar is paired with it by id.
export function scrollBox(id, child, { maxH = LAYOUT.bodyMaxH } = {}) {
  return div().relative()
    .child(div().id(id).max_h(maxH).overflow_y_scroll().child(child))
    .child(Scrollbar.vertical(id).absolute().inset_0());
}

// Bordered outer that never scrolls, inner scroller with a definite max height.
// A self-scrolling TextView lays out at zero in an auto-height parent; this is the scroller.
export function scrollInset(id, child, { maxH = LAYOUT.bodyMaxH } = {}) {
  const t = theme();
  return div().flex_none().p(SP.md).rounded(RADIUS.control).border_1().border_color(t.border)
    .child(scrollBox(id, child, { maxH }));
}

// list-row: hover fills; selected adds the selected fill, a 2px primary rule on the left and ink
// text, so fill is never the only cue. Callers add on_click and content. Stops mouse_down like
// the other controls so the press is not a window drag or a popover outside-dismiss.
export function hoverRow(id, { selected = false } = {}) {
  const t = theme();
  return div().id(id).rounded(RADIUS.control).cursor_pointer()
    .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
    .when(selected, (e) => e.bg(t.selected).border_l_2().border_color(t.accent).text_color(t.foreground))
    .when(!selected, (e) => e.hover((s) => s.bg(t.hover)));
}

// card: hairline on canvas, card radius and padding. linked (default) is card-linked: hover
// fills, the border stays, the card is a click target. A section card passes linked: false.
// Selected matches hoverRow: selected fill, a 2px primary rule on the left, ink text.
export function card(id, { linked = true, selected = false } = {}) {
  const t = theme();
  const el = v_flex().id(id).min_w(0).overflow_hidden().p(SP.md).rounded(RADIUS.card)
    .border_1().border_color(t.border);
  if (!linked) return el;
  return el.cursor_pointer()
    .when(selected, (e) => e.bg(t.selected).border_l_2().border_color(t.accent).text_color(t.foreground))
    .when(!selected, (e) => e.hover((s) => s.bg(t.hover)));
}

// The empty and loading state: muted body text ("Loading…", "No pull requests").
export function placeholder(content) {
  return text("body", content, theme().muted);
}

// DESIGN.md's error state: a one-line reason in the danger colour. Callers that can reload add
// an outline "Retry" button beside it.
export const dangerColor = () => theme()[STATUS.fail.field];

// The warn colour for text that carries no status glyph of its own (a wait reason, a stale note).
export const warnColor = () => theme()[STATUS.warn.field];

export function errorLine(content) {
  return text("body", content, dangerColor());
}

// Meta-sized supporting text; muted unless a colour is given.
export function caption(content, color) {
  return text("meta", content, color ?? theme().muted);
}

// Capacity reading from meterModel: discrete segments, a continuous bar, or text only.
// Track width is METER.w px via .w(), the same Length channel as .h().
export function meter(model, { muted = false, label = "" } = {}) {
  const t = theme();
  const ink = muted ? t.muted : t.foreground;
  const fill = muted ? t.muted : t.working;
  const hair = t.border;
  const row = h_flex().flex_none().gap(SP.sm).items_center()
    .when(Boolean(label), (e) => e.child(text("section", label, t.muted)));
  const track = meterTrack(model, fill, hair);
  if (track != null) row.child(track);
  return row.child(text("meta", model?.text ?? "", ink));
}

function meterTrack(model, fill, hair) {
  if (model == null || model.kind === "none") return null;
  const total = Math.max(0, Number(model.total) || 0);
  const filled = Math.max(0, Number(model.filled) || 0);
  if (model.kind === "segments") {
    if (total <= 0) return null;
    return h_flex().flex_none().w(METER.w).h(METER.h).gap(METER.gap).items_center()
      .children(Array.from({ length: total }, (_, i) =>
        div().flex_1().h(METER.h).rounded(RADIUS.tag).bg(i < filled ? fill : hair)));
  }
  if (model.kind === "bar") {
    const ratio = total <= 0 ? 0 : Math.min(1, filled / total);
    return div().flex_none().w(METER.w).h(METER.h).rounded(RADIUS.tag).bg(hair).overflow_hidden()
      .child(div().w(Math.round(METER.w * ratio)).h(METER.h).bg(fill));
  }
  return null;
}

// Stacked meter rows: a fixed-width label cell, the meter, then an optional warn/fail glyph.
export function meterRows(meters, { muted = false } = {}) {
  return v_flex().gap(SP.xs).children((meters ?? []).map((mt) => {
    const row = h_flex().flex_none().gap(SP.xs).items_center()
      .child(div().flex_none().w(LAYOUT.meterLabelW).child(text("section", mt.label, theme().muted)))
      .child(meter(mt.model, { muted }));
    if (mt.glyph === "warn" || mt.glyph === "fail") {
      row.child(statusText(mt.glyph, null, { aria: `${mt.label} ${mt.glyph}` }));
    }
    return row;
  }));
}

function machineTitleRow(m, role) {
  const row = h_flex().gap(SP.sm).items_center()
    .child(role === "title" ? text("title", m.title) : sectionLabel(m.title));
  if (m.status) row.child(statusText(m.status.kind, m.status.word));
  if (m.staleness) {
    row.child(m.staleness.warn ? statusText("warn", m.staleness.words) : caption(m.staleness.words));
  }
  return row;
}

function machineBody(m) {
  const children = [];
  if (m.meters?.length) children.push(meterRows(m.meters, { muted: m.muted }));
  if (typeof m.counts === "string" && m.counts !== "") {
    children.push(caption(m.counts, m.muted ? theme().muted : undefined));
  }
  if (m.hostNote != null) children.push(statusText("warn", m.hostNote));
  return children;
}

export function machineCard(id, m, onClick) {
  const el = card(id).gap(SP.xs).on_click(onClick).child(machineTitleRow(m, "section"));
  for (const child of machineBody(m)) el.child(child);
  return el;
}

export function machineHeader(m) {
  const el = v_flex().gap(SP.xxs).child(machineTitleRow(m, "title"));
  for (const child of machineBody(m)) el.child(child);
  return el;
}

export function paneHeader(title, { spinning = false, onRefresh, id = "refresh", icon = "mods/queue/refresh.svg", trail = null } = {}) {
  return paneBar().child(h_flex().items_center().gap(SP.sm)
    .child(div().flex_1().min_w(0).child(trail ?? text("title", title)))
    .child(iconButton(id, icon, spinning ? "Refreshing…" : "Refresh", () => onRefresh(), { spinning })));
}

// The centred, padded pane for an empty or error state.
export function emptyPane() {
  return type(v_flex().id("prs").size_full().items_center().justify_center().gap(SP.sm).p(SP.xl)
    .bg(theme().background), "body");
}

// A header that stays put while the content under it scrolls: a hairline below, always on, never a
// shadow (DESIGN.md). Every pinned header goes through here so the rule cannot be forgotten.
export function pinned(el) {
  return el.flex_none().border_b_1().border_color(theme().border);
}

// Navigation to the parent view: outline "← <parent>", first in the header beside the title.
export function backButton(id, onBack, label = "Back") {
  return button(id, `← ${label}`, onBack);
}

// DESIGN.md crumbs: leading ‹ (same hop as back, square control-height) then muted ancestors
// › current title. A segment with onClick is an ancestor; the last without one is here.
export function crumbs(items) {
  const t = theme();
  const list = items ?? [];
  const hop = (item) => Boolean(item.onClick);
  const parent = [...list].reverse().find(hop);
  const here = list.reduce((last, item, i) => (hop(item) ? last : i), -1);
  const link = (id, label, onClick, { square = false } = {}) => {
    let el = type(h_flex().id(id).flex_none().h(CONTROL.h).items_center().justify_center().rounded(RADIUS.control), "label")
      .text_color(t.muted).cursor_pointer()
      .hover((s) => s.bg(t.hover))
      .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
      .on_click(onClick);
    el = square ? el.w(CONTROL.h) : el.px(SP.xs);
    return el.child(label);
  };
  const kids = [];
  if (parent) {
    kids.push(link("crumb-back", "‹", parent.onClick, { square: true }).tooltip("Back").accessibility_label("Back"));
  }
  list.forEach((item, i) => {
    if (i > 0) kids.push(text("meta", "›", t.muted).flex_none());
    if (hop(item)) {
      kids.push(link(item.id, item.label, item.onClick));
      return;
    }
    if (i === here) {
      kids.push(type(div().id(item.id).min_w(0).truncate(), "title").text_color(t.foreground).child(item.label));
      return;
    }
    kids.push(type(div().id(item.id).flex_none(), "label").text_color(t.muted).child(item.label));
  });
  return h_flex().gap(SP.xs).items_center().min_w(0).children(kids);
}

// The top strip of a pane: hairline below, content stacked.
export function paneBar() {
  return pinned(v_flex().gap(SP.sm).px(SP.lg).py(SP.md));
}

// Pinned footer of a pane whose primary would scroll away: canvas, hairline top.
export function actionBar() {
  const t = theme();
  return v_flex().flex_none().gap(SP.sm).px(SP.lg).py(SP.md).bg(t.background).border_t_1().border_color(t.border);
}

// Selectable code: a fenced block in a TextView, so it can be highlighted and copied.
// The fence is longer than any backtick run in the lines so the text cannot close it early.
// Scrolling belongs on scrollInset: a self-scrolling TextView lays out at zero in an auto-height parent.
export function selectableCode(id, lines) {
  const body = lines.join("\n");
  const longest = Math.max(0, ...(body.match(/`+/g) ?? []).map((r) => r.length));
  const fence = "`".repeat(Math.max(3, longest + 1));
  return TextView.markdown(id, `${fence}\n${body}\n${fence}`).selectable();
}

// The scrolling body of a pane or column.
export function scrollBody() {
  return v_flex().flex_1().min_h(0).overflow_y_scrollbar();
}

// One choice in a segmented control: muted label, or ink fill with canvas label when selected.
export function segment(id, label, active, onClick) {
  const t = theme();
  return type(div().id(id).px(CONTROL.px).h(CONTROL.hDense).flex().items_center().rounded(RADIUS.control), "label")
    .cursor_pointer()
    .when(active, (e) => e.bg(t.solid).text_color(t.solid_foreground))
    .when(!active, (e) => e.text_color(t.muted).hover((s) => s.bg(t.hover)))
    .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
    .on_click(onClick).child(label);
}

// segmented: the hairline track holding the segments, control height overall.
export function segmented(items) {
  const t = theme();
  return h_flex().flex_none().h(CONTROL.h).items_center().px(SP.xxs).gap(SP.xxs)
    .rounded(RADIUS.control).border_1().border_color(t.border)
    .children(items);
}

// Checkbox indicator: outline edge, tag radius, SP.lg. Checked is ring fill and a canvas tick,
// never the accent colour.
export function checkbox(on) {
  const t = theme();
  return type(div().flex_none().size(SP.lg).flex().items_center().justify_center()
    .rounded(RADIUS.tag).border_1().border_color(t.input).bg(t.background), "meta")
    .when(on, (e) => e.bg(t.ring).border_color(t.ring).text_color(t.background).child("✓"));
}

// A filter/option row: checkbox indicator and truncated label on one line, optional hint or
// meta count, optional trailing control (Hide/Unhide). Hover fills; the border does not change.
// gpui-base Checkbox is an unstyled block, so the indicator and label live in an h_flex child
// rather than as stacked Checkbox children.
export function checkRow(id, { on, label, hint, count, muted, onToggle, trailing } = {}) {
  const t = theme();
  const ink = muted ? t.muted : t.foreground;
  return h_flex().min_h(ROW_H.list).px(SP.xs).gap(SP.sm).flex_wrap().items_center().rounded(RADIUS.control)
    .hover((s) => s.bg(t.hover))
    .child(
      Checkbox.new(id)
        .checked(Boolean(on))
        .on_change(() => onToggle?.())
        .flex_1().min_w(0)
        .child(
          h_flex().items_center().gap(SP.sm).flex_1().min_w(0)
            .child(checkbox(Boolean(on)))
            .child(text("label", label, ink).flex_1().min_w(0).truncate())
            .when(Boolean(hint), (e) => e.child(caption(hint)))
            .when(count != null, (e) => e.child(caption(String(count)))),
        ),
    )
    .when(trailing != null, (e) => e.child(trailing));
}

// Anchored menu surface: popover fill, input edge, card radius and padding.
export function popoverSurface() {
  const t = theme();
  return v_flex().p(SP.md).gap(SP.xxs).rounded(RADIUS.card)
    .border_1().border_color(t.input).bg(t.popover).text_color(t.foreground)
    .min_w(LAYOUT.colMin);
}

// menu-button: outline trigger that opens a popover. No id and no mouse-down
// stop_propagation — Popover needs the click. Active shows •; ▾ is muted.
export function menuButton(label, { active = false } = {}) {
  const t = theme();
  return h_flex().flex_none().h(CONTROL.h).px(CONTROL.px).gap(SP.xs).items_center()
    .rounded(RADIUS.control).border_1().border_color(t.border)
    .hover((s) => s.bg(t.hover))
    .child(text("label", label))
    .when(active, (e) => e.child(text("label", "•", t.foreground)))
    .child(text("label", "▾", t.muted));
}

// A board lane's heading: title in ink with its count in meta beside it, and an optional
// control at the far end.
export function laneTitle(label, count = null, action = null, state = {}) {
  const slot = countSlot(count, state);
  return h_flex().flex_none().px(SP.md).py(SP.md).gap(SP.sm).items_center()
    .child(text("title", label).min_w(0).truncate())
    .when(slot != null, (e) => e.child(slot))
    .when(Boolean(action), (e) => e.child(div().flex_1()).child(action));
}

export function pane(id) {
  return v_flex().id(id).size_full().min_h(0).bg(theme().background).text_color(theme().foreground);
}

export function addStat(n) {
  return div().text_color(theme()[DIFF.add]).child(`+${n}`);
}

export function delStat(n) {
  return div().text_color(theme()[DIFF.del]).child(`-${n}`);
}

// One presentation badge (_lib/pr_status.js): status text, a tag, or muted meta text.
export function badge(b) {
  if (b.kind === "status") return statusText(b.status, b.text);
  if (b.kind === "tag") return tag(b.text);
  return text("meta", b.text, theme().muted);
}
// Compact two-column facts. DESIGN.md has no key-value entry; keys use table-header
// (section, muted) and values use meta, with the code role for paths. A value truncates to one
// line unless its row sets `wrap` (a list that is the point of the row, such as enabled models).
export function keyValue(rows) {
  const t = theme();
  return v_flex().gap(SP.xxs).children((rows ?? []).map((row) => {
    const value = text(row.mono ? "code" : "meta", row.value).min_w(0).flex_1();
    return h_flex().gap(SP.sm).items_center().min_w(0)
      .child(text("section", row.key, t.muted).flex_none())
      .child(row.wrap ? value : value.truncate());
  }));
}

// A wrapping row of badges: a card's badge row, the detail's status row.
export function badgeRow(list) {
  return h_flex().gap_x(SP.xs).gap_y(SP.xs).flex_wrap().items_center().children(list.map(badge));
}
// A presentation's stats (+N, -N, N files) in meta, coloured by DIFF.
export function statsRow(stats) {
  const t = theme();
  return h_flex().gap(SP.sm).items_center()
    .child(text("meta", stats.additions, t[DIFF.add]))
    .child(text("meta", stats.deletions, t[DIFF.del]))
    .child(text("meta", stats.files, t[DIFF.mod]));
}
