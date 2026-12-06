#!/usr/bin/env bats
# Tests for bin/local/validate-mcp-tools-fixture — the always-run check that the
# golden MCP tool set is current, for the pushes where pre-push skips pytest.
#
# The failing cases run against a stub generator in a throwaway root reached
# through REPO_ROOT, so what is under test is the validator's own handling of the
# generator's verdict, not the real fixture's contents.

setup() {
  load 'test_helper'
  common_setup
  VALIDATOR="$REPO_ROOT/bin/local/validate-mcp-tools-fixture"
  FAKE_ROOT="$TMPDIR/root"
  mkdir -p "$FAKE_ROOT/bin/local"
}

teardown() {
  common_teardown
}

# _stub_generator STATUS — a generator whose --check exits STATUS after naming it.
_stub_generator() {
  cat > "$FAKE_ROOT/bin/local/generate-mcp-tools-fixture" <<STUB
#!/usr/bin/env bash
[[ "\$1" == "--check" ]] || exit 9
echo "stub saw --check" >&2
exit $1
STUB
  chmod +x "$FAKE_ROOT/bin/local/generate-mcp-tools-fixture"
}

@test "the committed fixture is current" {
  run "$VALIDATOR" --quiet
  [ "$status" -eq 0 ]
  [ -z "$output" ]
}

@test "a stale fixture fails with the generator's own message" {
  _stub_generator 1
  run env REPO_ROOT="$FAKE_ROOT" "$VALIDATOR" --quiet
  [ "$status" -eq 1 ]
  [[ "$output" == *"stub saw --check"* ]]
}

@test "a current fixture passes and announces it" {
  _stub_generator 0
  run env REPO_ROOT="$FAKE_ROOT" "$VALIDATOR"
  [ "$status" -eq 0 ]
  [[ "$output" == *"mcp tools fixture current"* ]]
}

@test "an unknown argument is a usage error" {
  run "$VALIDATOR" --nope
  [ "$status" -eq 2 ]
  [[ "$output" == *"Unknown argument"* ]]
}
