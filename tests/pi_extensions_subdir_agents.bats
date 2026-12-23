#!/usr/bin/env bats
# Tests for the Pi subdir-agents extension's discovery and eviction logic.
#
# detect.ts imports node builtins only, so plain `node` loads it. index.ts
# imports the Pi SDK as values and cannot be loaded here; it is checked by
# reading its wiring instead.
setup() {
  load 'test_helper'
  common_setup

  # A `$BATS_FILE_TMPDIR` cache survives across cases; common_setup pins
  # $TMPDIR per test, which would discard it.
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  export DETECT="$REPO_ROOT/ai/pi/extensions/subdir-agents/detect.ts"
  export PROJ="$BATS_TEST_TMPDIR/proj"
  mkdir -p "$PROJ"
  # Canonical cwd: macOS reports $BATS_TEST_TMPDIR under /var, realpath under /private/var.
  PROJ="$(cd "$PROJ" && pwd -P)"
  export PROJ
}

teardown() {
  common_teardown
}

# _discover RAWPATH [LOADED_JSON_ARRAY] — prints discovery as JSON, paths relative to $PROJ.
_discover() {
  run node --input-type=module -e "
    const d = await import(process.env.DETECT);
    const [raw, loadedJson] = process.argv.slice(1);
    const cwd = process.env.PROJ;
    const loaded = new Set(JSON.parse(loadedJson || '[]').map((p) => cwd + '/' + p));
    const r = d.discoverSubdirContextFiles(raw, cwd, loaded);
    const rel = (p) => (p === null ? null : p.slice(cwd.length + 1));
    process.stdout.write(JSON.stringify({
      files: r.files.map((f) => ({ path: rel(f.canonicalPath), rel: f.relPath, dir: f.dirRelPath, content: f.content, cut: f.truncatedBytes })),
      self: rel(r.selfMatchedCanonicalPath),
    }));
  " -- "$@"
  [ "$status" -eq 0 ]
}

# _paths — the discovered file paths from the last _discover, comma-joined.
_paths() {
  printf '%s' "$output" | node -e 'const r = JSON.parse(require("fs").readFileSync(0, "utf8")); process.stdout.write(r.files.map((f) => f.path).join(","))'
}

_field() {
  printf '%s' "$output" | node -e 'const r = JSON.parse(require("fs").readFileSync(0, "utf8")); const v = process.argv[1].split(".").reduce((o, k) => o[k], r); process.stdout.write(typeof v === "string" ? v : JSON.stringify(v))' "$1"
}

@test "subdir-agents: finds nested AGENTS.md below cwd, outermost first" {
  mkdir -p "$PROJ/a/b/c"
  echo A > "$PROJ/a/AGENTS.md"
  echo B > "$PROJ/a/b/AGENTS.md"
  echo C > "$PROJ/a/b/c/AGENTS.md"
  echo x > "$PROJ/a/b/c/file.go"
  _discover a/b/c/file.go
  [ "$(_paths)" = "a/AGENTS.md,a/b/AGENTS.md,a/b/c/AGENTS.md" ]
}

@test "subdir-agents: never injects cwd's own AGENTS.md or ancestors above cwd" {
  echo ROOT > "$PROJ/AGENTS.md"
  echo PARENT > "$PROJ/../AGENTS.md"
  mkdir -p "$PROJ/sub"
  echo x > "$PROJ/sub/f.txt"
  _discover sub/f.txt
  [ "$(_paths)" = "" ]
  # A file directly in cwd has no strictly-below directory either.
  echo y > "$PROJ/top.txt"
  _discover top.txt
  [ "$(_paths)" = "" ]
}

@test "subdir-agents: per-directory precedence is override > AGENTS.md > CLAUDE.md" {
  mkdir -p "$PROJ/p" "$PROJ/q"
  echo OVR > "$PROJ/p/AGENTS.override.md"
  echo AG > "$PROJ/p/AGENTS.md"
  echo CL > "$PROJ/p/CLAUDE.md"
  echo AG2 > "$PROJ/q/AGENTS.md"
  echo CL2 > "$PROJ/q/CLAUDE.md"
  echo x > "$PROJ/p/f"
  echo x > "$PROJ/q/f"
  _discover p/f
  [ "$(_paths)" = "p/AGENTS.override.md" ]
  _discover q/f
  [ "$(_paths)" = "q/AGENTS.md" ]
}

@test "subdir-agents: no fallback to a lower-priority file once the top one is loaded" {
  mkdir -p "$PROJ/p"
  echo AG > "$PROJ/p/AGENTS.md"
  echo CL > "$PROJ/p/CLAUDE.md"
  echo x > "$PROJ/p/f"
  _discover p/f '["p/AGENTS.md"]'
  [ "$(_paths)" = "" ]
}

