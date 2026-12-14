/**
 * Include/exclude filter actions, matching, and the compact filter-bar model.
 *
 * Renderers (mod and web) only draw; this module owns the state transitions.
 */

import {
  DEFAULT_FILTERS,
  filterFacets,
  filterLabels,
  filterOn,
  filterRepos,
  isMine,
} from './columns.js';

export const SEARCH_MIN = 8;

const FLAG_KEYS = Object.keys(DEFAULT_FILTERS);

const LIST_KEYS = Object.freeze([
  'repos',
  'labels',
  'authors',
  'excludeRepos',
  'excludeLabels',
  'excludeAuthors',
]);

const INCLUDE_OF = Object.freeze({
  repo: 'repos',
  label: 'labels',
  author: 'authors',
});

const EXCLUDE_OF = Object.freeze({
  'not-repo': 'excludeRepos',
  'not-label': 'excludeLabels',
  'not-author': 'excludeAuthors',
});

const OTHER_OF = Object.freeze({
  repo: 'excludeRepos',
  label: 'excludeLabels',
  author: 'excludeAuthors',
  'not-repo': 'repos',
  'not-label': 'labels',
  'not-author': 'authors',
});

const FACET_META = Object.freeze({
  repos: { key: 'repos', label: 'Repo', prefix: 'repo' },
  labels: { key: 'labels', label: 'Label', prefix: 'label' },
  authors: { key: 'authors', label: 'Author', prefix: 'author' },
});

function fold(s) {
  return String(s ?? '').toLowerCase();
}

