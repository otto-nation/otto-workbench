/**
 * Compact view selection for the PRs board.
 */
import { BREAKPOINT, LAYOUT } from "./tokens.js";

// Compact rail beside detail: column max, not an even flex split.
export function railMaxW() {
  return LAYOUT.colMax;
}

// The block's measured width picks the density: a narrow panel gets the compact list.
export function viewOf(width) {
  return (width ?? Infinity) < BREAKPOINT.compact ? "compact" : "board";
}

// The herdr panel is too narrow to split: an open PR fills it (`detail`) unless fullscreen.
// Fullscreen compact is still a rail; fullscreen board width is columns + detail.
// Expanded fullscreen is the PR alone (`detail`), not a split.
export function shellOf(width, hasDetail, { fullscreen = false, expanded = false } = {}) {
  if (hasDetail && (!fullscreen || expanded)) return "detail";
  if (viewOf(width) === "compact") return "rail";
  return hasDetail ? "board-split" : "board";
}

// The Team lanes a narrow list leads with, in this order; every other lane follows in board order.
const COMPACT_FIRST = ["review-ready", "needs-my-review", "open"];

const rankOf = (key) => {
  const at = COMPACT_FIRST.indexOf(key);
  return at < 0 ? COMPACT_FIRST.length : at;
};

// A lane with PRs, or one whose data is still loading or failed (its state is the section's content).
// A group without a status is ready. The list leads with COMPACT_FIRST; the sort is stable, so the
// rest keep the board's order.
export function compactSections(groups) {
  return (groups ?? [])
    .map((g, i) => ({ g, i }))
    .sort((a, b) => rankOf(a.g.key) - rankOf(b.g.key) || a.i - b.i)
    .map(({ g }) => g)
    .filter((g) => (g.items ?? []).length > 0 || (g.status ?? 'ready') !== 'ready')
    .map((g) => ({
      key: g.key, label: g.label, count: (g.items ?? []).length, items: g.items ?? [],
      batch: g.batch ?? null, status: g.status ?? 'ready', message: g.message ?? null,
    }));
}
