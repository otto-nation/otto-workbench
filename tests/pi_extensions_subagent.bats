#!/usr/bin/env bats
# Tests for the first-party `subagent` Pi extension (runner + wire + spend/failover contracts).
# select-on: ai/pi/extensions/subagent/* ai/pi/extensions/_shared/extension-names.ts ai/pi/extensions/_shared/fallback-tools.ts
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  SUBAGENT="$REPO_ROOT/ai/pi/extensions/subagent"
  SPEND="$REPO_ROOT/ai/pi/extensions/_shared/spend.ts"
  FAILOVER="$REPO_ROOT/ai/pi/extensions/model-router/subagent-failover.ts"

  # Fake `pi` CLI that speaks `--mode json -p` for deterministic subprocess tests.
  FAKE_PI="$BATS_TEST_TMPDIR/fake-pi"
  cat > "$FAKE_PI" <<'SH'
#!/usr/bin/env node
const args = process.argv.slice(2);
const dashDash = args.indexOf("--");
const task = dashDash >= 0 ? args[dashDash + 1] : args[args.length - 1];
const modelIdx = args.indexOf("--model");
const model = modelIdx >= 0 ? args[modelIdx + 1] : "google-vertex/gemini-4-neon";

function emit(obj) {
  process.stdout.write(JSON.stringify(obj) + "\n");
}

if (task === "STALL") {
  setTimeout(() => {}, 30000);
} else if (task === "FAIL_QUOTA") {
  emit({ type: "session", id: "sess-quota" });
  emit({
    type: "message_end",
    message: {
      role: "assistant",
      model,
      stopReason: "error",
      errorMessage: "Quota exceeded for model",
      content: [],
      usage: { input: 10, output: 0, cacheRead: 0, cacheWrite: 0, cost: { total: 0 } },
    },
  });
  process.exit(1);
} else if (task === "TWO_TURNS") {
  emit({ type: "session", id: "sess-2" });
  emit({
    type: "message_end",
    message: {
      role: "assistant",
      model,
      stopReason: "toolUse",
      content: [{ type: "text", text: "turn 1" }],
      usage: { input: 100, output: 20, cacheRead: 0, cacheWrite: 0, cost: { total: 0.01 } },
    },
  });
  setTimeout(() => {
    emit({
      type: "message_end",
      message: {
        role: "assistant",
        model,
        stopReason: "stop",
        content: [{ type: "text", text: "turn 2 final" }],
        usage: { input: 150, output: 30, cacheRead: 50, cacheWrite: 0, cost: { total: 0.02 } },
      },
    });
    process.exit(0);
  }, 40);
} else if (task === "BIG_OUT") {
  emit({ type: "session", id: "sess-big" });
  emit({
    type: "message_end",
    message: {
      role: "assistant",
      model,
      stopReason: "stop",
      content: [{ type: "text", text: "a".repeat(60000) }],
      usage: { input: 1, output: 1, cacheRead: 0, cacheWrite: 0, cost: { total: 0.001 } },
    },
  });
} else if (task === "HUGE_LINE") {
  process.stdout.write("x".repeat(1200000) + "\n");
  emit({
    type: "message_end",
    message: {
      role: "assistant",
      model,
      stopReason: "stop",
      content: [{ type: "text", text: "after-huge" }],
      usage: { input: 1, output: 1, cacheRead: 0, cacheWrite: 0, cost: { total: 0.001 } },
    },
  });
} else if (task === "SPLIT_UTF8") {
  const line = Buffer.from(JSON.stringify({
    type: "message_end",
    message: {
      role: "assistant",
      model,
      stopReason: "stop",
      content: [{ type: "text", text: "héllo wörld ✓" }],
      usage: { input: 1, output: 1, cacheRead: 0, cacheWrite: 0, cost: { total: 0.001 } },
    },
  }) + "\n");
  const e = Buffer.from("é".repeat(40000));
  const writeSplit = (stream, buf, size) => {
    let p = 0;
    const tick = () => {
      if (p >= buf.length) return;
      stream.write(buf.subarray(p, p + size));
      p += size;
      setImmediate(tick);
    };
    tick();
  };
  writeSplit(process.stderr, e, 4097);
  const cut = line.indexOf(Buffer.from("é")) + 1;
  process.stdout.write(line.subarray(0, cut));
  setTimeout(() => process.stdout.write(line.subarray(cut)), 50);
  setTimeout(() => process.exit(0), 400);
} else if (task.startsWith("ECHO:")) {
  emit({ type: "session", id: "sess-echo" });
  emit({
    type: "message_end",
    message: {
      role: "assistant",
      model,
      stopReason: "stop",
      content: [{ type: "text", text: "DONE:" + task.slice(5) }],
      usage: { input: 50, output: 10, cacheRead: 0, cacheWrite: 0, cost: { total: 0.005 } },
    },
  });
} else {
  emit({ type: "session", id: "sess-ok" });
  emit({
    type: "message_end",
    message: {
      role: "assistant",
      model,
      stopReason: "stop",
      content: [{ type: "text", text: "ARGS=" + JSON.stringify(args) }],
      usage: { input: 20, output: 15, cacheRead: 0, cacheWrite: 0, cost: { total: 0.002 } },
    },
  });
}
SH
  chmod +x "$FAKE_PI"
}

