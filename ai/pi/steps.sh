#!/usr/bin/env bash
# description: Pi coding agent config
# Pi setup steps — sourced by ai/setup.sh.
# All paths come from lib/constants.sh (loaded via lib/ui.sh before this file is sourced).

# Bootstrap when run standalone; when sourced, the caller has already set up the environment.
if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
  set -e
  WORKBENCH_DIR="$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)"
  . "$WORKBENCH_DIR/lib/ui.sh"
fi

# _pi_package_repo SOURCE — prints the owner/repo a GitHub package source names.
# Prints nothing for a source that names no GitHub repo — an npm spec, a local
# path, or a repo on another host — which the gate then leaves alone.
#
# A pinned `@ref` and a trailing `.git` are both stripped: the probe addresses a
# repo, and neither is part of its name.
_pi_package_repo() {
  local source="$1"
  if [[ ! "$source" =~ github\.com[:/]([^/]+)/([^/@#]+) ]]; then
    return 0
  fi
  printf '%s/%s' "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]%.git}"
}

# _pi_repo_reachable REPO — prints reachable, unreachable, or unknown for an
# owner/repo.
#
# The question the gate needs answered is whether the clone will succeed, which
# is not the same as whether this machine belongs to the owning org. A public
# user-owned repo has no org to belong to, and a deleted or team-restricted repo
# inside an org this machine does belong to still cannot be cloned.
#
# Unknown is every answer that is not a verdict: no gh, no auth, no network, or
# a scope the token lacks. It is distinct from unreachable because the two lead
# to opposite actions — a sync run offline must not withdraw a package that
# already works, and must not add one it could not verify.
_pi_repo_reachable() {
  local repo="$1" out status
  if ! command -v gh > /dev/null 2>&1; then
    printf 'unknown'
    return 0
  fi

  # No --jq: exit 0 is itself the allow signal, and repo JSON carries no field
  # worth reading here. The body is captured only so a failure's error text can
  # be matched, and is discarded on success.
  out=$(gh api "repos/$repo" 2>&1) && status=0 || status=$?

  if [[ $status -eq 0 ]]; then
    printf 'reachable'
    return 0
  fi
  # GitHub answers 404 for a private repo this token cannot see exactly as it
  # does for one that does not exist. Both mean the clone fails, so the gate
  # does not need to tell them apart.
  if [[ "$out" == *"HTTP 404"* || "$out" == *"Not Found"* ]]; then
    printf 'unreachable'
    return 0
  fi
  printf 'unknown'
}

# _pi_partition_packages ALLOWED_VAR BLOCKED_VAR — splits the template's packages
# into JSON arrays of what this machine was confirmed to reach and confirmed not to.
#
# An entry this machine cannot clone leaves Pi retrying the clone on every
# startup. Packages whose repo could not be probed land in neither array and are
# left however the live file has them.
#
# Every local here carries the __pi_ prefix for the same reason the namerefs carry
# __: a local sharing a name with the variable the caller named would shadow the
# nameref's target, and the result would be assigned to this scope rather than to
# the caller's — silently, since a nameref reports no error for it.
_pi_partition_packages() {
  local -n __allowed=$1
  local -n __blocked=$2
  local -a __pi_ok=() __pi_no=()
  local __pi_entry __pi_source __pi_repo __pi_verdict

  while IFS= read -r __pi_entry; do
    [[ -z "$__pi_entry" ]] && continue
    __pi_source=$(jq -r 'if type == "object" then .source else . end' <<< "$__pi_entry")
    __pi_repo=$(_pi_package_repo "$__pi_source")
    __pi_verdict=reachable
    [[ -n "$__pi_repo" ]] && __pi_verdict=$(_pi_repo_reachable "$__pi_repo")
    case "$__pi_verdict" in
      reachable)   __pi_ok+=("$__pi_entry") ;;
      unreachable) __pi_no+=("$__pi_entry"); skip "Pi package $__pi_source — cannot reach $__pi_repo" ;;
      *)           skip "Pi package $__pi_source — could not verify $__pi_repo is reachable" ;;
    esac
  done < <(jq -c '(.packages // [])[]' "$PI_SETTINGS_SRC")

  __allowed='[]'
  __blocked='[]'
  [[ ${#__pi_ok[@]} -gt 0 ]] && __allowed=$(printf '%s\n' "${__pi_ok[@]}" | jq -sc '.')
  [[ ${#__pi_no[@]} -gt 0 ]] && __blocked=$(printf '%s\n' "${__pi_no[@]}" | jq -sc '.')
  return 0
}

# _pi_rule_reaches_pi FILE — true when FILE is an always-on rule that is not
# scoped away from Pi.
#
# Two exclusions, for different reasons. A `paths:` rule is loaded by Claude
# Code only when a matching file is touched, and Pi has no path scoping for
# context files — carrying it would mean Ansible rules in a Go repo, in every
# session. That half is Pi's own question, which is why it lives here rather
# than in rule_harness_ok. The other half — a `harness:` list that omits pi —
# is the same opt-out workbench-rules and validate-rules ask about, so it is the
# shared predicate.
_pi_rule_reaches_pi() {
  local paths
  paths="$(frontmatter_field "$1" paths)"
  # `paths: []` reads back as the literal `[]` — frontmatter_field keeps an
  # inline list's brackets on purpose, so `harness: []` stays distinguishable
  # from an absent key. An empty list scopes the rule to nothing, which is not a
  # scope, so it is normalized away here rather than read as "path-scoped".
  paths="${paths//[[:space:]]/}"
  if [[ "$paths" == "[]" ]]; then
    paths=""
  fi
  [[ -n "$paths" ]] && return 1
  rule_harness_ok "$1" pi
}

# _pi_rule_body FILE — prints FILE with its opening frontmatter block removed.
#
# Pi has no use for `paths:` or `harness:`, and a stray YAML block mid-document
# reads as content. A file with no frontmatter prints unchanged.
_pi_rule_body() {
  awk 'NR==1 && /^---$/ { in_fm=1; next }
       in_fm && /^---$/ { in_fm=0; next }
       !in_fm { print }' "$1"
}

# step_pi_guidelines — generates Pi's global context file from the merged rule
# set every harness shares.
#
# Pi reads exactly one context file per directory, first match of
# AGENTS.override.md, AGENTS.md, AGENTS.MD, CLAUDE.md, CLAUDE.MD — so unlike
# skills, which symlink into both harnesses unchanged, this side has to be
# concatenated. The operator's escape hatch is the first of those names, which
# this step never writes and never removes.
#
# resolve_rules rather than a harness's installed directory: all three layers
# this machine applies — repo defaults, the operator's overrides, and the
# generated workbench.md — resolve without any harness having been installed,
# so a machine running Pi alone gets the same context file as one running both.
step_pi_guidelines() {
  local -A layers
  resolve_rules layers

  local -a included=()
  local name file
  # Sorted, not associative-array order, which bash gives no guarantees about:
  # a context file that changes with no rule change is noise in every diff an
  # operator takes of it.
  while IFS= read -r name; do
    [[ -z "$name" ]] && continue
    file="${layers[$name]}"
    # An unreadable entry is skipped rather than read. frontmatter_field answers
    # empty for a path that is not there, so such an entry passes
    # _pi_rule_reaches_pi and then kills awk in _pi_rule_body, taking the whole
    # sync down with it. A rule source deleted by hand between syncs produces
    # this state.
    if [[ ! -f "$file" || ! -r "$file" ]]; then
      warn "$file is not a readable rule file — leaving it out of Pi's context file"
      continue
    fi
    if ! _pi_rule_reaches_pi "$file"; then
      continue
    fi
    included+=("$file")
  done < <(printf '%s\n' "${!layers[@]}" | sort)

  if [[ ${#included[@]} -eq 0 ]]; then
    warn "no rule reaches Pi — skipping Pi's context file"
    return 0
  fi

  mkdir -p "$PI_AGENT_DIR"

  # Composed into a temp file and moved into place, so a failure leaves the
  # previous context file rather than a truncated one. rc carries the failure out
  # of the group — the tmp is removed and the step fails, rather than a partial
  # AGENTS.md.tmp outliving the run beside a missing AGENTS.md.
  local tmp="$PI_CONTEXT_FILE.tmp"
  local rc=0
  {
    printf '<!-- Generated by otto-workbench (step_pi_guidelines) from the rule\n'
    printf '     layers this machine resolves:\n'
    rules_layer_roots | sed 's/^/       /'
    printf '     Edits here are lost on the next sync. To replace this file\n'
    printf '     entirely, write %s/AGENTS.override.md — Pi\n' "$PI_AGENT_DIR"
    printf '     reads that in preference and the workbench never touches it. -->\n\n'
    [[ -f "$PI_CONTEXT_HEAD_SRC" ]] && { cat "$PI_CONTEXT_HEAD_SRC"; echo; }
    for file in "${included[@]}"; do
      printf -- '<!-- ─── %s ─── -->\n\n' "$(basename "$file")"
      _pi_rule_body "$file" || rc=1
      echo
    done
  } > "$tmp"

  if (( rc != 0 )); then
    rm -f "$tmp"
    err "Could not read every rule — leaving $PI_CONTEXT_FILE as it was"
    return 1
  fi
  mv "$tmp" "$PI_CONTEXT_FILE"

  [[ "${WORKBENCH_SYNC:-}" != true ]] \
    && success "Pi guidelines → $PI_CONTEXT_FILE (${#included[@]} rules)" || true
  return 0
}

# step_install_pi — installs Pi via its own installer unless pi is already on
# PATH.
#
# Pi ships as an npm package with no Homebrew formula. The installer is used
# rather than a bare `npm install -g` because it pins through the published
# npm-shrinkwrap and applies the registry min-age flags; the copy it leaves
# behind is an ordinary npm global either way, which `pi update` maintains. The
# installer prompts on /dev/tty for a missing Node and for a PATH edit it does
# not need here, and skips both when no terminal is attached.
#
# Gated on whether a pi runs, not a path: the installer writes to npm's global
# prefix, which varies by machine, so there is no fixed launcher to test by name.
# That gate means this step never moves a pi that is already there — keeping an
# installed host current is step_update_pi's job, and it runs on every sync.
#
# A mise shim with no version behind it (a repo pins pi, nothing global does) is
# not a pi that runs. The installer also refuses to run without a terminal while
# any other `pi` is on PATH, and that shim counts, so the install runs with
# mise's shims directory off PATH. The gate above is asked with the full PATH, so
# a working shim is still left alone.
#
# The strip happens inside `_pi_user_scope`, after `mise hook-env` has rewritten
# PATH for $HOME. Stripping in the caller is undone: under `mise activate`,
# hook-env re-exports PATH with `$MISE_SHIMS_DIR` included.
step_install_pi() {
  if _pi_runnable; then
    _pi_user_scope install_via_installer pi "$PI_INSTALL_URL" "Pi"
    return
  fi
  _pi_user_scope _pi_install_without_shims
}

# _pi_install_without_shims — runs Pi's installer with `$MISE_SHIMS_DIR` off PATH.
#
# Called from inside `_pi_user_scope` so mise hook-env has already dropped a
# repo-pinned pi. `mise which node` is asked here rather than in the caller, so
# a shim-only shell still finds node after the shims directory is gone.
_pi_install_without_shims() {
  local entry stripped="" node_bin=""
  local -a entries
  IFS=: read -ra entries <<< "$PATH"
  for entry in "${entries[@]}"; do
    [[ -n "$entry" && "$entry" != "$MISE_SHIMS_DIR" ]] || continue
    stripped+="${stripped:+:}$entry"
  done
  node_bin="$(mise which node 2>/dev/null)" || true
  if [[ -n "$node_bin" ]]; then
    node_bin="${node_bin%/*}"
    if [[ ":$stripped:" != *":$node_bin:"* ]]; then
      stripped+="${stripped:+:}$node_bin"
    fi
  fi
  PATH="$stripped" install_via_installer pi "$PI_INSTALL_URL" "Pi"
}

# step_pi_entrypoint — removes the `pi` link Pi's installer leaves in
# ~/.local/bin, so a repo that pins its own pi through mise is not shadowed by
# the unpinned managed one.
#
# ~/.local/bin is first on PATH (zsh/env.sh `workbench_path`), so a launcher
# linked there wins over mise's shim and the repo's pin never runs; the
# toolchain guard in such a repo then refuses every mise command. The launcher
# itself stays reachable from $PI_BIN_DIR, which sits behind the shims.
#
# Only a symlink that resolves to the managed launcher is removed. A regular
# file or a link to anything else is the operator's and is left in place with a
# warning naming it. $PI_BIN_DIR is then put on this run's PATH if it is not
# there: ensure_tool_path skips a directory that did not exist when it ran, and
# the steps after this one still need to find `pi`.
step_pi_entrypoint() {
  local link="$LOCAL_BIN_DIR/pi" launcher="$PI_BIN_DIR/pi"

  if [[ -L "$link" ]]; then
    local resolved_link resolved_launcher
    resolved_link="$(realpath "$link" 2>/dev/null)" || resolved_link=""
    resolved_launcher="$(realpath "$launcher" 2>/dev/null)" || resolved_launcher=""
    if [[ -x "$launcher" && -n "$resolved_link" && "$resolved_link" == "$resolved_launcher" ]]; then
      rm -f "$link" || { err "Could not remove $link"; return 0; }
      hash -d pi 2>/dev/null || true
      [[ "${WORKBENCH_SYNC:-}" != true ]] && success "Removed $link (shadowed repo-pinned pi)" || true
    else
      warn "$link is not Pi's managed launcher link — leaving it in place"
    fi
  elif [[ -e "$link" ]]; then
    warn "$link is not a link to Pi's managed launcher — leaving it in place"
  fi

  if [[ -x "$launcher" && ":$PATH:" != *":$PI_BIN_DIR:"* ]]; then
    PATH="$PATH:$PI_BIN_DIR"
  fi
  return 0
}

# _clear_pi_extension_entry PATH — empties an extension-root slot the workbench
# owns, with the same tri-state contract as _clear_skill_entry.
#
# Returns 0 once the slot is empty — either it already was, or its content was
# just removed. Returns 1 when the slot holds something the operator wrote and
# is left untouched: a refusal, reported with warn(), not a failure. Returns 2
# when the slot was the workbench's own but the removal itself failed.
#
# Only a symlink is ever the workbench's here, because this step only ever
# writes symlinks — unlike skills, no content is generated on the fly, so there
# is no marker file and nothing to distinguish a real directory from a
# hand-written extension. ~/.pi/agent/extensions is exactly where Pi's own docs
# tell an operator to put one, so a real directory is always theirs.
_clear_pi_extension_entry() {
  local path="$1"
  if [[ -L "$path" ]]; then
    if ! workbench_symlink_owned "$path" extensions; then
      warn "$path was not installed by the workbench — leaving it in place"
      return 1
    fi
    rm -f "$path" || { err "Could not remove symlink $path"; return 2; }
    return 0
  fi
  [[ -e "$path" ]] || return 0
  warn "$path was not installed by the workbench — leaving it in place"
  return 1
}

# _prune_pi_extensions TARGET_DIR LAYERS_VAR — removes workbench-installed
# extensions the layers no longer name.
#
# Globs "$target"/* rather than "$target"/*/, because the trailing-slash form
# only matches entries that *resolve* as directories — and a retired extension
# leaves a dangling symlink, which is precisely what has to be visited.
#
# The nameref's __ prefix is mandatory: a local of the same name in this
# function would shadow the caller's array rather than reference it.
_prune_pi_extensions() {
  local target="$1"
  local -n __extension_layers=$2
  local item entry name
  for item in "$target"/*; do
    entry="${item%/}"
    [[ -L "$entry" || -d "$item" ]] || continue
    name=$(basename "$item")
    [[ -z "${__extension_layers[$name]+set}" ]] || continue

    _clear_pi_extension_entry "$entry" || continue
    [[ "${WORKBENCH_SYNC:-}" != true ]] && echo -e "  ${DIM}⊘ pruned $name${NC}" || true
  done
  return 0
}

# step_pi_extensions — installs every workbench Pi extension into Pi's global
# extension root.
#
# Pi auto-discovers ~/.pi/agent/extensions/<name>/index.ts and follows symlinks
# when it does, so one source tree reaches Pi with no copy and no compile — it
# loads the TypeScript through jiti. The same arrangement step_skills uses for
# ~/.agents/skills.
#
# Directory-form rather than a flat <name>.ts for two mechanical reasons.
# resolve_layers keys on the full basename, so a flat layout would spell the
# override sentinel <name>.ts.disabled while every other override in the
# workbench is <name>.disabled. And Pi reads a package.json inside the
# directory, so an extension that later needs npm dependencies needs no move.
#
# Supports user overrides: overrides/ai/pi/extensions/<name>/ replaces the
# default, overrides/ai/pi/extensions/<name>.disabled suppresses it.
#
# Only what the workbench installed is ever removed — see
# _clear_pi_extension_entry. An extension an operator disabled through `pi
# config` stays disabled across syncs: that writes an enablement flag into
# settings, which nothing here touches, and operator intent should win.
#
# ai/pi/extensions-cli/ is deliberately not installed. What lives there is
# passed with --extension by one pipeline and must not load in every session.
#
# A _-prefixed directory is a shared module the extensions import, not an
# extension — see ai/pi/extensions/_shared. It is skipped silently, because the
# entry-point warning below exists to name a *malformed* extension and a
# warning on every sync for a directory that is correct as it stands is the
# noise that hides one.
step_pi_extensions() {
  [[ -d "$PI_EXTENSIONS_SRC_DIR" ]] \
    || { warn "No Pi extensions in $PI_EXTENSIONS_SRC_DIR — skipping"; return; }
  mkdir -p "$PI_EXTENSIONS_DIR"
  [[ "${WORKBENCH_SYNC:-}" != true ]] \
    && info "Installing Pi extensions to $PI_EXTENSIONS_DIR/" || true

  local -A layers
  resolve_layers "$PI_EXTENSIONS_SRC_DIR" "$USER_PI_EXTENSIONS_DIR" "*/" layers

  _prune_pi_extensions "$PI_EXTENSIONS_DIR" layers

  local name source
  for name in "${!layers[@]}"; do
    source="${layers[$name]}"

    # Shared module rather than an extension — never installed, never warned.
    [[ "$name" == _* ]] && continue

    # Pi's own entry-point rule, checked here so a malformed override is named
    # rather than silently discovered as nothing. Pi reads package.json first,
    # then index.ts, then index.js.
    if [[ ! -f "$source/index.ts" && ! -f "$source/index.js" \
       && ! -f "$source/package.json" ]]; then
      warn "No index.ts, index.js or package.json in $source — skipping $name"
      continue
    fi

    install_symlink "$source" "$PI_EXTENSIONS_DIR/$name" "$name → pi"
  done
  return 0
}

# _pi_models OUT — sets OUT to the Pi half of wb_config_harness_models: the
# defaultModel, defaultProvider, defaultThinkingLevel, enabledModels and
# modelThinkingLevels the machine-wide `models.*` name. A key nothing names is
# absent, so the overlay in sync-settings.jq leaves Pi's own value standing.
# A nameref rather than stdout, so the warning below is printed, not captured.
#
# A config that cannot be read sets OUT to {} and warns, the same as Claude
# Code's step: the models Pi has are kept rather than withdrawn over a typo.
_pi_models() {
  local -n __pm_out=$1
  __pm_out='{}'
  local view
  if ! view=$(wb_config_harness_models); then
    warn "Pi's model settings left as they were — fix the models section of config.yml"
    return 0
  fi
  __pm_out=$(jq -c '.pi' <<< "$view")
}

# _pi_warn_unknown_models SETTINGS_JSON — warn when the merged settings name a
# model pi does not list: the defaultModel, and every enabledModels entry. Never
# fails the sync: a missing or broken `pi` is skipped, because pi may be absent
# or offline and a 404 mid-review is still how those machines find out. Quiet
# when every model is listed.
#
# The defaultModel is checked whoever wrote it. With models.session unset the
# workbench leaves Pi's own value in place, and a stale one there — an id the
# provider has since retired — fails every prompt the same way a wrong config
# value would.
#
# A `provider/id` entry is checked under that provider. A bare id is checked
# under the merged defaultProvider, or under any provider when there is none,
# since that is where pi resolves it from.
#
# The catalog is the user's own pi's, asked from $HOME: a repo whose
# .mise.toml pins an older pi, or whose .pi/settings.json loads other
# packages, lists a different catalog, and the warning would blame values
# that are correct for the pi the operator actually runs.
#
# A provider with no rows at all is one pi did not load, not a set of wrong
# ids, so it gets one warning instead of one per model. The Vertex
# extensions decline to register when the shell has no GOOGLE_CLOUD_PROJECT or
# no ADC file — typically a shell started before ~/.env.local or
# `gcloud auth application-default login` supplied them — and a missing or
# broken extension clone looks the same from here, so the message names both.
_pi_warn_unknown_models() {
  local settings="$1"

  # pi may be absent (a Claude-only machine) or a mise shim with no version.
  # Skip rather than fail.
  _pi_runnable || return 0

  local default_provider
  default_provider=$(jq -r '.defaultProvider // ""' <<< "$settings" 2> /dev/null) || return 0

  local -a refs=()
  local ref
  while IFS= read -r ref; do
    [[ -n "$ref" ]] && refs+=("$ref")
  done < <(jq -r '[.defaultModel // empty] + (.enabledModels // []) | unique[]' <<< "$settings" 2> /dev/null)
  (( ${#refs[@]} > 0 )) || return 0

  local listing
  listing=$(_pi_user_catalogue) || {
    warn "Pi models were not checked: ${listing}"
    return 0
  }
  [[ -n "$listing" ]] || return 0

  local -A listed=() listed_any=() loaded=()
  local col1 col2
  while read -r col1 col2 _ || [[ -n "$col1" ]]; do
    [[ "$col1" == "provider" ]] && continue
    [[ -n "$col2" ]] || continue
    listed["$col1/$col2"]=1
    listed_any["$col2"]=1
    loaded["$col1"]=1
  done <<< "$listing"

  local provider id
  local -A reported=()
  for ref in "${refs[@]}"; do
    provider="$default_provider"
    id="$ref"
    if [[ "$ref" == */* ]]; then
      provider="${ref%%/*}"
      id="${ref#*/}"
    fi

    if [[ -z "$provider" ]]; then
      [[ -n "${listed_any[$id]+x}" ]] && continue
      warn "Pi lists no model $id under any provider — set models.* in config.yml to one it lists"
      continue
    fi

    if [[ -z "${loaded[$provider]+x}" ]]; then
      [[ -n "${reported[$provider]+x}" ]] && continue
      reported["$provider"]=1
      _pi_warn_provider_not_loaded "$provider"
      continue
    fi

    [[ -n "${listed[$provider/$id]+x}" ]] && continue
    warn "$id is not listed under $provider — set models.* in config.yml to a model pi lists"
  done
  return 0
}

# _pi_warn_provider_not_loaded PROVIDER — the one warning for a provider pi
# lists no rows for. The project/ADC advice is the Vertex extensions' alone;
# another provider gets only the extension-refresh hint.
_pi_warn_provider_not_loaded() {
  if [[ "$1" == google-vertex* ]]; then
    warn "Pi lists no models under $1 — the provider did not load. Check GOOGLE_CLOUD_PROJECT and ADC in this shell (a shell started before ~/.env.local set them lacks them: start a new one), or run: pi update --extensions"
    return 0
  fi
  warn "Pi lists no models under $1 — the provider did not load. Check that its extension is installed and configured, or run: pi update --extensions"
}

# _pi_warn_no_default_model SETTINGS_JSON — warn when the merged settings leave
# Pi with no defaultModel. Pi then picks its first provider's default, which on
# a Vertex machine is a Gemini preview that the configured location may not
# serve: every prompt 404s, and the cause is a missing line, not a broken model.
# Skipped on a machine without pi, where the settings file is inert.
_pi_warn_no_default_model() {
  _pi_runnable || return 0
  jq -e '.defaultModel // empty' <<< "$1" > /dev/null 2>&1 && return 0
  warn "Pi has no default model — run: otto-workbench config set models.session <tier or model>, or pi falls back to its first provider's default"
  return 0
}

# step_pi_settings — merges the workbench's managed keys into Pi's global settings.
#
# Merged rather than copied because Pi writes to the same file: `pi install`,
# `pi config` and Ctrl+S in /model all land in ~/.pi/agent/settings.json.
# Template scalars override the live file on every sync so the workbench stays
# authoritative. Model settings come from the machine-wide `models.*` in
# config.yml — the same place Claude Code's step reads them — and are applied
# after template scalars so they always win.
step_pi_settings() {
  mkdir -p "$PI_AGENT_DIR"

  local existing="{}" content
  content=$(cat "$PI_SETTINGS_FILE" 2> /dev/null) || true
  [[ -n "$content" ]] && existing="$content"

  local allowed blocked
  _pi_partition_packages allowed blocked

  local models
  _pi_models models

  local result
  result=$(jq -n \
    --argjson t "$(cat "$PI_SETTINGS_SRC")" \
    --argjson e "$existing" \
    --argjson allowed "$allowed" \
    --argjson blocked "$blocked" \
    --argjson models "$models" \
    -f "$PI_SYNC_SETTINGS_JQ") \
    || { err "Failed to sync Pi settings"; return 1; }
  _pi_warn_no_default_model "$result"

  printf '%s\n' "$result" > "$PI_SETTINGS_FILE"
  local label="Pi settings synced"
  [[ "$existing" == "{}" ]] && label="Pi settings written"
  [[ "${WORKBENCH_SYNC:-}" != true ]] && success "$label" || true
  return 0
}

# _pi_user_scope CMD [ARGS...] — runs CMD from $HOME with mise's environment
# re-derived there, so `pi` resolves to the user's own install rather than to
# whatever the directory sync was started from pins.
#
# The pi steps below speak for this machine's user scope, but `pi` is resolved
# from PATH, and PATH is the operator's shell's. Started inside a repo whose
# .mise.toml pins npm:@earendil-works/pi-coding-agent, mise activation has put
# that pin ahead of everything else: `pi update` then runs against a binary pi
# cannot move, the validator compares the user clones against the project's
# pi, and the report names a cure (`pi update`) that cannot work. The same
# sync from $HOME reports the machine correctly.
#
# cd alone is not enough under `mise activate`: its hook rewrites PATH on a
# prompt, not on a cd in a child process, so the project's paths would stay.
# `mise hook-env` recomputes them for the new directory and drops the ones it
# added for the old one (tracked in __MISE_DIFF). Shim-only setups need only
# the cd — a shim resolves from the cwd. A subshell keeps both changes off the
# rest of the sync.
_pi_user_scope() {
  (
    cd "$HOME" || exit 1
    if [[ -n "${__MISE_DIFF:-}" ]] && command -v mise > /dev/null 2>&1; then
      # Best-effort: if mise cannot answer, the cd above still moves every
      # shim-resolved pi to user scope, and the validator names the binary it
      # checked, so a pin that survives is reported rather than hidden.
      eval "$(mise hook-env -s bash 2> /dev/null)" || true
    fi
    "$@"
  )
}

# _pi_runnable — true when the user's own pi runs, not a mise shim with no
# version behind it. sync_pi and step_install_pi already asked this; every
# later step that used `command -v pi` now asks it too, so a skipped install
# during `ai/setup.sh` does not run `pi update` through a broken shim.
_pi_runnable() {
  _pi_user_scope _cmd_runnable pi
}

# _pi_user_via FUNC [ARGS...] — resolve python3 on this PATH, then run
# FUNC PYTHON ARGS... under `_pi_user_scope`.
#
# python3 is resolved here, then passed into `_pi_user_scope` so mise's
# hook-env can put the user's `pi` on PATH without replacing the workbench
# interpreter. stderr is merged so a caller that captures stdout still
# sees why a failure failed.
_pi_user_via() {
  local py func
  py=$(command -v python3) || {
    echo "python3 not found"
    return 1
  }
  func="$1"
  shift
  _pi_user_scope "$func" "$py" "$@" 2>&1
}

# _pi_user_catalogue — prints the bounded listing on stdout, or a reason
# on stdout with a non-zero status.
_pi_user_catalogue() {
  _pi_user_via wb_pi_catalogue
}

# _pi_user_bounded CMD... — runs CMD under the REFRESH bound in user scope.
# Prints nothing on success; on failure prints the reason on stdout
# (stderr merged) and returns non-zero.
_pi_user_bounded() {
  _pi_user_via wb_run_bounded -- "$@"
}

# step_pi_packages — refreshes the git package clones Pi resolves from
# settings.json, so a user-scope clone cannot sit at a SHA the installed pi
# cannot serve.
#
# Pi clones a `git:` package once and then reuses whatever is on disk:
# resolvePackageSources refetches only for `temporary` scope, so a user clone
# freezes at the SHA it had on its first run and nothing moves it again.
# `pi update` with no target updates the host binary alone — that is what
# step_update_pi does, immediately before this step, so the clones are
# refreshed against the pi they will actually run under.
#
# That skew is silent in the direction that matters. A provider predating pi
# 0.86's TranscriptContext sends the model no system prompt and no tool
# declarations, so the agent cannot call a tool and answers without one —
# runs exit 0 having done no work. bin/local/validate-pi-extension-clones
# reports the condition; this is what cures it, and the two belong together
# or the gate is a red light with no pedal.
#
# --no-approve because sync speaks for this machine's user scope only. Without
# it, a sync run from inside a repo carrying .pi/settings.json would adopt and
# update that project's packages too — the operator's call, not something a
# config re-apply should make for them.
#
# A pinned package stays pinned: pi resolves the declared ref, so an `@v6.3.0`
# entry re-fetches that tag rather than advancing. Non-fatal, because a
# machine that is offline or behind a forge that is down should still get the
# rest of its config applied.
step_pi_packages() {
  _pi_runnable || { warn "pi not found in PATH — skipping"; return; }

  [[ "${WORKBENCH_SYNC:-}" != true ]] && info "Refreshing Pi packages" || true

  local reason
  if reason=$(_pi_user_bounded pi update --extensions --no-approve); then
    [[ "${WORKBENCH_SYNC:-}" != true ]] && success "Pi packages refreshed" || true
  else
    warn "Could not refresh Pi packages — ${reason} — run: pi update --extensions"
  fi
  return 0
}

# step_update_pi — moves the installed pi forward, so the host does not sit
# still while the package clones beside it advance.
#
# step_install_pi is gated on whether a pi runs: it installs a machine that has
# no pi and says "already installed" to every machine that does. Nothing else
# touched the host, so a pi installed once stayed at that release indefinitely
# — this machine reached twelve releases behind that way while step_pi_packages
# kept pulling its clones up to upstream main every sync. That is the skew
# bin/local/validate-pi-extension-clones exists to catch, manufactured by the
# sync that was meant to prevent it.
#
# Ordered before step_pi_packages so the host moves first and the clones are
# then refreshed against the pi they will actually run under.
#
# Does not install: a machine without pi is one whose operator did not choose
# the tool, and sync re-applies config rather than adding tools. Same guard
# sync_pi itself carries.
#
# Non-fatal, for the same reason step_pi_packages is: an offline machine
# should still get the rest of its config applied. The gate is what reports a
# host left behind by a failure here — a warning scrolls past, and this one
# would otherwise be the only notice.
step_update_pi() {
  _pi_runnable || { warn "pi not found in PATH — skipping"; return; }

  [[ "${WORKBENCH_SYNC:-}" != true ]] && info "Updating Pi" || true

  local reason
  if reason=$(_pi_user_bounded pi update); then
    [[ "${WORKBENCH_SYNC:-}" != true ]] && success "Pi is current" || true
  else
    warn "Could not update Pi — ${reason} — run: pi update"
  fi
  return 0
}

# step_pi_verify — reports skew that survived the two updates above.
#
# Both of those steps are non-fatal by design: an offline machine should still
# get the rest of its config applied. That leaves the failure this whole gate
# exists for reachable through the happy path — `pi update` warns, the warning
# scrolls past, and the machine goes on running agents against a host its
# clones have moved beyond. Acting without checking is how the drift was
# introduced; checking after acting is what makes the sync's claim true.
#
# The validator is the same one pre-push runs, so this adds no second
# definition of skew — it moves the existing one to where the damage happens.
# An operator who syncs and then runs agents may not push for days.
#
# Reads only what is already on disk: no network, about a second for the ten
# clones on this machine.
#
# Non-fatal like its siblings, and for a further reason: the condition is
# usually not the operator's to fix in the moment — a clone lagging its host
# waits on upstream. Saying so is the whole job.
step_pi_verify() {
  _pi_runnable || { warn "pi not found in PATH — skipping"; return; }

  local validator="$BIN_SRC_DIR/local/validate-pi-extension-clones"
  if [[ ! -x "$validator" ]]; then
    warn "Cannot verify Pi clones — $validator is missing or not executable"
    return 0
  fi

  [[ "${WORKBENCH_SYNC:-}" != true ]] && info "Verifying Pi clones" || true

  if _pi_user_scope "$validator" --quiet; then
    [[ "${WORKBENCH_SYNC:-}" != true ]] && success "Pi host and clones agree" || true
  else
    warn "Pi host and clones disagree — see above; agents may lose their tools"
  fi
  return 0
}

# step_pi_models — checks the models Pi's settings name against the catalog the
# user's pi actually serves.
#
# Runs after step_pi_packages, not inside step_pi_settings: the catalog for a
# provider comes from its extension clone, and the clone is what that step
# refreshes. Asked earlier, a clone the same sync was about to repair lists no
# models, and every correct id reads as unknown.
step_pi_models() {
  _pi_runnable || return 0
  local settings
  settings=$(cat "$PI_SETTINGS_FILE" 2> /dev/null) || return 0
  _pi_warn_unknown_models "$settings"
}

# step_pi_compaction — sizes Pi's per-model compaction reserves from the
# machine-wide `context.compact_at`, so every model whose window is wider than
# the ceiling compacts at it. Pi compacts when
# `contextTokens > contextWindow - reserveTokens`; the reserve that turns that
# into the ceiling depends on each model's window, which only the catalogue
# knows — hence a step after step_pi_packages, for the reason step_pi_models
# gives, rather than a key in step_pi_settings' overlay.
#
# Writes `compaction.modelOverrides["provider/id"].reserveTokens` for each listed
# model wider than the ceiling, and removes it from each listed model at or under
# it, so lowering or raising the ceiling never leaves a stale reserve behind.
# Other fields of an entry (keepRecentTokens), and entries for models the
# catalogue does not list, are left as they are. While the ceiling is set it owns
# the reserve of every listed model: a hand-set one is replaced.
#
# Unset, each reserve $COMPACTION_RECORD_FILE says an earlier sync wrote is
# withdrawn while it still holds that value, and nothing else is touched. The
# catalogue is listed only when there is a ceiling to size against.
step_pi_compaction() {
  _pi_runnable || return 0

  local view
  if ! view=$(wb_config_harness_context); then
    warn "Pi's compaction settings left as they were — fix the context section of config.yml"
    return 0
  fi

  local reserves='{}' withdraw='{}'
  if jq -e '.compact_at == null' <<< "$view" > /dev/null; then
    withdraw=$(wb_compaction_record pi)
    [[ "$withdraw" != '{}' ]] || return 0
  else
    local listing
    listing=$(_pi_user_catalogue) || {
      warn "Pi lists no models, so context.compact_at was not applied to Pi: ${listing}"
      return 0
    }
    if ! view=$(wb_config_harness_context "$listing"); then
      warn "Pi's compaction settings left as they were — fix the context section of config.yml"
      return 0
    fi
    reserves=$(jq -c '.pi.reserveTokens' <<< "$view")
    if [[ "$reserves" == '{}' ]]; then
      warn "Pi lists no models, so context.compact_at was not applied to Pi — run otto-workbench sync again once pi --list-models works"
      return 0
    fi
  fi

  local existing="{}" content
  content=$(cat "$PI_SETTINGS_FILE" 2> /dev/null) || true
  [[ -n "$content" ]] && existing="$content"

  local result
  result=$(jq --argjson reserves "$reserves" --argjson withdraw "$withdraw" '
    def drop($k):
      del(.compaction.modelOverrides[$k].reserveTokens)
      | if .compaction.modelOverrides[$k] == {} then del(.compaction.modelOverrides[$k]) else . end;
    reduce ($reserves | to_entries[]) as $r (.;
      if $r.value != null then .compaction.modelOverrides[$r.key].reserveTokens = $r.value
      elif .compaction.modelOverrides[$r.key] == null then .
      else drop($r.key) end)
    | reduce ($withdraw | to_entries[]) as $r (.;
      if .compaction.modelOverrides[$r.key].reserveTokens == $r.value then drop($r.key) else . end)
    | if .compaction.modelOverrides == {} then del(.compaction.modelOverrides) else . end
    | if .compaction == {} then del(.compaction) else . end
  ' <<< "$existing") || { err "Failed to write Pi's compaction settings"; return 1; }

  if [[ "$result" != "$(jq . <<< "$existing")" ]]; then
    wb_write_json_file "$PI_SETTINGS_FILE" "$result" \
      || { err "Failed to write $PI_SETTINGS_FILE"; return 1; }
  fi
  wb_compaction_record_set pi "$(jq -c 'with_entries(select(.value != null))' <<< "$reserves")" \
    || warn "Could not record Pi's compaction reserves in $COMPACTION_RECORD_FILE — unsetting context.compact_at will not withdraw them"
  return 0
}

# _export_pi_config DIR — copies Pi config into DIR for tarball export.
_export_pi_config() {
  local dest="$1"
  mkdir -p "$dest"
  if [[ -f "$PI_SETTINGS_SRC" ]]; then
    cp "$PI_SETTINGS_SRC" "$dest/settings.json"
  fi
}

# sync_pi — runs all Pi sync steps non-interactively.
# Called automatically by otto-workbench sync via the sync_<tool> convention.
#
# A machine without Pi is left alone rather than installed onto: sync re-applies
# config, and the install belongs to setup, where the operator chose the tool.
# Same guard sync_claude carries.
sync_pi() {
  _pi_runnable || { warn "pi not found in PATH — skipping"; return; }

  sync_header "pi entrypoint"
  step_pi_entrypoint

  sync_header "pi settings → $PI_SETTINGS_FILE"
  step_pi_settings

  sync_header "pi extensions → $PI_EXTENSIONS_DIR/"
  step_pi_extensions

  sync_header "pi guidelines → $PI_CONTEXT_FILE"
  step_pi_guidelines

  sync_header "pi host"
  step_update_pi

  sync_header "pi packages"
  step_pi_packages

  sync_header "pi skew"
  step_pi_verify

  sync_header "pi models"
  step_pi_models

  sync_header "pi compaction"
  step_pi_compaction
}

register_pi_steps() {
  register_step "Install pi"     step_install_pi
  register_step "Pi entrypoint"  step_pi_entrypoint
  register_step "Pi settings"    step_pi_settings
  register_step "Pi extensions"  step_pi_extensions
  register_step "Pi guidelines"  step_pi_guidelines
  register_step "Update pi"      step_update_pi
  register_step "Pi packages"    step_pi_packages
  register_step "Pi skew"        step_pi_verify
  register_step "Pi models"      step_pi_models
  register_step "Pi compaction"  step_pi_compaction
}

# ─── Standalone execution ─────────────────────────────────────────────────────

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
  echo -e "${BOLD}${BLUE}Pi sync${NC}\n"
  sync_pi
  echo
  success "Pi sync complete!"
fi
