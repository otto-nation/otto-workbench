#!/usr/bin/env bats
# validate-skills refuses a subagent dispatch that names a concrete model.
setup() {
  load 'test_helper'
  common_setup
  load 'validate_skills_helper'
  # shellcheck disable=SC2034  # read by _run_validate
  VALIDATE_SKILLS="$REPO_ROOT/bin/local/validate-skills"

  FAKE_WORKBENCH="$TMPDIR/workbench"
  mkdir -p "$FAKE_WORKBENCH/ai/skills"
}

teardown() {
  common_teardown
}

@test "a dispatch onto a workbench tier passes" {
  _make_skill plan-review
  printf '\nDispatch a read-only `deep` subagent at `thinking: high`.\n' \
    >> "$FAKE_WORKBENCH/ai/skills/plan-review/SKILL.md"

  _run_validate --quiet
  [ "$status" -eq 0 ]
}

@test "a dispatch onto opus fails" {
  _make_skill plan-review
  printf '\nDispatch a read-only `opus` subagent at `thinking: high`.\n' \
    >> "$FAKE_WORKBENCH/ai/skills/plan-review/SKILL.md"

  _run_validate --quiet
  [ "$status" -eq 1 ]
  [[ "$output" == *"concrete model as a dispatch target"* ]]
}

@test "an Observed line naming opus is not a dispatch" {
  _make_skill plan-review
  printf '\nObserved 2026-11 (opus plan, grok implementers through pi'\''s subagent tool).\n' \
    >> "$FAKE_WORKBENCH/ai/skills/plan-review/SKILL.md"

  _run_validate --quiet
  [ "$status" -eq 0 ]
}

@test "a never-pass-opus teaching line is not a dispatch" {
  _make_skill plan-review
  printf '\nPass a workbench tier as `model`, never opus, grok, gemini, or a provider/id.\n' \
    >> "$FAKE_WORKBENCH/ai/skills/plan-review/SKILL.md"

  _run_validate --quiet
  [ "$status" -eq 0 ]
}

@test "spawn opus is a dispatch" {
  _make_skill plan-review
  printf '\nspawn opus for the plan review.\n' \
    >> "$FAKE_WORKBENCH/ai/skills/plan-review/SKILL.md"

  _run_validate --quiet
  [ "$status" -eq 1 ]
  [[ "$output" == *"concrete model as a dispatch target"* ]]
}

@test "a wrapped dispatch naming opus fails" {
  _make_skill plan-review
  printf '\nDispatch a read-only\n`opus` subagent at `thinking: high`.\n' \
    >> "$FAKE_WORKBENCH/ai/skills/plan-review/SKILL.md"

  _run_validate --quiet
  [ "$status" -eq 1 ]
  [[ "$output" == *"concrete model as a dispatch target"* ]]
}

@test "an Observed grok in a later list item does not flag an earlier dispatch bullet" {
  _make_skill plan-review
  printf '\n- One item per dispatch for implementers.\n- Observed 2026-11 (grok through pi'\''s subagent tool).\n' \
    >> "$FAKE_WORKBENCH/ai/skills/plan-review/SKILL.md"

  _run_validate --quiet
  [ "$status" -eq 0 ]
}

@test "a dispatch that also says revisit when still fails" {
  _make_skill plan-review
  printf '\nDispatch a read-only `opus` subagent. Revisit when the stall timeout changes.\n' \
    >> "$FAKE_WORKBENCH/ai/skills/plan-review/SKILL.md"

  _run_validate --quiet
  [ "$status" -eq 1 ]
  [[ "$output" == *"concrete model as a dispatch target"* ]]
}
