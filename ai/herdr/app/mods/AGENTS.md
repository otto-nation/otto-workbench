# herdr-app mods

Conventions for the mods under this directory (`prs`, `queue`, `hosts`, `sessions`, `plans`, `workbench`, `workbench-button`, `settings`, `_lib`, `_ui`, …).

## Where things live

- Shared UI components: `_ui/ui.js` (installed into every mod as `./_ui/ui.js`, like `_lib/`). Reuse `button` (outline), `solidButton` (the one primary action), `dangerButton` (button-danger: destructive confirm only), `iconButton`, `menuButton` (menu-button; the value goes beside it), `crumbs` (‹ Workbench › dest › here; ‹ goes one level back), `backButton` (Batch, Files, and review reading), `checkbox`, `checkRow`, `popoverSurface`, `inset` (static bordered box), `scrollBox` (a max-height scroller with its bar; never `overflow_y_scrollbar()` on a `max_h` element, which clips instead of scrolling), `scrollInset` (bordered outer around `scrollBox` — never a self-scrolling TextView), `segment`/`segmented`, `laneTitle`, `card`, `hoverRow`, `pane`, `paneBar`, `actionBar` (pinned footer, the mirror of `pinned`), `emptyPane`, `scrollBody`, `placeholder`, `caption`, `meter` (drawn capacity track from `meterModel`, colour from `theme()`), `type`/`text`, `tag`, `statusText`, `sectionLabel`, `badge`/`badgeRow`/`statsRow`, `addStat`/`delStat`, `textInput` (the one text field: body type, outline border, control height; never a bare `Input.new`), `keyValue` (compact two-column facts: section-muted keys, meta values, code for paths), `mono` before hand-building a chain; add a component there when a pattern appears a second time
- Every top-level `_*/` directory under `mods/` is a shared tree installed into every mod, so only put real libraries there (no scratch dirs like `_tmp/`)
- Sizes, spacing, fills and breakpoints: `_lib/tokens.js`. Colours come only from `theme()`. No literal pixel or colour values in views
- Pure logic: `_lib/*.js`, covered by `tests/herdr_app_mods_lib_*.bats`
- Handlers use the long-lived context saved in `init` (`this.acx`), never the render's `cx`, for notify and spawn

## Board code lives in _lib

