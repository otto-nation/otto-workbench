<!-- last-reviewed: 2026-12-02 -->
# Architecture Context

otto-workbench is a dotfiles / developer-environment manager (install, sync,
components). Product install/sync/PATH narrative: `docs/architecture.md`.
This file is agent identity and herdr IA, not that doc.

## Software identity

- Herdr workbench UI is `ai/herdr/app/` (mods + `layouts/workbench.jq`), not
  the homelab Ovis client and not the PR-board web release on the NAS.
- Issue tracker for this repo is GitHub.
- This repo has no Taskfile and does not use go-task. GitHub
  PATs for `pr` commands live in `$WORKBENCH_CONFIG_DIR/github.env`
  (or `<repo>/.workbench/github.env` per repo), not
  `~/.config/task/taskfile.env` or `.taskfile/taskfile.env`.
  <!-- added by /architecture 2026-11-27 -->

## Herdr navigation

- Layout owner: `ai/herdr/app/layouts/workbench.jq`. Herdr's tabs mod
  hard-codes Files/Changes; workbench injects one sibling toggle
  (`workbench-button`) in `tabs-row` and seven `panel-body` children
  (`workbench-panel`, `prs-panel`, `queue-panel`, `hosts-panel`,
  `sessions-panel`, `plans-panel`, `settings-panel`). Hub tiles in `workbench/` select the
  destination children; the sticky toggle stays selected on any of them
  (`_lib/panel_button.js` group helpers).
- Queue, Hosts, Sessions, Plans and Settings drill: machines home
  (`machineCard`, this computer first, `_lib/machines.js` `machineTargets`)
  → machine page. Nav is `shared("<mod>.machine")` over `_lib/machine_nav.js`.
  `bin/local/validate-herdr-mods` refuses an `exec` panel that uses neither
  `machineTargets` nor `spaceTargets` (PRs).
- Sessions groups rows on a machine page by first worktree else cwd
  (`_lib/sessions.js` `groupsOf`).
- Sessions lists Pi and Claude Code sessions per machine, not Pi-only.
  Claude rows have no TL;DR, PR tags, or Rename.
  <!-- added by /architecture 2026-11-27 -->
- PRs is a board across repos, not a machine drill.
- PRs: Team is other people's PRs, Mine is the viewer's; the same PR is
  never on both.
  <!-- added by /architecture 2026-11-27 -->
- PRs: the herdr panel fills with detail; fullscreen keeps the list
  beside it unless the PR is expanded (then the window is that PR).
  Open session is Mine only.
  <!-- added by /architecture 2026-12-03 -->
- Settings edits the chosen host's model config. Picker writes mark that
  machine dirty; `Sync` (`otto-workbench ai sync`) runs on that host.
  <!-- added by /architecture 2026-11-27 -->
- Mods have no cross-mod navigation (`mods/AGENTS.md` § Queue). Panel switches
  are the hub tiles plus the one tab-bar toggle.

## Known constraints

- `herdr-core serve` loads mod JS at start. A load-backoff fix in tree does
  not apply until that process restarts.
- `prs/workflows.js` 15s batch `status --list` poll is not load-gated.
- Per-repo memory is keyed by hosted origin when the clone has one, else by
  shared git-dir path. Relocating a clone with `remote.origin.url` keeps the
  same directory; a leftover path-keyed slug is adopted by
  `ai/claude/migrations/20261125-memory-key-origin.sh`.
