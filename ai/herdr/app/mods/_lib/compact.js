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

// A lane with PRs, or one whose data is still loading or failed (its state is the section's content).
// A group without a status is ready.
export function compactSections(groups) {
  return (groups ?? [])
    .filter((g) => (g.items ?? []).length > 0 || (g.status ?? 'ready') !== 'ready')
    .map((g) => ({
      key: g.key, label: g.label, count: (g.items ?? []).length, items: g.items ?? [],
      batch: g.batch ?? null, status: g.status ?? 'ready', message: g.message ?? null,
    }));
}
