#!/usr/bin/env bats
# Tests for step_pi_extensions — the Pi extension installer: installing, overrides, pruning, ownership.
#
# The subject is filesystem reconciliation, so this mirrors skills_install.bats
# rather than pi_settings.bats: a fake workbench tree, the real libraries
# sourced against it, and assertions about what survives a prune.
# select-on: ai/pi/extensions/*
setup() {
  load 'test_helper'
  common_setup

  export HOME="$TMPDIR/home"
  export WORKBENCH_CONFIG_DIR="$TMPDIR/config"
  export WORKBENCH_SYNC=true
  mkdir -p "$HOME"

  # Around 150 cases below evaluate a guard predicate by spawning `node` to
  # import one .ts module, and nearly all of the ~82ms that costs is startup
  # and type-stripping rather than the predicate. Node's compile cache makes
  # that work survive across processes, taking it to ~59ms.
  #
  # $BATS_FILE_TMPDIR, not $TMPDIR: common_setup pins the latter per test, so a
  # cache written there is discarded before the next case can read it, and the
  # first-run cost would be paid every time. bats removes the file-level
  # directory when the file finishes, so nothing outlives the run.
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"

  FAKE_WORKBENCH="$TMPDIR/workbench"
  mkdir -p "$FAKE_WORKBENCH/ai/pi/extensions"
  cp "$REPO_ROOT/ai/pi/steps.sh" "$FAKE_WORKBENCH/ai/pi/steps.sh"

  PI_EXT_DIR="$HOME/.pi/agent/extensions"
}

teardown() {
  common_teardown
}

# _make_extension NAME [ENTRY] — writes a minimal extension into the fake tree.
# ENTRY defaults to index.ts; pass another name to test Pi's other entry points.
_make_extension() {
  local name="$1" entry="${2:-index.ts}"
  local dir="$FAKE_WORKBENCH/ai/pi/extensions/$name"
  mkdir -p "$dir"
  printf 'export default function (pi) {}\n' > "$dir/$entry"
}

# _make_override NAME [ENTRY] — the same, in the operator's override layer.
_make_override() {
  local name="$1" entry="${2:-index.ts}"
  local dir="$WORKBENCH_CONFIG_DIR/overrides/ai/pi/extensions/$name"
  mkdir -p "$dir"
  printf 'export default function (pi) { /* override */ }\n' > "$dir/$entry"
}

# _make_handwritten NAME — an extension the operator wrote directly into Pi's
# discovery root, which the workbench never installed and must never remove.
_make_handwritten() {
  local dir="$PI_EXT_DIR/$1"
  mkdir -p "$dir"
  printf 'export default function (pi) { /* mine */ }\n' > "$dir/index.ts"
}

# _run_step — sources the real libraries against the fake workbench.
#
# `set -e` matches every production caller, and WORKBENCH_STABLE_DIR is pinned
# to the fake tree because lib/constants.sh only derives it when unset — the
# real checkout's value would otherwise leak in from the environment and
# install_symlink would rewrite every source path back to it.
_run_step() {
  run bash -c "
    set -e
    export WORKBENCH_DIR='$FAKE_WORKBENCH'
    export WORKBENCH_STABLE_DIR='$FAKE_WORKBENCH'
    . '$REPO_ROOT/lib/ui.sh'
    . '$FAKE_WORKBENCH/ai/pi/steps.sh'
    step_pi_extensions
  "
}

# _run_step_from_worktree — the everyday configuration on a worktree machine,
# where WORKBENCH_STABLE_DIR names a different tree from WORKBENCH_DIR.
#
# install_symlink rewrites each source path through the stable dir, so here no
# installed symlink points at WORKBENCH_DIR at all. Pinning the two together
# hides whether ownership is decided against the path actually written.
_run_step_from_worktree() {
  run bash -c "
    set -e
    export WORKBENCH_DIR='$FAKE_WORKBENCH'
    export WORKBENCH_STABLE_DIR='$TMPDIR/main'
    . '$REPO_ROOT/lib/ui.sh'
    . '$FAKE_WORKBENCH/ai/pi/steps.sh'
    step_pi_extensions
  "
}

# ─── Installing ─────────────────────────────────────────────────────────────

@test "an extension is installed into Pi's discovery root" {
  _make_extension capture
  _run_step
  [ "$status" -eq 0 ]
  [ -L "$PI_EXT_DIR/capture" ]
}

@test "the installed symlink points at the source directory" {
  _make_extension capture
  _run_step
  [ "$(readlink "$PI_EXT_DIR/capture")" = "$FAKE_WORKBENCH/ai/pi/extensions/capture" ]
}

