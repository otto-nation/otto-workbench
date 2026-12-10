/**
 * Scope helpers for the PRs board: which checkouts the board reads
 * ("this space" or every open space) and how their results merge. Pure
 * values; no imports.
 */

const SKIPPABLE_RE = /not a git repository|not in a repository|origin is not a GitHub remote/i;

const SKIPPABLE_KINDS = new Set(['no-checkout', 'no-origin', 'not-git', 'not-github']);

export function skippable(err) {
  if (SKIPPABLE_KINDS.has(err?.kind)) return true;
  return err?.kind === 'failed' && SKIPPABLE_RE.test(err.message ?? '');
}

// What the desktop app calls the machine the board itself runs on; the web board names it with its own
// `name` instead. The one spelling `friendlyError` and `history.js` `historyRows` both default to.
export const OWN_HOST = 'this Mac';

// Operator-facing text for a failed target; raw git/gh stderr never reaches the board. `here` names
// the machine the board itself runs on (the desktop app is on a Mac; the web board is a server).
export function friendlyError(err, on, scope = 'this', here = OWN_HOST) {
  if (!err) return '';
  const where = on != null ? String(on) : here;
  if (err.kind === 'auth') return `run gh auth login on ${where}`;
  if (err.kind === 'outdated') {
    return `the workbench \`pr\` on ${where} does not match this board (run otto-workbench sync there)`;
  }
  if (err.kind === 'not-git' || err.kind === 'no-origin' || err.kind === 'no-checkout') {
    const hint = scope !== 'all' ? '; open a space in a repo or use All spaces' : '';
    return `this space is not in a git repository${hint}`;
  }
  if (err.kind === 'not-github') return 'origin is not a GitHub remote';
  if (err.kind === 'gh-failed') return err.message ?? '';
  const what = err.command || 'a command';
  if (err.kind === 'timeout') return `${what} took too long on ${where}`;
  if (err.kind === 'exec') {
    // herdr's exec throws with no reason when output passes its size cap.
    if (!err.message) return `${what} failed on ${where} with no reason from herdr (often output over its size limit)`;
    return `${what} failed on ${where}: ${err.message}`;
  }
  if (err.kind === 'missing-tool') {
    if (Array.isArray(err.tools) && err.tools.length) {
      return `install ${err.tools.join(', ')} on ${where}`;
    }
    return `a program could not start on ${where}: ${err.message}`;
  }
  const msg = err.message ?? '';
  if (SKIPPABLE_RE.test(msg)) {
    const hint = scope !== 'all' ? '; open a space in a repo or use All spaces' : '';
    if (/not a git repository/i.test(msg)) {
      return `this space is not in a git repository${hint}`;
    }
    if (/not in a repository/i.test(msg)) {
      return `this space has no folder${hint}`;
    }
  }
  return msg;
}

// The panes of space `s` (those in one of its tabs), in pane order.
export function spacePanes(s, panes) {
  const tabIds = new Set((s?.tabs ?? []).map((t) => t.id));
  return (panes ?? []).filter((p) => tabIds.has(p?.tab));
}

// Space `s`'s distinct folders: its panes' live folders in pane order, else its own folder.
export function spaceFolders(s, panes) {
  const folders = [];
  for (const p of spacePanes(s, panes)) {
    if (p.cwd && !folders.includes(p.cwd)) folders.push(p.cwd);
  }
  if (!folders.length && s?.folder) folders.push(s.folder);
  return folders;
}

// Distinct (machine, folder) among the open spaces, in space order then pane
// order. Prefers the panes' live folders and falls back to the space folder.
export function spaceTargets(spaces, panes) {
  const seen = new Set();
  const out = [];
  for (const s of spaces ?? []) {
    const on = s.machine ?? null;
    for (const folder of spaceFolders(s, panes)) {
      const id = `${on ?? ''}\u0000${folder}`;
      if (seen.has(id)) continue;
      seen.add(id);
      out.push({ on, cwd: folder });
    }
  }
  return out;
}

// The machine a state was pulled on: null is the board's own host.
const machineOfState = (st) => st.repo.on ?? null;

// A card's review runs, each tagged with the machine they were read on (`machine`, null for the board's
// own host). `elsewhere` marks a run read on a machine other than the card's primary: only the
// primary's runs can be posted or recovered from the card's checkout.
function taggedRuns(runs, machine, elsewhere) {
  return runs.map((entry) => (entry?.run != null && typeof entry.run === 'object'
    ? { ...entry, run: { ...entry.run, machine, ...(elsewhere ? { elsewhere: true } : {}) } }
    : entry));
}