@test "subdir-agents: alreadyLoaded paths are skipped, others still injected" {
  mkdir -p "$PROJ/a/b"
  echo A > "$PROJ/a/AGENTS.md"
  echo B > "$PROJ/a/b/AGENTS.md"
  echo x > "$PROJ/a/b/f"
  _discover a/b/f '["a/AGENTS.md"]'
  [ "$(_paths)" = "a/b/AGENTS.md" ]
}

@test "subdir-agents: reading an AGENTS.md sets self-match, skips its own body, keeps ancestors" {
  mkdir -p "$PROJ/a/b"
  echo A > "$PROJ/a/AGENTS.md"
  echo B > "$PROJ/a/b/AGENTS.md"
  _discover a/b/AGENTS.md
  [ "$(_field self)" = "a/b/AGENTS.md" ]
  [ "$(_paths)" = "a/AGENTS.md" ]
}

@test "subdir-agents: a target outside cwd yields nothing" {
  mkdir -p "$PROJ/../outside"
  echo O > "$PROJ/../outside/AGENTS.md"
  echo x > "$PROJ/../outside/f"
  _discover ../outside/f
  [ "$(_paths)" = "" ]
  [ "$(_field self)" = "null" ]
}

@test "subdir-agents: a symlinked directory escaping cwd is not followed" {
  mkdir -p "$PROJ/../esc"
  echo E > "$PROJ/../esc/AGENTS.md"
  echo x > "$PROJ/../esc/f"
  ln -s "$PROJ/../esc" "$PROJ/link"
  _discover link/f
  [ "$(_paths)" = "" ]
}

@test "subdir-agents: a symlinked context file pointing outside cwd is ignored" {
  mkdir -p "$PROJ/d" "$PROJ/../esc2"
  echo E > "$PROJ/../esc2/AGENTS.md"
  ln -s "$PROJ/../esc2/AGENTS.md" "$PROJ/d/AGENTS.md"
  echo x > "$PROJ/d/f"
  _discover d/f
  [ "$(_paths)" = "" ]
}

@test "subdir-agents: a symlinked context file pointing to cwd root is ignored" {
  mkdir -p "$PROJ/sub"
  echo R > "$PROJ/AGENTS.md"
  ln -s ../AGENTS.md "$PROJ/sub/AGENTS.md"
  echo x > "$PROJ/sub/f"
  _discover sub/f
  [ "$(_paths)" = "" ]
}

@test "subdir-agents: a nested symlink to an ancestor context file is injected only once" {
  mkdir -p "$PROJ/a/b"
  echo A > "$PROJ/a/AGENTS.md"
  ln -s ../AGENTS.md "$PROJ/a/b/AGENTS.md"
  echo x > "$PROJ/a/b/f"
  _discover a/b/f
  [ "$(_paths)" = "a/AGENTS.md" ]
}

@test "subdir-agents: reading a symlinked context file targeting a non-context filename self-matches without injecting itself" {
  mkdir -p "$PROJ/sub"
  echo R > "$PROJ/sub/README.md"
  ln -s README.md "$PROJ/sub/AGENTS.md"
  _discover sub/AGENTS.md
  [ "$(_field self)" = "sub/README.md" ]
  [ "$(_paths)" = "" ]
  _discover sub/README.md
  [ "$(_field self)" = "sub/README.md" ]
  [ "$(_paths)" = "" ]
}

@test "subdir-agents: leading @ is stripped from the path" {
  mkdir -p "$PROJ/sub"
  echo S > "$PROJ/sub/AGENTS.md"
  echo x > "$PROJ/sub/file.go"
  _discover @sub/file.go
  [ "$(_paths)" = "sub/AGENTS.md" ]
}

@test "subdir-agents: a not-yet-existing file in an existing directory still resolves" {
  mkdir -p "$PROJ/sub"
  echo S > "$PROJ/sub/AGENTS.md"
  _discover sub/new-file.go
  [ "$(_paths)" = "sub/AGENTS.md" ]
  # Its directory missing too: nothing to find, and no crash.
  _discover nodir/deeper/new.go
  [ "$(_paths)" = "" ]
}

@test "subdir-agents: .git and node_modules directories are skipped" {
  mkdir -p "$PROJ/node_modules/pkg" "$PROJ/.git/hooks" "$PROJ/real"
  echo N > "$PROJ/node_modules/pkg/AGENTS.md"
  echo N > "$PROJ/node_modules/AGENTS.md"
  echo G > "$PROJ/.git/hooks/AGENTS.md"
  echo R > "$PROJ/real/AGENTS.md"
  echo x > "$PROJ/node_modules/pkg/f"
  echo x > "$PROJ/.git/hooks/f"
  _discover node_modules/pkg/f
  [ "$(_paths)" = "" ]
  _discover .git/hooks/f
  [ "$(_paths)" = "" ]
}

