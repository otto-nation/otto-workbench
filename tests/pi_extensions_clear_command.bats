#!/usr/bin/env bats
# Tests for the clear-command Pi extension, driven with a fake pi and ctx.
# select-on: ai/pi/extensions/clear-command/*

setup() {
  load 'test_helper'
  common_setup
}

teardown() {
  common_teardown
}

# Runs the registered handler with a ctx whose newSession returns $1 (JS
# literal) and prints the recorded calls plus the registered command name.
drive() {
  node --input-type=module -e "
    const m = await import('$REPO_ROOT/ai/pi/extensions/clear-command/index.ts');
    let name, handler;
    m.default({ registerCommand: (n, c) => { name = n; handler = c.handler; } });
    const calls = [];
    await handler('', {
      hasUI: true,
      newSession: async (opts) => {
        calls.push('newSession');
        const r = $1;
        if (!r.cancelled) await opts.withSession({ hasUI: true, ui: { notify: (msg) => calls.push('notify:' + msg) } });
        return r;
      },
      waitForIdle: async () => { calls.push('waitForIdle'); },
      ui: { notify: () => { throw new Error('stale ctx used'); } },
    });
    process.stdout.write(JSON.stringify({ name, calls }));
  "
}

@test "clear-command: registers otto-clear and starts a new session without waiting for idle" {
  run drive '{ cancelled: false }'
  [ "$status" -eq 0 ]
  [ "$output" = '{"name":"otto-clear","calls":["newSession","notify:✓ New session started"]}' ]
}

@test "clear-command: a cancelled new session shows no confirmation" {
  run drive '{ cancelled: true }'
  [ "$status" -eq 0 ]
  [ "$output" = '{"name":"otto-clear","calls":["newSession"]}' ]
}
