#!/usr/bin/env bats
# Tests for the first-party `jobs` Pi extension (manager + wire + poll guards + coexistence).
# select-on: ai/pi/extensions/jobs/* ai/pi/extensions/_shared/extension-names.ts ai/pi/extensions/_shared/fallback-tools.ts
bats_require_minimum_version 1.5.0

setup() {
  load 'test_helper'
  common_setup
  export NODE_COMPILE_CACHE="$BATS_FILE_TMPDIR/node-compile-cache"
  JOBS="$REPO_ROOT/ai/pi/extensions/jobs"
}

teardown() {
  common_teardown
}

@test "job_start runs a command and delivers honest completion messages for 0 and non-zero exits" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const tools = {};
    const handlers = {};
    const sent = [];
    const statuses = [];
    wire({
      on(ev, fn) { handlers[ev] = fn; },
      registerTool(def) { tools[def.name] = def; },
      sendMessage(msg, opts) { sent.push({ msg, opts }); },
      getActiveTools() { return Object.keys(tools); },
      setActiveTools() {},
    });
    const ctx = { cwd: process.cwd(), mode: "tui", hasUI: true, ui: { setStatus(k, v) { statuses.push([k, v]); } } };
    await handlers.session_start({}, ctx);

    const s1 = await tools.job_start.execute("1", { command: "echo hello-job", label: "greet" }, undefined, undefined, ctx);
    const s2 = await tools.job_start.execute("2", { command: "echo bad-news >&2; exit 7", label: "fail-case" }, undefined, undefined, ctx);

    const deadline = Date.now() + 5000;
    while (sent.length < 2 && Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 30));
    }
    await handlers.session_shutdown({}, ctx);

    const okMsg = sent.find((x) => x.msg.details.job.label === "greet");
    const badMsg = sent.find((x) => x.msg.details.job.label === "fail-case");
    console.log(JSON.stringify({
      startOk: !s1.isError && !s2.isError,
      okDelivered: Boolean(okMsg && okMsg.msg.content.includes("succeeded (exit code 0)") && okMsg.msg.content.includes("hello-job")),
      badDelivered: Boolean(badMsg && badMsg.msg.content.includes("FAILED (exit code 7)") && badMsg.msg.content.includes("bad-news")),
      followUp: sent.every((x) => x.opts.deliverAs === "followUp" && x.opts.triggerTurn === true),
      statusCleared: statuses[statuses.length - 1]?.[1] === undefined,
    }));
  ' -- "$JOBS/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"startOk":true,"okDelivered":true,"badDelivered":true,"followUp":true,"statusCleared":true}' ]
}

@test "timeout_minutes: 0 disables deadline; finite timeout sends SIGTERM before SIGKILL" {
  run node --input-type=module -e '
    const { JobManager } = await import(process.argv[1]);
    const completed = [];
    const mgr = new JobManager({ onComplete: (j) => completed.push(j), sigkillGraceMs: 400 });

    const unlimited = mgr.start({ command: "echo ok", cwd: process.cwd(), timeoutMs: 0 });
    const timed = mgr.start({
      command: "trap '\''echo GOT_SIGTERM; exit 0'\'' TERM; sleep 30",
      cwd: process.cwd(),
      timeoutMs: 120,
    });

    const deadline = Date.now() + 5000;
    while (completed.length < 2 && Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 30));
    }
    const timedOut = mgr.output(timed.id);
    const timedFinal = mgr.get(timed.id);
    await mgr.dispose();

    console.log(JSON.stringify({
      unlimitedNull: unlimited.deadlineAt === null && unlimited.timeoutMs === 0,
      timedState: timedFinal.state,
      sawSigterm: timedOut.includes("GOT_SIGTERM"),
      hasTimeoutReason: Boolean(timedFinal.reason && timedFinal.reason.includes("timed out")),
    }));
  ' -- "$JOBS/manager.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"unlimitedNull":true,"timedState":"killed","sawSigterm":true,"hasTimeoutReason":true}' ]
}

@test "job_extend raises deadline on bounded jobs and reports no-op on unlimited jobs" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const tools = {};
    const handlers = {};
    wire({
      on(ev, fn) { handlers[ev] = fn; },
      registerTool(def) { tools[def.name] = def; },
      sendMessage() {},
    });
    const ctx = { cwd: process.cwd(), mode: "tui" };
    await handlers.session_start({}, ctx);

    const bounded = await tools.job_start.execute("1", { command: "sleep 30", timeout_minutes: 5 }, undefined, undefined, ctx);
    const unlimited = await tools.job_start.execute("2", { command: "sleep 30", timeout_minutes: 0 }, undefined, undefined, ctx);
    const ext1 = await tools.job_extend.execute("3", { id: bounded.details.job.id, minutes: 10 });
    const ext2 = await tools.job_extend.execute("4", { id: unlimited.details.job.id, minutes: 10 });
    await handlers.session_shutdown({}, ctx);

    console.log(JSON.stringify({
      ext1Ok: !ext1.isError && ext1.content[0].text.includes("New limit: 15 min."),
      ext2Noop: !ext2.isError && ext2.content[0].text.includes("no time limit"),
    }));
  ' -- "$JOBS/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"ext1Ok":true,"ext2Noop":true}' ]
}

