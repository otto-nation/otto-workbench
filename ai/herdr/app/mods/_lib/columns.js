/**
 * Document lanes and list filters for the PR board.
 *
 * Python owns lane membership (`pr.lanes`); `laneOf` reads it. `isMine` is the one
 * viewer-authorship predicate; board_model.js `tabList` applies the Show flags and
 * splits Team from Mine on it.
 */

export const TEAM_COLUMNS = [
  { key: 'open', label: 'Open' },
  { key: 'needs-my-review', label: 'Needs My Review' },
  { key: 'in-queue', label: 'In Queue' },
  { key: 'in-progress', label: 'In Progress' },
  { key: 'review-ready', label: 'Review Ready' },
  { key: 'reviewed', label: 'Reviewed' },
  { key: 'landed', label: 'Landed' },
];

export const MINE_COLUMNS = [
  { key: 'has-conflicts', label: 'Has Conflicts' },
  { key: 'ci-failing', label: 'CI Failing' },
  { key: 'has-comments', label: 'Has Comments' },
  { key: 'changes-requested', label: 'Changes Requested' },
  { key: 'in-review', label: 'In Review' },
  { key: 'awaiting-review', label: 'Awaiting Review' },
  { key: 'approved', label: 'Approved' },
  { key: 'in-queue', label: 'In Queue' },
  { key: 'merged', label: 'Merged' },
];

// `pr board` features a board consumer drives; add one when a newer `pr` must be told from an older one.
export const QUEUE_LANES = 'queue-lanes';

export function hasQueueLanes(pr) {
  return (pr?.features ?? []).includes(QUEUE_LANES);
}

// A document row always carries its lanes (Python owns them; `pr board` via rowToPr is the only producer),
// so a row without them is malformed and groupColumns drops it. `reviewing` (a live review terminal) and
// a `queue` ticket (when the machine's features include queue-lanes) pick the variant: Team queued →
// In Queue, running or a terminal → In Progress; Mine running → In Review, queued stays resting.
// A terminal and a queue entry count once. After those, `pendingLane[board]` (a local click overlay)
// paints until `pr board` confirms; live reviewing still wins so In Progress is not overwritten by a
// stale pending Ready. `board` is 'team' or 'mine'. An older `pr` has no queue-lanes.
export function laneOf(pr, board) {
  const l = pr.lanes ?? {};
  if (pr.reviewing) return l[`${board}_reviewing`];
  if (hasQueueLanes(pr)) {
    const state = pr.queue?.state;
    if (state === 'running') return l[`${board}_reviewing`];
    if (state === 'queued' && board === 'team') return 'in-queue';
  }
  if (pr.pendingLane?.[board]) return pr.pendingLane[board];
  return l[board];
}

// The document's column specs for one board, in order.
export function columnsFor(columns, board) {
  return (columns ?? []).filter((c) => c.board === board).sort((a, b) => a.order - b.order);
}

// Show-menu flag defaults
export const DEFAULT_FILTERS = Object.freeze({
  drafts: false,
  mineDrafts: false,
  landed: false,
  empty: false,
  hideBots: false,
});

// Stored boolean wins; otherwise DEFAULT_FILTERS[key], or false for an unknown key.
export function filterOn(filters, key) {
  const stored = filters?.[key];
  if (typeof stored === 'boolean') return stored;
  return DEFAULT_FILTERS[key] ?? false;
}

// The one viewer-authorship predicate. A document row's `isMine` (Python `row.is_mine`, which resolves the
// viewer per repo for multi-host and multi-account setups) wins; the login comparison is the fallback for a
// row without it, and never matches when either side is empty.
export function isMine(pr, me) {
  if (typeof pr?.isMine === 'boolean') return pr.isMine;
  const login = String(pr?.author ?? '').toLowerCase();
  const who = String(pr?.viewer ?? me ?? '').toLowerCase();
  return Boolean(who) && login === who;
}

// `loaded` lists every repo the board has loaded, even one with no open PRs; a saved selection
// naming a repo outside it is ignored. Without it, the repos seen in `prs` stand in.
export function filterRepos(prs, repos, loaded) {
  const known = new Set((loaded ?? prs.map((p) => p.repoSlug)).map((r) => String(r ?? "").toLowerCase()));
  const active = new Set(
    [...(repos ?? [])].map((r) => String(r).toLowerCase()).filter((r) => known.has(r)),
  );
  if (active.size === 0) return prs;
  return prs.filter((p) => active.has(String(p.repoSlug ?? "").toLowerCase()));
}

function fold(s) {
  return String(s ?? '').toLowerCase();
}

/** Distinct repo slugs (first-seen) and label names (case-insensitive sort) among `prs`: the chips a view offers. */
export function filterFacets(prs) {
  const repos = [];
  const seenRepos = new Set();
  const labels = [];
  const seenLabels = new Set();
  for (const pr of prs ?? []) {
    const slug = pr?.repoSlug;
    if (slug && !seenRepos.has(fold(slug))) {
      seenRepos.add(fold(slug));
      repos.push(slug);
    }
    for (const name of pr?.labels ?? []) {
      if (!name || seenLabels.has(fold(name))) continue;
      seenLabels.add(fold(name));
      labels.push(name);
    }
  }
  labels.sort((a, b) => fold(a).localeCompare(fold(b)));
  return { repos, labels };
}

// A PR matches when it carries any selected label. A selection naming no label among `prs` is
// ignored, as a stale repo is, so a label whose last PR merged does not empty the view.
// `knownLabels` lists the labels the board offers as chips; without it, those among `prs` stand in.
export function filterLabels(prs, labels, knownLabels) {
  const known = new Set((knownLabels ?? filterFacets(prs).labels).map(fold));
  const active = new Set([...(labels ?? [])].map(fold).filter((l) => known.has(l)));
  if (active.size === 0) return prs;
  return prs.filter((p) => (p.labels ?? []).some((n) => active.has(fold(n))));
}

// Bucket PRs into the given columns; unknown colOf keys are dropped.
export function groupColumns(prs, colOf, columns) {
  const buckets = {};
  for (const c of columns) buckets[c.key] = [];
  for (const pr of prs) {
    const key = colOf(pr);
    if (buckets[key]) buckets[key].push(pr);
  }
  return columns.map((c) => ({ ...c, items: buckets[c.key] ?? [] }));
}

export function visibleColumns(cols, showEmpty) {
  return showEmpty ? cols : cols.filter(c => c.items.length > 0);
}
