#!/usr/bin/env bash
# Path and filename constants, auto-derived from the workbench root.
#
# The single source of truth for `WORKBENCH_DIR`, `LOCAL_BIN_DIR`,
# `ZSH_CONFIG_DIR`, `CLAUDE_DIR`, `MIGRATIONS_STATE_FILE`, `INSTALL_YML_FILE`,
# `INSTALLED_STATE_FILE`, `MAINTENANCE_LAST_FILE`, and every other shared path.
#
# HOME-relative paths work on any machine without any caller setup. Workbench
# source paths are derived from this file's own location, so callers never need
# to set `WORKBENCH_DIR`, `DOTFILES_DIR`, `SCRIPT_DIR`, or `_AI_DIR`; any caller
# may set `WORKBENCH_DIR` before sourcing to override the derived path.
#
# No public functions — constants only. Sources `roots.sh`.

# shellcheck disable=SC2034  # All constants are used by sourcing scripts

# ─── Workbench root ───────────────────────────────────────────────────────────
# Auto-derived from this file's location (lib/constants.sh → workbench root).
# Respects DOTFILES_DIR (set by install.sh) and WORKBENCH_DIR if already set.
if [[ -z "${WORKBENCH_DIR:-}" ]]; then
  _constants_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
  WORKBENCH_DIR="${DOTFILES_DIR:-"$(dirname "$_constants_dir")"}"
  unset _constants_dir
fi

# _main_worktree DIR — prints DIR's main worktree, or nothing when DIR is not a
# bare repo. Ends on a command that succeeds either way: a bare `[[ ]] &&` here
# would return 1 from the source and abort any caller running under `set -e`,
# which maintenance/bin/otto-workbench-maintenance does.
_main_worktree() {
  local dir="$1"
  [[ "$(git -C "$dir" config --get core.bare 2>/dev/null)" == "true" ]] || return 0
  # awk drains the listing: exiting after the match closes the pipe while git
  # may still have a write to make, and under pipefail that SIGPIPE fails the
  # caller.
  git -C "$dir" worktree list 2>/dev/null | awk '!found && /\[main\]/ { print $1; found = 1 }'
}

# Stable symlink target — in bare repos, resolves to the main worktree so
# symlinks created by install_symlink survive worktree switches.
# In normal repos (non-bare), equals WORKBENCH_DIR.
if [[ -z "${WORKBENCH_STABLE_DIR:-}" ]]; then
  _main_wt="$(_main_worktree "$WORKBENCH_DIR")"
  WORKBENCH_STABLE_DIR="${_main_wt:-$WORKBENCH_DIR}"
  unset _main_wt
fi
unset -f _main_worktree

# ─── Shell dotfiles ───────────────────────────────────────────────────────────
ZSHRC_FILE="$HOME/.zshrc"
BASHRC_FILE="$HOME/.bashrc"
ENV_LOCAL_FILE="$HOME/.env.local"
GITCONFIG_FILE="$HOME/.gitconfig"
GIT_HOOKS_DIR="$HOME/.git-hooks"
SSH_DIR="$HOME/.ssh"
SSH_CONFIG_FILE="$SSH_DIR/config"
SSH_KNOWN_HOSTS_FILE="$SSH_DIR/known_hosts"

# ─── XDG-style config and local dirs ─────────────────────────────────────────
LOCAL_BIN_DIR="$HOME/.local/bin"
# Where mise puts the shims for the tools it manages — resolved the way mise
# itself resolves its data dir: MISE_DATA_DIR, else $XDG_DATA_HOME/mise, else
# ~/.local/share/mise. MISE_SHIMS_DIR keeps the same value it had when it
# inlined this expression; MISE_INSTALLS_DIR is the tree `mise prune` drains.
MISE_DATA_ROOT="${MISE_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/mise}"
MISE_SHIMS_DIR="$MISE_DATA_ROOT/shims"
MISE_INSTALLS_DIR="$MISE_DATA_ROOT/installs"
# Where sync_mise moves the real mise binary so ~/.local/bin/mise can be the
# path wrapper. Shims are symlinks to ~/.local/bin/mise; they must keep pointing
# there. tests/mise_path_wrapper.bats holds the layout together.
MISE_REAL_BIN="$MISE_DATA_ROOT/bin/mise"
MISE_WRAPPER_SRC="$WORKBENCH_DIR/mise/path-wrapper.sh"
# mise's own installer, which puts the binary in ~/.local/bin. Used by the mise
# component and by the package installer when a machine has neither installer.
# After that install, sync_mise relocates the binary to MISE_REAL_BIN.
MISE_INSTALL_URL="https://mise.run"
# Homebrew's bin dir: Apple Silicon macOS, and Linuxbrew.
HOMEBREW_BIN_DIR_MACOS="/opt/homebrew/bin"
HOMEBREW_BIN_DIR_LINUX="/home/linuxbrew/.linuxbrew/bin"
ZSH_CONFIG_DIR="$HOME/.config/zsh/config.d"
STARSHIP_CONFIG_FILE="$HOME/.config/starship.toml"
# Where the zsh component installs oh-my-zsh and the zsh plugins on a machine
# without Homebrew. framework/ohmyzsh.zsh and tools/zsh-plugins.zsh resolve the
# same paths; tests/zsh_plugins.bats holds each pair together.
OH_MY_ZSH_DIR="$HOME/.oh-my-zsh"
ZSH_PLUGINS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/zsh/plugins"
# Legacy PAT file (GH_TOKEN for pr commands). New path is WORKBENCH_GITHUB_ENV.
TASK_CONFIG_DIR="$HOME/.config/task"
TASKFILE_ENV="$TASK_CONFIG_DIR/taskfile.env"
# Mirrors the tiers ai/lib/pr/gh_token.py reads; an empty value is unset.
GH_TOKEN_SET_RE='^GH_TOKEN(__[A-Z0-9_]+)?=.+'

