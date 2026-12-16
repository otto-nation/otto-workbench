#!/usr/bin/env bash
# Migration: withdraw the retired git:github.com/usemaximum/pi-extensions
# package from Pi's live global settings and remove its local clone.
#
# Earlier syncs installed that package from ai/pi/settings.json. Now that the
# repository is archived and dropped from the template, sync-settings.jq will
# not withdraw it on its own — withdrawal there is driven by reachability, not
# by template diff, and an archived repo still responds HTTP 200. Removing a
# package the workbench once installed is therefore a migration.
#
# Any operator-managed `extensions` paths or other `packages` entries are left
# untouched.

migration_20261216_drop_pi_extensions() {
  local ident='git:github.com/usemaximum/pi-extensions'
  local clone_dir="$PI_AGENT_DIR/git/github.com/usemaximum/pi-extensions"
  local changed=0

  local present=1
  if [[ -f "$PI_SETTINGS_FILE" ]]; then
    local rc=0
    jq -e --arg id "$ident" '
      (.packages // [])
      | any((if type == "object" then .source else . end) | type == "string" and (sub("@[^@/:]+$"; "") == $id))
    ' "$PI_SETTINGS_FILE" > /dev/null || rc=$?
    if [[ $rc -eq 0 ]]; then
      present=0
    elif [[ $rc -ne 1 ]]; then
      warn "Could not parse $PI_SETTINGS_FILE; left unchanged"
      return 1
    fi
  fi

  if [[ $present -eq 0 ]]; then
    # Sibling temp file and atomic rename, so a failure mid-write leaves the original.
    local tmp="$PI_SETTINGS_FILE.tmp.$$"
    if ! jq --arg id "$ident" '
      .packages |= map(select(((if type == "object" then .source else . end) | type == "string" and (sub("@[^@/:]+$"; "") == $id)) | not))
    ' "$PI_SETTINGS_FILE" > "$tmp"; then
      rm -f "$tmp"
      warn "Could not remove pi-extensions from $PI_SETTINGS_FILE; left unchanged"
      return 1
    fi
    mv "$tmp" "$PI_SETTINGS_FILE"
    changed=1
  fi

  if [[ -e "$clone_dir" || -L "$clone_dir" ]]; then
    rm -rf "${clone_dir:?}"
    rmdir "$(dirname "$clone_dir")" 2> /dev/null || true
    changed=1
  fi

  [[ $changed -eq 1 ]] || return "$MIGRATION_NOOP"
  success "Removed retired pi-extensions package from Pi"
}