- Pull composition (`_lib/board_store.js` `createBoardStore` over `_lib/board_pull.js` `pullTarget`), lanes, facets, chips, counts, lane status and lane Batch presets (`_lib/board_model.js` `boardModel`), and badges (`_lib/pr_status.js` `presentationOf`) live in `_lib`. The herdr-app mod and the web board only choose targets, say what they show (`want`, from `wantFor`), schedule and draw. A board feature lands in `_lib` or in neither view; `tests/herdr_board_parity.bats` enforces it. Python owns facts, lanes, badges and columns (`pr board`); the views add the live review terminal, the batch item, and a click overlay (`_lib/board_overlay.js`) that paints `pendingLane` until `pr board` confirms. A `queue` ticket on a row (`queued` / `running`) is a fact; `_lib/columns.js` `laneOf` and `presentationOf` read it only when that machine's `pr board` features include `queue-lanes`. Overlay is independent of that feature: `laneOf` honours `pendingLane[board]` before the document lane (live reviewing still wins). An older `pr` on a machine reads as `outdated`, never a partial board. Review-run identity, the latest row (`primaryRun`), the list (`listRows`), the reading pick (`readingKeyOf`), History toggle (`toggleHistory`), and open/load decisions are `_lib/history.js` (`runKey`, `toggleOpen`); the live run's `stamp` is `""`.
- Batch orchestration is `_lib` too: `_lib/batch_terminals.js` starts `pr batch run` into per-repo `hc` terminals (`startBatches`) and follows each until its run says it started (`createLaunchTracker`, whose `look` a view calls every `WATCH_MS`), and `_lib/batch_runs.js` `createRunStore` holds the runs per machine (list, documents, which run owns a PR, the pin, `cancel`). `prs/batch_launcher.js` keeps the Start form and its timer, `prs/workflows.js` its timers, folder watch and the log, preview and session panels; neither builds a `pr batch` argv, reads a launched terminal or parses a run, and a web Batch page drives the same two modules (`tests/herdr_board_parity.bats` holds this)
- Has Comments (owed) loads on demand: only while Mine is in view (`LANE_NEEDS` / `wantFor(tab)`; the mod's panel copy while the panel shows the board, the web while a connected page is on Mine). Until owed has loaded, the lane shows a static `…` and "Loading comments…", never an empty lane that reads as no comments; a failed read shows `×` and the reason. It ranks above Changes Requested: owed feedback is the author's work, while a request with every comment answered waits on the reviewer. It does not outrank Approved: approve-with-comment is the usual review, and those PRs sit in Approved

- Team shows other people's PRs and Mine shows the viewer's, never the same PR on both: `_lib/board_model.js` `tabList` is the one owner of board membership and partitions on `_lib/columns.js` `isMine` (the row's `isMine`, Python `row.is_mine`, then a login compare that never matches an empty login). `_lib/filters.js` and `_lib/pr_fixes.js` ask `isMine` too; no view or filter compares an author to `me` itself

## The Mine board

- The herdr panel is too narrow to split: an open PR fills it (`shellOf` `detail`) with the PR trail. Close, ‹, or the PRs crumb returns. Fullscreen keeps the list beside detail (compact rail, or columns at board width) with a hair divider; the PR trail is only when it is expanded (`shellOf` `detail`: the window is that PR). The web still splits at board width and above; below it (a phone) an open PR fills the page and Back returns to the list. The Batch page may still replace the board
- A PR header's PR ref, branch, short commit and Copy link copy on click and read "Copied" for `COPIED_MS`: what is copyable and the https-only PR URL come from `_lib/pr_link.js` (`copyFields`, `prUrl`), drawn by `_ui/ui.js` `copyable` here and `public/dom.js` `copyable` on the web, and written to the clipboard from `prs/main.js` `copyField` only.
- Mine lanes, in precedence order: Merged, In Queue, In Review (a review running now, including a running review ticket), Has Conflicts, CI Failing, Approved, Has Comments, Changes Requested, Awaiting Review (`board/columns.py`, read through `_lib/columns.js` `laneOf`). A queued review stays in its resting lane with a `queued` status; Team puts it in In Queue and a running one in In Progress. Team columns: Open, Needs My Review, In Queue, In Progress, Review Ready, Reviewed, Landed. Review Ready (an unposted run) outranks Needs My Review
- Card problems and every PR slot come from `_lib/pr_status.js` `presentationOf`, shared by prs/board.js, prs/compact.js, prs/detail.js and the web; state tags sit top right in the title row; positive state shows only in the detail; batch run/step/item status kinds and step labels come from `_lib/batch.js` (`RUN_STATUS`, `STEP_STATUS`, `STEP_LABEL`, `AI_STEPS`), never a view map
- Mine's Select for batch (header) shows a box on each open PR and a lane Select all, with a selection bar (Clear, Cancel, Continue); Continue opens the Batch page with them selected and starts nothing. When the selection is one lane's, that lane's step set carries over: `COLUMN_BATCH` in `_lib/batch_launch.js` owns which lanes have one (Has Conflicts and Has Comments with AI on, CI Failing, Approved with PRs only behind), `selectionPreset` picks it; a lane that waits on someone else has none. There is no Batch button on a lane
- The detail of the viewer's own open PR offers a fix per present problem, from the row's `issues` kinds (`_lib/pr_fixes.js`): Rebase (conflicts), Fix CI (CI failing), Answer comments (owed comments or changes requested), each a one-PR `pr batch run` step with AI on that `BatchLauncher.fixOne` starts at once, without touching the Batch page's form. It follows in the Batch tab. Own PRs are not offered Approve or Request changes (`actionsFor` `own`)
- A row's `busy` flag (a running batch item or review) also makes `batchReason` refuse it. A row's `lock` (Python `board.locks`) badges in the busy slot and disables every `pr`-starting control through `_lib/actions.js` `blockReason` / `_lib/batch_launch.js` `batchReason`; mod views never decide this themselves
- An expanded recent run on the Batch page offers Open trail when that run has a trail id, which launches `otto-log show` on the run's machine. herdr hears of a terminal a moment after `hc run` replies and refuses `terminal.keep` until then, so every keep of a just-started terminal (Open session, Open trail) goes through `_lib/launch.js` `keepStarted`, which waits up to `KEEP_WAIT_MS` for `terminals()` to list it and otherwise reports the address to attach to. Cancel and Kill remain (`pr batch cancel`). Labels stay action-only (no counts)
- A PR's detail header offers Open session only on Mine, for its target's session (`pr --branch B target session --json`, started as `pr target session` in the branch's worktree), gated on `target-session`; a target session with no labelled terminal brings forward an agent pane already in that checkout (an `otto.worktree` label on its terminal counts over its cwd) before starting one; `_lib/run_session.js` `SESSION_KINDS` is the one table of what differs. Session (`wt switch pr:N`, this machine only) opens a space on the checkout to iterate focus; Review is `pr review` with optional `--focus`. The default body is the latest run card (`listRows`); History (`toggleHistory`) and Files are outline toggles, not tabs — History opens the stack; a click drills into the markdown (`readingKeyOf`) with crumbs (‹ hops to the PR); split view uses **back** because the trail is hidden
- Team, Mine and the Batch page share one `prs.filters`. `_lib/filters.js` owns `filterAction`/`facetView`/`barModel` (shared with the web); `prs/filter_bar.js` and `web/public/filter_bar.js` only draw. Active chips sit with Clear on the tags row (search and facet menus above). Each value is included or hidden; exclude wins; Author and Hide bots are Team only; a stale include is ignored; a stale exclude is kept as a tag. Author rows carry a per-author count in `option.count` (never in the label) and bots sit in their own `barModel` group. Drafts is one setting for Team and one for Mine and Batch; a draft sits in the lane for its real state with a Draft tag, never in a lane of its own, and keeps its real CI status

## The Queue panel

- Lanes, position, timing, grouping and staleness live in `_lib/queue_lanes.js` (`lanesModel`, `staleness`, `refreshSpinning`). The machines home and pages (`homeModel`, `machinePage`, `meterModel`) live in `_lib/queue_home.js`. Navigation (`selectMachine`, `clearMachine`, `pageOf`) lives in `_lib/machine_nav.js`. `queue/main.js` chooses machines and asks the model; `queue/view.js` only draws
- Default screen is the machines home: one `card` per machine from `homeModel` — name plus a staleness caption, a `meter` per class, the counts line (`N failed today` from the CLI's `failed24h` when present, else the rows, `20+` at `RECENT_TERMINAL`). When the host is not admitting heavy work, `hostNote` is `heavy waits: <reason>` (the CLI's reason string) and the card and machine header draw it as one `statusText('warn')` line. The card is one click target that opens that machine via `selectMachine` into `shared("queue.machine")`. No runs on the home. A disappeared machine falls back through `pageOf` to the home. The machine page trail is Workbench › Queue › machine; then meters, counts, the host note when present, and Running / Waiting / Finished: a non-empty section is a `card` with `laneTitle`; an empty one is not drawn (the counts line already says `0 queued`), no `None`. Machine card, header, meter rows and pane header live in `_ui/ui.js`, shared with Hosts
- Hosts is read-only; a home of one `machineCard` per machine (this one first, then `_lib/machines.js` `remoteOns`) and, on click, a machine page (`machineHeader`, a Processes card with a CPU/Memory toggle, a Details card) with the nav state `shared("hosts.machine")` over `_lib/machine_nav.js`; the model is `_lib/hosts.js` (`severityOf`, `hostSummary`, `machineModel`, `hostsModel`, `hostPage`, `topProcesses`), loaded through `_lib/hosts_load.js` `loadHealth`; the card, header, meter rows and pane header are the same `_ui/ui.js` pieces Queue uses (`machineCard`, `machineHeader`, `meterRows`, `paneHeader`); status `ok`/`loaded`/`strained` from the worst of load per core (`BUSY_PER_CORE`, `STRAINED_PER_CORE` in `_lib/load_backoff.js`), memory free and disk used; an unreachable or unsynced host is `warn`, never `ok`; polls every 15 s only while the panel is selected; nothing here kills or changes a process
- A row is glyph, action + subject (or label), timing, then `#id · class · position · retry/failure`. A coalesced group expands inline against its model `key` in `shared("queue.groups")`. An expanded row offers `Open PR` when `row.subject` is set (copies the GitHub URL; mods have no cross-mod navigation) and `Open terminal` when `row.terminal` is set (`focusSteps`). There is no All / Live / Failed filter. The refresh icon spins only when `refreshSpinning` says so

## The Sessions panel

- `sessions/` lists pi and Claude Code sessions per machine (this one, then `_lib/machines.js` `remoteOns`) from `pi-sessions list --json --since N` (`_lib/sessions.js` `loadSessions`; a machine without `pi-sessions` reads as outdated with `OUTDATED_TEXT`). Python owns every fact (`ai/lib/pi_sessions/claude.py` reads Claude Code's transcripts and `sessions/<pid>.json` records beside pi's) — title, TL;DR, PRs, worktrees, live RSS and idle, spend, and the close-candidate verdict (idle > 16 h and RSS > 200 MB, `ai/lib/pi_sessions/live.py`); `_lib/sessions.js` `machineSessions`/`groupsOf`/`rowModel` only word, group (the row's `repo` from `pi_sessions.repo.repo_of`: the bare-repo container or clone, never one worktree; an older `pi-sessions` sends none and falls back to the first worktree, else cwd) and order them (close candidates first, then most recent). The panel never closes anything on its own
- Default screen is the machines home: one `card` per machine. A click opens that machine via `selectMachine` into `shared("sessions.machine")`. The machine page rolls sessions into folders (`shared("sessions.open")`; default folded, a single group starts open)
- Rows show the title (a person's name, else the auto title, else folder · short id), a `pi` or `claude` tag (`row.harness`; a row from an older `pi-sessions` with none is pi), a `close candidate` warn mark, the TL;DR, PR tags, and one state line (`live · RSS · idle N` or `closed · N ago`, plus `opus $12.40 · grok $0.01` when the brief has spend). A Claude row has no TL;DR or PR tags (it has no brief), its live process has no herdr terminal label, so a live one reads as running outside herdr, and it has no Rename. Actions: Copy ID (after Open/Close/Rename: the session id to the clipboard, "Copied" for `COPIED_MS`), Open (`_lib/sessions_open.js` `openPiSession`: a live terminal labelled `otto.session=<id>` is brought forward; a closed session starts as `hc run --bg pi --session <file>` (Claude: `claude --resume <id>`) in its cwd and is kept as a tab; a live session with no labelled terminal is never started twice), Close (live only: `pi-sessions close <id>`, SIGTERM; the file stays), Rename (closed only: opens it with `--name`; a live session is renamed with /name inside it). A refusal shows beside the row
- No polling (T1-a): loads on mount, when the panel comes on screen (a 1 s layout-only watch that spawns nothing), on Refresh and after an action. Show older widens that machine's window by `SINCE_STEP_DAYS` and loads it on demand

## The Plans panel

- `plans/` lists the plans and specs in every repository's workspace on this machine from `workspace-list --all --json` (`_lib/plans.js` `loadPlans`; a machine without `workspace-list` reads as outdated with `OUTDATED_TEXT`). Python owns every fact (`ai/lib/workspace/listing.py`, over the frontmatter contract in `ai/lib/core/workspace_docs.py`): status, branch, spec, pr, the title, date, task counts and mtime derived from the file, the worktree that holds the branch, `spec_exists`, `linked_plans`, and a document's `problems`. `_lib/plans.js` `itemsOf`/`rowModel`/`groupsOf` only pair a plan with its spec, word, group by repository and order them (invalid first, then in-progress, approved, draft, parked, then finished by newest). The panel never scans the filesystem or parses a document
- A plan and the spec it names are one row; a spec no plan links is its own row. Rows carry the kind and status as tags, then one muted line (`3 of 10 tasks · branch · #PR · date · updated N ago`); a document that fails the contract is listed with each problem in `statusText('warn')`, never hidden. Shipped and superseded rows are hidden behind Show finished (`shared("plans.finished")`), and folders are the Sessions folder state under `shared("plans.open")`
- Actions: Open session (`_lib/plans_open.js` `openPlanSession`: the branch's target session in the worktree the lister found, started as `pr target session --attach PLAN --attach SPEC`; an open one is brought forward and the row says the documents were not attached; with no worktree or no branch the button is disabled and its tooltip says why), Open plan and Open spec (`openDoc`: `less -R` as a tab labelled `otto.doc=<path>`, so a second click brings that tab forward). A button for a file the row does not have is not drawn. Nothing here edits a document: the frontmatter is the guards' contract (`workspace-doc-check`), and an Edit that breaks it shows up as a problem
- No polling (T1-a): loads on mount, when the panel comes on screen (the same 1 s layout-only watch Sessions uses), on Refresh

## Trying models

- A `Models` popover (`prs/model_picker.js`) sits in the PR detail's action bar and in the Batch form's Options. Choices come from `pr models --json` as an inline searchable list per phase (Configured, Tiers, Enabled in Pi, then by provider); blank / Configured uses the configured model. An expanded phase offers Use for all review phases, which copies that value onto every review phase this picker shows, skipping a phase whose row would be disabled. Free text stays as Custom… and as the fallback when `pr` is older, times out, or returns bad JSON. The set values show as text beside the button. Overrides are per run and session-only: `_lib/model_overrides.js` turns them into `pr --phase-model PHASE=MODEL`, which `pr` validates (unknown phase, bad model, a review phase on a light or Haiku model), so a bad value comes back as that run's own error. Saved models are `otto-workbench config model`, not this UI
- `REVIEW_PHASES` / `BATCH_PHASES` must name phases `pr` knows; `tests/herdr_app_mods_lib_model_overrides.bats` checks them against the registry. Only Review, Re-run, Recover and Batch carry the flags: posting and dismissing run no agent
- A later `pr batch run --continue ID` does not replay Batch form model overrides

## Posting

- Post actions create a draft or publish: Post draft, Post comment, Approve, Request changes, Publish draft. Same-label pairs are never enabled together; the bar draws only enabled actions
- When the PR head has moved since the review, post actions stay hidden and the bar warns `Head moved since the review — re-run` (draft: `Head moved since the draft — re-run`); Re-run stays
- A pending draft shows "draft on GitHub — only you can see it" and offers Publish draft / Approve / Request changes
- Posting needs `review-publish` in that machine's `pr board` `features`; otherwise the buttons say to update `pr` (`Update pr on this machine to post (otto-workbench sync)`)
- Owners: `_lib/actions.js` `POSTS` `actionBarWarn`, `_lib/history.js` `postOf`

## Full screen

- Only the panel copy (mounted with `props.placement === "panel"`) offers it. The layout owns "is full screen": `main` hidden (`_lib/fullscreen.js` `fullscreenState` reads it from `layout()`; a shown node's `hidden` is absent, not `false`). Enter hides `main` and sets the panel to weight 1; exit shows `main` and restores the width saved in `shared("prs.panelPx")`. `_lib/fullscreen_run.js` owns that sequence; the board button and each tab-bar toggle (`_lib/panel_button.js`) call it
- Herdr clamps a node to its `max` even at weight 1, and `layout.resize` takes only `px` or `weight`, so a panel `max` of 900 held full screen to 900px. `workbench.jq` drops the panel's `max` and gives `main` a `min` of 320 instead: the everyday panel still cannot take the terminals, and full screen fills the window
- A render is not re-run by a layout click, but `layout()` read in a `cx.timer.every` callback is current, so anything derived from it is refreshed by a timer, not left to `render`
- herdr's tabs mod shows or hides the panel per space, so a space switch can leave `main` and the panel both hidden. Each tab-bar toggle (`_lib/panel_button.js`) heals that from a one-second timer (`healDue` is the rule) by exiting full screen, exits at startup so the app never opens with the terminals hidden, and its click exits before it hides the panel. `ai/herdr/app/layouts/workbench.jq` mounts `workbench-panel`, `prs-panel`, `queue-panel`, `hosts-panel`, `sessions-panel`, `plans-panel`, `settings-panel` as `panel-body` children (not files or changes) and `workbench-button` in `tabs-row`; the toggle is selected while any workbench child is active
- No Esc to exit: a mod only gets keys when it is focusable

## Workbench hub

- Hub tiles (`HUB_TILES` in `_lib/workbench.js`) open the destination panels; captions are static. Pane headers trail `Workbench › …` (`crumbs`); Workbench goes to the hub. The sticky `workbench-button` stays selected on any destination: hidden → hub, any workbench child → hide
- `settings/` edits machine-wide `models.session` (`otto-workbench config set models.session`) and `models.{deep,standard,light}` (`otto-workbench config model`) on this machine only, using `otto-workbench config models` for current values plus a read-only `keyValue` preview and `pr models --json` (plus `Auto (workbench tiers)` for Session) for choices (`_lib/settings.js`). Picker writes mark the pane dirty without syncing; `Sync` (`otto-workbench ai sync`) applies them

## Design

Read the brand's `DESIGN.md` before changing a view (root `AGENTS.md` § UI and
styling says where), and apply its Do's and Don'ts, Elevation, Shapes and
Components. Each value has one owner, so this section names the owners and
restates none of their contents:

- Colour: `theme()`, which `ai/herdr/app/palettes/otto.toml` fills from the
  brand tokens. To find the field for a brand role, read the palette's
  `[themes.*.colors]` and `ansi` entries for both schemes. Text takes a field
  the palette maps to ink or ink-muted in both, never one mapped to outline,
  which the brand defines as a non-text boundary. Prefer a named field to an
  `ansiN` slot when one carries the role in both schemes.
- Status glyphs and colour fields: `_lib/status.js`. A view never names an `ansiN` slot:
  it reads danger and warn through `dangerColor()` and `warnColor()` in `_ui/ui.js`, and
  diff fills and counts through `DIFF` (`tests/herdr_app_mods_style.bats` holds this)
- Size, spacing, radius and type: `_lib/tokens.js`, which reads the brand's
  values from `_lib/brand.generated.js` (rendered by
  `bin/local/generate-herdr-app-themes`). Text takes one of `TYPE`'s roles,
  applied with `_ui/ui.js` `type()` or `text()`, never a bare size.
- Shape of a control, card, tag, status or label: `_ui/ui.js`, one function per
  `DESIGN.md` component.
- There is no ghost button: a labelled action is an outline `button`, the primary one a `solidButton`, an icon-only one an `iconButton`; a borderless clickable reads as text.
- Buttons follow `DESIGN.md` **button hierarchy**, **confirm**,
  **menu-button**, **back**, **crumbs**, **action-bar**, **icon-button**, the `disabled`
  state and the Layout click-target paragraph. **back** and **crumbs** are not in the same header.
- `tests/herdr_app_mods_style.bats` holds the views to the brand rules a grep
  can see: no hover that changes a border, no `pill`, no ✗ glyph.

Where `DESIGN.md` is silent, keep to those owners rather than inventing a value,
and fix the gap in otto-nation/otto-nation.github.io's `packages/brand/DESIGN.md` directly.

## Loading

- Owners: `_lib/scope.js` `repoStates`, `_lib/load_state.js` `errorsStatus`, `prs/load_status.js`
- Indicators are static glyphs (queued `·`, loading/hydrating `…`, stale `!`, failed `×`): no spin, frames, loop, or CSS animation
- A lane whose data is read on demand carries `status`/`message` from `_lib/board_model.js` (`ready`, `loading`, `error`): until owed has loaded for every shown repo, Has Comments shows `…` in its count slot and "Loading comments…" in an empty body, never "None"; a failed owed read shows `×` and the reason. The lane stays shown while not ready and offers no Batch until it is. Views draw it (`_ui/ui.js` `laneTitle`/`sectionLabel`, `web/public/dom.js` `laneTitle`) and decide nothing
- The header line, progress, and strip appear only after 1s (`LOAD_DELAY_MS`); before that, empty boards stay muted "Loading…"
- `hydrating` and `hydrated: false` come from `pr board`'s listing phase (CI loading in a row's presentation) until its status phase lands

## Run output

- Owner: `_lib/run_output.js` `outputModel` (status kinds from `_lib/status.js`, elapsed via `durationText`, last meaningful line, landed run). The panel auto-opens on a successful launch. Glyphs are static (no spinners). `prs/detail.js` draws one `paneBar`: a status row with the outline cluster (Show/Hide output only when there is output, Open as tab, Hide, View review for a finished review/rerun/recover), one summary line from `line`/`lineKind`, and the tail in `scrollInset` only while open. A finished review/rerun/recover swaps to the landed run (`reviewed_at >= startedMs`); the raw tail stays behind Show output. The running batch step shows the same one-line summary, from a 20-line preview on the existing 3 s timer.

## Checking and installing

- Check an assembled copy, not the source tree: `_herdr_app_install_mods "$tmp"` then `herdr-app check "$tmp/mods/prs"` (source `lib/ui.sh`, `lib/constants.sh` and `ai/herdr/steps.sh` first)
- Install live with `rm -rf ~/.config/herdr-app/mods/prs` then `_herdr_app_install_mods ~/.config/herdr-app`. Never patch the live files; edit the source and reinstall
- A reload briefly reports "no main.js"; `herdr-app status` settles to `"errors": []`

## Screenshots

- `herdr-app shot` races: select the tab (`herdr-app do tab.select --id <id>`), wait 8–10 s, shoot twice, then re-select the user's tab. Repeat if the shot shows another session
- Overlays do not appear in shots
