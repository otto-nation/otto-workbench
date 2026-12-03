---
name: ci-failures
description: "Diagnose and fix GitHub Actions CI failures with run-aware progression tracking: fetch, classify, diagnose, fix, push, and monitor across workflow runs. TRIGGER when: user asks about CI failures, broken builds, failing checks, or wants to fix CI on their PR branch; CI checks fail after a push; user asks why CI is red. SKIP: reviewing code (use code-review or pr review instead); addressing PR review comments (use pr-comments instead)."
source: otto-workbench/ai/skills/ci-failures/SKILL.md
invocation: "/ci-failures [<pr_number_or_run_id_or_branch>]"
trigger: "Use when user asks about CI failures, broken builds, failing checks, or wants to fix CI on their PR branch; CI checks fail after a push; user asks why CI is red."
skip: "Do not use for code review (use code-review or pr review instead); do not use for addressing PR review comments (use pr-comments instead)."
output_schema:
  tool: pr ci
---

# CI Failures

Diagnoses and fixes GitHub Actions failures on PR branches with full lifecycle
tracking. Fetches run data, classifies failures by kind, diagnoses root causes,
applies fixes, pushes, and tracks progression across workflow runs.

Run with `/ci-failures`, `/ci-failures <pr_number>`, `/ci-failures <run_id>`,
or `/ci-failures <branch_name>`.

---

## Arguments

- `pr_number_or_run_id_or_branch` (optional): PR number, GitHub Actions run ID, or
  branch name to diagnose. Defaults to auto-detection from the current branch.
  - Numeric values are treated as PR numbers (small) or run IDs (large)
  - Values containing `/` are treated as branch names

---

## Steps

### 1. Fetch status and display dashboard

Run the `pr ci` wrapper to fetch the latest run, classify failures, and display
status. The wrapper handles branch resolution, repo detection, and context
injection — pass arguments through directly:

- **Branch name** (contains `/` or is not numeric): `pr ci --branch <argument> 2>&1`
- **PR number** (small integer): `pr ci --pr <number> 2>&1`
- **Run ID** (large integer): `pr ci --run <run_id> 2>&1`
- **No argument**: `pr ci 2>&1` — only when CWD is the target branch's worktree

**Always pass the target explicitly.** With no argument `pr ci` resolves the
branch from CWD, and a session often sits in the `main` worktree, so a bare
`pr ci` reports on `main` and "all checks passed" says nothing about the PR. If
the user names a branch, PR, or run (including a bare branch name in the
prompt), pass it as `--branch`/`--pr`/`--run`. If nothing was named, check
`git branch --show-current` first and stop to ask when it is `main`. State which
branch the report is for when presenting it.

**Target already owned.** `pr ci` refuses with `another pr run already owns this
target ... (pid N)` when a `pr batch` run holds the branch. Nothing was checked.
Do not report CI as passing or failing. Tell the user the run id and pid, and
offer: wait, `pr batch status <run-id>`, or `kill <pid>`. Never kill it yourself.

`pr ci` creates no worktree. `pr ci --fix` creates one when the branch has none.
Only pass `--repo-dir <path>` when CWD is outside the target worktree (e.g., in a bare repo).

The script outputs:
- **stderr:** Human-readable dashboard (run number, commit, failure counts by kind, progression)
- **stdout:** Structured JSON report with all failures, classifications, and progression markers

**Invocation rules:** Run the command as a single simple statement. Do not use command substitution `$(...)` or pipes to resolve arguments — `pr ci` handles all resolution internally. Capture both stderr and stdout together with `2>&1`. The dashboard and JSON are the report — do not follow them by fetching job logs. Without `--wait`, the dashboard text appears first, followed by the JSON report starting with `{` on its own line — parse from there. With `--wait`, output uses `---`-delimited JSON chunks instead (see below).

**In-progress runs:** When the run is in-progress (dashboard says "Checks still running"):
- Add `--wait` to poll until all jobs complete with incremental reporting
- `--wait` emits `---`-delimited JSON chunks to stdout: `"type": "partial"` for each batch of new failures, `"type": "final"` for the complete report
- Start diagnosing failures from each `"partial"` report immediately — don't wait for the final report
- Status lines on stderr show progress: `4/7 jobs complete, 2 running, 1 queued`
- Default timeout is 15 minutes (override with `--wait-timeout <seconds>`)