teardown() {
  common_teardown
}

@test "buildPiArgs builds default isolated args with recursive subagent excluded" {
  run node --input-type=module -e '
    const { buildPiArgs } = await import(process.argv[1]);
    const args = buildPiArgs(
      { task: "-leading-dash" },
      { defaultProvider: "google-vertex", defaultModel: "gemini-4-neon", projectTrusted: false },
    );
    console.log(JSON.stringify(args));
  ' -- "$SUBAGENT/runner.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '["--mode","json","-p","--no-session","--no-approve","--model","google-vertex/gemini-4-neon","--exclude-tools","subagent","--","-leading-dash"]' ]
}

@test "buildPiArgs forwards session, trust, explicit model, thinking, tools, and promptFile" {
  run node --input-type=module -e '
    const { buildPiArgs } = await import(process.argv[1]);
    const withTools = buildPiArgs(
      { task: "audit", model: "xai/grok-4.6", thinking: "low", tools: ["read", "grep"] },
      { projectTrusted: true, sessionFile: "/tmp/s.jsonl", promptFile: "/tmp/p.md" },
    );
    const noTools = buildPiArgs(
      { task: "pure", tools: [] },
      { projectTrusted: false },
    );
    console.log(JSON.stringify({ withTools, noTools }));
  ' -- "$SUBAGENT/runner.ts"
  [ "$status" -eq 0 ]
  [[ "$output" == *'"--session","/tmp/s.jsonl","--approve","--model","xai/grok-4.6","--thinking","low","--tools","read,grep","--append-system-prompt","/tmp/p.md","--","audit"'* ]]
  [[ "$output" == *'"--no-tools","--","pure"'* ]]
}

@test "parseJsonlEvent sums multi-turn usage without double-counting agent_end" {
  run node --input-type=module -e '
    const { emptyResult, parseJsonlEvent } = await import(process.argv[1]);
    const r = emptyResult({ task: "x" });
    parseJsonlEvent("not json at all", r);
    parseJsonlEvent(JSON.stringify({ type: "session", id: "abc" }), r);
    parseJsonlEvent(JSON.stringify({
      type: "message_end",
      message: {
        role: "assistant", provider: "google-vertex", model: "gemini-4-neon",
        content: [{ type: "text", text: "first" }],
        usage: { input: 100, output: 20, cacheRead: 10, cacheWrite: 0, cost: { total: 0.01 } },
      },
    }), r);
    parseJsonlEvent(JSON.stringify({
      type: "message_end",
      message: {
        role: "assistant", provider: "google-vertex", model: "gemini-4-neon", stopReason: "stop",
        content: [{ type: "text", text: "final answer" }],
        usage: { input: 200, output: 40, cacheRead: 0, cacheWrite: 5, cost: { total: 0.03 } },
      },
    }), r);
    parseJsonlEvent(JSON.stringify({
      type: "agent_end",
      messages: [{ role: "assistant", content: [{ type: "text", text: "final answer" }], usage: { cost: { total: 0.03 } } }],
    }), r);
    console.log(JSON.stringify({
      sessionId: r.sessionId, output: r.output, model: r.model,
      turns: r.usage.turns, cost: Number(r.usage.cost.toFixed(4)), input: r.usage.input,
    }));
  ' -- "$SUBAGENT/runner.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"sessionId":"abc","output":"final answer","model":"google-vertex/gemini-4-neon","turns":2,"cost":0.04,"input":300}' ]
}

