#!/usr/bin/env bats
# The Plans panel's model reads what `plans list --json` really prints: the lister runs over a real
# container, and its output goes through plans.js. The pure suite builds its documents by hand, so only
# this one can notice the two disagreeing about a field's spelling.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/app/mods/_lib/plans.js ai/lib/workspace/listing.py ai/lib/core/workspace_docs.py ai/lib/cli/plans_list.py ai/bin/plans

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  SEED="$BATS_TEST_TMPDIR/seed"
  CONTAINER="$BATS_TEST_TMPDIR/repo"
  mkdir -p "$SEED"
  echo seed > "$SEED/README"
  make_container_seed "$SEED"
  make_worktree_container "$CONTAINER" "$SEED"
  mkdir -p "$CONTAINER/workspace/plans" "$CONTAINER/workspace/specs"
}

teardown() {
  common_teardown
}

# _rows — the lister's JSON for CONTAINER through plans.js, as the rows of its first group.
_rows() {
  "$REPO_ROOT/ai/bin/plans" list --repo-dir "$CONTAINER/main" --json > "$BATS_TEST_TMPDIR/list.json"
  run node --input-type=module -e "
    import * as p from '$REPO_ROOT/ai/herdr/app/mods/_lib/plans.js';
    import { readFileSync } from 'node:fs';
    const parsed = p.parseList(JSON.parse(readFileSync('$BATS_TEST_TMPDIR/list.json', 'utf8')));
    if (!parsed.ok) throw new Error(parsed.error.message);
    const page = p.plansPage({ result: parsed, showFinished: true }, Date.now());
    $1
  "
}

@test "a plan and the spec it names are one row carrying both files" {
  printf -- '---\nstatus: in-progress\nbranch: feat/x\ncreated: 2026-01-01\nspec: x.md\n---\n\n# The plan\n\n- [x] one\n- [ ] two\n' \
    > "$CONTAINER/workspace/plans/x.md"
  printf -- '---\nstatus: approved\nbranch: not-created\ncreated: 2026-01-01\n---\n\n# The spec\n' \
    > "$CONTAINER/workspace/specs/x.md"
  _rows 'const rows = page.groups.flatMap((g) => g.rows);
    process.stdout.write(JSON.stringify([page.groups.map((g) => g.key), rows.map((r) => [r.kind, r.title, r.status, r.specStatus, r.progress,
      r.planPath.endsWith("/plans/x.md"), r.specPath.endsWith("/specs/x.md")])]));'
  [ "$status" -eq 0 ]
  [ "$output" = '[["repo"],[["plan","The plan","in-progress","approved","1 of 2 tasks",true,true]]]' ]
}

@test "a spec no plan names is a row of its own, and a document with no frontmatter is listed with its problem" {
  printf -- '---\nstatus: draft\nbranch: n/a\ncreated: 2026-01-02\n---\n\n# Alone\n' > "$CONTAINER/workspace/specs/a.md"
  printf -- '# No block\n' > "$CONTAINER/workspace/plans/b.md"
  _rows 'const rows = page.groups.flatMap((g) => g.rows);
    process.stdout.write(JSON.stringify(rows.map((r) => [r.kind, r.status, r.problems.length])));'
  [ "$status" -eq 0 ]
  [ "$output" = '[["plan",null,1],["spec","draft",0]]' ]
}
