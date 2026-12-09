#!/usr/bin/env bash
# repo-scoped: the plans and specs live in the workspace at the container every
# worktree of the repo shares, so having given them frontmatter is a fact about
# that repo rather than about any one checkout of it. The framework records it
# against the shared git dir, so a repo registered after the first sync is still
# visited.
#
# Not adoption-sensitive: it adds a block to files, it does not drain a path
# under the config or state root. A document written later without one is
# refused by the write guards, so the set this visits does not grow.
#
# Migration: give the plans and specs written before the frontmatter contract
# the block they lack, so the Plans panel and `workspace-list` stop reporting
# them as invalid.
#
# `workspace-doc-init` owns what goes in the block — a `status` from the
# document's own `Status:` line when it clearly says one, `parked` otherwise,
# `branch: n/a`, and the `spec` a plan's `Spec:` line names when that spec
# exists. This only calls it. The workspace is outside every checkout, so git
# cannot give a file back; the tool copies each original under
# `<state>/workspace-backup/<repo>-<hash>/<timestamp>/` before it writes.
#
# Run `workspace-doc-init --all` first for the dry run: it prints what each
# document would get and why, and writes nothing.
#
# A content refusal (a file that is not UTF-8, exit 1) is warned about once and
# still counts as done. Retrying would refuse the same file on every sync; the
# document stays as it was, and the lister keeps naming it. An I/O failure
# (cannot read, back up or write; exit 75) is retried on the next sync.

migration_20261208_workspace_docs_frontmatter() {
  local work_tree="$1"
  local summary status=0

  # An ordinary clone has no container, so no workspace to visit.
  "$BIN_SRC_DIR/resolve-workspace" "$work_tree" >/dev/null 2>&1 \
    || return "$MIGRATION_NOOP"

  # stderr is left alone so each refusal reaches the operator by name.
  summary="$("$AI_SRC_DIR/bin/workspace-doc-init" --repo-dir "$work_tree" --apply --quiet)" \
    || status=$?

  # 0 is done and 1 is "something was refused for its content"; anything else
  # is the tool or the filesystem failing, which a later sync may get past.
  if (( status > 1 )); then
    warn "workspace-doc-init failed for $work_tree (exit $status) — will retry on next run"
    return 1
  fi

  [[ -n "$summary" ]] || return "$MIGRATION_NOOP"
  info "$summary"
  return 0
}