**With `--fix`:** Always pass `--wait` to capture all failures before applying fixes: `pr ci --fix --wait 2>&1`

**The verify gate.** `pr ci --fix` puts every claimed fix through the same verify gate the review and comments fix passes use, before the commit: a fix it finds broken is committed but recorded as needing a person rather than as fixed, and one it could not check stays fixed but unverified. `--no-verify` skips the gate, and every fix then lands unverified.

**Early exit — check BEFORE proceeding to step 2.** If the command failed (non-zero exit) or all checks passed, report the result to the user and **stop — do not proceed further**. Without `--wait`, all-pass means no JSON report in the output. With `--wait`, the final JSON is always emitted — check for `"failures": []` in the `"type": "final"` report instead.

**`failures: []` is not on its own a pass.** Check `unread` first: a non-empty list names the checks this run could not read — a rollup the API refused, a run whose payload did not come back, more checks than were listed. The failures reported are then what was *found*, not what there is, and `conclusion` is cleared rather than `success`. Report the unread reasons to the user and treat the result as unknown; do not tell them CI is green, and do not start fixing as though the list were complete. A re-run of `pr ci` is usually enough, since most causes are transient.

### 2. Classify and group failures

**Incremental mode (with `--wait`):** Process each `---`-delimited JSON chunk as it arrives. For `"type": "partial"` chunks, classify and begin diagnosing the failures immediately — more may arrive. When `"type": "final"` arrives, present the complete classification table and summarize any already-diagnosed failures.

Read `in_diff` on each failure. `false` is a triage signal, not a skip: the
failing file is outside the three-dot diff, which is often a flake or a main
failure, but a PR that edits a library routinely breaks an unmodified test or
caller. Deprioritise those items; diagnose them when the failing file (or its
package) depends on changed code. Group `in_diff: true` first, then the rest,
by kind in priority order:

1. **Regressed** — failures that were fixed but came back (urgent)
2. **Persisting** — failures from prior run that survived a fix attempt
3. **New** — first-time failures

Present the classification table and proceed immediately to diagnosis:

```
## CI Failures — Run #7 (abc1234)

| # | Kind | Job | File | Line | Progression | Summary |
|---|------|-----|------|------|-------------|---------|
| 1 | lint | shellcheck | bin/foo.sh | 42 | new | SC2086: Double quote |
| 2 | test | pytest | tests/auth.py | 18 | persisting | AssertionError |
| 3 | infra | docker | — | — | new | connection refused |
| 4 | external | CodeQL | app/db.py | 42 | new | Hard-coded credential |
```

Do not ask for confirmation — proceed to diagnosis and fix. The user can interrupt
to override classifications at any point (e.g. "that test failure is flaky").

### 4. Diagnose

For each non-infra, non-flaky, non-external failure. Prefer `in_diff: true`.
For `in_diff: false`, check whether the failing file or package depends on
changed code before treating it as main/flake:

- **lint:** The annotation usually contains the exact fix. Read the file to confirm context.
- **test:** Read both the test file and the code under test. Identify the mismatch — is the test wrong, or is the code wrong?
- **build:** Parse the log output. Look for missing dependencies, version mismatches, or config errors.
- **infra:** Flag to user with the raw error. Do not attempt a fix. Rate-limit-only infra is already rerun once by `ci-check --fix` before anything is handed over; other infra (timeouts, OOM) still needs a person.
- **flaky:** Flag to user. Suggest re-running the workflow.
- **external:** Flag to user with the annotation and the check's URL. Do not attempt a fix — another system reached this verdict and what would clear it is not knowable from here.

Present diagnosis per group and proceed directly to fixing.

For persisting/regressed failures, include context from prior attempts:
> "Previously diagnosed as X, fix Y was applied at commit Z — still failing. The prior fix may have been incomplete or targeted the wrong root cause."

### 5. Rebase if behind main

Check the `behind_main` field in the JSON report. If the branch is behind
`origin/main`:

