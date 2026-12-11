#!/usr/bin/env bash
# repo-scoped: the plans and specs live in the workspace at the container every
# worktree of the repo shares, so normalizing their filenames and adding
# `created` is a fact about that repo rather than about any one checkout of it.
# Recorded against the shared git dir, so a repo registered after the first
# sync is still visited.
#
# Not adoption-sensitive: it upgrades workspace documents, it does not drain a
# path under the config or state root.
#
# Migration: bring existing plans and specs up to the `<slug>.md` filename and
# `created: YYYY-MM-DD` frontmatter contract through `plans init`.
#
# Originals are copied under `<state>/workspace-backup/<repo>-<hash>/<timestamp>/`
# before anything is written; run `plans init --all` for the dry run. A content
# refusal (exit 1) is warned about once and counts as done; an I/O failure
# (exit 75) is retried next sync.

migration_20261211_workspace_docs_naming_and_created() {
  local work_tree="$1"
  local summary status=0

  # An ordinary clone has no container, so no workspace to visit.
  "$BIN_SRC_DIR/resolve-workspace" "$work_tree" >/dev/null 2>&1 \
    || return "$MIGRATION_NOOP"

  summary="$("$AI_SRC_DIR/bin/plans" init --repo-dir "$work_tree" --apply --quiet)" \
    || status=$?

  if (( status > 1 )); then
    warn "plans init failed for $work_tree (exit $status) — will retry on next run"
    return 1
  fi

  [[ -n "$summary" ]] || return "$MIGRATION_NOOP"
  info "$summary"
  return 0
}
