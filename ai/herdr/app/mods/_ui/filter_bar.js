// Shared top filter bar for every Herdr mod: search input, Show / value-facet popovers,
// active filter chips, Clear, and an optional trailing control slot. State transitions live in
// `_lib/filter_core.js` and each mod's `_lib/*` model; this module only draws the canonical
// filter bar model (`{ facets, tags, clear, queryActive }`).
import { div } from "gpui-kit";
import { h_flex, v_flex, Popover, InputState } from "gpui-base";
import { theme } from "herdr";
import { hasChipsRow, searchOptions } from "../_lib/filter_core.js";
import { SP, RADIUS, CONTROL } from "../_lib/tokens.js";
import {
  button, iconButton, textInput, checkRow, popoverSurface, menuButton, pinned,
  scrollBox, text, sectionLabel,
} from "./ui.js";

export class FilterBar {
  // Accepts either `(acx, { id, placeholder, query })` or legacy `(acx, queryString)`.
  constructor(acx, opts = {}) {
    const cfg = typeof opts === "string" ? { id: "prs", placeholder: "Search PRs", query: opts } : (opts ?? {});
    this.acx = acx;
    this.id = cfg.id ?? "filters";
    this.open = null;
    this.query = "";
    this._onAction = null;
    this.search = InputState.new({ placeholder: "Search" });
    this.search.on("change", () => {
      this.query = this.search.value();
      acx.notify();
    });
    this.mainSearch = InputState.new({
      placeholder: cfg.placeholder ?? "Search",
      value: cfg.query ?? "",
    });
    this.mainSearch.on("change", () => {
      this._onAction?.(`query:${this.mainSearch.value()}`);
      acx.notify();
    });
  }

  // Sync the input when filter state resets externally (e.g. switching machines).
  setQuery(value) {
    const next = String(value ?? "");
    if (this.mainSearch.value() !== next) this.mainSearch.set_value(next);
  }

  render(model, onAction, { trailing = null, hairline = false } = {}) {
    const t = theme();
    this._onAction = onAction;
    const tags = model.tags ?? [];
    const showChips = hasChipsRow(model);
    const clearId = this.id === "prs" ? "filters-clear" : `${this.id}-filters-clear`;
    const bar = v_flex().id(`${this.id}-filters`).flex_none().gap(SP.sm).px(SP.lg).py(SP.sm).bg(t.background)
      .child(h_flex().flex_none().flex_wrap().items_center().gap(SP.sm)
        .child(this.queryField(model, onAction))
        .children((model.facets ?? []).map((f) => this.facet(f, onAction)))
        .when(trailing != null, (e) => e.child(trailing)))
      .when(showChips, (el) => el.child(
        h_flex().flex_none().flex_wrap().items_center().gap(SP.sm)
          .when(tags.length > 0, (row) => row.child(this.tagsRow(tags, onAction)))
          .when(Boolean(model.clear), (row) => row.child(
            button(clearId, "Clear", () => {
              this.mainSearch.set_value("");
              onAction(model.clear);
            }),
          )),
      ));
    return hairline ? pinned(bar) : bar;
  }

  queryField(model, onAction) {
    const clearId = this.id === "prs" ? "filters-query-clear" : `${this.id}-query-clear`;
    return h_flex().id(`${this.id}-query`).flex_1().min_w(0).h(CONTROL.h).gap(SP.xs).items_center()
      .child(
        textInput(this.mainSearch).flex_1().min_w(0),
      )
      .when(Boolean(model.queryActive), (e) => e.child(
        iconButton(clearId, "mods/prs/close.svg", "Clear search", () => {
          this.mainSearch.set_value("");
          onAction("query:");
        }),
      ));
  }

  facet(f, onAction) {
    const trigger = menuButton(f.label, { active: f.active });
    const content = f.key === "show" ? this.showContent(f, onAction) : this.valueContent(f, onAction);
    return Popover.new(`${this.id}-facet-${f.key}`)
      .open(this.open === f.key)
      .on_open_change((open) => {
        if (open) {
          this.open = f.key;
          this.query = "";
          this.search.set_value("");
          if (f.search) this.search.focus();
        } else if (this.open === f.key) {
          this.open = null;
        }
        this.acx.notify();
      })
      .trigger(trigger)
      .content(content);
  }

  showContent(f, onAction) {
    const t = theme();
    const kids = (f.rows ?? []).map((row) => this.flagRow(f, row, onAction));
    if (f.bots) {
      kids.push(div().h(SP.hair).bg(t.border));
      kids.push(this.flagRow(f, {
        key: f.bots.action,
        label: f.bots.label,
        on: f.bots.on,
        action: f.bots.action,
        hint: f.bots.hint,
      }, onAction));
    }
    return popoverSurface().children(kids);
  }

  valueContent(f, onAction) {
    const t = theme();
    const groups = f.groups?.length
      ? f.groups
      : [{ label: null, options: f.options ?? [] }];
    const kids = [];
    for (const g of groups) {
      const opts = searchOptions(g.options, this.query);
      if (!opts.length) continue;
      if (g.label) {
        kids.push(div().h(SP.hair).bg(t.border));
        kids.push(sectionLabel(g.label));
      }
      for (const o of opts) kids.push(this.valueRow(f, o, onAction));
    }
    return popoverSurface()
      .when(Boolean(f.search), (e) => e.child(
        textInput(this.search),
      ))
      .child(scrollBox(`${this.id}-facet-${f.key}-list`, v_flex().children(kids)));
  }

  flagRow(f, row, onAction) {
    return checkRow(`${this.id}-fopt-${f.key}-${row.key}`, {
      on: Boolean(row.on),
      label: row.label,
      hint: row.hint,
      onToggle: () => onAction(row.action),
    });
  }

  valueRow(f, o, onAction) {
    const excluded = o.state === "exclude";
    return checkRow(`${this.id}-fopt-${f.key}-${o.value}`, {
      on: o.state === "include",
      label: o.label,
      count: o.count,
      muted: excluded,
      onToggle: () => onAction(o.include),
      trailing: button(
        `${this.id}-fhide-${f.key}-${o.value}`,
        excluded ? "Unhide" : "Hide",
        () => onAction(o.exclude),
      ),
    });
  }

  tagsRow(tags, onAction) {
    return h_flex().flex_none().flex_wrap().gap(SP.xs).items_center()
      .children(tags.map((tag) => this.filterTag(tag, onAction)));
  }

  filterTag(tag, onAction) {
    const t = theme();
    return h_flex().h(CONTROL.hDense).px(SP.sm).gap(SP.xs).items_center()
      .rounded(RADIUS.tag).border_1().border_color(t.border).cursor_pointer()
      .on_click(() => onAction(tag.action))
      .hover((s) => s.bg(t.hover))
      .child(text("label", tag.text, tag.excluded ? t.muted : t.foreground))
      .child(text("label", "×", t.muted));
  }
}