# ─── Workbench roots (config / state / cache) ─────────────────────────────────
# WORKBENCH_CONFIG_DIR, WORKBENCH_STATE_DIR, WORKBENCH_CACHE_DIR are owned by
# lib/roots.sh — its own module because the otto-ai-tools tarball ships it
# without shipping this file.
# shellcheck source=./roots.sh
. "$(dirname "${BASH_SOURCE[0]}")/roots.sh"

# GitHub PATs for pr create / pr describe --post. Legacy: TASKFILE_ENV.
WORKBENCH_GITHUB_ENV="$WORKBENCH_CONFIG_DIR/github.env"

# The single root everything used to share, before the split into three.
# Only adopt_legacy_workbench_root in lib/migrations.sh reads this — it is the
# path being emptied, not a path anything should still write to.
LEGACY_WORKBENCH_ROOT="$HOME/.config/workbench"

# Core components — always synced, never tracked in install.yml.
CORE_COMPONENTS="bin git zsh"

# ─── Docker / Colima ──────────────────────────────────────────────────────────
DOCKER_RUN_DIR="$HOME/.docker/run"
COLIMA_DIR="$HOME/.colima"
# System Docker daemon sockets on Linux, in preference order: systemd-managed, then legacy.
DOCKER_SYSTEM_SOCKETS=(/run/docker.sock /var/run/docker.sock)
TESTCONTAINERS_FILE="$HOME/.testcontainers.properties"
# Symlink written by docker/setup.sh pointing to docker/<runtime>/aliases.zsh.
# Sourced by zsh/config.d/aliases/docker.zsh to load runtime-specific config.
DOCKER_RUNTIME_ALIASES="$WORKBENCH_STATE_DIR/docker-aliases.zsh"
MIGRATIONS_STATE_FILE="$WORKBENCH_STATE_DIR/migrations.applied"
# Written by maintenance/bin/otto-workbench-maintenance, read by `otto-workbench
# maintenance status`.
MAINTENANCE_LAST_FILE="$WORKBENCH_STATE_DIR/maintenance.last"
# Written by the maintenance script, read by `maintenance status`.
MAINTENANCE_CLEANUP_FILE="$WORKBENCH_STATE_DIR/maintenance.cleanup.json"
INSTALLED_STATE_FILE="$WORKBENCH_STATE_DIR/installed.components"
# State despite the name reading like config: lib/state.sh writes it through
# state_record and state_set, and it is what installed.components migrated
# into. The hand-authored settings are overrides/ under the config root.
INSTALL_YML_FILE="$WORKBENCH_STATE_DIR/install.yml"

# ─── Project registry ─────────────────────────────────────────────────────────
# The repos on this machine that use otto-workbench, one absolute path per line.
# lib/projects.sh owns every read and write; ai/lib/core/workbench_paths.py spells the
# same filename for Python, and tests/workbench_roots.bats fails when the two
# drift. Newline-delimited text rather than YAML for the same reason
# migrations.applied is: every write is an append and every read is a scan, and
# a YAML file would pay a `yq` fork on each of them.
PROJECTS_REGISTRY_NAME="projects.registry"
PROJECTS_REGISTRY_FILE="$WORKBENCH_STATE_DIR/$PROJECTS_REGISTRY_NAME"