@test "job_kill terminates a running job cleanly" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const tools = {};
    const handlers = {};
    const sent = [];
    wire({
      on(ev, fn) { handlers[ev] = fn; },
      registerTool(def) { tools[def.name] = def; },
      sendMessage(msg) { sent.push(msg); },
    });
    const ctx = { cwd: process.cwd(), mode: "tui" };
    await handlers.session_start({}, ctx);

    const started = await tools.job_start.execute("1", { command: "sleep 30", label: "sleeper" }, undefined, undefined, ctx);
    const killed = await tools.job_kill.execute("2", { id: started.details.job.id });

    const deadline = Date.now() + 5000;
    while (sent.length < 1 && Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 30));
    }
    await handlers.session_shutdown({}, ctx);

    console.log(JSON.stringify({
      killOk: !killed.isError && killed.content[0].text.includes("Killing job-1"),
      completedKilled: sent[0]?.details?.job?.state === "killed",
    }));
  ' -- "$JOBS/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"killOk":true,"completedKilled":true}' ]
}

@test "job_output refuses repeat reads of a running job as a poll and allows unlimited reads once finished" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const tools = {};
    const handlers = {};
    const sent = [];
    wire({
      on(ev, fn) { handlers[ev] = fn; },
      registerTool(def) { tools[def.name] = def; },
      sendMessage(msg) { sent.push(msg); },
    });
    const ctx = { cwd: process.cwd(), mode: "tui" };
    await handlers.session_start({}, ctx);

    const started = await tools.job_start.execute("1", { command: "echo started; sleep 30" }, undefined, undefined, ctx);
    const id = started.details.job.id;
    const read1 = await tools.job_output.execute("2", { id });
    const read2 = await tools.job_output.execute("3", { id });
    // User prompt resets the poll latch.
    await handlers.input({}, ctx);
    const read3 = await tools.job_output.execute("4", { id });
    await tools.job_kill.execute("5", { id });

    const deadline = Date.now() + 5000;
    while (sent.length < 1 && Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 30));
    }
    const done1 = await tools.job_output.execute("6", { id });
    const done2 = await tools.job_output.execute("7", { id });
    await handlers.session_shutdown({}, ctx);

    console.log(JSON.stringify({
      read1Ok: !read1.isError,
      read2Poll: Boolean(read2.isError && read2.content[0].text.includes("is a poll.")),
      read3AfterInput: !read3.isError,
      doneUnlimited: !done1.isError && !done2.isError,
    }));
  ' -- "$JOBS/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"read1Ok":true,"read2Poll":true,"read3AfterInput":true,"doneUnlimited":true}' ]
}

@test "job_list refuses unchanged repeat calls while running and resets on completion" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const tools = {};
    const handlers = {};
    const sent = [];
    wire({
      on(ev, fn) { handlers[ev] = fn; },
      registerTool(def) { tools[def.name] = def; },
      sendMessage(msg) { sent.push(msg); },
    });
    const ctx = { cwd: process.cwd(), mode: "tui" };
    await handlers.session_start({}, ctx);

    const started = await tools.job_start.execute("1", { command: "sleep 30" }, undefined, undefined, ctx);
    const list1 = await tools.job_list.execute("2", {});
    const list2 = await tools.job_list.execute("3", {});
    await tools.job_kill.execute("4", { id: started.details.job.id });

    const deadline = Date.now() + 5000;
    while (sent.length < 1 && Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 30));
    }
    const list3 = await tools.job_list.execute("5", {});
    await handlers.session_shutdown({}, ctx);

    console.log(JSON.stringify({
      list1Ok: !list1.isError,
      list2Poll: Boolean(list2.isError && list2.content[0].text.includes("is a poll.")),
      list3AfterDone: !list3.isError && list3.content[0].text.includes("0 running"),
    }));
  ' -- "$JOBS/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"list1Ok":true,"list2Poll":true,"list3AfterDone":true}' ]
}