@test "single mode runs subprocess, returns session note, and feeds _shared/spend.ts" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const { spendFromEntries } = await import(process.argv[2]);
    let tool, onStart;
    wire(
      { on(ev, fn) { if (ev === "session_start") onStart = fn; }, registerTool(def) { tool = def; } },
      {
        makeSessionFile: () => "/tmp/subagent-test.jsonl",
        getInvocation: (args) => ({ command: process.argv[3], args }),
      },
    );
    await onStart({}, { cwd: process.cwd() });
    const res = await tool.execute(
      "call-1",
      { task: "TWO_TURNS", label: "check", model: "google-vertex-claude/claude-sonnet-5-5" },
      undefined,
      undefined,
      { cwd: process.cwd(), modelRegistry: { getAvailable: () => [{ provider: "google-vertex-claude", id: "claude-sonnet-5-5" }] } },
    );
    const spend = spendFromEntries([{ details: res.details }]);
    console.log(JSON.stringify({
      isError: Boolean(res.isError),
      hasFinal: res.content[0].text.includes("turn 2 final"),
      hasSession: res.content[0].text.includes("Subagent session: /tmp/subagent-test.jsonl (id: sess-2)"),
      turns: res.details.results[0].usage.turns,
      spend,
    }));
  ' -- "$SUBAGENT/wire.ts" "$SPEND" "$FAKE_PI"
  [ "$status" -eq 0 ]
  [ "$output" = '{"isError":false,"hasFinal":true,"hasSession":true,"turns":2,"spend":[{"label":"sonnet","cost":0.03}]}' ]
}

@test "parallel mode preserves order and surfaces partial failure to SubagentFailover" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const { SubagentFailover } = await import(process.argv[2]);
    let tool, onStart;
    wire(
      { on(ev, fn) { if (ev === "session_start") onStart = fn; }, registerTool(def) { tool = def; } },
      { getInvocation: (args) => ({ command: process.argv[3], args }) },
    );
    await onStart({}, { cwd: process.cwd() });
    const tiers = {
      deep: { provider: "google-vertex", id: "gemini-4-neon", level: "high" },
      standard: { provider: "xai", id: "grok-4.6", level: "high" },
    };
    const backups = { deep: [{ provider: "google-vertex-claude", id: "claude-opus-5-5", level: null }] };
    const failover = new SubagentFailover();
    const input = {
      tasks: [
        { label: "first", task: "ECHO:one", model: "xai/grok-4.6" },
        { label: "second", task: "FAIL_QUOTA", model: "google-vertex/gemini-4-neon" },
      ],
    };
    failover.record("c2", ["standard", "deep"], input, tiers);
    const res = await tool.execute("c2", input, undefined, undefined, { cwd: process.cwd() });
    const note = failover.directive(
      "c2",
      res.details,
      Boolean(res.isError),
      res.content[0].text,
      { nonTrigger: /^$/, quota: /Quota exceeded/i, providerError: /^$/ },
      tiers,
      backups,
      () => true,
    );
    console.log(JSON.stringify({
      topError: Boolean(res.isError),
      detailsError: res.details.isError,
      statuses: res.details.results.map((r) => r.status),
      hasOne: res.content[0].text.includes("DONE:one"),
      recommendsOpus: Boolean(note && note.includes("Task 2 on models.deep failed") && note.includes("google-vertex-claude/claude-opus-5-5")),
    }));
  ' -- "$SUBAGENT/wire.ts" "$FAILOVER" "$FAKE_PI"
  [ "$status" -eq 0 ]
  [ "$output" = '{"topError":false,"detailsError":true,"statuses":["completed","failed"],"hasOne":true,"recommendsOpus":true}' ]
}