# ─── Workbench config ─────────────────────────────────────────────────────────
# Hand-authored settings, one file per scope: the global file under the config
# root and one per repo at its toplevel. lib/config.sh reads them;
# ai/lib/config/workbench_config.py is the typed owner and the source
# config.schema.json is generated from. Every name below is spelled a second
# time there, and tests/config.bats fails when the two sets drift.
WORKBENCH_CONFIG_NAME="config.yml"
WORKBENCH_CONFIG_FILE="$WORKBENCH_CONFIG_DIR/$WORKBENCH_CONFIG_NAME"
WORKBENCH_PROJECT_CONFIG_NAME=".workbench.yml"

# The generated JSON Schema, and the raw URL that serves it. Pinned to main
# rather than a release tag: the config on a machine tracks whatever workbench
# is installed, and main is where the schema is regenerated.
WORKBENCH_CONFIG_SCHEMA_NAME="config.schema.json"
WORKBENCH_REPO_RAW_URL="https://raw.githubusercontent.com/otto-nation/otto-workbench/main"
WORKBENCH_CONFIG_SCHEMA_URL="$WORKBENCH_REPO_RAW_URL/$WORKBENCH_CONFIG_SCHEMA_NAME"

# The modeline a config file is born with, so an editor's YAML language server
# validates the file against that schema as the user hand-edits it.
WORKBENCH_CONFIG_HEADER="# yaml-language-server: \$schema=$WORKBENCH_CONFIG_SCHEMA_URL"

# The dotted config keys bash reads. Spelled here for the same reason the file
# names above are: workbench_config.py holds the other spelling, and
# tests/config.bats fails when a pair drifts.
GITHUB_SSH_443_CONFIG_KEY="github.ssh_over_443"
ISSUE_PROVIDER_CONFIG_KEY="issues.provider"
MAINTENANCE_PRUNE_GO_CACHE_CONFIG_KEY="maintenance.prune.go_cache"
MAINTENANCE_PRUNE_GO_CACHE_GB_CONFIG_KEY="maintenance.prune.go_cache_gb"
MAINTENANCE_PRUNE_MISE_CONFIG_KEY="maintenance.prune.mise"
MAINTENANCE_PRUNE_DOCKER_CONFIG_KEY="maintenance.prune.docker"
MAINTENANCE_DISK_PCT_CONFIG_KEY="maintenance.disk_pct"
MAINTENANCE_AUTO_TASKS_DREAM_ENABLED_CONFIG_KEY="maintenance.auto_tasks.dream.enabled"
MAINTENANCE_AUTO_TASKS_PROMOTE_ENABLED_CONFIG_KEY="maintenance.auto_tasks.promote.enabled"
MAINTENANCE_AUTO_TASKS_RETRO_ENABLED_CONFIG_KEY="maintenance.auto_tasks.retro.enabled"
MAINTENANCE_AUTO_TASKS_WIKI_CAPTURE_ENABLED_CONFIG_KEY="maintenance.auto_tasks.wiki_capture.enabled"
REAPER_ENABLED_CONFIG_KEY="reaper.enabled"
REAPER_GRACE_S_CONFIG_KEY="reaper.grace_s"
REAPER_MAX_MINUTES_LINT_CONFIG_KEY="reaper.max_minutes.lint"
REAPER_MAX_MINUTES_GO_CONFIG_KEY="reaper.max_minutes.go"
REAPER_MAX_MINUTES_GH_CONFIG_KEY="reaper.max_minutes.gh"
REAPER_MAX_MINUTES_TASKS_CONFIG_KEY="reaper.max_minutes.tasks"

# The name `otto-workbench config get` prints for the machine-wide scope. A
# report over other people's repos distinguishes an answer a repo gave from one
# it inherited, and this is the string that tells them apart — so it is a wire
# value between the two languages, cross-validated like the keys above.
WORKBENCH_GLOBAL_SCOPE="global"

# ─── Review state ─────────────────────────────────────────────────────────────
# The shell half of two joins the Python side also spells out — this file for
# bash, ai/lib/core/workbench_paths.py's reviews_dir() and retro.consumed's
# CONSUMED_REVIEWS_NAME for Python. tests/workbench_roots.bats cross-validates
# both pairs, the same way it does the roots they hang off.
REVIEWS_DIR="$WORKBENCH_STATE_DIR/reviews"
# Written by `retro-scan --consume` and consumed by ai/bin/retro-consume, which
# honours it only for the scan that wrote it. No shell reads its contents — the
# name is here because the state root it hangs off is shared, and
# tests/workbench_roots.bats holds the two spellings together.
RETRO_CONSUMED_REVIEWS_FILE="$WORKBENCH_STATE_DIR/retro-consumed-reviews.json"