@test "the entry point is reachable through the symlink" {
  _make_extension capture
  _run_step
  [ -f "$PI_EXT_DIR/capture/index.ts" ]
}

@test "an extension with an index.js is installed" {
  _make_extension compiled index.js
  _run_step
  [ -L "$PI_EXT_DIR/compiled" ]
}

@test "an extension declaring its own entry points in package.json is installed" {
  _make_extension packaged package.json
  _run_step
  [ -L "$PI_EXT_DIR/packaged" ]
}

@test "a directory with no entry point is skipped rather than installed" {
  # What the skip itself does: the entry-less directory is not installed, and
  # the step still succeeds rather than treating it as fatal.
  mkdir -p "$FAKE_WORKBENCH/ai/pi/extensions/empty"
  _make_extension real
  _run_step
  [ "$status" -eq 0 ]
  [ ! -e "$PI_EXT_DIR/empty" ]
  [ -L "$PI_EXT_DIR/real" ]
}

@test "a malformed extension does not stop the others installing" {
  # What the skip does to the *loop*: `continue` rather than `return`, so
  # extensions queued after the bad one are still reached. The test above
  # would pass even if the loop aborted, since it has only one good entry.
  mkdir -p "$FAKE_WORKBENCH/ai/pi/extensions/empty"
  _make_extension one
  _make_extension two
  _run_step
  [ "$status" -eq 0 ]
  [ -L "$PI_EXT_DIR/one" ]
  [ -L "$PI_EXT_DIR/two" ]
}

@test "a second run changes nothing" {
  _make_extension capture
  _run_step
  local before
  before="$(readlink "$PI_EXT_DIR/capture")"
  _run_step
  [ "$status" -eq 0 ]
  [ "$(readlink "$PI_EXT_DIR/capture")" = "$before" ]
}

@test "an absent source tree is skipped, not an error" {
  rm -rf "$FAKE_WORKBENCH/ai/pi/extensions"
  _run_step
  [ "$status" -eq 0 ]
}

# ─── Overrides ──────────────────────────────────────────────────────────────

@test "an override replaces the shipped extension of the same name" {
  _make_extension capture
  _make_override capture
  _run_step
  [ "$(readlink "$PI_EXT_DIR/capture")" \
    = "$WORKBENCH_CONFIG_DIR/overrides/ai/pi/extensions/capture" ]
}

@test "an override adds an extension the workbench does not ship" {
  _make_override mine
  _run_step
  [ -L "$PI_EXT_DIR/mine" ]
}

@test "a .disabled sentinel suppresses a shipped extension" {
  _make_extension capture
  mkdir -p "$WORKBENCH_CONFIG_DIR/overrides/ai/pi/extensions"
  touch "$WORKBENCH_CONFIG_DIR/overrides/ai/pi/extensions/capture.disabled"
  _run_step
  [ "$status" -eq 0 ]
  [ ! -e "$PI_EXT_DIR/capture" ]
}

@test "the sentinel is spelled without the entry point's extension" {
  # resolve_layers keys a "*/" glob on the directory name, which is what makes
  # <name>.disabled work here as it does for skills. A flat <name>.ts layout
  # would key on "capture.ts" and this sentinel would silently do nothing.
  _make_extension capture
  mkdir -p "$WORKBENCH_CONFIG_DIR/overrides/ai/pi/extensions"
  touch "$WORKBENCH_CONFIG_DIR/overrides/ai/pi/extensions/capture.ts.disabled"
  _run_step
  [ -L "$PI_EXT_DIR/capture" ]
}

# ─── Pruning ────────────────────────────────────────────────────────────────

@test "an extension removed from the tree is pruned" {
  _make_extension capture
  _run_step
  rm -rf "$FAKE_WORKBENCH/ai/pi/extensions/capture"
  _make_extension other
  _run_step
  [ "$status" -eq 0 ]
  [ ! -L "$PI_EXT_DIR/capture" ]
}

@test "pruning a retired extension removes the dangling symlink itself" {
  # The prune loop globs "$target"/* rather than "$target"/*/ for this: the
  # trailing-slash form only matches entries that resolve as directories, so a
  # dangling link would never be visited and -e alone would pass while the
  # broken link stayed.
  _make_extension capture
  _run_step
  rm -rf "$FAKE_WORKBENCH/ai/pi/extensions/capture"
  _make_extension other
  _run_step
  [ ! -L "$PI_EXT_DIR/capture" ]
  [ ! -e "$PI_EXT_DIR/capture" ]
}