@test "one-shot sessions skip registering job tools and hide/refuse owned ones if mode switches" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);

    // Fresh one-shot session: registers nothing and never touches setActiveTools
    // (so a project-local jobs extension in the same session is undisturbed).
    const freshTools = {};
    const freshHandlers = {};
    let freshSetActiveCalls = 0;
    wire({
      on(ev, fn) { freshHandlers[ev] = fn; },
      registerTool(def) { freshTools[def.name] = def; },
      getAllTools() { return []; },
      getActiveTools() { return ["read", "bash", "job_start"]; },
      setActiveTools() { freshSetActiveCalls += 1; },
      sendMessage() {},
    });
    await freshHandlers.session_start({}, { cwd: process.cwd(), mode: "json" });
    await freshHandlers.session_start({}, { cwd: process.cwd(), mode: "print" });

    // Owned tools transitioning into one-shot mode: hidden and refused.
    const tools = {};
    const handlers = {};
    let active = ["read", "bash"];
    wire({
      on(ev, fn) { handlers[ev] = fn; },
      registerTool(def) { tools[def.name] = def; active.push(def.name); },
      getAllTools() { return Object.keys(tools).map((name) => ({ name })); },
      getActiveTools() { return active; },
      setActiveTools(next) { active = next; },
      sendMessage() {},
    });
    const ctx = { cwd: process.cwd(), mode: "tui" };
    await handlers.session_start({}, ctx);
    await handlers.session_start({}, { cwd: process.cwd(), mode: "json" });
    const res = await tools.job_start.execute("1", { command: "echo hi" }, undefined, undefined, ctx);
    console.log(JSON.stringify({
      freshRegistered: Object.keys(freshTools),
      freshSetActiveCalls,
      active,
      refused: Boolean(res.isError && res.content[0].text.includes("one-shot")),
    }));
  ' -- "$JOBS/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"freshRegistered":[],"freshSetActiveCalls":0,"active":["read","bash"],"refused":true}' ]
}

@test "coexistence: registers no slash commands and leaves UI status untouched when idle" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const handlers = {};
    let registeredCommands = 0;
    let statusCalls = 0;
    wire({
      on(ev, fn) { handlers[ev] = fn; },
      registerTool() {},
      registerCommand() { registeredCommands += 1; },
      sendMessage() {},
    });
    const ctx = { cwd: process.cwd(), mode: "tui", hasUI: true, ui: { setStatus() { statusCalls += 1; } } };
    await handlers.session_start({}, ctx);
    await handlers.session_shutdown({}, ctx);
    console.log(JSON.stringify({ registeredCommands, statusCalls }));
  ' -- "$JOBS/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"registeredCommands":0,"statusCalls":0}' ]
}

@test "dispose gives SIGTERM grace period before escalating to SIGKILL" {
  run node --input-type=module -e '
    const { JobManager } = await import(process.argv[1]);
    const fs = await import("node:fs");
    const mgr = new JobManager({ sigkillGraceMs: 600 });
    const a = mgr.start({ command: "trap '\''sleep 0.15; echo CLEANED; exit 0'\'' TERM; echo READY; while :; do sleep 0.05; done", cwd: process.cwd(), timeoutMs: 0 });
    const b = mgr.start({ command: "trap '\'''\'' TERM; echo READY; while :; do sleep 0.05; done", cwd: process.cwd(), timeoutMs: 0 });
    const dl = Date.now() + 5000;
    while ((!mgr.output(a.id).includes("READY") || !mgr.output(b.id).includes("READY")) && Date.now() < dl) {
      await new Promise((r) => setTimeout(r, 20));
    }
    const t0 = Date.now();
    await mgr.dispose();
    const elapsed = Date.now() - t0;
    console.log(JSON.stringify({
      logRemoved: !fs.existsSync(a.logFile),
      waited: elapsed >= 550 && elapsed < 3000,
      again: (await mgr.dispose()) === undefined,
    }));
  ' -- "$JOBS/manager.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"logRemoved":true,"waited":true,"again":true}' ]
}

@test "job_kill gives child SIGTERM grace window to run a delayed cleanup trap" {
  run node --input-type=module -e '
    const { JobManager } = await import(process.argv[1]);
    const done = [];
    const mgr = new JobManager({ onComplete: (j) => done.push(j), sigkillGraceMs: 600 });
    const j = mgr.start({ command: "trap '\''sleep 0.15; echo CLEANUP_DONE; exit 0'\'' TERM; echo READY; while :; do sleep 0.05; done", cwd: process.cwd(), timeoutMs: 0 });
    const dl = Date.now() + 5000;
    while (!mgr.output(j.id).includes("READY") && Date.now() < dl) await new Promise((r) => setTimeout(r, 20));
    mgr.kill(j.id);
    while (done.length < 1 && Date.now() < dl) await new Promise((r) => setTimeout(r, 20));
    const out = mgr.output(j.id);
    const st = mgr.get(j.id).state;
    await mgr.dispose();
    console.log(JSON.stringify({ st, cleanup: out.includes("CLEANUP_DONE") }));
  ' -- "$JOBS/manager.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"st":"killed","cleanup":true}' ]
}

