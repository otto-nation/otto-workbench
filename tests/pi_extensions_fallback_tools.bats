#!/usr/bin/env bats
# Tests for runtime fallback tool registration (_shared/fallback-tools.ts)
# and its wiring in the global `jobs` and `subagent` Pi extensions.
# select-on: ai/pi/extensions/_shared/extension-names.ts ai/pi/extensions/_shared/fallback-tools.ts ai/pi/extensions/jobs/* ai/pi/extensions/subagent/* ai/pi/extensions/model-router/handoff.ts
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  NAMES="$REPO_ROOT/ai/pi/extensions/_shared/extension-names.ts"
  FALLBACK="$REPO_ROOT/ai/pi/extensions/_shared/fallback-tools.ts"
  JOBS="$REPO_ROOT/ai/pi/extensions/jobs"
  SUBAGENT="$REPO_ROOT/ai/pi/extensions/subagent"
  HANDOFF="$REPO_ROOT/ai/pi/extensions/model-router/handoff.ts"
}

teardown() {
  common_teardown
}

@test "extension-names builds and registers prefixed names and rejects malformed or double-prefixed slugs" {
  run node --input-type=module -e '
    const names = await import(process.argv[1]);
    const { HANDOFF_COMMAND } = await import(process.argv[2]);
    const throwsOn = (fn) => { try { fn(); return false; } catch { return true; } };
    const calls = { cmd: [], flag: [], tool: [] };
    const fakePi = {
      registerCommand(name, opts) { calls.cmd.push({ name, desc: opts.description }); },
      registerFlag(name, opts) { calls.flag.push({ name, type: opts.type }); },
      registerTool(def) { calls.tool.push({ name: def.name, label: def.label }); },
    };
    const regCmd = names.registerWorkbenchCommand(fakePi, "foo-bar", { description: "d", handler() {} });
    const regFlag = names.registerWorkbenchFlag(fakePi, "dry-run", { type: "boolean" });
    const regTool = names.registerWorkbenchTool(fakePi, "run_status", { label: "Status" });
    console.log(JSON.stringify({
      cmdPrefix: names.WORKBENCH_COMMAND_PREFIX,
      flagPrefix: names.WORKBENCH_FLAG_PREFIX,
      toolPrefix: names.WORKBENCH_TOOL_PREFIX,
      handoff: HANDOFF_COMMAND,
      regCmd,
      regFlag,
      regTool,
      calls,
      subagent: names.SUBAGENT_TOOL,
      jobTools: Object.values(names.JOB_TOOLS),
      rejectEmpty: throwsOn(() => names.workbenchCommand("")),
      rejectDoubleCmd: throwsOn(() => names.workbenchCommand("otto-handoff")),
      rejectDoubleFlag: throwsOn(() => names.workbenchFlag("otto-trace")),
      rejectDoubleTool: throwsOn(() => names.workbenchTool("otto_status")),
      rejectWrongCase: throwsOn(() => names.workbenchCommand("Bad_Slug")),
      rejectDashInTool: throwsOn(() => names.workbenchTool("bad-slug")),
    }));
  ' -- "$NAMES" "$HANDOFF"
  [ "$status" -eq 0 ]
  [ "$output" = '{"cmdPrefix":"otto-","flagPrefix":"otto-","toolPrefix":"otto_","handoff":"otto-handoff","regCmd":"otto-foo-bar","regFlag":"otto-dry-run","regTool":"otto_run_status","calls":{"cmd":[{"name":"otto-foo-bar","desc":"d"}],"flag":[{"name":"otto-dry-run","type":"boolean"}],"tool":[{"name":"otto_run_status","label":"Status"}]},"subagent":"subagent","jobTools":["job_start","job_list","job_output","job_extend","job_kill"],"rejectEmpty":true,"rejectDoubleCmd":true,"rejectDoubleFlag":true,"rejectDoubleTool":true,"rejectWrongCase":true,"rejectDashInTool":true}' ]
}

@test "registerFallbackTools registers all tools when none are already taken" {
  run node --input-type=module -e '
    const { registerFallbackTools } = await import(process.argv[1]);
    const registered = [];
    const res = registerFallbackTools(
      {
        getAllTools: () => [{ name: "read" }, { name: "bash" }],
        registerTool: (t) => registered.push(t.name),
      },
      [{ name: "job_start" }, { name: "job_list" }],
    );
    console.log(JSON.stringify({ res, registered }));
  ' -- "$FALLBACK"
  [ "$status" -eq 0 ]
  [ "$output" = '{"res":{"registered":true,"conflicts":[]},"registered":["job_start","job_list"]}' ]
}