@test "an extension installed from a worktree is pruned once its source is gone" {
  mkdir -p "$TMPDIR/main"
  _make_extension capture
  _run_step_from_worktree
  [ -L "$PI_EXT_DIR/capture" ]
  rm -rf "$FAKE_WORKBENCH/ai/pi/extensions/capture"
  _make_extension other
  _run_step_from_worktree
  [ ! -L "$PI_EXT_DIR/capture" ]
}

# ─── Ownership ──────────────────────────────────────────────────────────────

@test "a hand-written extension directory survives a prune" {
  # ~/.pi/agent/extensions is where Pi's own docs tell an operator to put one,
  # so a real directory here is always theirs.
  _make_handwritten mine
  _make_extension capture
  _run_step
  [ "$status" -eq 0 ]
  [ -f "$PI_EXT_DIR/mine/index.ts" ]
}

@test "a hand-written extension is reported rather than removed silently" {
  _make_handwritten mine
  _make_extension capture
  _run_step
  [[ "$output" == *"was not installed by the workbench"* ]]
}

@test "a symlink pointing outside the workbench survives a prune" {
  mkdir -p "$TMPDIR/elsewhere/extensions/theirs"
  mkdir -p "$PI_EXT_DIR"
  ln -s "$TMPDIR/elsewhere/extensions/theirs" "$PI_EXT_DIR/theirs"
  _make_extension capture
  _run_step
  [ "$status" -eq 0 ]
  [ -L "$PI_EXT_DIR/theirs" ]
}

@test "a symlink into the checkout but outside an extensions dir survives" {
  # The extensions/ path segment is what stops ownership swallowing the whole
  # checkout: a hand-placed link to a note or a doc is not something this step
  # ever wrote.
  mkdir -p "$FAKE_WORKBENCH/docs"
  printf 'notes\n' > "$FAKE_WORKBENCH/docs/notes.md"
  mkdir -p "$PI_EXT_DIR"
  ln -s "$FAKE_WORKBENCH/docs/notes.md" "$PI_EXT_DIR/notes.md"
  _make_extension capture
  _run_step
  [ -L "$PI_EXT_DIR/notes.md" ]
}

@test "a plain file in the discovery root survives a prune" {
  mkdir -p "$PI_EXT_DIR"
  printf 'export default function (pi) {}\n' > "$PI_EXT_DIR/theirs.ts"
  _make_extension capture
  _run_step
  [ "$status" -eq 0 ]
  [ -f "$PI_EXT_DIR/theirs.ts" ]
}

# ─── What is deliberately not installed ─────────────────────────────────────

@test "the real tree's extensions-cli is not installed globally" {
  # review-guard is passed with --extension for review runs only. Installed
  # into the discovery root it would load in every interactive session, where
  # REVIEW_WORKTREE_DIR is unset.
  [ -f "$REPO_ROOT/ai/pi/extensions-cli/review-guard.ts" ]
  [ ! -e "$REPO_ROOT/ai/pi/extensions/review-guard.ts" ]
  [ ! -d "$REPO_ROOT/ai/pi/extensions/review-guard" ]
}

@test "the README beside the extensions is not installed as one" {
  printf '# notes\n' > "$FAKE_WORKBENCH/ai/pi/extensions/README.md"
  _make_extension capture
  _run_step
  [ "$status" -eq 0 ]
  [ ! -e "$PI_EXT_DIR/README.md" ]
}