@test "job_start and job_extend reject non-finite, negative, and overflowing durations" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const tools = {}; const handlers = {};
    wire({ on(ev, fn) { handlers[ev] = fn; }, registerTool(d) { tools[d.name] = d; }, sendMessage() {} });
    const ctx = { cwd: process.cwd(), mode: "tui" };
    await handlers.session_start({}, ctx);
    const bad = [NaN, Infinity, -1, 1e9];
    const starts = [];
    for (const v of bad) starts.push((await tools.job_start.execute("s", { command: "sleep 30", timeout_minutes: v }, undefined, undefined, ctx)).isError === true);
    const ok = await tools.job_start.execute("o", { command: "sleep 30", timeout_minutes: 5 }, undefined, undefined, ctx);
    const exts = [];
    for (const v of bad) exts.push((await tools.job_extend.execute("e", { id: ok.details.job.id, minutes: v })).isError === true);
    const list = await tools.job_list.execute("l", {});
    await handlers.session_shutdown({}, ctx);
    console.log(JSON.stringify({ starts, exts, alive: list.content[0].text.startsWith("1 job(s), 1 running") }));
  ' -- "$JOBS/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"starts":[true,true,true,true],"exts":[true,true,true,true],"alive":true}' ]
}

@test "job_start rejects missing or non-directory cwd synchronously without creating a job" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const tools = {}; const handlers = {}; const sent = [];
    wire({ on(ev, fn) { handlers[ev] = fn; }, registerTool(d) { tools[d.name] = d; }, sendMessage(m) { sent.push(m); } });
    const ctx = { cwd: process.cwd(), mode: "tui" };
    await handlers.session_start({}, ctx);
    const missing = await tools.job_start.execute("1", { command: "echo hi", cwd: "/nonexistent-dir-xyz" }, undefined, undefined, ctx);
    const file = await tools.job_start.execute("2", { command: "echo hi", cwd: process.argv[1] }, undefined, undefined, ctx);
    await new Promise((r) => setTimeout(r, 200));
    const list = await tools.job_list.execute("3", {});
    await handlers.session_shutdown({}, ctx);
    console.log(JSON.stringify({ missing: missing.isError === true, file: file.isError === true, none: list.content[0].text === "No background jobs.", sent: sent.length }));
  ' -- "$JOBS/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"missing":true,"file":true,"none":true,"sent":0}' ]
}

@test "auto-wake budget exhaustion annotates completion message and sendMessage failure notifies UI" {
  run node --input-type=module -e '
    const { wire } = await import(process.argv[1]);
    const tools = {}; const handlers = {}; const sent = []; const notes = [];
    let fail = false;
    wire({
      on(ev, fn) { handlers[ev] = fn; },
      registerTool(d) { tools[d.name] = d; },
      sendMessage(m, o) { if (fail) throw new Error("boom"); sent.push({ m, o }); },
    }, { maxAutoWakes: 1 });
    const ctx = { cwd: process.cwd(), mode: "tui", ui: { notify(msg, lvl) { notes.push([msg, lvl]); } } };
    await handlers.session_start({}, ctx);
    const wait = async (n) => { const dl = Date.now() + 5000; while (sent.length < n && Date.now() < dl) await new Promise((r) => setTimeout(r, 20)); };
    await tools.job_start.execute("1", { command: "echo a" }, undefined, undefined, ctx);
    await wait(1);
    await tools.job_start.execute("2", { command: "echo b" }, undefined, undefined, ctx);
    await wait(2);
    await handlers.input({}, ctx);
    await tools.job_start.execute("3", { command: "echo c" }, undefined, undefined, ctx);
    await wait(3);
    fail = true;
    await tools.job_start.execute("4", { command: "echo d" }, undefined, undefined, ctx);
    const dl = Date.now() + 5000;
    while (!notes.some((n) => n[0].includes("Failed to deliver")) && Date.now() < dl) await new Promise((r) => setTimeout(r, 20));
    await handlers.session_shutdown({}, ctx);
    console.log(JSON.stringify({
      triggers: sent.map((s) => s.o.triggerTurn),
      notice: sent.map((s) => s.m.content.includes("budget exhausted")),
      failNotified: notes.some((n) => n[0].includes("Failed to deliver") && n[1] === "warning"),
    }));
  ' -- "$JOBS/wire.ts"
  [ "$status" -eq 0 ]
  [ "$output" = '{"triggers":[true,false,true],"notice":[false,true,false],"failNotified":true}' ]
}