# Cooldown stamps for the Stop-hook gates. Most are per repo, one file per repo
# named by _canonical_slug; RETRO_STAMP_FILE below is the exception and is one
# per machine. Under the state root rather than in a harness's tree because the
# gates ask a question about a repo, not about a harness: a repo worked in only
# from Pi has no directory in Claude's store, and a stamp written there would
# gate on a directory that never appears.
#
# Dream and promote stamps live here too — they are regenerable cooldown
# state, not authored topic files. Authored memory is under WORKBENCH_MEMORY_DIR.
GATE_STAMPS_DIR="$WORKBENCH_STATE_DIR/gates"

# Authored per-repo memory topic files. Under the data root because a dream
# pass writes them from transcripts that then rotate away — there is no
# producer to re-run. Distinct from GATE_STAMPS_DIR, which holds the
# regenerable .last-dream / .last-promote stamps. The Python half is
# workbench_paths.memory_dir(); tests/workbench_roots.bats holds the pair.
WORKBENCH_MEMORY_DIR="$WORKBENCH_DATA_DIR/memory"

# The retro cooldown, which is one per machine rather than one per repo: a retro
# is a single sweep over every registered repo's reviews. Unslugged for that
# reason, and unable to collide with the per-repo stamps beside it because those
# all carry a `--`-delimited _canonical_slug prefix.
#
# LAST_RETRO_NAME in ai/lib/retro/scan.py is the Python half — it reads this file
# while retro-complete.sh writes it — and tests/workbench_roots.bats fails when
# the two drift.
RETRO_STAMP_FILE="$GATE_STAMPS_DIR/last-retro"

# ─── Claude Code ──────────────────────────────────────────────────────────────
CLAUDE_DIR="$HOME/.claude"
CLAUDE_CONFIG_FILE="$HOME/.claude.json"
CLAUDE_GUIDELINES_FILE="$CLAUDE_DIR/CLAUDE.md"
CLAUDE_SETTINGS_FILE="$CLAUDE_DIR/settings.json"
# What the last sync wrote into the file above, so the next one can tell its own
# entries from a user's. It lives beside the settings file's *state*, not inside
# it: Claude Code validates settings.json and rejects the whole file when a hook
# entry appears under any key other than `hooks` — which is what a manifest
# recording managed hooks inline looked like.
CLAUDE_SETTINGS_MANIFEST="$WORKBENCH_STATE_DIR/claude-settings.manifest.json"
# What the last sync wrote for context.compact_at, per harness: `claude` holds the
# autoCompactWindow, `pi` each `provider/id` reserve. Unsetting the ceiling
# withdraws only a value still equal to the one recorded, so a window chosen with
# /autocompact or a reserve edited by hand since is never taken back. Outside the
# settings files for the reason the manifest above is.
COMPACTION_RECORD_FILE="$WORKBENCH_STATE_DIR/compaction.written.json"
CLAUDE_RULES_DIR="$HOME/.claude/rules"
CLAUDE_AGENTS_DIR="$HOME/.claude/agents"
CLAUDE_SKILLS_DIR="$HOME/.claude/skills"
# Claude Code's own installer, which step_install_claude pipes to bash and the
# cask migration replays.
CLAUDE_INSTALL_URL="https://claude.ai/install.sh"
# The launcher that installer manages, a symlink into ~/.local/share/claude.
# The migration tests this path by name rather than asking `command -v claude`,
# which a Homebrew cask still on PATH answers just as readily.
CLAUDE_NATIVE_BIN="$HOME/.local/bin/claude"

# ─── Agent Skills — cross-harness install root ───────────────────────────────
# Pi's built-in cross-harness discovery root, and the shared standard's own
# location. Pi stats each entry before recursing (dist/core/skills.js:171-176),
# so a symlinked skill directory here is followed like a real one — which is why
# no per-harness copy is needed. Named for the standard rather than for Pi: the
# skills installed here belong to no one harness, and CLAUDE_SKILLS_DIR above is
# its Claude Code counterpart.
AGENTS_SKILLS_DIR="$HOME/.agents/skills"