@test "chain mode substitutes {previous} and stops on first failing step" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    let tool, onStart;
    wire(
      { on(ev, fn) { if (ev === "session_start") onStart = fn; }, registerTool(def) { tool = def; } },
      { getInvocation: (args) => ({ command: process.argv[2], args }) },
    );
    await onStart({}, { cwd: process.cwd() });
    const ok = await tool.execute(
      "c3",
      {
        chain: [
          { label: "s1", task: "ECHO:alpha" },
          { label: "s2", task: "ECHO:got-{previous}" },
        ],
      },
      undefined,
      undefined,
      { cwd: process.cwd() },
    );
    const stopped = await tool.execute(
      "c4",
      {
        chain: [
          { label: "s1", task: "FAIL_QUOTA" },
          { label: "s2", task: "ECHO:never" },
        ],
      },
      undefined,
      undefined,
      { cwd: process.cwd() },
    );
    console.log(JSON.stringify({
      okError: Boolean(ok.isError),
      chained: ok.details.results[1].output,
      stoppedError: Boolean(stopped.isError),
      stoppedCount: stopped.details.results.length,
      namesStep: stopped.content[0].text.includes("Chain stopped at step 1 of 2"),
    }));
  ' -- "$SUBAGENT/wire.ts" "$FAKE_PI"
  [ "$status" -eq 0 ]
  [ "$output" = '{"okError":false,"chained":"DONE:got-DONE:alpha","stoppedError":true,"stoppedCount":1,"namesStep":true}' ]
}

@test "pre-spawn validation rejects unavailable model and triggers SubagentFailover preSpawn" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const { SubagentFailover } = await import(process.argv[2]);
    let tool, onStart;
    wire({ on(ev, fn) { if (ev === "session_start") onStart = fn; }, registerTool(def) { tool = def; } });
    await onStart({}, { cwd: process.cwd() });
    const tiers = { deep: { provider: "google-vertex", id: "gemini-4-neon", level: "high" } };
    const backups = { deep: [{ provider: "google-vertex-claude", id: "claude-opus-5-5", level: null }] };
    const failover = new SubagentFailover();
    const input = { task: "plan", model: "google-vertex/gemini-4-neon" };
    failover.record("c5", ["deep"], input, tiers);
    const res = await tool.execute(
      "c5",
      input,
      undefined,
      undefined,
      { cwd: process.cwd(), modelRegistry: { getAvailable: () => [{ provider: "google-vertex-claude", id: "claude-opus-5-5" }] } },
    );
    const note = failover.directive(
      "c5",
      res.details,
      Boolean(res.isError),
      res.content[0].text,
      undefined,
      tiers,
      backups,
      () => true,
    );
    console.log(JSON.stringify({
      isError: Boolean(res.isError),
      namesModel: res.content[0].text.includes("google-vertex/gemini-4-neon"),
      recommendsBackup: Boolean(note && note.includes("google-vertex-claude/claude-opus-5-5")),
    }));
  ' -- "$SUBAGENT/wire.ts" "$FAILOVER"
  [ "$status" -eq 0 ]
  [ "$output" = '{"isError":true,"namesModel":true,"recommendsBackup":true}' ]
}

@test "validation rejects ambiguous modes, >8 parallel tasks, and invalid thinking level" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    let tool, onStart;
    wire({ on(ev, fn) { if (ev === "session_start") onStart = fn; }, registerTool(def) { tool = def; } });
    await onStart({}, { cwd: process.cwd() });
    const ctx = { cwd: process.cwd() };
    const none = await tool.execute("v1", {}, undefined, undefined, ctx);
    const both = await tool.execute("v2", { task: "a", tasks: [{ task: "b" }] }, undefined, undefined, ctx);
    const tooMany = await tool.execute("v3", { tasks: Array.from({ length: 9 }, () => ({ task: "x" })) }, undefined, undefined, ctx);
    const badThink = await tool.execute("v4", { task: "a", thinking: "turbo" }, undefined, undefined, ctx);
    console.log(JSON.stringify({
      none: Boolean(none.isError),
      both: Boolean(both.isError),
      tooMany: Boolean(tooMany.isError) && tooMany.content[0].text.includes("at most 8"),
      badThink: Boolean(badThink.isError) && badThink.content[0].text.includes("Invalid thinking level"),
    }));
  ' -- "$SUBAGENT/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"none":true,"both":true,"tooMany":true,"badThink":true}' ]
}