function normalizeList(raw) {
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

function minus(include, exclude) {
  const drop = new Set(exclude);
  return include.filter((v) => !drop.has(v));
}

export function isBot(login) {
  return /\[bot\]$/i.test(String(login ?? ''));
}

export function normalizeFilters(raw) {
  const src = raw ?? {};
  const out = {};
  for (const key of FLAG_KEYS) {
    out[key] = typeof src[key] === 'boolean' ? src[key] : DEFAULT_FILTERS[key];
  }
  const lists = {};
  for (const key of LIST_KEYS) {
    lists[key] = normalizeList(src[key]);
  }
  lists.repos = minus(lists.repos, lists.excludeRepos);
  lists.labels = minus(lists.labels, lists.excludeLabels);
  lists.authors = minus(lists.authors, lists.excludeAuthors);
  const query = typeof src.query === 'string' ? src.query : '';
  return { ...out, ...lists, query };
}

/** Case-folded substring match across number, title, repo, author, and head branch. */
export function matchesQuery(pr, query) {
  const q = fold(query).trim();
  if (!q) return true;
  const terms = q.split(/\s+/).filter(Boolean);
  const slug = String(pr?.repoSlug ?? '');
  const name = slug.split('/').pop() ?? '';
  const number = pr?.number == null ? '' : String(pr.number);
  const fields = [
    number,
    number ? `#${number}` : '',
    pr?.title,
    slug,
    name,
    pr?.author,
    pr?.branch,
  ].map(fold);
  return terms.every((term) => fields.some((f) => f.includes(term)));
}

function toggleList(list, value) {
  return list.includes(value) ? list.filter((v) => v !== value) : [...list, value];
}

export function filterAction(filters, action) {
  const name = String(action ?? '');
  if (!name) return filters;
  if (FLAG_KEYS.includes(name)) {
    const next = normalizeFilters(filters);
    next[name] = !filterOn(filters, name);
    return next;
  }
  const colon = name.indexOf(':');
  if (colon < 0) return filters;
  const kind = name.slice(0, colon);
  if (kind === 'query') {
    const nextQ = name.slice(colon + 1);
    if (filters && filters.query === nextQ) return filters;
    const next = normalizeFilters(filters);
    next.query = nextQ;
    return next;
  }
  const value = fold(name.slice(colon + 1));
  if (!value) return filters;
  if (kind === 'clear') {
    if (value !== 'team' && value !== 'mine' && value !== 'batch') return filters;
    const next = normalizeFilters(filters);
    next.repos = [];
    next.labels = [];
    next.excludeRepos = [];
    next.excludeLabels = [];
    next.query = '';
    if (value === 'team') {
      next.authors = [];
      next.excludeAuthors = [];
      next.hideBots = false;
    }
    return next;
  }
  const listKey = INCLUDE_OF[kind] ?? EXCLUDE_OF[kind];
  if (!listKey) return filters;
  const next = normalizeFilters(filters);
  next[listKey] = toggleList(next[listKey], value);
  next[OTHER_OF[kind]] = next[OTHER_OF[kind]].filter((v) => v !== value);
  return next;
}

/**
 * The targets a manual Refresh reads: those whose repo the Repo filter leaves showing. `slugOf(target)`
 * is the repo slug a target's last pull found, or null for one never pulled, which is always kept
 * (its repo is not known yet). An include naming no known repo is ignored, as `filterRepos` does,
 * and a filter that would leave nothing reads everything rather than refreshing no one.
 */
export function refreshTargets(targets, filters, slugOf) {
  const f = normalizeFilters(filters);
  const all = targets ?? [];
  const slugs = all.map((t) => fold(slugOf(t)));
  const known = new Set(slugs.filter(Boolean));
  const include = new Set(f.repos.map(fold).filter((r) => known.has(r)));
  const exclude = new Set(f.excludeRepos.map(fold));
  const kept = all.filter((_, i) => {
    const slug = slugs[i];
    if (!slug) return true;
    if (exclude.has(slug)) return false;
    return include.size === 0 || include.has(slug);
  });
  return kept.length ? kept : all;
}

function dropExcluded(prs, exclude, field) {
  const drop = new Set(exclude);
  if (drop.size === 0) return prs;
  if (field === 'labels') {
    return prs.filter((p) => !(p.labels ?? []).some((n) => drop.has(fold(n))));
  }
  return prs.filter((p) => !drop.has(fold(p[field])));
}

function authorStats(prs, me) {
  const counts = new Map();
  for (const pr of prs ?? []) {
    const a = fold(pr?.author);
    if (!a || isMine(pr, me)) continue;
    counts.set(a, (counts.get(a) ?? 0) + 1);
  }
  const authors = [...counts.keys()].sort((a, b) => a.localeCompare(b));
  return { authors, authorCounts: Object.fromEntries(counts) };
}

export function facetView(base, filters, {
  tab = 'team',
  me = '',
  loadedRepos,
  knownLabels,
  authorsFrom,
} = {}) {
  const f = normalizeFilters(filters);
  const { authors, authorCounts } = authorStats(authorsFrom ?? base, me);
  let list = filterRepos(base ?? [], f.repos, loadedRepos);
  list = dropExcluded(list, f.excludeRepos, 'repoSlug');
  const offered = filterFacets(list).labels;
  list = filterLabels(list, f.labels, knownLabels ?? offered);
  list = dropExcluded(list, f.excludeLabels, 'labels');
  if (tab === 'team') {
    const known = new Set(authors);
    const includeAuthors = f.authors.filter((a) => known.has(a));
    if (includeAuthors.length > 0) {
      const want = new Set(includeAuthors);
      list = list.filter((p) => want.has(fold(p.author)));
    }
    list = dropExcluded(list, f.excludeAuthors, 'author');
    if (filterOn(f, 'hideBots')) {
      list = list.filter((p) => !isBot(p.author));
    }
  }
  list = list.filter((p) => matchesQuery(p, f.query));
  return { list, options: { labels: offered, authors, authorCounts } };
}

function repoLabel(slug) {
  const parts = String(slug ?? '').split('/');
  return parts[parts.length - 1] || String(slug ?? '');
}

function facetOptions(prefix, offered, includes, excludes, labelOf, counts) {
  const includeSet = new Set(includes);
  const excludeSet = new Set(excludes);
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
  for (const value of excludes) {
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

function compareOption(a, b, counted) {
  const pin = Number(Boolean(b.state)) - Number(Boolean(a.state));
  if (pin) return pin;
  if (!counted) return 0;
  const byCount = (b.count ?? 0) - (a.count ?? 0);
  if (byCount) return byCount;
  return fold(a.label).localeCompare(fold(b.label)) || a.value.localeCompare(b.value);
}

function authorGroups(rows, counted) {
  const people = [];
  const bots = [];
  for (const row of rows) {
    (isBot(row.value) ? bots : people).push(row);
  }
  people.sort((a, b) => compareOption(a, b, counted));
  bots.sort((a, b) => compareOption(a, b, counted));
  const groups = [];
  if (people.length) groups.push({ label: null, options: people });
  if (bots.length) groups.push({ label: 'Bots', options: bots });
  return groups;
}

function showRows(f, tab) {
  const draftKey = tab === 'team' ? 'drafts' : 'mineDrafts';
  const rows = [
    { key: draftKey, label: 'Drafts', on: filterOn(f, draftKey), action: draftKey },
  ];
  if (tab !== 'batch') {
    rows.push(
      { key: 'landed', label: 'Landed', on: filterOn(f, 'landed'), action: 'landed' },
      { key: 'empty', label: 'Empty lanes', on: filterOn(f, 'empty'), action: 'empty' },
    );
  }
  return rows;
}

function valueTags(options, excludePrefix) {
  const tags = [];
  for (const o of options) {
    if (o.state === 'include') tags.push({ text: o.label, action: o.include, excluded: false });
  }
  for (const o of options) {
    if (o.state === 'exclude') {
      tags.push({ text: `${excludePrefix}${o.label}`, action: o.exclude, excluded: true });
    }
  }
  return tags;
}

export function barModel(filters, { tab = 'team', options = {} } = {}) {
  const f = normalizeFilters(filters);
  const reposOffered = options.repos ?? [];
  const labelsOffered = options.labels ?? [];
  const authorsOffered = options.authors ?? [];
  const authorCounts = options.authorCounts ?? null;
  const rows = showRows(f, tab);
  const bots = tab === 'team'
    ? {
      label: 'Hide bots',
      hint: 'login ends in [bot]',
      on: filterOn(f, 'hideBots'),
      action: 'hideBots',
    }
    : null;
  const facets = [{
    key: 'show',
    label: 'Show',
    active: rows.some((r) => r.on) || Boolean(bots?.on),
    rows,
    bots,
  }];
  const repoOpts = facetOptions('repo', reposOffered, f.repos, f.excludeRepos, repoLabel);
  const labelOpts = facetOptions('label', labelsOffered, f.labels, f.excludeLabels, (v) => String(v));
  const authorCounted = authorCounts != null;
  const authorOpts = facetOptions(
    'author',
    authorsOffered,
    f.authors,
    f.excludeAuthors,
    (v) => String(v),
    authorCounts,
  );
  const authorFacetGroups = authorGroups(authorOpts, authorCounted);
  const authorOptsGrouped = authorFacetGroups.flatMap((g) => g.options);
  if (reposOffered.length > 1) {
    facets.push({
      key: 'repos',
      label: 'Repo',
      active: repoOpts.some((o) => o.state),
      search: repoOpts.length > SEARCH_MIN,
      options: repoOpts,
    });
  }
  facets.push({
    key: 'labels',
    label: 'Label',
    active: labelOpts.some((o) => o.state),
    search: labelOpts.length > SEARCH_MIN,
    options: labelOpts,
  });
  if (tab === 'team') {
    facets.push({
      key: 'authors',
      label: 'Author',
      active: authorOptsGrouped.some((o) => o.state),
      search: authorOptsGrouped.length > SEARCH_MIN,
      options: authorOptsGrouped,
      groups: authorFacetGroups,
    });
  }
  const tags = [
    ...valueTags(repoOpts, 'not '),
    ...valueTags(labelOpts, 'not '),
  ];
  if (tab === 'team') {
    tags.push(...valueTags(authorOptsGrouped, 'not '));
    if (bots?.on) tags.push({ text: 'Bots hidden', action: 'hideBots', excluded: false });
  }
  const query = f.query;
  const queryActive = fold(query).trim() !== '';
  const clear = tags.length > 0 || queryActive ? `clear:${tab}` : null;
  const count = tags.length + rows.filter((r) => r.on).length + (queryActive ? 1 : 0);
  const emptyLabel = queryActive ? `No PRs match "${query.trim()}"` : 'No pull requests';
  return { facets, tags, clear, count, query, queryActive, emptyLabel };
}

export function searchOptions(rows, query) {
  const q = fold(query).trim();
  if (!q) return rows ?? [];
  return (rows ?? []).filter((r) => (
    r.state || fold(r.label).includes(q) || fold(r.value).includes(q)
  ));
}