# ─── Pi coding agent ──────────────────────────────────────────────────────────
# Pi reads global settings from ~/.pi/agent/settings.json. PI_LEGACY_SETTINGS_FILE
# is the path an earlier sync wrote to, which Pi never read.
PI_HOME="$HOME/.pi"
PI_AGENT_DIR="$PI_HOME/agent"
PI_SETTINGS_FILE="$PI_AGENT_DIR/settings.json"
# Pi's managed installer puts its launcher here and links it into LOCAL_BIN_DIR.
# step_pi_entrypoint removes that link, because LOCAL_BIN_DIR is first on PATH
# and the link would shadow a repo's mise pin; this directory stays on PATH
# behind mise's shims.
PI_BIN_DIR="$PI_AGENT_DIR/bin"
PI_LEGACY_SETTINGS_FILE="$PI_HOME/settings.json"
# Pi's global context file — the one-file counterpart to Claude Code's
# ~/.claude/rules/ directory. AGENTS.md rather than APPEND_SYSTEM.md because
# AGENTS.override.md sorts ahead of it in Pi's candidate list, which gives the
# operator an unmanaged escape hatch the workbench needs no code to support.
PI_CONTEXT_FILE="$PI_AGENT_DIR/AGENTS.md"
# Pi auto-discovers extensions here and follows symlinks when it does, so one
# source tree reaches Pi with no copy and no compile step — it loads TypeScript
# through jiti. The same arrangement ai/skills uses for ~/.agents/skills.
PI_EXTENSIONS_DIR="$PI_AGENT_DIR/extensions"
# Pi's own installer, which step_install_pi pipes to bash. It runs
# `npm install -g` into npm's global prefix, so the launcher it produces is
# `$(npm prefix -g)/bin/pi` — /opt/homebrew/bin/pi wherever Node came from
# Homebrew. Where a self-managed root under ~/.pi is used instead, its launcher
# is $PI_BIN_DIR/pi, linked into ~/.local/bin (which step_pi_entrypoint
# removes). There is no fixed path to test the install by name, and no need
# for one: `pi update` reads the install method off the copy it is running from
# and handles the npm one natively.
PI_INSTALL_URL="https://pi.dev/install.sh"

# Herdr's own installer writes a single binary to $HOME/.local/bin/herdr and
# leaves `herdr update` enabled; a Homebrew install disables self-update and
# sync_packages never upgrades, so the vendor installer is the path that keeps
# herdr current on sync.
HERDR_INSTALL_URL="https://herdr.dev/install.sh"

# herdr TUI config. The workbench owns only [theme]'s name, auto_switch,
# light_name and dark_name (step_herdr_tui_theme); the rest of the file is the
# person's until a managed template replaces that step (#1660).
HERDR_CONFIG_DIR="$HOME/.config/herdr"
HERDR_CONFIG_FILE="$HERDR_CONFIG_DIR/config.toml"
# herdr built-in theme names (not the HERDR_APP_THEME_* file stems below) for the TUI's light/dark auto-switch pair.
HERDR_TUI_THEME_LIGHT="gruvbox-light"
HERDR_TUI_THEME_DARK="gruvbox"

# herdr's desktop app (herdr-app) — a separate binary from the herdr TUI, with its
# own config dir. The workbench owns its theme files and settings.json's `theme`
# key only; every other file there is the app's or the person's.
HERDR_APP_DIR="$HOME/.config/herdr-app"
# The app bundle. Herdr's installer also links its binary into ~/.local/bin as
# herdr-app; sync replaces that link with ai/herdr/bin/herdr-app, which reaches the
# binary through this path. Override for a bundle installed elsewhere.
HERDR_APP_BUNDLE="${HERDR_APP_BUNDLE:-$HOME/Applications/Herdr.app}"
HERDR_APP_THEMES_DIR="$HERDR_APP_DIR/themes"
HERDR_APP_SETTINGS_FILE="$HERDR_APP_DIR/settings.json"
HERDR_APP_THEMES_SRC_DIR="$WORKBENCH_DIR/ai/herdr/app/themes"
# Workbench-owned herdr-app mods, installed as directory copies into HERDR_APP_DIR/mods.
HERDR_APP_MODS_SRC_DIR="$WORKBENCH_DIR/ai/herdr/app/mods"
# Personal layouts derived at sync from HERDR_APP_DIR/layouts/main.json via jq.
HERDR_APP_LAYOUTS_DIR="$HERDR_APP_DIR/layouts"
HERDR_APP_LAYOUTS_SRC_DIR="$WORKBENCH_DIR/ai/herdr/app/layouts"
HERDR_APP_LAYOUTS_MANIFEST="$WORKBENCH_STATE_DIR/herdr-app-layouts.manifest"
# Same derivation tracked separately for the untrusted app dir.
HERDR_UNTRUSTED_APP_LAYOUTS_MANIFEST="$HERDR_APP_LAYOUTS_MANIFEST.untrusted"
# Suffix of the files bin/local/generate-herdr-app-themes writes there. Sync links
# <name>$HERDR_APP_THEME_SUFFIX as <name>.json: herdr-app names a theme by its file stem.
HERDR_APP_THEME_SUFFIX=".generated.json"
# Theme names for the app's light/dark pair.
HERDR_APP_THEME_LIGHT="otto-light"
HERDR_APP_THEME_DARK="otto-dark"
# Isolated herdr-app home and herdr-core session for agent machines. The session
# name is a cross-repo contract with homelab's
# scripts/setup-herdr-untrusted-window.sh --session default; both repos pin
# the literal `untrusted` in a test rather than reading each other's constants.
HERDR_UNTRUSTED_APP_DIR="$HOME/.config/herdr-app-untrusted"
HERDR_UNTRUSTED_SESSION="untrusted"

