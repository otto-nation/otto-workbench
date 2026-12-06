#!/usr/bin/env bats
# Tests for ai/herdr/web/bin/pr-board-tag — a release tag is cut only when the shipped tree changed.
bats_require_minimum_version 1.5.0
# select-on: ai/herdr/web/* ai/herdr/app/mods/_lib/*.js ai/herdr/app/themes/*

setup() {
  load 'test_helper'
  common_setup
  FIX="$BATS_TEST_TMPDIR/fix"
  mkdir -p "$FIX/ai/herdr/app"
  cp -R "$REPO_ROOT/ai/herdr/web" "$FIX/ai/herdr/web"
  mkdir -p "$FIX/ai/herdr/app/mods" "$FIX/ai/herdr/app/themes"
  cp -R "$REPO_ROOT/ai/herdr/app/mods/_lib" "$FIX/ai/herdr/app/mods/_lib"
  cp "$REPO_ROOT"/ai/herdr/app/themes/otto-{light,dark}.generated.json "$FIX/ai/herdr/app/themes/"
  TAG="$FIX/ai/herdr/web/bin/pr-board-tag"
  _git init -q -b main
  _git add -A
  _git commit -q -m base
}

_git() { git -C "$FIX" -c user.name=t -c user.email=t@example.com "$@"; }

# A tag already on the base commit, the way a previous release left it.
_release() { _git tag -a "$1" -m "$1"; }

_commit() {
  _git add -A
  _git commit -q -m "$1"
}

@test "tag: no earlier release tag cuts the first one" {
  run "$TAG" --date 2026.12.06
  [ "$status" -eq 0 ]
  [ "$output" = "pr-board-2026.12.06" ]
  [ "$(_git cat-file -t refs/tags/pr-board-2026.12.06)" = "tag" ]
  [ "$(_git rev-parse 'pr-board-2026.12.06^{commit}')" = "$(_git rev-parse HEAD)" ]
}

@test "tag: a commit that does not touch the shipped tree cuts nothing" {
  _release pr-board-2026.12.01
  echo unrelated > "$FIX/README.md"
  echo "a doc" > "$FIX/ai/herdr/web/bin/notes.txt"
  _commit unrelated
  run "$TAG" --date 2026.12.06
  [ "$status" -eq 0 ]
  [ -z "$output" ]
  [ -z "$(_git tag --list 'pr-board-2026.12.06*')" ]
}

@test "tag: a changed public file cuts a tag at HEAD" {
  _release pr-board-2026.12.01
  echo '/* changed */' >> "$FIX/ai/herdr/web/public/style.css"
  _commit css
  run "$TAG" --date 2026.12.06
  [ "$status" -eq 0 ]
  [ "$output" = "pr-board-2026.12.06" ]
  [ "$(_git cat-file -t refs/tags/pr-board-2026.12.06)" = "tag" ]
}

@test "tag: a new shared _lib file counts" {
  _release pr-board-2026.12.01
  echo 'export const X = 1;' > "$FIX/ai/herdr/app/mods/_lib/brand_new.js"
  _commit lib
  run "$TAG" --date 2026.12.06
  [ "$output" = "pr-board-2026.12.06" ]
}

@test "tag: a removed shipped file counts" {
  _release pr-board-2026.12.01
  rm "$FIX/ai/herdr/web/public/index.html"
  _commit gone
  run "$TAG" --date 2026.12.06
  [ "$output" = "pr-board-2026.12.06" ]
}

@test "tag: a taken name gets the next suffix and the existing tag does not move" {
  _release pr-board-2026.12.06
  before="$(_git rev-parse pr-board-2026.12.06)"
  echo '/* changed */' >> "$FIX/ai/herdr/web/public/style.css"
  _commit css
  run "$TAG" --date 2026.12.06
  [ "$output" = "pr-board-2026.12.06.1" ]
  echo '/* again */' >> "$FIX/ai/herdr/web/public/style.css"
  _commit again
  run "$TAG" --date 2026.12.06
  [ "$output" = "pr-board-2026.12.06.2" ]
  [ "$(_git rev-parse pr-board-2026.12.06)" = "$before" ]
}

@test "tag: compares against the newest tag, not an older one" {
  _release pr-board-2026.11.12
  echo '/* changed */' >> "$FIX/ai/herdr/web/public/style.css"
  _commit css
  _release pr-board-2026.12.01
  run "$TAG" --date 2026.12.06
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "tag: tags that are not release tags are ignored" {
  _git tag -a pr-board-latest -m x
  _git tag -a v1.2.3 -m x
  run "$TAG" --date 2026.12.06
  [ "$output" = "pr-board-2026.12.06" ]
}

@test "tag: --dry-run prints the name and creates no tag" {
  run "$TAG" --dry-run --date 2026.12.06
  [ "$status" -eq 0 ]
  [ "$output" = "pr-board-2026.12.06" ]
  [ -z "$(_git tag --list 'pr-board-*')" ]
}

@test "tag: a bad date or unknown flag exits 2" {
  run "$TAG" --date 2026-12-06
  [ "$status" -eq 2 ]
  run "$TAG" --date
  [ "$status" -eq 2 ]
  run "$TAG" --bogus
  [ "$status" -eq 2 ]
}

@test "tag: a tree that cannot be built exits 1 and cuts nothing" {
  _release pr-board-2026.12.01
  rm "$FIX/ai/herdr/web/server/main.js"
  _commit broken
  run "$TAG" --date 2026.12.06
  [ "$status" -eq 1 ]
  [ -z "$(_git tag --list 'pr-board-2026.12.06*')" ]
}