@test "registerFallbackTools yields the whole tool group when even one tool name is already registered" {
  run node --input-type=module -e '
    const { registerFallbackTools } = await import(process.argv[1]);
    const registered = [];
    const res = registerFallbackTools(
      {
        getAllTools: () => [{ name: "read" }, { name: "job_list" }],
        registerTool: (t) => registered.push(t.name),
      },
      [{ name: "job_start" }, { name: "job_list" }, { name: "job_kill" }],
    );
    console.log(JSON.stringify({ res, registered }));
  ' -- "$FALLBACK"
  [ "$status" -eq 0 ]
  [ "$output" = '{"res":{"registered":false,"conflicts":["job_list"]},"registered":[]}' ]
}

@test "registerFallbackTools registers when getAllTools is omitted on a minimal target" {
  run node --input-type=module -e '
    const { registerFallbackTools } = await import(process.argv[1]);
    const registered = [];
    const res = registerFallbackTools(
      { registerTool: (t) => registered.push(t.name) },
      [{ name: "subagent" }],
    );
    console.log(JSON.stringify({ res, registered }));
  ' -- "$FALLBACK"
  [ "$status" -eq 0 ]
  [ "$output" = '{"res":{"registered":true,"conflicts":[]},"registered":["subagent"]}' ]
}

@test "jobs wire registers zero tools at factory load and registers all five on interactive session_start" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const registered = [];
    const handlers = {};
    wire({
      on(ev, fn) { handlers[ev] = fn; },
      getAllTools() { return registered.map((name) => ({ name })); },
      registerTool(def) { registered.push(def.name); },
      sendMessage() {},
    });
    const atLoad = [...registered];
    const ctx = { cwd: process.cwd(), mode: "tui" };
    await handlers.session_start({}, ctx);
    const afterStart = [...registered];
    await handlers.session_start({}, ctx);
    const afterSecondStart = [...registered];
    await handlers.session_shutdown({}, ctx);
    console.log(JSON.stringify({ atLoad, afterStart, noDuplicate: afterSecondStart.length === afterStart.length }));
  ' -- "$JOBS/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"atLoad":[],"afterStart":["job_start","job_list","job_output","job_extend","job_kill"],"noDuplicate":true}' ]
}

@test "jobs wire yields all five tools when a project extension already registered any job_* tool" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const runCase = async (existingNames) => {
      const registered = [];
      const handlers = {};
      wire({
        on(ev, fn) { handlers[ev] = fn; },
        getAllTools() { return existingNames.map((name) => ({ name })); },
        registerTool(def) { registered.push(def.name); },
        sendMessage() {},
      });
      const ctx = { cwd: process.cwd(), mode: "tui" };
      await handlers.session_start({}, ctx);
      await handlers.session_shutdown({}, ctx);
      return registered;
    };
    const fullOverlap = await runCase(["job_start", "job_list", "job_output", "job_extend", "job_kill"]);
    const partialOverlap = await runCase(["read", "job_list"]);
    console.log(JSON.stringify({ fullOverlap, partialOverlap }));
  ' -- "$JOBS/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"fullOverlap":[],"partialOverlap":[]}' ]
}

@test "subagent wire registers zero tools at factory load and registers on session_start only when absent" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const runCase = async (existingNames) => {
      const registered = [];
      const handlers = {};
      wire({
        on(ev, fn) { handlers[ev] = fn; },
        getAllTools() { return [...existingNames, ...registered].map((name) => ({ name })); },
        registerTool(def) { registered.push(def.name); },
      });
      const atLoad = [...registered];
      await handlers.session_start({}, { cwd: process.cwd(), mode: "tui" });
      const afterFirst = [...registered];
      await handlers.session_start({}, { cwd: process.cwd(), mode: "tui" });
      return { atLoad, afterFirst, afterSecond: [...registered] };
    };
    const fresh = await runCase(["read", "bash"]);
    const shadowed = await runCase(["read", "subagent"]);
    console.log(JSON.stringify({ fresh, shadowed }));
  ' -- "$SUBAGENT/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"fresh":{"atLoad":[],"afterFirst":["subagent"],"afterSecond":["subagent"]},"shadowed":{"atLoad":[],"afterFirst":[],"afterSecond":[]}}' ]
}