// Merge per-target states into one PR list: one card per (repo, number) (two spaces on one repo count
// once), each PR tagged with its repo slug, plus repoSlugs in first-seen order (one per distinct
// repoId, even when that repo has no PRs). A repo's primary state is the first by (board host, then
// machine name), so discovery and load order never change who owns a card: it owns the card
// (checkout, actions, lane). The same repo read on another machine adds that machine's review runs to
// the primary's cards it also lists; a card only that machine lists is not added. A second state on
// a machine the repo already has is ignored.
export function mergeStates(states) {
  const primary = new Map();
  const prs = [];
  const repoSlugs = [];
  let me = '';
  let slug = null;
  let columns = null;
  // Deterministic primary: the board's own host (null) first, then by machine name, whatever the
  // discovery or load order was.
  const ordered = (states ?? []).filter((st) => st?.repo && st.prs).sort((a, b) => {
    const ma = machineOfState(a), mb = machineOfState(b);
    if (ma === mb) return 0;
    if (ma === null) return -1;
    if (mb === null) return 1;
    return ma < mb ? -1 : 1;
  });
  for (const st of ordered) {
    columns = columns ?? (st.columns?.length ? st.columns : null);
    const id = repoId(st.repo);
    const machine = machineOfState(st);
    const first = primary.get(id);
    if (first) {
      if (first.machines.has(machine)) continue;
      first.machines.add(machine);
      for (const pr of st.prs) {
        const card = first.cards.get(pr.number);
        if (!card || !Array.isArray(pr.reviewRuns) || !pr.reviewRuns.length) continue;
        card.reviewRuns = [...(card.reviewRuns ?? []), ...taggedRuns(pr.reviewRuns, machine, true)];
      }
      continue;
    }
    const cards = new Map();
    primary.set(id, { machines: new Set([machine]), cards });
    repoSlugs.push(st.repo.slug);
    slug = slug ?? st.repo.slug;
    me = me || st.me || '';
    for (const pr of st.prs) {
      const card = {
        ...pr, repoSlug: st.repo.slug, host: st.repo.host, viewer: st.me,
        on: st.repo.on ?? null, cwd: st.repo.cwd ?? null,
        features: st.features ?? [],
      };
      if (Array.isArray(pr.reviewRuns)) card.reviewRuns = taggedRuns(pr.reviewRuns, machine, false);
      cards.set(pr.number, card);
      prs.push(card);
    }
  }
  return { prs, me, repos: primary.size, slug, repoSlugs, columns };
}

export function repoId(repo) {
  return `${repo.host ?? ''}/${repo.slug}`;
}

export const REPO_PHASES = Object.freeze([
  'queued', 'loading', 'hydrating', 'loaded', 'failed', 'stale',
]);

export function repoPhase(st) {
  if (REPO_PHASES.includes(st?.phase)) return st.phase;
  if (st?.error) return st.updatedAt != null ? 'stale' : 'failed';
  if (st?.prs == null && st?.pulling) return 'loading';
  if (st?.prs == null) return 'queued';
  return 'loaded';
}

function folderName(cwd) {
  return String(cwd ?? '').split('/').filter(Boolean).pop() ?? '';
}

// Cache keys no longer in the keep set.
export function staleKeys(keys, keep) {
  const hold = new Set(keep);
  return [...keys].filter((k) => !hold.has(k));
}

// Unique per repo so two repos' #12 never share an element id.
export function cardId(pr) {
  return `pr-${pr.repoSlug ?? ""}#${pr.number}`;
}

// The pull key of a repo on a machine: one checkout per key is pulled, so a repo open on two machines
// is two keys and one open in two spaces of a machine is one.
export function machineRepoKey(on, id) {
  return `${on ?? ''}\u0000${id}`;
}

// First target per (machine, known repo); unknown-repo targets all stay so they get resolved.
export function representatives(targets, repoOf) {
  const seen = new Set();
  const out = [];
  for (const t of targets ?? []) {
    const id = repoOf(t);
    if (id == null) { out.push(t); continue; }
    const key = machineRepoKey(t.on, id);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(t);
  }
  return out;
}

// What the board shows for these targets: merged PRs, each failure with the
// target it belongs to, counts of skipped and still-loading targets, and one
// repoStates entry per distinct repo (unknown-repo targets all stay). A repo read on a second machine
// is still one entry, the primary's: the lanes' on-demand state (owed) is the primary row's, and the
// other machine's failure is in `errors`.
export function boardState(targets, states, scope) {
  const shown = [], errors = [], repoStates = [];
  let skipped = 0, loading = 0;
  const seen = new Set();
  targets.forEach((t, i) => {
    const st = states[i] ?? {};
    if (scope === 'all' && skippable(st.error)) { skipped++; return; }
    // updatedAt is the last successful load, so a failed refresh over older data reads as stale.
    if (st.error) errors.push({ on: t.on ?? null, cwd: t.cwd ?? null, error: st.error, updatedAt: st.updatedAt ?? null });
    else if (st.prs == null) loading++;
    shown.push(st);
    if (st.repo) {
      const id = repoId(st.repo);
      if (seen.has(id)) return;
      seen.add(id);
    }
    repoStates.push({
      slug: st.repo?.slug ?? null,
      folder: folderName(t.cwd),
      on: t.on ?? null,
      phase: repoPhase(st),
      error: st.error ?? null,
      partial: Boolean(st.partial),
      owed: { state: st.owedState ?? 'idle', error: st.owedError ?? null },
      updatedAt: st.updatedAt ?? null,
    });
  });
  return { ...mergeStates(shown), errors, skipped, loading, repoStates };
}
