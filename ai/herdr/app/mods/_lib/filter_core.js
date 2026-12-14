/**
 * Shared filter primitives for Herdr mods (PRs, Plans, Sessions) and the web board.
 *
 * Pure functions, no `herdr` imports: case-folded text search, include/exclude list normalization
 * and toggling, popover facet option/tag builders, and the canonical FilterBar model consumed by
 * `_ui/filter_bar.js` (and `web/public/filter_bar.js`).
 */

export const SEARCH_MIN = 8;

export function fold(s) {
  return String(s ?? '').toLowerCase();
}

export function normalizeList(raw) {
  if (!Array.isArray(raw)) return [];
  const out = [];
  const seen = new Set();
  for (const item of raw) {
    const v = fold(item);
    if (seen.has(v)) continue;
    seen.add(v);
    out.push(v);
  }
  return out;
}

export function minus(include, exclude) {
  const drop = new Set(exclude);
  return include.filter((v) => !drop.has(v));
}

export function toggleList(list, value) {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}

/** Case-folded multi-term substring match: every whitespace-separated term must match some field. */
export function matchesText(fields, query) {
  const q = fold(query).trim();
  if (!q) return true;
  const terms = q.split(/\s+/).filter(Boolean);
  const folded = (fields ?? []).map(fold);
  return terms.every((term) => folded.some((f) => f.includes(term)));
}

/**
 * Apply an include/exclude value filter action (`<prefix>:<val>` or `not-<prefix>:<val>`) against
 * `filters`, returning a new object or `filters` unchanged when `action` does not match any prefix.
 */
export function applyFacetAction(filters, action, { includeOf, excludeOf, otherOf }) {
  const name = String(action ?? '');
  const colon = name.indexOf(':');
  if (colon < 0) return null;
  const kind = name.slice(0, colon);
  const listKey = includeOf[kind] ?? excludeOf[kind];
  if (!listKey) return null;
  const value = fold(name.slice(colon + 1));
  if (!value) return filters;
  const next = { ...filters };
  next[listKey] = toggleList(next[listKey] ?? [], value);
  const other = otherOf[kind];
  if (other) next[other] = (next[other] ?? []).filter((v) => v !== value);
  return next;
}

/** Filter a list of items by include/exclude sets on a folded value extracted by `valueOf`. */
export function filterByFacet(items, includes, excludes, valueOf) {
  let out = items ?? [];
  const inc = includes ?? [];
  const exc = excludes ?? [];
  if (inc.length > 0) {
    const want = new Set(inc);
    out = out.filter((item) => want.has(fold(valueOf(item))));
  }
  if (exc.length > 0) {
    const drop = new Set(exc);
    out = out.filter((item) => !drop.has(fold(valueOf(item))));
  }
  return out;
}

export function compareOption(a, b, counted) {
  const pin = Number(Boolean(b.state)) - Number(Boolean(a.state));
  if (pin) return pin;
  if (!counted) return 0;
  const byCount = (b.count ?? 0) - (a.count ?? 0);
  if (byCount) return byCount;
  return fold(a.label).localeCompare(fold(b.label)) || a.value.localeCompare(b.value);
}

/** Build popover rows for one include/exclude value facet. */
export function facetOptions(prefix, offered, includes, excludes, labelOf = (v) => String(v), counts = null) {
  const includeSet = new Set(includes ?? []);
  const excludeSet = new Set(excludes ?? []);
  const rows = [];
  const seen = new Set();
  const counted = counts != null;
  for (const raw of offered ?? []) {
    const value = fold(raw);
    if (!value || seen.has(value)) continue;
    seen.add(value);
    const state = excludeSet.has(value) ? 'exclude' : includeSet.has(value) ? 'include' : null;
    const row = {
      value,
      label: labelOf(raw),
      state,
      include: `${prefix}:${value}`,
      exclude: `not-${prefix}:${value}`,
    };
    if (counted) row.count = counts[value] ?? 0;
    rows.push(row);
  }
  for (const value of excludes ?? []) {
    if (seen.has(value)) continue;
    seen.add(value);
    const row = {
      value,
      label: labelOf(value),
      state: 'exclude',
      include: `${prefix}:${value}`,
      exclude: `not-${prefix}:${value}`,
    };
    if (counted) row.count = counts[value] ?? 0;
    rows.push(row);
  }
  rows.sort((a, b) => compareOption(a, b, counted));
  return rows;
}

/** Build active-filter chip tags from one facet's `facetOptions` rows. */
export function valueTags(options, excludePrefix = 'not ') {
  const tags = [];
  for (const o of options ?? []) {
    if (o.state === 'include') tags.push({ text: o.label, action: o.include, excluded: false });
  }
  for (const o of options ?? []) {
    if (o.state === 'exclude') {
      tags.push({ text: `${excludePrefix}${o.label}`, action: o.exclude, excluded: true });
    }
  }
  return tags;
}

/** Build the standard `Show` checkbox-flag popover facet. */
export function showFacet(rows, bots = null) {
  return {
    key: 'show',
    label: 'Show',
    active: (rows ?? []).some((r) => r.on) || Boolean(bots?.on),
    rows: rows ?? [],
    bots,
  };
}

/** Build a standard value-picker popover facet (`Repo`, `Status`, `Label`, `Author`, `Harness`). */
export function valueFacet({ key, label, options, groups = null, searchMin = SEARCH_MIN }) {
  const list = options ?? [];
  const facet = {
    key,
    label,
    active: list.some((o) => o.state),
    search: list.length > searchMin,
    options: list,
  };
  if (groups != null) facet.groups = groups;
  return facet;
}

/** Build the canonical FilterBar model shared by every mod's top filter bar. */
export function filterBarModel({
  facets = [],
  tags = [],
  query = '',
  clearAction = null,
  activeFlagCount = 0,
  emptyLabel = 'Nothing to show',
  matchNoun = 'items',
  clearFlags = false,
}) {
  const q = String(query ?? '');
  const queryActive = fold(q).trim() !== '';
  const clear = tags.length > 0 || queryActive || (clearFlags && activeFlagCount > 0) ? clearAction : null;
  const count = tags.length + activeFlagCount + (queryActive ? 1 : 0);
  const resolvedEmpty = queryActive ? `No ${matchNoun} match "${q.trim()}"` : emptyLabel;
  return { facets, tags, clear, count, query: q, queryActive, emptyLabel: resolvedEmpty };
}

export function hasChipsRow(model) {
  return (model?.tags?.length ?? 0) > 0 || Boolean(model?.queryActive) || Boolean(model?.clear);
}

function isFilterMap(stored) {
  return stored != null && typeof stored === 'object' && !Array.isArray(stored)
    && Object.values(stored).every((v) => v != null && typeof v === 'object' && !Array.isArray(v));
}

export function machineFiltersOf(stored, key, defaults) {
  const base = defaults ?? {};
  if (!isFilterMap(stored)) return { ...base };
  return { ...base, ...(stored[key] ?? {}) };
}

export function withMachineFilters(stored, key, next) {
  const map = isFilterMap(stored) ? stored : {};
  return { ...map, [key]: next };
}

/** Filter popover option rows by a live search query, keeping any selected row visible. */
export function searchOptions(rows, query) {
  const q = fold(query).trim();
  if (!q) return rows ?? [];
  return (rows ?? []).filter((r) => (
    r.state || fold(r.label).includes(q) || fold(r.value).includes(q)
  ));
}
