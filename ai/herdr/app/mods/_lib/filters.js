/**
 * Include/exclude filter actions, matching, and the compact filter-bar model for the PRs board.
 *
 * Renderers (mod and web) only draw; this module owns the PR-specific state transitions.
 * Shared primitives live in `_lib/filter_core.js`.
 */

import {
  DEFAULT_FILTERS,
  filterFacets,
  filterLabels,
  filterOn,
  filterRepos,
  isMine,
} from './columns.js';
import {
  SEARCH_MIN,
  applyFacetAction,
  compareOption,
  facetOptions,
  filterBarModel,
  fold,
  minus,
  normalizeList,
  matchesText,
  searchOptions,
  showFacet,
  valueFacet,
  valueTags,
} from './filter_core.js';

export { SEARCH_MIN, searchOptions };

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
  const slug = String(pr?.repoSlug ?? '');
  const name = slug.split('/').pop() ?? '';
  const number = pr?.number == null ? '' : String(pr.number);
  return matchesText([
    number,
    number ? `#${number}` : '',
    pr?.title,
    slug,
    name,
    pr?.author,
    pr?.branch,
  ], query);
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
  if (kind === 'clear') {
    const value = fold(name.slice(colon + 1));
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
  if (!fold(name.slice(colon + 1))) return filters;
  const applied = applyFacetAction(normalizeFilters(filters), name, {
    includeOf: INCLUDE_OF,
    excludeOf: EXCLUDE_OF,
    otherOf: OTHER_OF,
  });
  return applied ?? filters;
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
  const facets = [showFacet(rows, bots)];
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
    facets.push(valueFacet({ key: 'repos', label: 'Repo', options: repoOpts }));
  }
  facets.push(valueFacet({ key: 'labels', label: 'Label', options: labelOpts }));
  if (tab === 'team') {
    facets.push(valueFacet({
      key: 'authors',
      label: 'Author',
      options: authorOptsGrouped,
      groups: authorFacetGroups,
    }));
  }
  const tags = [
    ...valueTags(repoOpts, 'not '),
    ...valueTags(labelOpts, 'not '),
  ];
  if (tab === 'team') {
    tags.push(...valueTags(authorOptsGrouped, 'not '));
    if (bots?.on) tags.push({ text: 'Bots hidden', action: 'hideBots', excluded: false });
  }
  return filterBarModel({
    facets,
    tags,
    query: f.query,
    clearAction: `clear:${tab}`,
    activeFlagCount: rows.filter((r) => r.on).length,
    emptyLabel: 'No pull requests',
    matchNoun: 'PRs',
  });
}