# ─── Workbench source — root ──────────────────────────────────────────────────
BIN_SRC_DIR="$WORKBENCH_DIR/bin"
BIN_REGISTRY_FILE="$WORKBENCH_DIR/bin/registry.yml"
LIB_SRC_DIR="$WORKBENCH_DIR/lib"
INSTALL_COMPONENTS_FILE="$WORKBENCH_DIR/install.components"

# ─── Workbench source — packages ────────────────────────────────────────────
PACKAGES_DIR="${PACKAGES_DIR:-$WORKBENCH_DIR/packages}"
CORE_MANIFEST="$PACKAGES_DIR/Brewfile"

# ─── Workbench source — maintenance ──────────────────────────────────────────
MAINTENANCE_SRC_DIR="$WORKBENCH_DIR/maintenance"

# ─── Workbench source — docker ────────────────────────────────────────────────
DOCKER_SRC_DIR="$WORKBENCH_DIR/docker"
TESTCONTAINERS_SRC="$WORKBENCH_DIR/docker/testcontainers.properties"

# ─── Workbench source — terminals ────────────────────────────────────────────
TERMINALS_SRC_DIR="$WORKBENCH_DIR/terminals"
GHOSTTY_SRC_DIR="$WORKBENCH_DIR/terminals/ghostty"
GHOSTTY_CONFIG_TEMPLATE="$WORKBENCH_DIR/terminals/ghostty/config.template"
GHOSTTY_CONFIG_DIR="$HOME/.config/ghostty"
GHOSTTY_CONFIG_FILE="$HOME/.config/ghostty/config"

# ─── Worktrunk ───────────────────────────────────────────────────────────────
WORKTRUNK_CONFIG_FILE="$HOME/.config/worktrunk/config.toml"

# ─── Workbench source — git ───────────────────────────────────────────────────
GIT_SRC_DIR="$WORKBENCH_DIR/git"
GIT_SHARED_CONFIG="$WORKBENCH_DIR/git/gitconfig.shared"
GIT_CONFIG_TEMPLATE="$WORKBENCH_DIR/git/gitconfig.template"
GIT_HOOKS_SRC_DIR="$WORKBENCH_DIR/git/hooks"
GIT_IDENTITY_DIR="$HOME/.config/git/identities"

# ─── Workbench source — zsh ───────────────────────────────────────────────────
ZSH_SRC_DIR="$WORKBENCH_DIR/zsh"
ZSH_CONFIG_SRC_DIR="$WORKBENCH_DIR/zsh/config.d"
ZSH_ZSHRC_TEMPLATE="$WORKBENCH_DIR/zsh/.zshrc"
ENV_LOCAL_TEMPLATE="${ENV_LOCAL_TEMPLATE:-$WORKBENCH_DIR/zsh/.env.local.template}"
STARSHIP_SRC_FILE="$WORKBENCH_DIR/zsh/starship.toml"
# The shell Brewfile names the zsh plugins; a machine without Homebrew clones
# the same list, so the Brewfile stays the one place a plugin is added.
SHELL_MANIFEST="$PACKAGES_DIR/shell/shell.Brewfile"
# Resolves a repo's agent instructions file (AGENTS.md, else a legacy
# CLAUDE.md); bash asks it rather than keeping the candidate order itself.
PROJECT_CONTEXT_PY="$WORKBENCH_DIR/ai/lib/core/project_context.py"
# The first Claude Code release that reads AGENTS.md as project instructions on
# its own. otto-workbench's AGENTS.md support assumes it; `ai sync` warns below
# it rather than failing. Python carries the same value in
# core/project_context.py; tests/project_context_test.py holds the two
# together.
CLAUDE_CODE_MIN_VERSION="2.1.277"
ZSH_LOADER_SRC="$ZSH_CONFIG_SRC_DIR/loader.zsh"
ZSH_LOADER_DST="$ZSH_CONFIG_DIR/loader.zsh"
# The environment every non-interactive caller loads (zsh/env.sh). The
# destination is HOME-fixed, not under ZSH_CONFIG_DIR's layers or an XDG root:
# herdr-app's remote preamble names the same path on a machine whose roots it
# cannot resolve (ai/herdr/app/mods/_lib/board_data.js), and
# tests/workbench_env.bats holds the two together.
ZSH_ENV_SRC="$ZSH_SRC_DIR/env.sh"
ZSH_ENV_DST="$HOME/.config/zsh/env.sh"
ZSH_SNIPPET_GLOB="*.zsh"

