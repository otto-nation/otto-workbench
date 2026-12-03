# Shared helpers for the PR board web suites (tests/herdr_web_*.bats).
#
# _web JS — runs JS (statements, top-level await allowed) as an ES module under node, with:
#   W  absolute path of ai/herdr/web      L  absolute path of ai/herdr/app/mods/_lib
#   T  this test's scratch dir             out(v)  print JSON.stringify(v)
#   fakeExec(table) an exec answering from rows {prefix, code, stdout, stderr, reject}, matched by
#                   prefix against "cmd arg1 arg2…"; unmatched calls answer code 1 "unexpected …"
#   calls  every call fakeExec saw: {cmd, args, cwd, on, timeout}
#   innerToolCall(cmd, args)  peels the workbench-env wrap so a custom exec can match on pr/hc
# The JS goes through a node_body file (tests/test_helper.bash), never interpolated, so it
# needs no shell escaping, and never as a long command-line argument (see node_body).

WEB_FAKE_EXEC='
const calls = [];
const peel = (cmd, args) => {
  let inner = innerToolCall(cmd, args);
  const dash = inner.args.indexOf("--");
  if (dash >= 0) {
    const launched = innerToolCall(inner.args[dash + 1], inner.args.slice(dash + 2));
    inner = { cmd: inner.cmd, args: [...inner.args.slice(0, dash + 1), launched.cmd, ...launched.args] };
  }
  return inner;
};
const fakeExec = (table) => async (cmd, args, opts = {}) => {
  ({ cmd, args } = peel(cmd, args));
  calls.push({ cmd, args: [...args], cwd: opts.cwd ?? null, on: opts.on ?? null, timeout: opts.timeout ?? null });
  const key = [cmd, ...args].join(" ");
  for (const row of table) {
    if (!key.startsWith(row.prefix)) continue;
    if (row.reject) throw new Error(row.reject);
    const stdout = typeof row.stdout === "string" ? row.stdout : JSON.stringify(row.stdout ?? "");
    return { code: row.code ?? 0, stdout, stderr: row.stderr ?? "" };
  }
  return { code: 1, stdout: "", stderr: "unexpected " + key };
};'

_web() {
  run node --input-type=module -e "
    const W = '$REPO_ROOT/ai/herdr/web';
    const L = '$REPO_ROOT/ai/herdr/app/mods/_lib';
    const T = '$BATS_TEST_TMPDIR';
    const { innerToolCall } = await import(L + '/board_data.js');
    const out = (v) => process.stdout.write(JSON.stringify(v));
    $WEB_FAKE_EXEC
    const body = new (async () => {}).constructor('W', 'L', 'T', 'out', 'fakeExec', 'calls', 'innerToolCall', $(node_body_read 1));
    await body(W, L, T, out, fakeExec, calls, innerToolCall);
  " -- "$(node_body "$1")"
}
