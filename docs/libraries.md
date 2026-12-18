---
title: Libraries
description: All shared code in lib/ — the modules loaded through the ui.sh facade and those sourced directly.
---
<!-- Generated from docs/libraries.src.md by bin/local/compose-docs — do not edit. -->

# Libraries

All shared code lives in `lib/`. Most modules are loaded through the `ui.sh` facade; some are sourced directly by specific consumers.

Each section below is the module's own header comment, rendered from `lib/` by [`generate-doc-reference`](../bin/local/generate-doc-reference) — so the prose describing a module lives beside the code it describes, and its function table is read out of the file rather than restated here.

A function's Purpose cell is the first paragraph of its doc comment, in full. Rationale that belongs to the implementation rather than the contract goes below a blank comment line, where the reader who opens the file finds it and the table does not carry it.

## Loading

Scripts source `lib/ui.sh` via `git rev-parse --show-toplevel` — depth-independent:

```bash
_SELF="$(readlink "${BASH_SOURCE[0]}" 2>/dev/null || echo "${BASH_SOURCE[0]}")"
. "$(git -C "$(dirname "$_SELF")" rev-parse --show-toplevel)/lib/ui.sh"
```

`ui.sh` is a facade: the modules it sources are the ones marked *Loaded via `ui.sh`* below. Every other module is sourced directly by its consumers. `roots.sh` reaches the facade through `constants.sh`, and is also sourced on its own by consumers that need the roots without the rest of the framework.

## Core Modules

### ai_init.sh

Project AI scaffold — `otto-workbench ai init`. Streams Claude tool-use
progress while `/analyze-project` runs, then writes `.claude/` in the
current git worktree.

Sourced by `bin/otto-workbench`. `cmd_ai_init` is a one-line wrapper.

| Function | Purpose |
|----------|---------|
| `ai_init_run [ --force \| --analyze \| -h \| --help ]` | scaffold `.claude/` in the current git worktree. `--force` re-scaffolds; `--analyze` runs /analyze-project after. Returns rather than exiting so the CLI wrapper can keep the process. |

### branch_state.sh

"Has this branch's work finished?", shared by the cleanup tools.

The answer comes from the issue tracker rather than from git whenever a PR
exists, because git cannot always give one: a branch descending from a
different root has no merge base with the default branch, so `git cherry` and
`git branch --merged` have nothing to compare and report it unmerged forever.
The PR state is the only signal that survives a re-rooted repo.

The lookup asks about the branches the caller names, not about the repo. It
used to page the whole PR history with `gh pr list --limit 1000` and index the
result, which cost a page that grows with every merge to answer about the
handful of branches a machine has worktrees for — and silently stopped being
correct once a repo passed 1000 PRs, since the oldest fell off the page and
read as "no PR at all". A branch nobody asked about is one nobody has to fetch.

One REST request per branch, against the `core` hourly budget. An aliased
GraphQL query would answer every branch for a single point, which is cheaper
on paper and worse here: `gh pr view`, `gh pr list` and every read the review
pipeline makes spend the *graphql* budget, and this runs unattended on every
maintenance cycle, once per registered repo. It has been observed asking its question with graphql exhausted
and core almost untouched, where the batch returns no answer at all — and no
answer means a squash-merged worktree is kept forever, since git alone cannot
see that merge. Nothing else in `bin/` or `lib/` spends core.

The per-branch cost that buys is bounded by what the caller can act on: one
worktree each, a handful per machine.

```bash
declare -A states
branch_pr_states states feat/x feat/y || echo "no tracker available"
echo "${states[feat/x]:-}"   # OPEN | MERGED | CLOSED, or empty
```

Bash-only — the state map is an associative array returned through a nameref.
Sourced directly by scripts that already load `lib/ui.sh` or on its own;
it depends only on `gh` and `jq`.

`ai/lib/gh/client.py` owns "how to talk to GitHub" for Python, with retries and
budget accounting this deliberately does not reach for: its rate-limit ladder
waits up to nine minutes, which inside a `--quiet` janitor is a hang nobody
sees. Nothing owns that question for bash, and the two `gh` calls below are not
yet a reason to build an owner — a third caller would be.

| Function | Purpose |
|----------|---------|
| `branch_gh_available` | whether gh can answer for the current repo. |
| `branch_pr_states ASSOC_ARRAY_NAME BRANCH...` | fill an associative array branch → state for the named branches. |

### commands.sh

Subcommand documentation, declared once per script.

A script lists its commands in a `COMMANDS` array of alternating usage form
and description; the usage text and the dispatcher both read that array, so a
new subcommand cannot ship undocumented. Nested dispatchers use
`COMMANDS_PARENT` (uppercased) arrays, and handler functions follow `cmd_NAME`
at the top level or `cmd_PARENT_CHILD` when nested.

Bash-only — it uses arrays and namerefs.

| Function | Purpose |
|----------|---------|
| `commands_usage [ARRAY_NAME]` | Print formatted command list from a COMMANDS-style array. Auto-aligns description column based on the longest usage form. |

Loaded via `ui.sh`.

### components.sh

Component discovery via convention-based glob patterns.

The single source of truth for finding `steps.sh` files and migration
directories across the workbench. All discovery uses the same two-level glob —
top-level dirs plus one level of nesting — so a new component tier such as
`editors/zed/` is found without an edit here.

Sourced by `migrations.sh` and `install.sh`:

```bash
. "$WORKBENCH_DIR/lib/components.sh"
discover_step_files  _steps_arr    # populates array with steps.sh paths
discover_migration_dirs _dirs_arr  # populates array with migration dir paths
```

| Function | Purpose |
|----------|---------|
| `discover_step_files ARRAY_REF` | Populates the nameref array with paths to all steps.sh files: $WORKBENCH_DIR/*/steps.sh and $WORKBENCH_DIR/*/*/steps.sh |
| `discover_migration_dirs ARRAY_REF` | Populates the nameref array with paths to all migration directories: $WORKBENCH_DIR/*/migrations and $WORKBENCH_DIR/*/*/migrations |

### config.sh

Hand-authored settings, read from YAML — one file per scope, this checkout first.

```bash
wb_config_get "reuse.level"           # value, or nothing
wb_config_get "reuse.level" "full"    # value, or the given default
```

The read is not performed here. `wb_config_get` shells out to `otto-workbench
config get`, which is [`lib/config_cli.py`](../lib/config_cli.py) over
[`ai/lib/config/workbench_config.py`](../ai/lib/config/workbench_config.py) — the typed
owner of these files, and the only thing that knows all three scopes. Bash
used to carry two partial readers of its own and they disagreed with the
loader about the same repo in the same session: the machine profile called a
tracker recorded above a bare repo's worktrees `unset` while the SessionStart
line named it. A bash caller that needs a config value asks that command; a
second reader here is the bug, not a shortcut.

A file nothing can parse still reads as the built-in default, which is what
`load_config_or_default` gives every other reader on the machine — so a
caller's own fallback still applies and a `yq` parse error never lands on
stdout. A key the config surface does not define is refused instead, loudly:
that is a caller asking a question with no answer.