1. Report to the user: "Branch is N commits behind main — rebasing before applying fixes."
2. Run `pr rebase --fix` (auto-resolves conflicts and force-pushes)
3. Continue to step 6 with the original failure report — do NOT re-run `pr ci`
   (the rebased HEAD has no CI results yet; the original run's failures are what
   we need to fix)

If `behind_main` is 0, skip this step.

If a rebase finished outside `pr` and you publish with `pr rebase --push-only
--expect <SHA>` or `pr push --expect <SHA>`, `<SHA>` is the commit origin
currently holds, never the new local HEAD. Passing the commit you want to
publish is refused as `stale info`.

**Exit 4 is a refusal, not a failure.** The rebase declined its preflight — the
branch's PR already merged, or GitHub could not be asked whether it had because
the API budget is spent. Nothing was replayed and nothing was pushed. Do not
retry it and do not pass `--force`: report what it said and let the user decide.
Fixes applied after a refusal land on the un-rebased base, which is fine, but
say so rather than reporting the branch as current.

### 6. Apply fixes and push

**Worktree switch:** If CWD is not the branch's worktree, switch immediately
using `wt switch <branch>` — do not ask, just switch and proceed with fixes.

For each diagnosis:
1. Edit the files to address the failure
2. After all edits, stage and commit:

```bash
git add <changed-files>
git commit -m "fix: address CI failures from run #<number>"
git push
```

Group all fixes into a single commit. The state file is updated automatically on the next `pr ci` invocation.

### 7. Monitor (on re-invocation)

When re-invoked after a push:
1. Fetch the new run triggered by the push
2. Compute progression against the prior run
3. Present delta:

```
## Progression — Run #8 vs Run #7

Resolved: 2 (shellcheck SC2086, pytest test_auth)
Persisting: 1 (pytest test_validate — was diagnosed as X, fix Y applied)
New: 1 (bats test_cleanup)
```

Re-enter Step 4 for persisting failures with context of what was already tried.

### 8. Report

Print:
- Number of fixes applied
- Commit SHA
- Number of failures resolved vs persisting
- Any infra/flaky/external failures that need manual action
- Link to the PR or run

---

## Failure Kinds

| Kind | Examples | Log depth | Fix strategy |
|------|----------|-----------|--------------|
| **lint** | ShellCheck, ESLint, yamllint | Annotations only | Direct code fix |
| **test** | pytest, bats, jest | Annotations; `log_file` when those are generic | Code or test fix |
| **build** | Docker, webpack, gradle | `log_file` (failed step); never paste | Dependency/config fix |
| **infra** | Timeouts, OOM; rate limits (rerun once by `run_fix`) | `log_file` (failed step); never paste | Flag to user; rate-limit-only is rerun then re-waited |
| **flaky** | Same test passed in prior run | Never | Flag, suggest re-run |
| **external** | CodeQL, Trivy, Scalr plan, any non-Actions check | Annotations only — it has no Actions logs | Flag to user |

---

## Constraints

- An empty `failures` means CI passed only when `unread` is also empty — otherwise it means nobody could see all of it
- Present classification + diagnosis, then proceed to fix without waiting for confirmation — the user can interrupt to override
- Never paste job logs, `gh run view --log`, or `gh run view --log-failed` output into the conversation.
- Do not fetch CI logs into the prompt (`gh run view`, `gh api`, `gh run view --log`). The `pr ci` JSON report includes short failure context and a `log_file` path when logs were fetched. If that is not enough: redirect failed-step logs to a file (`gh run view RUN --log-failed` into a file), then `rg` that file. Never dump the file into context.
- NEVER auto-fix infra, flaky or external failures (rate-limit-only infra is rerun once by `ci-check --fix` / `run_fix`, not by editing the repo)
- A commit can be checked by something that ran no workflow. The report then names no run number and the dashboard reads `## CI Checks (<sha>)` rather than `## CI Run #N` — that is a commit with checks, not a missing run
- Persisting failures on re-invocation include context of prior fix attempts
- Single commit per fix cycle
- State file lives at `<worktree>/ignore/ci-failures/state.json` — travels with the branch
- When overriding a classification, respect the user's judgment — if they say "flaky", treat it as flaky