@test "subdir-agents: an oversized file is cut on a UTF-8 boundary with a truncation note" {
  mkdir -p "$PROJ/big"
  # 3-byte characters: 50 KiB is not a multiple of 3, so a naive cut splits one.
  node -e 'require("fs").writeFileSync(process.argv[1], "€".repeat(30000))' "$PROJ/big/AGENTS.md"
  echo x > "$PROJ/big/f"
  run node --input-type=module -e "
    const d = await import(process.env.DETECT);
    const r = d.discoverSubdirContextFiles('big/f', process.env.PROJ, new Set());
    const f = r.files[0];
    const bytes = Buffer.byteLength(f.content, 'utf-8');
    const block = d.formatSubdirContextBlock(r.files);
    console.log(JSON.stringify({
      bytes, max: d.MAX_FILE_BYTES, cut: f.truncatedBytes,
      clean: !f.content.includes('\ufffd'),
      note: block.includes('[truncated: ' + f.truncatedBytes + ' bytes omitted; read big/AGENTS.md for the rest]'),
    }));
  "
  [ "$status" -eq 0 ]
  [ "$(_field bytes)" = 51198 ]
  [ "$(_field cut)" = 38802 ]
  [ "$(_field clean)" = true ]
  [ "$(_field note)" = true ]
}

@test "subdir-agents: the total across files is capped at MAX_TOTAL_BYTES" {
  mkdir -p "$PROJ/a/b/c"
  for d in a a/b a/b/c; do
    head -c 45000 /dev/zero | tr '\0' 'x' > "$PROJ/$d/AGENTS.md"
  done
  echo x > "$PROJ/a/b/c/f"
  run node --input-type=module -e "
    const d = await import(process.env.DETECT);
    const r = d.discoverSubdirContextFiles('a/b/c/f', process.env.PROJ, new Set());
    console.log(JSON.stringify({
      total: r.files.reduce((n, f) => n + Buffer.byteLength(f.content), 0),
      max: d.MAX_TOTAL_BYTES,
      sizes: r.files.map((f) => Buffer.byteLength(f.content)),
      cuts: r.files.map((f) => f.truncatedBytes),
    }));
  "
  [ "$status" -eq 0 ]
  [ "$(_field total)" = 102400 ]
  [ "$(_field sizes)" = "[45000,45000,12400]" ]
  [ "$(_field cuts)" = "[0,0,32600]" ]
}

@test "subdir-agents: a file whose first character does not fit the remaining budget is deferred" {
  mkdir -p "$PROJ/a/b/c"
  head -c 51200 /dev/zero | tr '\0' 'x' > "$PROJ/a/AGENTS.md"
  head -c 51198 /dev/zero | tr '\0' 'x' > "$PROJ/a/b/AGENTS.md"
  printf '€€€' > "$PROJ/a/b/c/AGENTS.md"
  echo x > "$PROJ/a/b/c/f"
  _discover a/b/c/f
  [ "$(_field files.length)" = 2 ]
}

# _evict MESSAGES_JSON LOADED_JSON_PAIRS — prints the surviving map keys as JSON.
_evict() {
  run node --input-type=module -e "
    const d = await import(process.env.DETECT);
    const [messages, pairs] = process.argv.slice(1).map((s) => JSON.parse(s));
    const m = new Map(pairs);
    d.evictMissingFromMessages(m, messages);
    process.stdout.write(JSON.stringify([...m.keys()]));
  " -- "$1" "$2"
  [ "$status" -eq 0 ]
}

@test "subdir-agents: eviction keeps paths whose tool result still carries the tag" {
  _evict '[{"role":"toolResult","toolCallId":"t1","content":[{"type":"text","text":"x <subdirectory-context path=\"a/AGENTS.md\">y"}]}]' \
    '[["a/AGENTS.md","t1"]]'
  [ "$output" = '["a/AGENTS.md"]' ]
}

@test "subdir-agents: eviction drops paths whose tool result was pruned or replaced" {
  _evict '[{"role":"toolResult","toolCallId":"t1","content":[{"type":"text","text":"[pruned]"}]},{"role":"assistant","toolCallId":"t2","content":"<subdirectory-context path=\"c\">"}]' \
    '[["a/AGENTS.md","t1"],["b/AGENTS.md","gone"],["c/AGENTS.md","t2"]]'
  [ "$output" = '[]' ]
}

@test "subdir-agents: eviction preserves self-marked entries and mixes correctly" {
  _evict '[{"role":"toolResult","toolCallId":"t1","content":"<subdirectory-context path=\"a\">"}]' \
    '[["self/AGENTS.md","__self__"],["a/AGENTS.md","t1"],["b/AGENTS.md","t9"]]'
  [ "$output" = '["self/AGENTS.md","a/AGENTS.md"]' ]
}

@test "subdir-agents: index.ts resets on session events, evicts on context, injects on tool_result" {
  local idx="$REPO_ROOT/ai/pi/extensions/subdir-agents/index.ts"
  for ev in session_start session_compact session_tree session_shutdown context tool_result; do
    grep -q "pi.on(\"$ev\"" "$idx"
  done
  grep -q 'evictMissingFromMessages(loadedByPath, event.messages)' "$idx"
  grep -q 'SELF_MARKER' "$idx"
}
