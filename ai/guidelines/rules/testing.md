# Testing

## Writing Tests

- Write tests the same way as existing tests in the project
- Tests are not complete until they run and pass. A job whose tests skip unless an env var is set, and whose CI does not set it, has not run
- Never disable a test as a fix for a failing test
- A test failing because it reached for a tool the CI platform lacks is a portability bug in the test, not a case for a platform guard; read the subject portably
- When a foundational method's contract changes, audit every test that asserts the old behavior
- Prefer real dependencies over mocks when feasible — mocks hide integration bugs
- Every bug fix and behavioral change includes a regression test (the self-review fix pass reports a claimed fix without one as unverified)

## Reading a Suite Result

- Never pipe a test suite or validator into `tail`, `head`, `grep`, or any filter. The pipeline's exit status is the filter's (`false | tail -1` exits 0), so a failing run reads as a pass. Redirect to a file, read the status, then grep the file. `set -o pipefail` is the one narrow case where a pipe is safe; prefer the redirect anyway
- Do not finish the command with `; echo $?` either: the trailing statement becomes the command's exit status, so `npm test > out.txt 2>&1; echo "EXIT=$?"` exits 0 whatever the suite did. A background job reports the process's exit code as its pass/fail notice, so a masked status is announced as "succeeded". Let the runner be the last thing the command does; where a status must be captured mid-command, end with `exit "$status"`
- Enforced by `test-pipe-guard` and `exit-status-guard` (Pi) and `claude-bash-guard` (Claude Code)

## A Test Must Fail When Its Subject Breaks

A passing test proves nothing until the subject is broken and the test is seen to fail. Break the line the test exists to hold (never the expected value), run the whole test file (never a `-k`, `grep` or subset that can deselect the test), then restore by rewriting the file. Never restore with `git checkout <file>` (it reverts the change under test too), and `grep` for the held line before believing the restored run. Procedure, fixture pitfalls and `check-new-tests`: `ai/skills/test-verification/SKILL.md`.

- Do not add tests that simply assert constant values
- The assertion cannot be satisfied incidentally: no always-true `or` arm; no bare `err != nil` (it passes on any failure, including one from a field the test forgot to set); no membership check against the value's own enum or allow-list (it passes when two entries are swapped). Assert the sentinel, error type, or exact mapped value
- A value other code depends on (exit code, permission action, replica-vs-primary route, DAG `depends`/`when`) is asserted as a literal, never through the production constant it guards, on an input that can distinguish the two sides
- A callback passed to `require.EventuallyWithT` asserts on the collected `*assert.CollectT`, never `require.*` / `t.FailNow()` on the outer `*testing.T` (`runtime.Goexit` off the test goroutine violates `testing.T` and trips `go vet`'s `testinggoroutine`). `assert.Never` takes `func() bool`
- The patch target is the name the code under test actually looks up: patching `mod.subprocess.run` proves nothing once the function calls `gh_client.api`
- The input reaches the branch under test rather than stopping at an early guard, and the fixture is one production can produce: raise the exception type the callee really raises (`grpc.RpcError`, not `RuntimeError`), replay the real execution path and event history, build parsed input through the real parser
- Cover the path the change is on before the edge case beside it — a rework of a common-path helper needs a test of the common path, not only non-ASCII or empty input
- Assert the exit status alongside the output; a test matching only stdout passes for a command that printed the right line then failed
- Cover both unset and empty-string for a config or env-var fallback — `get(k, default)` returns `""` where `get(k) or default` returns the default
- Extracting code two consumers share: first pin the behaviour with characterization tests that pass against the unmodified code, then move the code with the suite untouched. A value your prediction got wrong is a recorded ruling — the test follows the code. An intended behaviour change goes in its own commit that edits only the tests it names

## Test Isolation

- Keep test files inside the test's own `tmp_path` — a static filename in `tmp_path.parent` or `/tmp` races other tests
- A tracked file is never scratch space: copy it into `tmp_path` and point the tool at the copy, rather than rewriting the real file and restoring it in `finally`
- State a test changes outside itself (signal handlers, listeners, module globals, shared stubs, env, remote temp files) is restored in teardown (`afterEach`, a fixture's `yield`, `try/finally`, `t.Cleanup`), never by a line at the end of the test body. Inside `t.Cleanup` do not use `t.Context()` (cancelled before cleanup runs): use `context.WithoutCancel(t.Context())` with a timeout, or `context.Background()`
- In bats, never `rm -rf "$TMPDIR"` in teardown (a setup that failed early leaves it the machine's real temp dir) and never `mktemp -d`; bats makes and removes its own scratch
- A temp git repo in a fixture needs an identity (`-c user.name=... -c user.email=...` or `GIT_AUTHOR_*`), or its commits fail on a machine without a global git config
