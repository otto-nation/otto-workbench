#!/usr/bin/env bash
set -e
# checkout-scoped: moves files inside each work tree's .claude/, so being done is
# a fact about a work tree and not about the machine.
# Migration: move the generated anatomy index and ceiling-debt ledger from
# .claude/ to .agents/, where the generators now write them. Both are
# regenerated and gitignored, so a file left behind is stale rather than lost;
# moving it keeps the index current until the next session refreshes it.
#
# A tracked copy is left where it is. The files are ignored by name, so one a
# project committed anyway is that project's, and `mv` would show as a deleted
# tracked file in its tree. A work tree with neither file, or whose files were
# already moved, answers MIGRATION_NOOP.
#
# The ignore entry is written before the file lands, so the moved file is never
# untracked. `.claude/.gitignore` keeps its old entries: removing them would edit
# a tracked file in every project to retire a rule that matches nothing.

# _agent_artifacts_ignore DIR NAME — ensures DIR/.gitignore lists NAME.
_agent_artifacts_ignore() {
  local dir="$1" name="$2"
  mkdir -p "$dir"
  grep -qxF "$name" "$dir/.gitignore" 2>/dev/null || printf '%s\n' "$name" >> "$dir/.gitignore"
}

migration_20261214_agent_artifacts_to_agents_dir() {
  local project_dir="$1" name old new moved=0

  for name in anatomy.md ceiling-debt.md; do
    old="$project_dir/.claude/$name"
    new="$project_dir/.agents/$name"
    [[ -f "$old" ]] || continue
    if git -C "$project_dir" ls-files --error-unmatch ".claude/$name" >/dev/null 2>&1; then
      continue
    fi
    _agent_artifacts_ignore "$project_dir/.agents" "$name"
    # An index the generator already wrote at the new path is newer than this one.
    if [[ -e "$new" ]]; then
      rm -f "$old"
    else
      mv "$old" "$new"
    fi
    moved=$((moved + 1))
  done

  (( moved > 0 )) || return "$MIGRATION_NOOP"
  success "Moved $moved generated artifact(s) from .claude/ to .agents/ in $project_dir"
}
