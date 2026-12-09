#!/usr/bin/env bash
# repo-scoped: the plans and specs live in the workspace at the container every
# worktree of the repo shares, so having given the archived ones frontmatter is a
# fact about that repo rather than about any one checkout of it. Recorded against
# the shared git dir, so a repo registered after the first sync is still visited.
#
# Not adoption-sensitive: it adds a block to files, it does not drain a path
# under the config or state root.
#
# Migration: give the documents already in plans/archive/ and specs/archive/ the
# frontmatter block they lack. The migration of 20261208 ran before an archive
# was part of the contract, so it left them without one. `workspace-doc-init`
# owns what goes in the block; it now reads archive/ too, and there a `draft` or
# `approved` a document claims for itself is `parked`, since an archived
# document is not live work. A second run finds nothing, and so does every
# repo with no archive.
#
# Originals are copied under `<state>/workspace-backup/<repo>-<hash>/<timestamp>/`
# before anything is written, the same as the earlier migration; run
# `workspace-doc-init --all` for the dry run. A content refusal (exit 1) is warned
# about once and counts as done; an I/O failure (exit 75) is retried next sync.

migration_20261209_workspace_archive_frontmatter() {
  local work_tree="$1"
  local summary status=0

  # An ordinary clone has no container, so no workspace to visit.
  "$BIN_SRC_DIR/resolve-workspace" "$work_tree" >/dev/null 2>&1 \
    || return "$MIGRATION_NOOP"

  summary="$("$AI_SRC_DIR/bin/workspace-doc-init" --repo-dir "$work_tree" --apply --quiet)" \
    || status=$?

  if (( status > 1 )); then
    warn "workspace-doc-init failed for $work_tree (exit $status) — will retry on next run"
    return 1
  fi

  [[ -n "$summary" ]] || return "$MIGRATION_NOOP"
  info "$summary"
  return 0
}