@test "stall timeout terminates a silent subagent cleanly" {
  run node --input-type=module -e '
    const { runTask } = await import(process.argv[1]);
    const res = await runTask(
      { task: "STALL" },
      {
        mode: "single",
        defaultCwd: process.cwd(),
        projectTrusted: false,
        stallTimeoutMs: 150,
        getInvocation: (args) => ({ command: process.argv[2], args }),
      },
    );
    console.log(JSON.stringify({
      status: res.status,
      hasMessage: Boolean(res.errorMessage && res.errorMessage.startsWith("Subagent produced no output for")),
    }));
  ' -- "$SUBAGENT/runner.ts" "$FAKE_PI"
  [ "$status" -eq 0 ]
  [ "$output" = '{"status":"failed","hasMessage":true}' ]
}

@test "maxTurns cap stops a multi-turn subagent and marks it failed" {
  run node --input-type=module -e '
    const { runTask } = await import(process.argv[1]);
    const res = await runTask(
      { task: "TWO_TURNS", maxTurns: 1 },
      {
        mode: "single",
        defaultCwd: process.cwd(),
        projectTrusted: false,
        getInvocation: (args) => ({ command: process.argv[2], args }),
      },
    );
    console.log(JSON.stringify({
      status: res.status,
      errorMessage: res.errorMessage,
    }));
  ' -- "$SUBAGENT/runner.ts" "$FAKE_PI"
  [ "$status" -eq 0 ]
  [ "$output" = '{"status":"failed","errorMessage":"Subagent reached maxTurns limit (1)"}' ]
}

@test "AbortSignal aborts a running subagent" {
  run node --input-type=module -e '
    const { runTask } = await import(process.argv[1]);
    const controller = new AbortController();
    setTimeout(() => controller.abort(), 80);
    const res = await runTask(
      { task: "STALL" },
      {
        mode: "single",
        defaultCwd: process.cwd(),
        projectTrusted: false,
        signal: controller.signal,
        stallTimeoutMs: 10000,
        getInvocation: (args) => ({ command: process.argv[2], args }),
      },
    );
    console.log(JSON.stringify({ status: res.status, errorMessage: res.errorMessage }));
  ' -- "$SUBAGENT/runner.ts" "$FAKE_PI"
  [ "$status" -eq 0 ]
  [ "$output" = '{"status":"aborted","errorMessage":"Subagent aborted"}' ]
}

@test "truncateOutput enforces byte cap without corrupting multi-byte UTF-8" {
  run node --input-type=module -e '
    const { truncateOutput } = await import(process.argv[1]);
    const big = "é".repeat(500);
    const out = truncateOutput(big, 400);
    console.log(JSON.stringify({
      withinCap: Buffer.byteLength(out, "utf8") <= 400,
      hasNotice: out.includes("output truncated"),
      noReplacement: !out.includes("\uFFFD"),
    }));
  ' -- "$SUBAGENT/runner.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"withinCap":true,"hasNotice":true,"noReplacement":true}' ]
}

@test "subagent finishing cleanly at maxTurns or maxCost budget succeeds instead of failing" {
  run node --input-type=module -e '
    const { runTask } = await import(process.argv[1]);
    const run = (extra) => runTask(
      { task: "TWO_TURNS", ...extra },
      { mode: "single", defaultCwd: process.cwd(), projectTrusted: false, getInvocation: (args) => ({ command: process.argv[2], args }) },
    );
    const t2 = await run({ maxTurns: 2 });
    const c3 = await run({ maxCost: 0.03 });
    const t1 = await run({ maxTurns: 1 });
    const c1 = await run({ maxCost: 0.01 });
    console.log(JSON.stringify({ t2: t2.status, c3: c3.status, t1: t1.status, c1: c1.status }));
  ' -- "$SUBAGENT/runner.ts" "$FAKE_PI"
  [ "$status" -eq 0 ]
  [ "$output" = '{"t2":"completed","c3":"completed","t1":"failed","c1":"failed"}' ]
}

@test "runner caps oversized stdout lines and truncates result.output at PER_TASK_OUTPUT_CAP" {
  run node --input-type=module -e '
    const { runTask, PER_TASK_OUTPUT_CAP } = await import(process.argv[1]);
    const run = (task) => runTask(
      { task },
      { mode: "single", defaultCwd: process.cwd(), projectTrusted: false, getInvocation: (args) => ({ command: process.argv[2], args }) },
    );
    const huge = await run("HUGE_LINE");
    const big = await run("BIG_OUT");
    console.log(JSON.stringify({
      hugeStatus: huge.status,
      hugeOutput: huge.output,
      bigWithin: Buffer.byteLength(big.output) <= PER_TASK_OUTPUT_CAP,
      bigNotice: big.output.includes("output truncated"),
    }));
  ' -- "$SUBAGENT/runner.ts" "$FAKE_PI"
  [ "$status" -eq 0 ]
  [ "$output" = '{"hugeStatus":"completed","hugeOutput":"after-huge","bigWithin":true,"bigNotice":true}' ]
}