Both filenames, the schema URL and the modeline are declared once in
[`constants.sh`](#constantssh) — as `WORKBENCH_CONFIG_FILE`,
`WORKBENCH_PROJECT_CONFIG_NAME`, `WORKBENCH_CONFIG_SCHEMA_URL` and
`WORKBENCH_CONFIG_HEADER` — and `config.sh` holds functions only. The typed
owner spells those same names a second time for Python, and
`tests/config.bats` fails when a pair drifts. The scope and key tables below
are generated from the dataclass by `bin/local/generate-config-schema`,
alongside [`config.schema.json`](../config.schema.json);
`tests/workbench_config_test.py` fails if the committed schema goes stale.

| Scope | File |
|-------|------|
| Project | `.workbench.yml` at a repo toplevel |
| Container | `.workbench.yml` beside a bare repo's worktrees |
| Global | `config.yml` under the [config root](#rootssh) |

A new config file is born holding one line, the modeline that points an editor's YAML language server at [`config.schema.json`](../config.schema.json):

```yaml
# yaml-language-server: $schema=https://raw.githubusercontent.com/otto-nation/otto-workbench/main/config.schema.json
```

Every key any of them accepts:

| Key | Values | Default |
|-----|--------|---------|
| `reuse.level` | `lite`, `full`, `ultra` | — |
| `reuse.default` | `lite`, `full`, `ultra` | `full` |
| `agent.backend` | `claude`, `pi` | — |
| `agent.thinking` | `off`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max` | — |
| `agent.phases.<phase>.model` | string | — |
| `agent.phases.<phase>.thinking` | `off`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max` | — |
| `agent.pi_extensions` | list of string | `[]` |
| `models.deep` | string | — |
| `models.standard` | string | — |
| `models.light` | string | — |
| `models.session` | string | — |
| `models.backups.deep` | list of string | `[]` |
| `models.backups.standard` | list of string | `[]` |
| `models.backups.light` | list of string | `[]` |
| `context.compact_at` | integer | — |
| `review.effort` | `low`, `medium`, `high` | — |
| `review.self_effort` | `low`, `medium`, `high` | — |
| `review.archive_keep` | integer | `3` |
| `review.once_except` | list of string | `[usemaximum]` |
| `issues.provider` | `linear`, `github`, `jira` | — |
| `issues.team` | string | — |
| `issues.base_url` | string | — |
| `issues.labels` | list of string | `[follow-up]` |
| `github.ssh_over_443` | boolean | `false` |
| `github.host` | string | — |
| `github.owners` | map of string to list of string | `{}` |
| `github.bot_logins` | list of string | `[]` |
| `rebase.regenerate` | list of string | `[]` |
| `rebase.squash` | `auto`, `always`, `never` | `auto` |
| `fix.verify_command` | string | — |
| `fix.verify_timeout` | integer | `900` |
| `fix.verify_progress_interval` | integer | `60` |
| `fix.plan_stage` | boolean | `true` |
| `lint.nesting_scope` | `diff`, `file` | `diff` |
| `wiki.dir` | string | `wiki` |
| `wiki.link` | boolean | `false` |
| `wiki.root` | string | — |
| `batch.pool_max` | integer | `2` |
| `batch.pool_default` | integer | `1` |
| `batch.mem_reserve` | string | `2G` |
| `batch.cpu_pressure_max` | number | `30.0` |
| `batch.mem_pressure_max` | number | `5.0` |
| `batch.watch` | boolean | `false` |
| `batch.watch_interval` | integer | `300` |
| `batch.watch_checkouts` | list of string | `[]` |
| `maintenance.prune.go_cache` | boolean | `true` |
| `maintenance.prune.go_cache_gb` | integer | `15` |
| `maintenance.prune.mise` | boolean | `false` |
| `maintenance.prune.docker` | boolean | `false` |
| `maintenance.auto_tasks.dream.enabled` | boolean | `true` |
| `maintenance.auto_tasks.promote.enabled` | boolean | `true` |
| `maintenance.auto_tasks.retro.enabled` | boolean | `true` |
| `maintenance.auto_tasks.wiki_capture.enabled` | boolean | `true` |
| `maintenance.disk_pct` | integer | `85` |
| `reaper.enabled` | boolean | `true` |
| `reaper.grace_s` | integer | `30` |
| `reaper.max_minutes.lint` | integer | `30` |
| `reaper.max_minutes.go` | integer | `30` |
| `reaper.max_minutes.gh` | integer | `10` |
| `reaper.max_minutes.tasks` | integer | `45` |
| `queue.heavy_repos` | list of string | `[]` |
| `queue.heavy_max` | integer | — |
| `queue.agent_max` | integer | — |
| `queue.stuck_holder_minutes` | integer | `30` |

`<phase>` is one of: `single`, `holistic`, `scout`, `group`, `synthesis`, `disprove`, `fix`, `fix_verify`, `fix_plan`, `fix_implement`, `fix_escalate`, `comments_fix`, `comments_verify`, `comments_triage`, `comments_plan`, `comments_implement`, `comments_escalate`, `ci_fix`, `ci_verify`, `ci_plan`, `ci_implement`, `rebase`, `prepush_fix`, `prepush_plan`, `prepush_implement`, `describe`, `create`, `focus`, `explain`

`agent.pi_extensions` may only be written at container scope: it names code the agent loads, so a repo's own .workbench.yml, read by everyone who clones it, must not supply it, and a machine-wide value would name a path most repos do not have.

`batch.watch`, `batch.watch_checkouts` and `batch.watch_interval` may only be written at global scope: watch runs once per machine on its timer, from no repo in particular, so a repo's value would never be the one it read.

`context.compact_at` may only be written at global scope: both harnesses keep it in machine-wide settings, and Pi takes no per-run override, so a repo's value would never reach Pi.

`fix.verify_command` may only be written at container, project scope: it names a command inside one repo's checkout, which a machine-wide value would point every other repo at.

`fix.verify_progress_interval` may only be written at container, project scope: it paces heartbeats for this repo's own checks, beside the timeout it reports against.

`fix.verify_timeout` may only be written at container, project scope: it bounds this repo's own checks, and the budget that is generous for one repo's selected tests cuts another's off mid-run.

`github.bot_logins` may only be written at global scope: standup inventories PRs across an org from no repo in particular, and a repo's .workbench.yml is read by everyone who clones it — an upstream clone could otherwise silence human reviewers.

`github.host` may only be written at container, project scope: it describes which GitHub instance this repo is served by, which is a fact about the repo rather than the machine — a machine-wide value would key every other repo on this instance too.

`github.owners` may only be written at global scope: it decides which repositories an agent may post to, and a repo's .workbench.yml is read by everyone who clones it — an upstream clone could otherwise declare itself ours.

`github.ssh_over_443` may only be written at global scope: it describes the network this machine is on, never the repo, and a repo's .workbench.yml is read by everyone who clones it.

`lint.nesting_scope` may only be written at container, project scope: whether files are kept under the nesting limit is a fact about one repo, and a machine-wide value would apply that repo's policy to every other.

`maintenance.auto_tasks.dream.enabled`, `maintenance.auto_tasks.promote.enabled`, `maintenance.auto_tasks.retro.enabled`, `maintenance.auto_tasks.wiki_capture.enabled`, `maintenance.disk_pct`, `maintenance.prune.docker`, `maintenance.prune.go_cache`, `maintenance.prune.go_cache_gb` and `maintenance.prune.mise` may only be written at global scope: maintenance runs once per machine on its timer, from no repo in particular, so a repo's value would never be the one it read.

`queue.agent_max`, `queue.heavy_max` and `queue.stuck_holder_minutes` may only be written at global scope: queue concurrency caps match this machine's CPU and memory budget, so a repo cannot raise or lower them.

`queue.heavy_repos` may only be written at global scope: the queue guard decides per machine which repos are admitted, so a repo cannot opt itself in or out.

`reaper.enabled`, `reaper.grace_s`, `reaper.max_minutes.gh`, `reaper.max_minutes.go`, `reaper.max_minutes.lint` and `reaper.max_minutes.tasks` may only be written at global scope: the reaper runs once per machine on its timer, from no repo in particular, so a repo's value would never be the one it read.

`review.once_except` may only be written at global scope: it decides which GitHub owners still require a covering self-review, and a repo's .workbench.yml is read by everyone who clones it.

`wiki.root` may only be written at global scope: it is an absolute path on this machine, which means nothing on any other, and a repo's .workbench.yml is read by everyone who clones it.

Both writers seed the modeline — `wb_config_ensure_file` in bash, `set_value`
in Python — and `yq -i` carries it through every later write, so completion and
enum validation work while the file is hand-edited. A `.workbench.yml` that the
workbench creates for you — recording an answer such as
`issues.provider` — is seeded the same way; paste it in yourself at the
top of one you hand-author. A file that already exists is never seeded: the
modeline is a courtesy on creation, not something sync re-imposes.

Writes go through `otto-workbench config set KEY VALUE` (`--project` for the
repo's own committed file, `--container` for the one above its worktrees),
which is
[`lib/config_cli.py`](../lib/config_cli.py) over `set_value`. It refuses a key
neither this checkout nor the *installed* workbench reads: a checkout can be
weeks behind `main` and still write the file every repo on the machine shares,
and `serde` drops an unknown key on read, so a value recorded under a name the
config has moved off is gone with nothing said at either end. Both surfaces are
consulted because only the installed one can catch a stale writer using a key
that is still valid where it is standing. Hand-editing stays supported — that
is what the modeline is for — but nothing checks the key.

The value is checked against the same schema, and written with the type the
field holds rather than as a string. `serde` restores an int from `"3"` but
refuses a bool from `"true"` on purpose, since `bool("false")` is `True`, so a
boolean quoted into the file is a key that reads back as its default with
nothing said — the write is refused instead.

`otto-workbench config status` reports the read side: every scope in
precedence order with its path and whether the file is there, every key with
the value it resolved to and the file that supplied it, any key a file holds
that the surface does not have, and any key it holds a value the field cannot
be built from. Nothing else answers that — the loader merges the scopes and
returns the result, so an inherited value and a local one are
indistinguishable afterwards, and both a key written under a name nothing
reads and a value nothing can restore are dropped in silence by the loader and
the reader waiting on it alike.

Six layers decide an agent value, highest first:

| # | Layer | Example |
|---|-------|---------|
| 1 | Explicit flag | `--model claude-sonnet-5`, `--effort high` |
| 2 | Phase env var | `WORKBENCH_AI_SCOUT_MODEL` |
| 3 | Global env var | `WORKBENCH_AI_MODEL` |
| 4 | Project config | `<worktree>/.workbench.yml` |
| 5 | Container config | `<container>/.workbench.yml` |
| 6 | Global config | `config.yml` |

Within one file an `agent.phases.<phase>` entry outranks the `agent.*` section
it sits under, and a phase's model entry outranks `models.<tier>` for its tier.
Layers 4 through 6 deep-merge, so a project file that sets one phase keeps
every sibling the layers below it set.

A model no layer names is left to the backend's own default. A model names its
own provider (`xai/grok-4.6`); no setting supplies one to every model.

Layer 5 exists only in the bare-repo worktree layout, where every checkout is
a peer of the bare `.git` inside a container directory — the same directory
`otto-workbench permissions mirror` writes a repo's grants into. It is the
scope for an answer that belongs to the repo but cannot be committed to it: a
worktree file has to be copied into every checkout, is missing from whichever
one `wt switch -c` just cut, and is deleted along with the worktree by `wt
remove`. Ordered by specificity — this checkout, then this repo, then this
machine. A plain clone has no container and keeps exactly two layers.

`wb_config_get` below reads all three, because it does not read them itself —
it asks the loader, which is the only thing that knows layer 5 is there.
`otto-workbench config status` is where all three are visible.

A repo still holding the legacy `.claude/review.yml` is converted to
`.workbench.yml` the first time a review reads its issue tracker; the old file
is left in place, since it is usually tracked in the consumer repo. The
machine-wide files — `reuse-level`, `reuse-default`, `review.yml` — are folded
into `config.yml` by `bin/migrations/20260814-unify-workbench-config.sh`.

| Function | Purpose |
|----------|---------|
| `wb_config_ensure_file [FILE]` | create FILE holding just the modeline, when it does not already exist. |
| `wb_config_split_record RECORD SCOPE_OUT VALUE_OUT DIR_OUT` | the three fields of one `otto-workbench config get` record, assigned to the named variables. |
| `wb_config_get KEY [DEFAULT]` | a dotted config key resolved for the repo the caller is standing in, or DEFAULT when no scope sets it. Returns 1, printing why, when KEY is not one the config surface defines. |
| `wb_auto_task_enabled SKILL` | 0 when SKILL may spawn, 1 when maintenance.auto_tasks.<skill>.enabled is false. SKILL is the skill directory name (wiki-capture); the config key uses an underscore. Missing or unreadable config is enabled. |
| `wb_config_harness_models` | prints, as one JSON object, what the machine-wide `models.*` say Claude Code's and Pi's settings should hold: `.claude` and `.pi`, in the shape `config models` documents in `lib/config_cli.py`. Returns 1, printing why, when the config names a tier it leaves unset or cannot be read. |
| `wb_config_harness_context [LISTING]` | prints, as one JSON object, what the machine-wide `context.compact_at` says Claude Code's and Pi's compaction settings should hold, in the shape `config context` documents in `lib/config_cli.py`. LISTING is a `pi --list-models` listing; without one the Pi half is empty. Returns 1, printing why, when the config cannot be read. |
| `wb_pi_catalogue [PYTHON]` | prints the bounded `pi --list-models` listing on stdout. PYTHON is the interpreter that runs `lib/config_cli.py`; omitted, `python3` on PATH is used. Returns 1, printing why on stderr, when the listing cannot be read. |
| `wb_run_bounded [PYTHON] -- CMD...` | runs CMD through `config_cli.py run-bounded`. PYTHON is the interpreter that runs `lib/config_cli.py`; omitted, `python3` on PATH is used. Returns 1, printing why on stderr, when the command fails or the bound expires. The child's stdout is discarded unless `--relay` is passed before `--`, which streams its output to stderr as it is written. The default tier is REFRESH; pass `--tier NAME` before `--` to pick another bounded tier. |
| `wb_compaction_record HALF` | prints the object HALF (`claude` or `pi`) of $COMPACTION_RECORD_FILE: what the last sync wrote for context.compact_at into that harness's settings. `{}` when nothing was recorded or the file is unreadable, which withdraws nothing. |
| `wb_compaction_record_set HALF JSON` | replaces HALF of $COMPACTION_RECORD_FILE with JSON, leaving the other harness's half as it was. Returns 1 when the file cannot be written. |
| `wb_write_json_file PATH JSON` | replaces PATH with JSON through a sibling temp file, so a sync that dies mid-write leaves the old file whole. 0644, as the settings files it replaces are; mktemp answers 0600. Returns 1, leaving no temp file behind, when the write fails. |

Loaded via `ui.sh`.

### constants.sh

Path and filename constants, auto-derived from the workbench root.

The single source of truth for `WORKBENCH_DIR`, `LOCAL_BIN_DIR`,
`ZSH_CONFIG_DIR`, `CLAUDE_DIR`, `MIGRATIONS_STATE_FILE`, `INSTALL_YML_FILE`,
`INSTALLED_STATE_FILE`, `MAINTENANCE_LAST_FILE`, and every other shared path.

HOME-relative paths work on any machine without any caller setup. Workbench
source paths are derived from this file's own location, so callers never need
to set `WORKBENCH_DIR`, `DOTFILES_DIR`, `SCRIPT_DIR`, or `_AI_DIR`; any caller
may set `WORKBENCH_DIR` before sourcing to override the derived path.

No public functions — constants only. Sources `roots.sh`.

Loaded via `ui.sh`.

### conventions.sh

Git convention constants — single source of truth for commit and PR formatting.

Constants: `COMMIT_TYPES`, `COMMIT_HEADER_MAX_LEN`, `COMMIT_BODY_MAX_LEN`,
`BREAKING_CHANGE_FOOTER`, `BREAKING_CHANGE_FOOTER_ALT`, `NOT_BREAKING_FOOTER`,
`BREAKING_FOOTER_RE`. To add a commit type, append it to
`COMMIT_TYPES` — no other change is needed.

has_breaking_footer is called only by bin/local/check-surface-compat.
git/bin/local/generate-git-rules and git/bin/generate-changelog source the
constants and render them. ai/lib/core/conventions.py parses COMMIT_TYPES=
as text; it does not source this file.

No current caller needs POSIX — every sourcer is bash. The file stays POSIX
(no `[[`, no `<<<`, no pattern-replacement expansion) so the bats cases that
source it under sh keep holding that property.

| Function | Purpose |
|----------|---------|
| `has_breaking_footer MSG` | true when MSG declares a breaking change in its body. |

### discover.sh

Discover printers for installed components, registered scripts, and
scheduled agents (launchd on macOS, systemd user timers on Linux).

Sourced by `bin/otto-workbench`. Reads `_format_interval`, `_SYSTEMD_USER_DIR`,
and `_MAINTENANCE_*` from `lib/maintenance.sh`.

### env.sh

Reading a single variable's value out of ~/.env.local.

Both harness sync paths (ai/claude/steps.sh, ai/pi/steps.sh) resolve model
config the same way: grep the file directly for `export VAR=` rather than the
ambient environment, because the sync that matters most cannot see one —
maintenance/bin/otto-workbench-maintenance runs `otto-workbench sync` from
launchd with nothing but PATH set, so an environment-derived value would be
blanked on every unattended run and restored by hand the next time someone
synced from a terminal.

It has no dependencies beyond ENV_LOCAL_FILE (from lib/constants.sh), so a
caller that has not loaded the facade can source it on its own:

```bash
read_env_local_var GOOGLE_CLOUD_PROJECT
```

| Function | Purpose |
|----------|---------|
| `read_env_local_var VAR` | prints the value ~/.env.local exports for VAR, or nothing if VAR is not exported there. |
| `env_local_has_var VAR` | returns 0 when ~/.env.local carries an active export for VAR, whatever its value. |

Loaded via `ui.sh`.

### files.sh

File operations with idempotency: symlinks, copies, directory operations,
layer merging, and the frontmatter reads that decide where a layered item installs.

Bash-only — it uses `local`, arrays, and the prompt helpers.

| Function | Purpose |
|----------|---------|
| `install_symlink SOURCE TARGET [LABEL] [--no-prompt]` | Creates or updates a symlink at TARGET pointing to SOURCE. LABEL defaults to the basename of SOURCE. |
| `install_file SOURCE TARGET [LABEL]` | Copies SOURCE to TARGET if content differs. Removes stale symlinks at TARGET. Idempotent — no-op if file is already up to date. |
| `install_text TEXT TARGET [LABEL]` | install_file for content held in a variable: writes TEXT to TARGET when it differs, replacing a symlink, and prints the same status line. TEXT is written with one trailing newline, the form a `$(...)` capture of a file compares equal to. |
| `copy_dir SRC DST [GLOB] [--strip-ext] [--prune]` | Copies all files matching GLOB in SRC into DST, preserving filenames. GLOB defaults to '*'. --strip-ext removes the file extension from the display label. --prune removes stale files (or symlinks) in DST whose source counterpart is gone. |
| `symlink_dir SRC DST [GLOB] [--strip-ext] [--prune] [--replace-copies]` | Symlinks all items matching GLOB in SRC into DST, preserving filenames. GLOB defaults to '*'. |
| `normalize_path PATH` | collapses "." and ".." segments out of an absolute path string, purely lexically (the input need not exist). |
| `symlink_raw_target PATH` | resolves a symlink's raw target to an absolute path, lexically, without touching the filesystem. |
| `workbench_symlink_owned PATH COMPONENT` | true when PATH is a symlink pointing at a COMPONENT directory inside the workbench checkout or the override root. |
| `sync_component_bin COMPONENT_DIR` | symlinks extensionless scripts from COMPONENT_DIR/bin/ into LOCAL_BIN_DIR. No-op if bin/ subdirectory is absent. |
| `list_shell_scripts ROOT` | prints every file under ROOT whose *first* line is a shell or bats shebang, one per line, sorted. Skips .git, ignore/, __pycache__, node_modules/, and .py. |
| `pinned_shellcheck_version ROOT` | print the ShellCheck version CI pins for ROOT (without its leading `v`), or nothing when the install action is absent. |
| `installed_shellcheck_version [BIN]` | print the version reported by BIN (default `shellcheck`), or nothing when BIN cannot run. |
| `resolve_pinned_shellcheck ROOT` | print the directory of ROOT's mise-installed pinned shellcheck when PATH carries another version (or none), and exit 0. Exits 1 with no output when PATH already matches, no pin is declared, or mise cannot supply the pinned version. |
| `lint_shell_scripts ROOT` | ShellCheck every script list_shell_scripts prints, in batches of 20. -n 20 is on BSD and GNU xargs; do not add GNU-only -r. |
| `resolve_layers BASE_DIR USER_DIR GLOB RESULT_NAMEREF` | Merges two directory layers into an associative array: basename -> source_path. User dir wins for same-named files. A .disabled sentinel in user dir suppresses both. RESULT_NAMEREF must be a declared associative array in the caller. |
| `resolve_rules RESULT_NAMEREF` | Merges the three rule layers into an associative array: basename -> source path. Later layers win for a same-named file: the repo's defaults, then what workbench-rules generated for this machine, then the operator's override layer. A .disabled sentinel in the override layer suppresses a rule from any of them. RESULT_NAMEREF must be a declared associative array in the caller. |
| `drop_rule_skill_shadows RESULT_NAMEREF` | removes from a resolved rule set every entry whose name is a skill declaring `kind: rule`, and warns naming the file. |
| `rules_layer_roots` | prints the directory each rule layer is resolved from, one per line, so a caller pruning stale installs can tell a link it owns from one an operator made by hand. |
| `is_disabled USER_DIR NAME` | returns 0 if a .disabled sentinel exists. |
| `frontmatter_field FILE KEY` | prints the value KEY carries in FILE's opening YAML frontmatter block, and nothing at all when the key is absent, the file has no frontmatter, or the path does not exist. A block sequence prints one entry per line; an inline value prints as one line. |
| `rule_harness_ok FILE HARNESS` | true when FILE's `harness:` frontmatter list is absent, or is present and names HARNESS. Either YAML list form is accepted, and whitespace, brackets and quotes around the entries are ignored; a list naming nothing at all is false for every harness. |
| `skill_agent SKILL_FILE` | prints the agent name SKILL_FILE's frontmatter declares, and nothing at all for a skill that declares none or for a path that does not exist yet. |
| `install_hook_dispatcher SOURCE_RELPATH TARGET [LABEL]` | Writes a thin dispatcher script that execs the hook from the current worktree. Unlike symlinks, dispatchers resolve at runtime — so worktrees always run their own branch's version of the hook, not main's. |
| `apply_config_patch FILE OLD NEW` | Replaces OLD with NEW in FILE if OLD is present. Idempotent — no-op if already patched or if FILE does not exist. Assumes OLD and NEW do not contain the \| character. |

Loaded via `ui.sh`.

### git_layout.sh

The bare-repo worktree layout, as git names it — bash half.

A repository is one thing and its checkouts are several: `wt-init` and
`worktrunk` produce a container holding a bare `.git` with every worktree as a
peer, and a worktree comes and goes with `wt switch` and `wt remove` while the
repository stays. Anything recorded about the repository rather than about one
branch therefore needs a name the checkouts share, and
`git rev-parse --git-common-dir` is it: every worktree of one repository
resolves it to the same directory, and two repositories never share one.

```bash
. "$LIB_SRC_DIR/git_layout.sh"
git_shared_dir /path/to/worktree     # → /path/to/container/.git
```

`lib/git_layout.py` is the Python half and answers the
neighbouring question — the *container*, the shared git dir's parent, and
deliberately nothing for an ordinary clone whose parent belongs to somebody
else. This one is total, because the caller here wants an identity rather than
a directory to write into, and `/repo/.git` is a perfectly good identity.
`tests/projects_agreement.bats` cross-validates the two.

`bin/resolve-worktree` owns the other direction — container → the worktree it
stands in for.

The hooks in `git/hooks/` ask the same question of their own repository and
deliberately do not come here. `git_shared_dir` clears the git environment and
re-discovers from a directory, while the repository a hook answers for is the
one git named in the environment it exported: `git --git-dir=X --work-tree=Y
commit` runs a hook in Y with `GIT_DIR` set to X, and discovery from Y finds no
repository at all — or, worse, whichever one happens to enclose it. A hook is
the one caller that must leave the environment alone, so it asks
`git rev-parse --git-common-dir` itself.

| Function | Purpose |
|----------|---------|
| `git_shared_dir DIR` | the shared git directory DIR's repository uses, resolved to a physical path. Non-zero and silent when git cannot answer for DIR. |
| `git_bare_container DIR` | the bare-repo container DIR's repository sits in, printed; non-zero and silent when DIR is not in that layout. |

### git_remote.sh

The remote, its default branch, and whether a branch exists on it.

One ladder for "which branch is trunk". Sourced by the global pre-push hook
(`git/hooks/pre-push`), this repo's own pre-push hook
(`git/hooks/pre-push-workbench`), and the surface-compatibility gate
(`bin/local/check-surface-compat`). Without it, each spelled `main` as a
literal or walked `origin/HEAD`, `origin/main`, `origin/master` by hand, so a
`master` repo got a different answer depending on which one asked.

Two contracts, deliberately separate. `resolve_default_branch` always answers,
because a caller printing a hint needs a name even when it is a guess.
`default_base_ref` refuses to answer unless the ref is really there, because a
caller about to diff against it turns a wrong guess into a failure with
somebody else's error message on it.

It has no dependencies, so a caller that has not loaded the facade can source
it on its own — which the global pre-push hook does, so a push does not load
the rest of the workbench:

```bash
. "$WORKBENCH_DIR/lib/git_remote.sh"
base="$(default_base_ref)" || base=""
```

Every function takes the repository directory as its last optional argument,
defaulting to `.`. `git -C .` is the cwd, so a caller that has already changed
directory passes nothing and reads exactly as it did before. A positional and
not a `-C` flag, so no bash array is needed to pass it on — see below.

POSIX only as a kept guarantee, not a current need: every caller is bash
(`git/hooks/pre-push`, `git/hooks/pre-push-workbench`,
`bin/local/check-surface-compat`). tests/git_remote.bats sources it under
dash so a bashism cannot land silently. So no `[[`, no `<<<`, no arrays,
no pattern-replacement expansion.

| Function | Purpose |
|----------|---------|
| `resolve_default_branch [DIR]` | Resolves the remote's default branch and prints the name to stdout. DIR is the repository to ask, defaulting to the current directory. Always answers. |
| `remote_branch_ref_exists BRANCH [DIR]` | True when BRANCH has a remote-tracking ref under $GIT_REMOTE (refs/remotes/$GIT_REMOTE/BRANCH) in DIR, which defaults to the current directory. |
| `default_base_ref [DIR]` | Prints "$GIT_REMOTE/<default branch>" for DIR (default: the current directory) when that remote-tracking ref resolves, and returns 1 without printing when it does not. |

### gitenv.sh

The inherited git environment, and how to stop it choosing the repository.

git reads GIT_DIR ahead of the directory `-C` moved to, and GIT_INDEX_FILE
ahead of the index inside it. A script that takes a repository path from its
caller is therefore answered by whatever repository the environment names, not
by the one it was given — and the answer looks entirely ordinary. The pre-push
hook exports GIT_DIR, so every gate under `bin/local/` that accepts a path runs
in exactly that situation.

It has no dependencies, so a caller that has not loaded the facade can source
it on its own:

```bash
git_env_clear          # then `git -C DIR ...` really means DIR
```

| Function | Purpose |
|----------|---------|
| `git_env_clear` | drop every git environment override inherited from a caller, so that `git -C DIR` and repository discovery both answer for DIR. |

Loaded via `ui.sh`.

### heavy_commands.sh

Classify a process as one of the workbench's heavy commands.

The list is the single owner of those names. A process matches by
executable basename, or as a Python interpreter invoked with `-m tasks`
as whole arguments:

```bash
HEAVY_COMMANDS                  # golangci-lint go gh tasks
heavy_command_name COMM ARGS    # the heavy name, or nothing
```

`heavy_command_name` always returns 0 and prints nothing when the process
is not heavy, so a caller that wants the raw comm supplies it:

```bash
name=$(heavy_command_name "$comm" "$args")
name=${name:-$comm}
```

| Function | Purpose |
|----------|---------|
| `heavy_command_name COMM ARGS` | the heavy command name, or nothing. |

### install.sh

Component discovery, selection, and execution — the shared half of the install
flow, so bootstrapping a machine and `otto-workbench install` walk the same
steps.

Sourced by the top-level `install.sh` and by `bin/otto-workbench`. Requires
`ui.sh` first, which provides the constants, prompts, and file helpers. See
[Execution Flow — Install Flow](execution-flow.md#install-flow).

| Function | Purpose |
|----------|---------|
| `update_path_in_shell_rc` | appends ~/.local/bin to PATH in the user's shell rc file (~/.zshrc or ~/.bashrc) if the entry is not already present. No-op on unsupported shells. |
| `platform_supported PLATFORMS` | returns 0 if the current OS matches PLATFORMS. PLATFORMS is a space-separated list of: macos, linux. Empty or "all" means always supported. |
| `validate_components REGISTRY` | lightweight fast-fail guard before any side effects run. Checks only that registered components exist on disk and that no setup.conf is orphaned. |
| `discover_components REGISTRY` | reads component metadata in registry order. Populates COMPONENT_DIRS, COMPONENT_LABELS, COMPONENT_DESCS, COMPONENT_PLATFORMS. |
| `select_components` | presents a numbered menu and populates SELECTED_COMPONENTS. Platform-incompatible components are silently skipped. With --all flag or empty selection, all eligible components are selected. Components with `depends` in setup.conf have their deps auto-included and re-sorted into install.components order so deps always run before dependents. |
| `run_components` | executes setup.sh for each selected component. If setup.conf defines a `check` command, runs it first; skips the component if it exits 0. DOTFILES_DIR is exported so check commands can reference it. |
| `resolve_known_components` | builds lookup sets of all known core and optional component names. Populates KNOWN_CORE_COMPONENTS and KNOWN_OPTIONAL_COMPONENTS. |
| `validate_install_targets TARGETS...` | checks that every target is a known component. |
| `discover_core_components` | finds core component dirs and their descriptions. Populates the nameref arrays with dirs and descriptions. |
| `select_core_components RESULT_ARRAY DIRS_ARRAY DESCS_ARRAY` | presents selection menu for core components. Reads INSTALL_ALL, INSTALL_TARGETED, INSTALL_TARGETS from caller. |
| `run_core_component COMPONENT` | runs the install or sync function for a core component. |
| `parse_install_flags ARGS...` | parses --all, --remove NAME and component targets. Sets INSTALL_ALL, INSTALL_TARGETS, INSTALL_TARGETED and INSTALL_REMOVE in caller's scope. --remove is repeatable. |
| `remove_selected_tools COMPONENT NAME...` | drops each NAME from COMPONENT's recorded tool selection (`<component>.tools`) so sync stops setting it up. The removal is remembered, so a later install does not offer it as a new tool. Files the tool already installed stay where they are. Refuses, changing nothing, when any NAME is not in that selection. |
| `print_install_summary` | prints the final "All done" screen with a consolidated file listing, editable configs, and per-component summaries. |

### maintenance.sh

Maintenance scheduling on both platforms — launchd agent on macOS, systemd
user timer on Linux. Records each cleanup cycle and prints it from
`maintenance status`.

Callers must load lib/config.sh (`wb_write_json_file`, `wb_config_get`) and
lib/portable.sh (`fs_used_pct`). `bin/otto-workbench` already loads both
through `ui.sh`; the maintenance script sources them explicitly.
`lib/discover.sh` reads its globals (`_MAINTENANCE_*`, `_SYSTEMD_*`,
`_format_interval`).

| Function | Purpose |
|----------|---------|
| `maintenance_refresh_schedule` | re-installs an installed maintenance schedule whose files no longer match what the templates render, keeping its interval. A repo that moved leaves the schedule naming a path that no longer exists, and a template change otherwise reaches a machine only through `maintenance start`. Called by sync. A machine with no schedule installed is left without one, and a plist launchd has not loaded is corrected but not started. Skipped when sync runs inside the launchd job itself: reloading the job would end the run in progress, and a job that is running found its program. Non-fatal: always returns 0. |
| `maintenance_cleanup_record SWEEP_LINE PRUNE_LINE` | records one cleanup cycle and prints `Cleanup: SWEEP_LINE PRUNE_LINE`. |
| `maintenance_cleanup_status` | prints home disk use and the last cleanup line. |

### migrations.sh

Migration framework with state tracking.

Migration files live in `<component>/migrations/YYYYMMDD-slug.sh` and define a
single idempotent function named `migration_YYYYMMDD_slug` — dashes replaced
with underscores. Such a function returns 0 when it changed something,
`MIGRATION_NOOP` when it found nothing to do, `MIGRATION_DEFERRED` when the
target it converts does not exist yet, and anything else to fail. A change and
a no-op are recorded and never revisited; a deferral and a failure are retried
on the next sync, the deferral silently.

State file: `$MIGRATIONS_STATE_FILE` — `migrations.applied` under the [state
root](#rootssh). One line per applied migration; for a migration marked
`# checkout-scoped:` or `# repo-scoped:`, one line per target instead — the
key, a tab, and the target. A checkout-scoped migration's target is a work
tree from the [project registry](#projectssh) and a repo-scoped one's is the
shared git dir every work tree of a repo has in common, so removing a worktree
costs the first an entry and the second nothing. Stale entries, pointing at
migration files that have since been removed, are pruned automatically. See
[Execution Flow — Migrations](execution-flow.md#migrations).

```bash
. "$WORKBENCH_DIR/lib/migrations.sh"
run_all_migrations              # discover and run across all components
run_component_migrations DIR    # run for a single component directory
```

| Function | Purpose |
|----------|---------|
| `run_component_migrations DIR` | Discovers DIR/migrations/*.sh, skips already-applied migrations, sources and runs each function, and records success. Failed migrations are not recorded and retry on the next run. Migrations must be idempotent. |
| `adopt_legacy_workbench_root` | Move a pre-split ~/.config/workbench to whichever roots now own its contents. No-op once the legacy root is gone, or when a root still resolves to it. |
| `run_all_migrations` | Adopts the legacy root, backfills and prunes the project registry, records each repo's identity, prunes stale state, then runs every component's migrations. |

### output.sh

Output helpers — colors, logging, and portable sed.

Works in both bash and zsh, so it uses no bash-only features: the zsh
component's own scripts source it, and the facade sources it outside the
bash-only guard for that reason.

The color variables — `BOLD`, `GREEN`, `BLUE`, `YELLOW`, `RED`, `CYAN`, `DIM`,
`NC` — are exported alongside the functions for callers that format their own
output.

| Function | Purpose |
|----------|---------|
| `sed_i EXPRESSION FILE` | portable in-place sed (macOS and Linux). |
| `indent PREFIX` | copy stdin to stdout with PREFIX at the start of every line. PREFIX is written literally, so it is spaces for a nested block of output and a marker word for a machine-readable one. |
| `info MESSAGE` | blue info message with an arrow. |
| `success MESSAGE` | green success message with a checkmark. |
| `warn MESSAGE` | yellow warning; also logged to WORKBENCH_INSTALL_LOG. |
| `err MESSAGE` | red error to stderr; also logged to WORKBENCH_INSTALL_LOG. |
| `title TEXT` | bold blue section header. |
| `skip [label]` | print a skip line with optional label |
| `print_version SCRIPT_NAME [COMPONENT_KEY]` | print tool and workbench version. Reads from .github/.release-please-manifest.json in WORKBENCH_DIR. |
| `sync_header LABEL` | section header for sync steps. Suppressed during sync. |
| `summary_section LABEL` | cyan section header for summaries. Suppressed during sync. |
| `summary_ok MESSAGE` | indented success line. Suppressed during sync. |
| `summary_warn MESSAGE` | indented warning; logged instead of printed during sync. |
| `summary_err MESSAGE` | indented error line. Printed even during sync. |
| `summary_info MESSAGE` | indented dim detail line. Suppressed during sync. |

Loaded via `ui.sh`.

### overrides.sh

User-override helpers for AI agents, skills, and rules — list, copy, disable,
enable, and status against the defaults under the workbench tree.

Sourced by `bin/otto-workbench`. Reads path constants (`USER_*`, `CLAUDE_*`,
`SKILLS_*`, `GUIDELINES_*`) and colour vars from `lib/ui.sh`; nothing from
CLI-local state.

### owners_check.sh

Runs ai/lib/cli/owners_check.py for the global commit-msg and pre-push hooks.

Sourced on its own, with no dependencies, for the reason lib/git_remote.sh
gives: a hook that runs in every repository on the machine must not load
the whole workbench to answer one question.

```bash
. "$_workbench/lib/owners_check.sh"
owners_check_hook "$_workbench" --message-file "$1" --cwd "$PWD" || exit 1
```

| Function | Purpose |
|----------|---------|
| `owners_check_hook WORKBENCH ARGS...` | runs owners-check with ARGS; returns 1 only on a refusal. Stdin is passed through to python (pre-push redirects the captured ref lines). |

### packages.sh

Package manifests — the Brewfiles under packages/ and the install identity
their trailing annotations declare. One line owns each package: its formula,
how it installs without Homebrew, and the binary it provides.

Annotation grammar, after `#` on a brew line, `;`-separated:
  mise: SPEC | linux: system | macos-only | git: URL   (exactly one disposition)
  cmd: BIN                                             (optional)
Cask lines are implicitly macos-only.

| Function | Purpose |
|----------|---------|
| `package_manifests OUT` | fills array OUT with every *.Brewfile under $PACKAGES_DIR, recursively, sorted. |
| `package_lookup NAME OUT` | fills assoc OUT with the manifest entry for NAME (full formula or its short name) plus OUT[manifest]. Returns 1 when NAME is in no manifest under $PACKAGES_DIR. |
| `package_entries FILE OUT` | fills array OUT with FILE's short names in order. |
| `packages_use_bundle` | 0 when package stacks install with `brew bundle`: macOS with Homebrew on PATH. Everywhere else stacks install entry by entry through install_package, which still prefers Homebrew (Linuxbrew) where it exists but skips the macOS-only entries and casks a Linux brew cannot install. Reads `uname -s` rather than $OSTYPE, which bash sets itself and a caller cannot vary. |
| `install_package NAME [--version V]` | installs the manifest package NAME with Homebrew where it exists and otherwise with mise (`mise use -g SPEC[@V]`), bootstrapping mise first when neither is present. A Homebrew install that fails falls back to mise when the entry has a mise spec and mise is already installed. A spec handed to mise gets its backend's prerequisite installed first (MISE_BACKEND_PREREQS: uv for `pipx:`), and is not attempted when that fails. Skipped when the entry's binary already runs; a mise shim with no active version does not count. Returns 1 when NAME is in no manifest, has no mise spec on a machine without Homebrew, or the install fails; 2 on a usage error, including --version on a spec that already contains '@'. |

Loaded via `ui.sh`.

### portable.sh

Machine readers that work on both userlands.

GNU coreutils and BSD spell the same values differently — `stat` takes
different format flags, and the load average comes from `/proc/loadavg` on one
and `sysctl vm.loadavg` on the other. Each reader here tries both forms so no
caller has to branch on the platform. For `stat` that is also enforced:
nothing outside this module calls it with a format flag, and
`bin/local/validate-stat-portability` fails the build when something does. A
hand-rolled fallback prints a filesystem report before failing on GNU, which
has already broken CI once; the header on `_stat_field` has the details.

It has no dependencies, so a caller that has not loaded the facade can source
it on its own:

```bash
file_mtime PATH   # modification time, epoch seconds
file_birth PATH   # birth time, epoch seconds (0 where the FS has none)
file_mode  PATH   # permission bits, octal — e.g. 644
load_average      # one-minute load average, e.g. 3.72
iso_to_epoch TS   # ISO 8601 UTC timestamp to epoch seconds
cpu_count         # CPUs the machine reports, e.g. 18
fs_used_pct PATH  # used percent of PATH's filesystem, digits only
```

Each prints nothing and returns 1 when neither form resolves the value, so
callers that want a default supply it themselves:

```bash
ts=$(file_mtime "$f") || ts=0
```

| Function | Purpose |
|----------|---------|
| `file_mtime PATH` | modification time in epoch seconds. |
| `file_birth PATH` | birth (creation) time in epoch seconds. Prints 0 on filesystems that do not record one; callers must treat 0 as "unknown". |
| `file_mode PATH` | permission bits as an octal string, e.g. 644. |
| `load_average` | the machine's one-minute load average, as the kernel spells it. |
| `iso_to_epoch TIMESTAMP` | an ISO 8601 UTC timestamp (`2026-09-09T16:15:52Z`) in epoch seconds. |
| `cpu_count` | how many CPUs the machine reports, as a decimal string. |
| `fs_used_pct PATH` | used percent of the filesystem PATH sits on, digits only. |

Loaded via `ui.sh`.

### projects.sh

The repos on this machine that use otto-workbench.

State file: `$PROJECTS_REGISTRY_FILE` — `projects.registry` under the [state
root](#rootssh), one absolute path per line with `#` comment lines. Text rather
than YAML for the reason `migrations.applied` is: every write is an append and
every read is a scan, and YAML would pay a `yq` fork on each of them. The
filename is declared once, in [`constants.sh`](#constantssh), and this file
holds functions only.

A line is a work-tree path, optionally followed by a tab and the repo identity
every worktree of that repo shares — the realpath of its `--git-common-dir`.
Only `record_project_repo_ids` writes that second field, from the sync;
registration stays fork-free, so a line arrives bare and is resolved later.
Everything that matches a line compares the path ahead of the tab.

Membership means a workbench command actually ran in a repo. Nothing scans for
candidates — the two consumers that used to, the machine profile generator and
the checkout-scoped migrations, each carried their own guessed-at list of git
roots and a depth limit, so a repo cloned anywhere else was invisible and the
migration recorded itself applied all the same. Registration is an observation,
so it can only ever be late; `otto-workbench projects add` is what covers a
repo that joined after something needed to see it.
`record_project_repo_ids` is the sync-time step that gives each of those lines
the repo identity behind it, which is how work that belongs to a repo rather
than to a checkout is done once — see [Execution Flow —
Migrations](execution-flow.md#migrations). The registrations are:

| Caller | Where the root comes from |
|--------|---------------------------|
| Claude's SessionStart hook (`reuse-session-start`) | already resolved for the ceiling scan |
| `pr` | `ctx.worktree_root` |
| `otto-workbench ai init` | the repo being scaffolded |
| `otto-workbench projects add [DIR]` | by hand, for a repo that uses neither |

`project_register` does no discovery of its own and forks nothing: every caller
has a resolved work-tree root in hand. A path under `$TMPDIR`, `/tmp`,
`/var/folders`, or the workbench's own state or cache root is refused — `bats`
builds throwaway repos there and runs validators and pre-commit hooks inside
them. The `/private` twins of the temp roots are listed too, because callers
hand over a path `git rev-parse --show-toplevel` already resolved and those two
are symlinks into `/private` on macOS. A bare repo's container is refused as
well, holding worktrees rather than being one. `PROJECTS_EXCLUDED_PREFIXES` is
assignable so a test can register the repos it builds, which are all temporary.

Reads drop entries whose directory is gone, so a work tree removed between
syncs is invisible to every consumer the moment it goes. The sync makes that
drop permanent — `run_all_migrations` calls `project_prune` before it walks the
file — so the registry tracks the repos the machine has rather than every one
it has ever had. Read-time filtering alone keeps a dead line from being seen,
not from being stored: on a machine that cuts and removes worktrees as a matter
of routine the file grows without bound, and every read pays a stat per dead
line forever. `otto-workbench projects prune` is the same drop on demand.

Nothing is held back for a work tree that is merely unreachable — one on an
unmounted volume — because no reader distinguishes the two either: such a path
is already absent from `otto-workbench projects list`, from the machine
profile, and from every migration sweep, so keeping its line buys nothing it
does not already have. Losing it costs the append that the next workbench
command run in that repo makes anyway.

Repeats are dropped on read for a related reason: registration is an
append guarded by a membership check rather than a lock, so two workbench
commands starting in one repo at the same moment can each read "absent" and
each append. Absorbing that where it is read costs nothing; a lock would tax
every hook to prevent a duplicate line.

`otto-workbench projects forget DIR` canonicalises `DIR` before matching —
entries are stored as `git rev-parse --show-toplevel` returned them, and the
comparison is an exact string, so a relative path, one holding `..`, one
reaching through a symlink, or one naming a subdirectory of the repo all have
to arrive in that form or a valid request reads as "not in the registry". A
directory that is already gone can only be normalised lexically, which is the
right answer for it: whatever entry it matches was written while it still
existed.

`seed_project_registry` backfills the repos that predate the registry, once per
machine, from the `.projects` map in `~/.claude.json` — an observation Claude
Code wrote, not another guess at where repos live. Each key is a session cwd,
so `_project_seed_roots` turns one into a work-tree root: `git rev-parse
--show-toplevel` for a normal checkout, and for a bare-repo container — a
directory that refuses `--show-toplevel` outright — the worktree checked out on
the branch the container's HEAD names, the same choice `WORKBENCH_STABLE_DIR`
makes. A container's feature worktrees are deliberately left out: they come and
go, each would be a row of its own everywhere the registry is read, and any
still around registers itself the next time a workbench command runs in it.

A `# backfilled from <path>` line inside the file records that the backfill
ran: the Python half creates the file the first time `pr` registers anything,
so a backfill keyed on the file's existence would be skipped forever on a
machine that used a tool before it next synced. Without `jq` it writes no
marker and returns — no candidates for want of a reader is indistinguishable
from a machine that has none, and recording the marker on that reading would
retire the backfill before it ever ran. It is called from `run_all_migrations`
ahead of the framework rather than written as a migration, for the reason
adoption is — see [Execution Flow —
Migrations](execution-flow.md#migrations).

[`ai/lib/config/workbench_projects.py`](../ai/lib/config/workbench_projects.py) is the Python
half — the SessionStart hook and `pr` register through it, against the same
file in the same shape. It raises nothing: registration is a side effect of a
command run for some other reason, and a hook that died on an unwritable state
file would cost a session for a bookkeeping entry. The filename is declared
once in [`constants.sh`](#constantssh) as `PROJECTS_REGISTRY_NAME` and once in
`workbench_paths.py`; `tests/workbench_roots.bats` fails when the two drift,
and `tests/projects_agreement.bats` cross-validates the halves against one file.

| Function | Purpose |
|----------|---------|
| `project_register DIR` | record DIR as a repo that uses the workbench. |
| `project_registered` | print every registered repo that still exists, one per line. |
| `project_forget DIR` | drop DIR's entry. Returns 1 when it had none. |
| `project_prune` | drop entries whose directory is gone, and repeats. Prints how many went. |
| `memory_orphans` | every memory directory whose repo has left the registry, one `<key>\t<file count>` line each. |
| `project_repo_id DIR` | the identity DIR's repository keeps across its worktrees. |
| `project_repo_label REPO_ID` | the directory REPO_ID's repository lives at. |
| `project_repo_relative REPO_DIR WORK_TREE` | WORK_TREE named by the part of its path REPO_DIR has not already said, for a display that lists a repo's work trees under the repo's own row. |
| `project_repo_worktrees` | every registered work tree, under the repo it belongs to. Prints `<repo id><TAB><work-tree path>` — the reverse of a registry line, which is `<path><TAB><id>` — with a repo's work trees consecutive, repos in the order the registry first names one of theirs and each repo's work trees in registry order. Both production callers pipe this through `sort`, which reorders the repos alphabetically by id but leaves each repo's work trees consecutive underneath it. |
| `project_repo_leaders` | one registered work tree per repo, with its repo id. Prints the same `<repo id><TAB><work-tree path>` line `project_repo_worktrees` does, keeping the first of each repo's — so the first surviving work tree of each repo wins. The path is what a caller working per repo runs against, and the id is what it records the result under. |
| `record_project_repo_ids` | give every registry line the repo identity it lacks. |
| `seed_project_registry` | backfill the repos that predate the registry, once. |

Loaded via `ui.sh`.

### prompts.sh

User interaction: confirmations, menus, and config reading.

Bash-only — `read -n 1` behaves differently in zsh.

| Function | Purpose |
|----------|---------|
| `confirm "msg"` | [Y/n]; returns 0 for yes (default), 1 for no |
| `confirm_n "msg"` | [y/N]; returns 0 for yes, 1 for no (default) |
| `confirm_step RESULT_VAR MSG` | [Y/n/a]; writes "yes", "no", or "all" to RESULT_VAR. "a" means accept this step and all remaining steps without prompting. |
| `prompt_overwrite FILE` | warns that FILE already exists and presents a single combined prompt. [o]verwrite / [b]ackup and overwrite / [s]kip (default: skip) Creates a .backup copy before overwriting when b is chosen. Returns 1 if the user skips, 0 if they choose to overwrite (with or without backup). |
| `select_menu RESULT_VAR COUNT [--default all\|skip\|require] [--single]` | Displays a numbered selection prompt and writes the result back to RESULT_VAR. Validates input against 1..COUNT; warns and ignores out-of-range numbers. 0 always means explicit skip regardless of --default. |
| `installed_mark STATE_KEY ITEM` | prints " (installed)" when ITEM is in the state list at STATE_KEY, and nothing when it is not or STATE_KEY is empty. |
| `installed_hint STATE_KEY` | tells the operator that a pick only adds to the selection at STATE_KEY (`ai.tools`, `editors.tools`), and names the command that removes a tool from it. |
| `select_subdirs RESULT_VAR PARENT_DIR PROMPT [--installed STATE_KEY] [SELECT_MENU_OPTS...]` | Discovers subdirectories in PARENT_DIR that contain setup.sh, presents a numbered menu with PROMPT, and writes space-separated selected names to RESULT_VAR. `--installed STATE_KEY` marks each entry already in that state list and says how to remove one; any other argument is forwarded to select_menu (e.g. --default all, --single). Returns 1 if no subdirectories are found. |
| `conf_get FILE KEY` | reads a key = value line from a KEY = VALUE config file. Returns the trimmed value, or empty string if the key is not found. |

Loaded via `ui.sh`.

### queue_worker.sh

The otto-queue worker's supervisor units — a launchd agent on macOS; a systemd
user service and the workbench.slice hierarchy its jobs run in on Linux. The worker is
`otto-queue worker` (ai/lib/otto_queue/worker.py): `otto-queue submit` starts
it on demand and it exits when idle.

Sourced by `bin/otto-workbench` after `lib/maintenance.sh`, whose stable
checkout (`_maintenance_run_dir`), user unit directory and log directory it
shares. Unit names match `ai/lib/otto_queue/supervisor.py`.

| Function | Purpose |
|----------|---------|
| `queue_worker_refresh` | installs the otto-queue worker's supervisor units, or brings them to what the templates render for the stable checkout. Called by sync. Never starts, stops or restarts a running worker: maintenance runs as a queue job, so the sync calling this usually runs inside the worker. Linux: writes the service and the workbench slice hierarchy, reloads the manager and enables the service for the boot drain. macOS: loads a missing agent, re-renders an unloaded one without starting it, and reloads a changed loaded one only while the worker is idle. Non-fatal: always returns 0. |

### replay_audit.sh

Runs ai/lib/rebase/replay_audit.py for the global commit hooks.

Two hooks reach the same audit — `prepare-commit-msg` refuses a conflict
resolution that throws away changes, `post-rewrite` reports commits a rebase
dropped with their changes — and this is the one place that knows how to
start it. Sourced on its own, with no dependencies, for the reason
lib/git_remote.sh gives: a hook that runs in every repository on the machine
must not load the whole workbench to answer one question.

```bash
. "$_workbench/lib/replay_audit.sh"
replay_audit "$_workbench" commit || exit 1
```

| Function | Purpose |
|----------|---------|
| `replay_audit WORKBENCH SUBCOMMAND [ARGS...]` | runs the audit for SUBCOMMAND (`commit` or `rewritten`); returns 1 only on a refusal. |

### roots.sh

The four user-level roots the workbench writes to, each resolved through the
same chain:

```
WORKBENCH_<ROOT>_DIR  →  XDG_<ROOT>_HOME/workbench  →  built-in default
```

| Constant | Holds | XDG rung | Default |
|----------|-------|----------|---------|
| `WORKBENCH_CONFIG_DIR` | Hand-authored settings: config.yml, overrides/ | `XDG_CONFIG_HOME` | `~/.config/workbench` |
| `WORKBENCH_STATE_DIR` | Generated, machine-local data: reviews/, trail/, usage/, install.yml, migrations.applied | `XDG_STATE_HOME` | `~/.local/state/workbench` |
| `WORKBENCH_CACHE_DIR` | Recomputable data, safe to delete at any time: vertex-quota/ | `XDG_CACHE_HOME` | `~/.cache/workbench` |
| `WORKBENCH_DATA_DIR` | Authored data the workbench cannot regenerate: wiki/ | `XDG_DATA_HOME` | `~/.local/share/workbench` |

`install.yml` sits under state despite the name: `lib/state.sh` owns every
write to it, and it is what the old `installed.components` file migrated into.
It records what a sync found or installed, not anything a user chose to type.

Machines set up before the split keep everything in `~/.config/workbench`.
`adopt_legacy_workbench_root` in [`lib/migrations.sh`](../lib/migrations.sh)
carries that directory across on the next sync, entry by entry, and runs ahead
of the migration framework because `migrations.applied` is one of the files it
moves. Nothing falls back to the old path once it has run — the adoption is the
entire compatibility story.

Routing is by name and spelled out in three branches, not two plus a
fallthrough: `_LEGACY_CONFIG_ENTRIES` goes to the config root,
`_LEGACY_UNCLAIMED_ENTRIES` is skipped and left in the legacy root, and
everything else goes to the state root. That last default is deliberate — the
inventory behind the split found state files no manifest written in advance had
listed — but it must not also absorb a name no root holds any more: adoption
runs before any migration reads its bookkeeping, so an entry a completed
migration deleted on purpose (`logs/`, for one) would come back with nothing
left to take it out again. Adding one to the unclaimed list is the fix whenever
a migration prunes a top-level name from a root.

A file the new root already holds is normally kept on both sides and warned
about rather than clobbered. The exception is the append-only ledgers —
`trail.jsonl` and `usage/*.jsonl` — which are concatenated instead: their only
writers open them in append mode, and `otto-log` sorts every record by `ts`
after loading, so one history split across two files reassembles either way.
The rule is keyed on those names, not on the `.jsonl` extension, because the
review artifacts (`session.jsonl`, `post.jsonl`, `*.holistic.jsonl`) are
whole-file writes whose convention is prior-content-first.

Sourcing this file twice in one process is routine — `ui.sh` reaches it through
`constants.sh`, and `registries.sh` loads it on its own — so each root is
resolved afresh every time rather than the first source winning forever. A root
a caller named stays put across those re-sources; a root this file derived
re-derives, which is what lets a caller change `HOME` and get the roots that go
with it. Without that, a test sandboxing `HOME` wrote its settings file to the
sandbox and its manifest to the machine's real state root, because `CLAUDE_DIR`
re-derives from `HOME` and `WORKBENCH_STATE_DIR` did not.

Its own module rather than part of `constants.sh` because two other consumers
need the roots without the rest: the `otto-ai-tools` tarball ships `roots.sh`
alongside its own `ui.sh` facade (see `BASH_MODULES` in
`ai/bin/build-otto-ai-tools-tarball`), and `registries.sh` sources it
directly when a caller has not loaded `constants.sh`.

Two definitions outside `lib/` express the same chain, and
`tests/workbench_roots.bats` cross-validates all three:

- [`ai/lib/core/workbench_paths.py`](../ai/lib/core/workbench_paths.py) — the Python
  owner. Exposes `config_dir()`, `state_dir()`, `cache_dir(consumer=None)`,
  `trail_dir()`, and `reviews_dir()`, resolved per call rather than frozen at
  import. `cache_dir` takes a consumer name and rejects anything but a bare
  directory name — a path would land outside the tree the root's owner globs
  over. `trail_dir()` takes nothing: every trail writer shares one root,
  `<state>/trail/`, with one file per month. `reviews_dir()` is the sole owner
  of the reviews join, so the review system and the tool that reads its output
  — `retro-scan` for the findings — cannot disagree about where a review is.
- [`zsh/config.d/aliases/docker.zsh`](../zsh/config.d/aliases/docker.zsh) —
  spelled inline, because `WORKBENCH_DIR` is unknown at shell startup and
  sourcing would add a file read to every shell.

#### Trails

Every AI script appends to `trail_dir()`, in a file named for the emitting
event's UTC month. The layout mirrors `ai_usage.ledger_dir`: rotation falls out
of the filename, `--since` drops whole files without opening them, and nothing
needs a pruning job. `_emit` takes an `fcntl.flock` on the open handle inside
the module's thread lock — one file now takes appends from concurrent
processes (`pr` and the script it spawned), and a short write (NFS, a signal,
an rlimit boundary) can split a record across two `write()` calls, letting the
other process's append land in the gap.

The `20260814-unify-trail-root` migration carried the pre-cutover review trails
into `trail/legacy.jsonl`. `otto-log` always reads a file whose stem does not
name a month, which is what keeps it visible under `--since`.

### run_bounded.sh

Run a captured command with a progress heartbeat and a hard time bound.

One owner for "run this where nobody can see it, and do not let it hang".
The pre-push hook captures its validators' output (so a pass prints one line)
and asks gh a question that must not delay a push; both used to hand-roll the
same process-group poll loop, and only one had a heartbeat. `timeout` is GNU,
and this is a BSD userland, so the deadline is kept by polling.

The child runs in a process group of its own (`set -m`), so the deadline
reaches everything it spawned rather than reparenting its descendants to init.
A step killed this way had nothing in flight on the network — it is a local
check — which is what makes a hard bound safe here and not on `git push`.

Return 124 on timeout is also what a command that itself exits 124 produces.
A caller who needs to tell the two apart checks OUT.timeout, which this
writes only when the deadline fires.

| Function | Purpose |
|----------|---------|
| `bounded_seconds NAME DEFAULT` | whole seconds from env var NAME: unset or empty is DEFAULT, a decimal is truncated (a positive fraction under one becomes 1), and anything else warns on stderr and is DEFAULT, so a typo never removes a bound. |
| `run_bounded DEADLINE HEARTBEAT LABEL OUT ERR CMD...` | run CMD with a heartbeat and a hard bound; 124 on timeout. Writes OUT.timeout when the deadline fires so a caller can tell that from a command that itself exits 124. |

### setup.sh

Install workflow helpers: step registration, requirement checks, cask and
remote-installer installs.

Bash-only. Used primarily by `install.sh` and component setup scripts.

| Function | Purpose |
|----------|---------|
| `register_step NAME FN` | appends a step to the STEPS array. STEPS must be declared as an array in the calling script before register_step is used. |
| `run_steps` | prints all registered steps upfront, then runs each with [Y/n/a] confirmation. Steps are read from the global STEPS array (populated via register_step). Prints a summary of ran/skipped counts when complete. |
| `require_command NAME [MESSAGE]` | returns 1 with a warning if NAME is not in PATH. Caller decides whether to exit or return: require_command foo "msg" \|\| exit 0 |
| `run_remote_installer URL` | downloads the install script at URL and runs it, returning non-zero when either the download or the script fails. Prints nothing: the caller owns the message. |
| `install_cask CMD CASK LABEL MANUAL_URL` | installs CASK through Homebrew when CMD is not already in PATH, announcing it as LABEL and returning non-zero with a pointer to MANUAL_URL when Homebrew is missing or the install fails. |
| `install_via_installer CMD URL LABEL` | installs LABEL by running the vendor's own install script at URL, announcing it as LABEL and returning non-zero with a pointer to URL when curl is missing or the installer fails. The install is skipped when CMD is already runnable from PATH (see _cmd_runnable: a mise shim with no version behind it does not count). |
| `version_at_least HAVE WANT` | succeeds when dotted version HAVE is WANT or newer, comparing numeric fields left to right; a missing field counts as 0. Pure bash: `sort -V` is GNU-only, and BSD sort has no version ordering. |
| `ensure_tool_path` | puts the directories user-installed tools live in at the head of PATH, in the precedence an interactive shell resolves them (`workbench_path` in zsh/env.sh, which owns the list and the order). |
| `run_migrations DIR` | DEPRECATED: Use run_component_migrations from lib/migrations.sh instead. This function sources a single migrations.sh file with no state tracking. Kept for backward compatibility until all callers are migrated. |

Loaded via `ui.sh`.

### state.sh

Component installation state tracking.

Records which components and sub-tools are installed in a structured YAML
file. Core components — bin, git, zsh — are omitted, since they always
sync.

State file: `$INSTALL_YML_FILE` — `install.yml` under the state root. The flat
`installed.components` it replaced survives only as the second half of
`state_file_exists`.

```bash
state_record "ai"           # record a component
state_record "ai/claude"    # record a sub-tool
state_is_installed "ai"     # returns 0 if installed
state_remove "ai/claude"    # remove an entry
state_file_exists           # returns 0 if state file exists
```

| Function | Purpose |
|----------|---------|
| `state_record ENTRY` | records a component or sub-tool in install.yml. Idempotent. |
| `state_is_installed ENTRY` | returns 0 if entry is recorded in install.yml. |
| `state_remove ENTRY` | removes a component or sub-tool from install.yml. |
| `state_file_exists` | returns 0 if install.yml (or legacy state file) exists. |
| `state_list` | prints all installed entries, one per line (flat format for compat). |
| `state_prune_orphans` | removes YAML entries that have no matching steps.sh. Requires lib/components.sh to be sourced (provides discover_step_files). |
| `state_detect_installed` | detects currently installed components and records them. Uses heuristics (config files, symlinks, directories) to determine what is present. Called by the initial-state migration and by `otto-workbench discover regenerate`. |
| `state_set KEY VALUE` | sets an arbitrary YAML path under components. Example: state_set "docker.runtime" "orbstack" |
| `state_append_list KEY VALUE` | appends VALUE to a YAML list (idempotent). Example: state_append_list "packages.stacks" "infra/kubernetes" |
| `state_get KEY` | reads a YAML value. Returns empty string for missing/null keys. |
| `state_set_list KEY [VALUE...]` | replaces a YAML list with exactly VALUE..., or empties it when no values are given. Values must not contain newlines, the same assumption `state_get_list` makes by printing one per line. |
| `state_get_list KEY` | reads a YAML list, one item per line. |
| `state_list_contains KEY VALUE` | returns 0 when VALUE is an entry of the list at KEY, compared whole rather than by substring. |
| `state_add_to_list KEY [VALUE...]` | adds each VALUE not already in the list at KEY, keeping the saved entries and their order. This is how an install records what was picked: choosing a subset of tools sets those up without dropping the ones installed before. Removal is `state_remove_from_list`, never a re-pick. |
| `state_remove_from_list KEY [VALUE...]` | drops each VALUE from the list at KEY, leaving every other entry in its saved order. The one way a tool leaves a component's selection. |
| `state_removed_key KEY` | the sibling list recording tools removed from the selection at KEY: `ai.tools` → `ai.removed`. |
| `state_select_tools KEY NAME...` | records NAMEs as picked: added to the selection at KEY and taken off its removed list. Every installer menu records its answer through this, so a pick never drops a tool picked before. |
| `state_deselect_tools KEY NAME...` | records NAMEs as removed: dropped from the selection at KEY and added to its removed list, which drift detection in `state_load_selections` reads so a removed tool is not offered again as new. |
| `state_load_selections STATE_KEY SCRIPT_DIR RESULT_ARRAY [AVAILABLE_ARRAY]` | Loads saved selections from YAML, validates each against SCRIPT_DIR. When AVAILABLE_ARRAY is provided, detects new tools on disk that aren't in the saved list — forces a fresh menu so the user can opt in to them. |

Loaded via `ui.sh`.

### worktree.sh

Where a project artifact goes.

A file that lives inside a repository — `.agents/anatomy.md`, `.mcp.json`, a
`AGENTS.md` — belongs in a working tree. A bare-repo container has none: it
holds the bare `.git` plus each checkout as a peer, so a file written at the
container root is tracked by nothing, covered by no `.gitignore` rule, and
reached by no review or CI check. The only way one is ever found is by hand.

Every writer therefore resolves its tree before writing rather than trusting
the current directory, and does it the same way:

```bash
root="$(project_root)" || rc=$?
```

| Function | Purpose |
|----------|---------|
| `project_root [DIR]` | prints the working tree DIR belongs in, for a caller about to write a file that lives inside a repository. DIR defaults to the current directory. Exits 0 with the path, 1 when DIR is a bare-repo container naming no worktree to write into, 2 when DIR is in no repository at all, and 64 when DIR does not exist. |
| `agent_artifact_path ROOT NAME` | prints where the generated artifact NAME lives in the working tree ROOT: `ROOT/.agents/NAME`. Creates `.agents/` on demand and lists NAME in `.agents/.gitignore`, so the file the caller is about to write is never one `git add -A` picks up. ROOT is a working tree, as `project_root` returns it. |

Loaded via `ui.sh`.

## Registry & Config Modules

### registries.sh

Registry discovery, install-check gating, and env/auth iteration.

The schema these functions read — the meta block, the tool entry fields, the
`*.env.yml` shape, and the cross-validation modes — is documented once, in
[Registries](registries.md#schema). `KNOWN_TOOL_FIELDS`,
`KNOWN_COMMAND_FIELDS` and `KNOWN_ENV_FIELDS` below are what
`validate-registries` rejects unknown keys against.

Sourced directly by its consumers — `bin/local/generate-tool-context`,
`bin/local/validate-registries`, `packages/summary.sh`, `summary.sh`, and
`ai/claude/steps.sh`. Not in the `ui.sh` facade. It loads `roots.sh` itself when
the caller has not already sourced `constants.sh`, since an
`install_check_symlink` value may name a workbench root.

| Function | Purpose |
|----------|---------|
| `is_installed NAME` | returns 0 if NAME is found in PATH |
| `reg_load FILE...` | read every node of each FILE into the cache. |
| `reg_invalidate FILE...` | drop each FILE from the cache so the next read of it parses the file again. |
| `reg_has FILE PATH_SEGMENT...` | 0 when a node exists at that path. |
| `reg_type FILE PATH_SEGMENT...` | the YAML tag at that path, e.g. `!!str`. |
| `reg_type_into VAR FILE PATH_SEGMENT...` | `reg_type` without the fork. |
| `reg_get FILE PATH_SEGMENT...` | the scalar at that path, or empty. |
| `reg_get_into VAR FILE PATH_SEGMENT...` | `reg_get` without the fork. |
| `reg_keys FILE PATH_SEGMENT...` | the child keys of a map, one per line. |
| `reg_len FILE PATH_SEGMENT...` | the length of a sequence, or 0 when it holds nothing. |
| `reg_len_into VAR FILE PATH_SEGMENT...` | `reg_len` without the fork. |
| `collect_component_registries ARRAY_REF SCAN_DIR` | the component `registry.yml` files under a root. ARRAY_REF names the caller's array, which is replaced with the paths found one and two directories below SCAN_DIR, in glob order. SCAN_DIR is the root those globs are anchored at; a root holding none of them leaves the array empty rather than filling it with unexpanded patterns. |
| `collect_registries ARRAY_REF SCAN_DIR [PACKAGES_DIR]` | Populates the caller's array (via nameref) with deduplicated registry paths. |
| `registry_passes_install_check FILE` | returns 0 if the registry should be rendered. Checks meta.install_check and meta.install_check_command. |
| `iter_registry_env FILE CALLBACK` | Calls CALLBACK var comment default_val setup_url prefix for each env[] entry. |
| `iter_registry_auth FILE CALLBACK` | Calls CALLBACK name env_var setup_url prefix for each tool with an auth block. |
| `reg_scan_hold CMD [ARG...]` | run CMD with one registry scan shared by every collector it calls. |
| `collect_registry_permissions ARRAY_REF SCAN_DIR [PACKAGES_DIR]` | Populates the caller's array (via nameref) with Claude Code Bash permission patterns derived from tools' permission field, one of the tool entry fields described in this module's header comment above. |
| `collect_claude_env_vars SOURCES_REF TARGETS_REF SCAN_DIR [PACKAGES_DIR]` | Populates two caller arrays (via nameref) with the env vars declared by every registry whose meta block sets `claude_env: true`: sources — the canonical names in ~/.env.local (e.g. GOOGLE_CLOUD_PROJECT) targets — the names written into ~/.claude/settings.json (e.g. ANTHROPIC_VERTEX_PROJECT_ID) When a registry entry has no `target:` field, the target defaults to the source name (backward compatible with registries that predate the mapping). An entry carrying `claude_env: false` is skipped, so a flagged registry can hold one variable back without being split in two. |

### summary.sh

Post-run summary output for install and sync.

Prints a consolidated view of managed files, editable configs, and quick
reference commands. Every path variable comes from `constants.sh`, and the
environment-setup block is rendered from the registries, so a new `*.env.yml`
entry appears here without an edit.

Sourced directly by the top-level `install.sh` and `bin/otto-workbench`.

| Function | Purpose |
|----------|---------|
| `print_workbench_summary` | prints the consolidated summary of what the workbench manages and what the user can edit. |
| `print_warnings_summary` | replays collected warnings and errors from the install log. No-op if WORKBENCH_INSTALL_LOG is unset or the file is empty/missing. |
| `run_component_summaries [COMPONENT...]` | auto-discovers and calls print_<name>_summary() from */summary.sh files. If COMPONENT args are given, only those are checked; otherwise all components with summary.sh are discovered via glob. |

## AI Modules (`lib/ai/`)

`lib/ai/` holds `session-count.sh`, sourced directly — it does not go through the `ui.sh` facade.

### ai/session-count.sh

Session counting for the Stop-hook cooldown gates, and the project-directory
helpers the completion scripts reset stamps with.

The shell expression of ai/lib/core/sessions.py. Two languages spell this
because the gates run on every session exit and cannot afford a Python
start-up, while everything downstream of them is already Python. The pair is
the same arrangement lib/roots.sh and ai/lib/core/workbench_paths.py have, and
is held together the same way: tests/sessions_ssot.bats runs both against one
fixture tree and fails when they disagree.

Sourced directly rather than via lib/ui.sh: the Stop hooks that call this
helper skip ui.sh to stay inside their startup budget.