@test "every extension in the real tree has an entry point Pi can load" {
  for dir in "$REPO_ROOT"/ai/pi/extensions/*/; do
    [ -d "$dir" ] || continue
    # _-prefixed directories are shared modules imported by the extensions, not
    # extensions themselves. step_pi_extensions skips them outright, which is
    # the behaviour the next tests assert.
    [[ "$(basename "$dir")" == _* ]] && continue
    [ -f "${dir}index.ts" ] || [ -f "${dir}index.js" ] || [ -f "${dir}package.json" ]
  done
}

@test "a shared module is not installed as an extension" {
  # ../_shared is imported by the guards' detect.ts files, which Node loads
  # from their real path in the checkout rather than through the installed
  # symlink, so it can stay out of ~/.pi/agent/extensions. The entry point is
  # the exception — see the next test.
  mkdir -p "$FAKE_WORKBENCH/ai/pi/extensions/_shared"
  printf 'export function helper() {}\n' \
    > "$FAKE_WORKBENCH/ai/pi/extensions/_shared/util.ts"
  _make_extension capture
  _run_step
  [ "$status" -eq 0 ]
  [ ! -e "$PI_EXT_DIR/_shared" ]
  [ -L "$PI_EXT_DIR/capture" ]
}

@test "no extension entry point imports a shared module directly" {
  # Pi loads index.ts by its installed symlink path, so `../_shared` written
  # there resolves to ~/.pi/agent/extensions/_shared, which is never installed:
  # the extension then fails to load in every new session. Shared code reaches
  # an entry point through a sibling module (detect.ts), which Node loads from
  # its real path. Holding this by the source is what keeps the shared module
  # uninstalled, as the surrounding tests require.
  local entry offenders=()
  for entry in "$REPO_ROOT"/ai/pi/extensions/*/index.ts "$REPO_ROOT"/ai/pi/extensions/*/index.js; do
    [ -f "$entry" ] || continue
    if grep -Eq "from ['\"]\.\./_" "$entry"; then
      offenders+=("$entry")
    fi
  done
  if (( ${#offenders[@]} )); then
    printf 'imports ../_* directly: %s\n' "${offenders[@]}"
    return 1
  fi
}

@test "a shared module is skipped without a warning" {
  # The skip is by name, not by absent entry point, so nothing is reported. A
  # shared module is correct as it stands, and a warning on every sync for a
  # correct directory is what hides the one naming a malformed extension.
  mkdir -p "$FAKE_WORKBENCH/ai/pi/extensions/_shared"
  printf 'export function helper() {}\n' \
    > "$FAKE_WORKBENCH/ai/pi/extensions/_shared/util.ts"
  _make_extension capture
  _run_step
  [[ "$output" != *_shared* ]]
}

@test "a shared module carrying an entry point is still not installed" {
  # Skipped for its name, not for what it holds. Without this, a shared module
  # that grows a package.json for its own dependencies would start loading
  # into every Pi session as an extension.
  mkdir -p "$FAKE_WORKBENCH/ai/pi/extensions/_shared"
  printf 'export default function (pi) {}\n' \
    > "$FAKE_WORKBENCH/ai/pi/extensions/_shared/index.ts"
  _run_step
  [ "$status" -eq 0 ]
  [ ! -e "$PI_EXT_DIR/_shared" ]
}

# ─── Collision-safety and string-SSOT invariants for global extensions ──────

@test "no global extension registers an unprefixed tool at factory load" {
  # Pi runs detectExtensionConflicts() right after extension factories return
  # and exits 1 on any duplicate tool name. Global extensions either register
  # workbench-only tools under an `otto_` prefix via `registerWorkbenchTool` or
  # defer shared-contract fallback tools to `session_start` via
  # `_shared/fallback-tools.ts`.
  run node --input-type=module -e '
    import fs from "node:fs";
    import path from "node:path";

    const root = process.argv[1];
    const { WORKBENCH_TOOL_PREFIX } = await import(path.join(root, "_shared/extension-names.ts"));
    const { inspectExtensionsRoot } = await import(path.join(root, "_shared/inspect-wire.ts"));
    if (WORKBENCH_TOOL_PREFIX !== "otto_") {
      console.error(`unexpected WORKBENCH_TOOL_PREFIX: ${WORKBENCH_TOOL_PREFIX}`);
      process.exit(1);
    }
    const inspected = await inspectExtensionsRoot(root);
    const violations = [];
    for (const entry of fs.readdirSync(root, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      if (!entry.isDirectory() || entry.name.startsWith("_")) continue;
      const dir = path.join(root, entry.name);
      const files = fs.readdirSync(dir).filter((f) => f.endsWith(".ts") || f.endsWith(".js"));
      const callsRegisterTool = files.some((f) =>
        /\b(?:registerTool|registerWorkbenchTool)\s*\(/.test(fs.readFileSync(path.join(dir, f), "utf8")),
      );
      if (!callsRegisterTool) continue;
      if (!inspected[entry.name]) {
        violations.push(`${entry.name}: registers a tool outside a testable wire.ts`);
        continue;
      }
      for (const name of inspected[entry.name].tools) {
        if (!name.startsWith("otto_")) {
          violations.push(`${entry.name}: registers unprefixed tool "${name}" at factory load`);
        }
      }
    }
    if (violations.length > 0) {
      console.error(violations.join("\n"));
      process.exit(1);
    }
  ' -- "$REPO_ROOT/ai/pi/extensions"
  [ "$status" -eq 0 ]
}

@test "every global extension slash command and CLI flag registers through _shared/extension-names.ts" {
  # Pi exits 1 on duplicate CLI flags and renames duplicate slash commands to
  # `:1` / `:2`. Extensions never call `pi.registerCommand` / `pi.registerFlag`
  # directly: they call `registerWorkbenchCommand` / `registerWorkbenchFlag` so
  # the `otto-` prefix is applied dynamically at the single call site.
  run node --input-type=module -e '
    import fs from "node:fs";
    import path from "node:path";

    const root = process.argv[1];
    const { WORKBENCH_COMMAND_PREFIX, WORKBENCH_FLAG_PREFIX } = await import(
      path.join(root, "_shared/extension-names.ts"),
    );
    const { inspectExtensionsRoot } = await import(path.join(root, "_shared/inspect-wire.ts"));
    if (WORKBENCH_COMMAND_PREFIX !== "otto-" || WORKBENCH_FLAG_PREFIX !== "otto-") {
      console.error(`unexpected prefixes: ${WORKBENCH_COMMAND_PREFIX} / ${WORKBENCH_FLAG_PREFIX}`);
      process.exit(1);
    }
    const stripComments = (src) =>
      src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");
    const inspected = await inspectExtensionsRoot(root);
    const violations = [];
    for (const entry of fs.readdirSync(root, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      if (!entry.isDirectory() || entry.name.startsWith("_")) continue;
      const dir = path.join(root, entry.name);
      const files = fs.readdirSync(dir).filter((f) => f.endsWith(".ts") || f.endsWith(".js"));
      let usesHelper = false;
      for (const f of files) {
        const code = stripComments(fs.readFileSync(path.join(dir, f), "utf8"));
        for (const m of code.matchAll(/\bregister(Command|Flag)\s*\(/g)) {
          violations.push(`${entry.name}/${f}: direct register${m[1]}() call — use registerWorkbench${m[1]}() from _shared/extension-names.ts`);
        }
        if (/\bregisterWorkbench(Command|Flag)\s*\(/.test(code)) usesHelper = true;
      }
      if (usesHelper && !inspected[entry.name]) {
        violations.push(`${entry.name}: calls registerWorkbenchCommand/Flag outside a testable wire.ts`);
        continue;
      }
      const reg = inspected[entry.name];
      if (!reg) continue;
      for (const name of reg.commands) {
        if (!name.startsWith("otto-")) {
          violations.push(`${entry.name}: command "${name}" must start with "otto-"`);
        }
      }
      for (const name of reg.flags) {
        if (!name.startsWith("otto-")) {
          violations.push(`${entry.name}: flag "${name}" must start with "otto-"`);
        }
      }
    }
    if (violations.length > 0) {
      console.error(violations.join("\n"));
      process.exit(1);
    }
  ' -- "$REPO_ROOT/ai/pi/extensions"
  [ "$status" -eq 0 ]
}

@test "shared-contract tool names and workbench command names are never hardcoded outside _shared/extension-names.ts" {
  # JOB_TOOLS, SUBAGENT_TOOL, and workbenchCommand()/workbenchFlag()/workbenchTool()
  # live in _shared/extension-names.ts as the single source of truth so tool
  # guards, registrations, and user-facing command strings cannot drift.
  run node --input-type=module -e '
    import fs from "node:fs";
    import path from "node:path";

    const root = process.argv[1];
    const names = await import(path.join(root, "_shared/extension-names.ts"));
    const owned = new Set([
      ...Object.values(names.JOB_TOOLS),
      names.SUBAGENT_TOOL,
      "otto-handoff",
    ]);
    const ssotRel = path.join("_shared", "extension-names.ts");
    const stripComments = (src) =>
      src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/.*$/gm, "$1");

    const violations = [];
    for (const entry of fs.readdirSync(root, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      if (!entry.isDirectory()) continue;
      const dir = path.join(root, entry.name);
      for (const file of fs.readdirSync(dir, { recursive: true }).sort()) {
        if (!file.endsWith(".ts") && !file.endsWith(".js")) continue;
        const rel = path.join(entry.name, file);
        if (rel === ssotRel) continue;
        const code = stripComments(fs.readFileSync(path.join(dir, file), "utf8"));
        for (const m of code.matchAll(/(["'\''])([^"'\''\n]+)\1/g)) {
          if (owned.has(m[2])) {
            violations.push(`${rel}: hardcoded "${m[2]}" — import from _shared/extension-names.ts (or its owner constant)`);
          }
        }
      }
    }
    if (violations.length > 0) {
      console.error(violations.join("\n"));
      process.exit(1);
    }
  ' -- "$REPO_ROOT/ai/pi/extensions"
  [ "$status" -eq 0 ]
}