@test "runner preserves split multi-byte UTF-8 across stdout/stderr chunks and caps stderr by UTF-8 bytes" {
  run node --input-type=module -e '
    const { runTask } = await import(process.argv[1]);
    const res = await runTask(
      { task: "SPLIT_UTF8" },
      { mode: "single", defaultCwd: process.cwd(), projectTrusted: false, getInvocation: (args) => ({ command: process.argv[2], args }) },
    );
    console.log(JSON.stringify({
      status: res.status,
      output: res.output,
      stderrBytesOk: Buffer.byteLength(res.stderr) <= 32768 && Buffer.byteLength(res.stderr) > 32000,
      stderrClean: !res.stderr.includes("\uFFFD") && /^é+$/.test(res.stderr),
    }));
  ' -- "$SUBAGENT/runner.ts" "$FAKE_PI"
  [ "$status" -eq 0 ]
  [ "$output" = '{"status":"completed","output":"héllo wörld ✓","stderrBytesOk":true,"stderrClean":true}' ]
}

@test "validation rejects malformed tasks and chain entries without throwing" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    let tool, onStart;
    wire({ on(ev, fn) { if (ev === "session_start") onStart = fn; }, registerTool(def) { tool = def; } });
    await onStart({}, { cwd: process.cwd() });
    const ctx = { cwd: process.cwd() };
    const bad = [null, {}, { task: "" }, { task: 123 }];
    const out = [];
    for (const key of ["tasks", "chain"]) {
      for (const b of bad) {
        try {
          const r = await tool.execute("m", { [key]: [b] }, undefined, undefined, ctx);
          out.push(r.isError === true);
        } catch { out.push("threw"); }
      }
    }
    console.log(JSON.stringify(out));
  ' -- "$SUBAGENT/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '[true,true,true,true,true,true,true,true]' ]
}

@test "pre-spawn validation rejects unrecognized bare model names and accepts known bare ids" {
  run node --input-type=module -e '
    const { findUnavailableModels } = await import(process.argv[1]);
    const available = [{ provider: "p", id: "claude-x" }];
    console.log(JSON.stringify({
      typo: findUnavailableModels(["sonet"], available).length,
      alias: findUnavailableModels(["deep"], available).length,
      ok: findUnavailableModels(["claude-x"], available).length,
      okThink: findUnavailableModels(["claude-x:high"], available).length,
      malformed: findUnavailableModels(["/id"], available).length,
      empty: findUnavailableModels(["sonet"], []).length,
    }));
  ' -- "$SUBAGENT/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"typo":1,"alias":1,"ok":0,"okThink":0,"malformed":1,"empty":0}' ]
}

@test "chain mode truncates oversized {previous} output to PER_TASK_OUTPUT_CAP" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const { PER_TASK_OUTPUT_CAP } = await import(process.argv[3]);
    let tool, onStart;
    wire({ on(ev, fn) { if (ev === "session_start") onStart = fn; }, registerTool(def) { tool = def; } }, { getInvocation: (args) => ({ command: process.argv[2], args }) });
    await onStart({}, { cwd: process.cwd() });
    const res = await tool.execute(
      "c",
      { chain: [{ task: "BIG_OUT" }, { task: "ECHO:{previous}" }] },
      undefined, undefined, { cwd: process.cwd() },
    );
    const step2 = res.details.results[1].output;
    console.log(JSON.stringify({
      err: Boolean(res.isError),
      step1Within: Buffer.byteLength(res.details.results[0].output) <= PER_TASK_OUTPUT_CAP,
      notice: step2.includes("output truncated"),
      within: Buffer.byteLength(step2) <= PER_TASK_OUTPUT_CAP,
    }));
  ' -- "$SUBAGENT/wire.ts" "$FAKE_PI" "$SUBAGENT/runner.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"err":false,"step1Within":true,"notice":true,"within":true}' ]
}