# ─── Workbench source — AI ────────────────────────────────────────────────────
AI_SRC_DIR="$WORKBENCH_DIR/ai"
# Canonical skills, installed into both harnesses' discovery roots by
# ai/skills/steps.sh. Harness-neutral: the Agent Skills standard is the format
# and neither Claude Code nor Pi needs a translated copy.
SKILLS_SRC_DIR="$WORKBENCH_DIR/ai/skills"
GUIDELINES_RULES_SRC_DIR="$WORKBENCH_DIR/ai/guidelines/rules"
RULES_GLOB="*.md"
# The third rule layer: what workbench-rules generates for this machine, as
# opposed to what the repo ships (above) or what the operator wrote
# (USER_RULES_DIR below). Under the state root because it is regenerated on
# every sync — an operator editing it would have the edit overwritten, which is
# the distinction the config root's hand-authored layers do not carry.
GENERATED_RULES_DIR="$WORKBENCH_STATE_DIR/rules"

AI_MEMORY_BACKUP_DIR="$WORKBENCH_DIR/ai/memory"
# Authored retro and promote reports. Under the data root, not the checkout: a
# retro is machine-local analysis with no producer to re-run, and writing it
# into WORKBENCH_DIR lands in whichever worktree sourced constants.sh (usually
# main/). Distinct from AI_MEMORY_BACKUP_DIR, which is the gitignored copy of
# per-repo memory topics for machine-to-machine restore.
#
# RETRO.md is a single file every run overwrites. should-retro.sh fails closed
# while that file exists without a `<!-- drained: -->` marker, so a sitting
# that has not applied or dismissed the proposals is not buried by the next
# scan. retro-complete.sh still copies the outgoing report into
# RETRO_ARCHIVE_DIR, keyed by the scan that produced it, before anything can
# replace it. The Python half is workbench_paths.retro_dir() /
# promote_dir(); tests/workbench_roots.bats holds the pairs.
RETRO_DIR="$WORKBENCH_DATA_DIR/retro"
RETRO_REPORT_FILE="${RETRO_REPORT_FILE:-$RETRO_DIR/RETRO.md}"
RETRO_ARCHIVE_DIR="$RETRO_DIR/archive"
PROMOTE_DIR="$WORKBENCH_DATA_DIR/promote"
PROMOTE_REPORT_FILE="${PROMOTE_REPORT_FILE:-$PROMOTE_DIR/PROMOTE.md}"
CLAUDE_SRC_DIR="$WORKBENCH_DIR/ai/claude"
PI_SRC_DIR="$WORKBENCH_DIR/ai/pi"
# PI_SETTINGS_SRC carries only non-model scalars (thinking level, packages).
# Model settings are written at sync time from config.yml's models.* — the same
# place Claude Code's sync reads them.
PI_SETTINGS_SRC="$PI_SRC_DIR/settings.json"
PI_SYNC_SETTINGS_JQ="$PI_SRC_DIR/sync-settings.jq"
PI_CONTEXT_HEAD_SRC="$PI_SRC_DIR/AGENTS.head.md"
# Extensions installed into every Pi session. A subdirectory here holding an
# index.ts is installed; PI_CLI_EXTENSIONS_SRC_DIR next to it is for the ones a
# pipeline passes with --extension instead, which must not load globally.
PI_EXTENSIONS_SRC_DIR="$PI_SRC_DIR/extensions"
PI_CLI_EXTENSIONS_SRC_DIR="$PI_SRC_DIR/extensions-cli"
SERENA_SRC_DIR="$WORKBENCH_DIR/ai/serena"
HERDR_SRC_DIR="$WORKBENCH_DIR/ai/herdr"
CLAUDE_MCPS_SRC_DIR="$WORKBENCH_DIR/ai/claude/mcps"
CLAUDE_GUIDELINES_SRC="$WORKBENCH_DIR/ai/claude/guidelines.md"
CLAUDE_SETTINGS_SRC="$WORKBENCH_DIR/ai/claude/settings.json"
CLAUDE_SYNC_SETTINGS_JQ="$WORKBENCH_DIR/ai/claude/sync-settings.jq"
AGENTS_SRC_DIR="$WORKBENCH_DIR/ai/agents"
CLAUDE_TEMPLATES_DIR="$WORKBENCH_DIR/ai/claude/templates"

