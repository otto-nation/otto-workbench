#!/usr/bin/env bats
# Tests for model-router vendor classification, vendor-coherent routing, and phase-boundary offers.
# select-on: ai/pi/extensions/model-router/* ai/pi/extensions/_shared/tiers.ts

bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  ROUTER="$REPO_ROOT/ai/pi/extensions/model-router"
}

teardown() {
  common_teardown
}

_vendor_of() {
  node --input-type=module -e "
    const { vendorOf } = await import('$ROUTER/vendor.ts');
    const result = vendorOf(JSON.parse(process.argv[1]));
    process.stdout.write(result === undefined ? 'UNDEFINED' : result);
  " "$1"
}

_session_vendor() {
  node --input-type=module -e "
    const { sessionVendor, latestSuccessfulAssistant } = await import('$ROUTER/vendor.ts');
    const entries = JSON.parse(process.argv[1]);
    console.log(JSON.stringify({
      vendor: sessionVendor(entries) ?? null,
      latest: latestSuccessfulAssistant(entries) ?? null,
    }));
  " "$1"
}

@test "vendorOf classifies Anthropic providers and Claude model ids" {
  local spec
  for spec in \
    '{"provider":"anthropic","id":"claude-sonnet-5-5"}' \
    '{"provider":"google-vertex-claude","id":"claude-haiku-5-5"}' \
    '{"provider":"openrouter","id":"anthropic/claude-opus-5-5"}' \
    '{"provider":"bedrock","id":"us.anthropic.claude-sonnet-4-5-20250929-v1:0"}' \
    '{"provider":"bedrock","id":"arn:aws:bedrock:us-east-1:123456789012:inference-profile/us.anthropic.claude-opus-4-6-v1"}' \
    '{"provider":"custom","id":"claude-opus-5-5"}'
  do
    run _vendor_of "$spec"
    [ "$status" -eq 0 ]
    [ "$output" = "anthropic" ]
  done
}

@test "vendorOf classifies Google provider and Gemini ids, but not non-Gemini vertex models" {
  run _vendor_of '{"provider":"google","id":"future-model"}'
  [ "$status" -eq 0 ]
  [ "$output" = "google" ]

  run _vendor_of '{"provider":"google-vertex","id":"gemini-4-neon"}'
  [ "$status" -eq 0 ]
  [ "$output" = "google" ]

  run _vendor_of '{"provider":"openrouter","id":"google/gemini-3-pro"}'
  [ "$status" -eq 0 ]
  [ "$output" = "google" ]

  run _vendor_of '{"provider":"google-vertex","id":"meta/llama-4-maverick"}'
  [ "$status" -eq 0 ]
  [ "$output" = "google-vertex/meta/llama-4-maverick" ]
}

@test "vendorOf classifies xAI and OpenAI providers and model ids" {
  local spec
  for spec in \
    '{"provider":"xai","id":"grok-4.6"}' \
    '{"provider":"google-vertex-grok","id":"xai/grok-4.20-reasoning"}'
  do
    run _vendor_of "$spec"
    [ "$status" -eq 0 ]
    [ "$output" = "xai" ]
  done

  for spec in \
    '{"provider":"openai","id":"o3"}' \
    '{"provider":"openai-codex","id":"codex-1"}' \
    '{"provider":"azure-openai","id":"gpt-5.4"}' \
    '{"provider":"openrouter","id":"openai/gpt-5.4"}'
  do
    run _vendor_of "$spec"
    [ "$status" -eq 0 ]
    [ "$output" = "openai" ]
  done
}

@test "vendorOf returns undefined for workbench/auto" {
  run _vendor_of '{"provider":"workbench","id":"auto"}'
  [ "$status" -eq 0 ]
  [ "$output" = "UNDEFINED" ]
}

@test "vendorOf treats two unknown models on one provider as distinct vendors" {
  run _vendor_of '{"provider":"local","id":"Qwen-3"}'
  [ "$status" -eq 0 ]
  local first="$output"

  run _vendor_of '{"provider":"local","id":"Llama-4"}'
  [ "$status" -eq 0 ]
  local second="$output"

  [ "$first" = "local/qwen-3" ]
  [ "$second" = "local/llama-4" ]
  [ "$first" != "$second" ]
}

@test "vendorOf matches model id prefixes on boundaries only" {
  run _vendor_of '{"provider":"custom","id":"myclaude-1"}'
  [ "$status" -eq 0 ]
  [ "$output" = "custom/myclaude-1" ]

  run _vendor_of '{"provider":"custom","id":"mygemini-4"}'
  [ "$status" -eq 0 ]
  [ "$output" = "custom/mygemini-4" ]
}

@test "sessionVendor returns null on an empty or user-only branch" {
  run _session_vendor '[]'
  [ "$status" -eq 0 ]
  [ "$output" = '{"vendor":null,"latest":null}' ]

  run _session_vendor '[{"type":"message","message":{"role":"user","content":"hi"}}]'
  [ "$status" -eq 0 ]
  [ "$output" = '{"vendor":null,"latest":null}' ]
}

@test "sessionVendor skips error and aborted assistant turns and handles both entry and message shapes" {
  local entries='[
    {"type":"message","message":{"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"stop"}},
    {"type":"message","message":{"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"toolUse"}},
    {"type":"message","message":{"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"error"}},
    {"type":"message","message":{"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"aborted"}}
  ]'
  run _session_vendor "$entries"
  [ "$status" -eq 0 ]
  [ "$output" = '{"vendor":"google","latest":{"provider":"google-vertex","id":"gemini-4-neon"}}' ]

  local raw='[
    {"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"stop"},
    {"role":"assistant","provider":"google-vertex","model":"gemini-4-neon","stopReason":"stop"},
    {"role":"assistant","provider":"google-vertex-claude","model":"claude-sonnet-5-5","stopReason":"error"}
  ]'
  run _session_vendor "$raw"
  [ "$status" -eq 0 ]
  [ "$output" = '{"vendor":"google","latest":{"provider":"google-vertex","id":"gemini-4-neon"}}' ]
}