# ─── User overrides (hand-authored, so they live under the config root) ──────
USER_AI_DIR="$WORKBENCH_CONFIG_DIR/overrides/ai"
# Harness-neutral, matching ai/skills — the layer overrides a tree neither
# harness owns.
USER_SKILLS_DIR="$USER_AI_DIR/skills"
USER_PI_DIR="$USER_AI_DIR/pi"
USER_PI_EXTENSIONS_DIR="$USER_PI_DIR/extensions"
USER_CLAUDE_DIR="$USER_AI_DIR/claude"
USER_AGENTS_DIR="$USER_AI_DIR/agents"
USER_RULES_DIR="$USER_AI_DIR/guidelines/rules"
USER_GUIDELINES_SRC="$USER_CLAUDE_DIR/CLAUDE.md"
USER_GUIDELINES_LOCAL="$USER_CLAUDE_DIR/CLAUDE.local.md"
USER_SETTINGS_SRC="$USER_CLAUDE_DIR/settings.json"

# ─── Workbench source — editors ───────────────────────────────────────────────
ZED_SETTINGS_SRC="$WORKBENCH_DIR/editors/zed/settings.json"
ZED_SYNC_SETTINGS_JQ="$WORKBENCH_DIR/editors/zed/sync-settings.jq"
SUBLIME_SETTINGS_SRC="$WORKBENCH_DIR/editors/sublime/Preferences.sublime-settings"
SUBLIME_SYNC_SETTINGS_JQ="$WORKBENCH_DIR/editors/sublime/sync-settings.jq"

# ─── Editors — runtime paths ──────────────────────────────────────────────────
ZED_CONFIG_DIR="$HOME/.config/zed"
ZED_SETTINGS_FILE="$HOME/.config/zed/settings.json"
SUBLIME_PREFS_DIR="$HOME/Library/Application Support/Sublime Text/Packages/User"
SUBLIME_SETTINGS_FILE="$HOME/Library/Application Support/Sublime Text/Packages/User/Preferences.sublime-settings"

# The ~/.env.local variables that named models before config.yml's models.* did,
# each as VAR:KEY with the models.* key its value moved to. The AI_* names come
# first, and a key takes the first one set: the ANTHROPIC_* names are what those
# were renamed from, so where both are set the AI_* one is what was being read.
# Read by bin/migrations/20261023-models-from-env-local.sh, which carries the
# values over, and ai_warn_model_exports, which names any left behind.
# shellcheck disable=SC2034
LEGACY_MODEL_ENV_VARS="AI_MODEL:session AI_OPUS_MODEL:deep AI_SONNET_MODEL:standard AI_HAIKU_MODEL:light ANTHROPIC_MODEL:session ANTHROPIC_DEFAULT_OPUS_MODEL:deep ANTHROPIC_DEFAULT_SONNET_MODEL:standard ANTHROPIC_DEFAULT_HAIKU_MODEL:light"

# ─── Public surface snapshots ─────────────────────────────────────────────────
# One snapshot per released package, written by bin/local/generate-public-surface
# and diffed against a base ref by bin/local/check-surface-compat. Placement is
# load-bearing: the root release-please config sets exclude-paths: ["ai/claude"],
# so each snapshot's diff is attributed to the package that owns it.
WORKBENCH_SURFACE_RELPATH="public-surface.json"
AI_TOOLS_SURFACE_RELPATH="ai/claude/public-surface.json"
# Every snapshot, in the order the gate reports them.
PUBLIC_SURFACE_RELPATHS=("$WORKBENCH_SURFACE_RELPATH" "$AI_TOOLS_SURFACE_RELPATH")

# ─── Generated rule files ─────────────────────────────────────────────────────
TOOLS_GENERATED_RELPATH="ai/guidelines/rules/tools.generated.md"
GIT_GENERATED_RELPATH="ai/guidelines/rules/git.generated.md"
TOOLS_GENERATED_FILE="$WORKBENCH_DIR/$TOOLS_GENERATED_RELPATH"
GIT_GENERATED_FILE="$WORKBENCH_DIR/$GIT_GENERATED_RELPATH"

# ─── Auto-task sessions ───────────────────────────────────────────────────────
# run-auto-task exports WORKBENCH_AUTO_TASK before spawning its headless
# session, which runs the full hook set and so reaches the same Stop hooks that
# launched it. Every hook that would do work on the way back out checks this.
#
# Here rather than in lib/ai/session-count.sh because the callers do not share
# that file: the four cadence gates source it, the generator hooks source
# lib/ui.sh. constants.sh is what both reach.
#
# It replaced `claude --bare`, which stopped the cascade by skipping hooks
# altogether but also broke slash-command resolution, so the spawned session
# answered `Unknown command: /<skill>` and did nothing for six days.
_inside_auto_task() {
  [[ -n "${WORKBENCH_AUTO_TASK:-}" ]]
}
