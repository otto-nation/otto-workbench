---
name: pr-batch
description: "Sweep many open PRs with pr batch and turn the result into focused per-PR sessions. TRIGGER when: updating, rebasing, triaging or sweeping several open PRs, or running pr batch. SKIP: a single PR (use update-branch, pr-comments, ci-failures)."
source: otto-workbench/ai/skills/pr-batch/SKILL.md
invocation: "/pr-batch"
trigger: "Use when updating, rebasing, triaging or sweeping several open PRs, or running pr batch."
skip: "Do not use for a single PR (use update-branch, pr-comments, or ci-failures instead)."
---

# PR Batch

Sweeps the viewer's open PRs with `pr batch`: rebase, CI, and comments, each as
a drafted child. Nothing is pushed unless `--auto-publish ff`. `run` submits
ready jobs and returns. A default run never waits on a decision: it exits 0
when every still-needed step was submitted or already succeeded, 1 when
something needed remains unsubmitted. `pr batch report` / `<run-dir>/report.md`
prints what needs a person. This skill adds no lifecycle of its own — it wraps
the CLI.

Run with `/pr-batch`.

---

## When to use

Several open PRs need updating, rebasing, CI, or comments in one pass. For one
PR, use `update-branch`, `pr-comments`, or `ci-failures` instead.

---

## Preflight

Do these before `pr batch run`. They are not automatic.

1. `otto-workbench config get github.owners` — GitHub writes refuse when
   owners are unset. Record owners before the run, not after a child fails.
2. `otto-workbench config get fix.verify_command` — a missing command leaves
   every CI/comments fix unverified. Set it on the target repos that will run
   those steps.
3. `git worktree list` — a worktree already sitting on a branch the batch
   will assign collides. Move it (`git worktree move`) or leave that PR out
   with `--prs`.
4. `mise trust` on each checkout the run will enter, when the repo uses mise.
5. `pr batch plan --checkout DIR` — read the matrix; note stacks (a child
   whose base is another open PR). Build a stack map from `base_ref` /
   `stacked_on` before starting.

---

## Run

`run` is one-shot: it plans (unless `--plan` or `--continue`), submits ready
jobs to otto-queue, and returns. It is not a long-running driver.

```bash
pr batch run --checkout DIR
```

`run` plans for itself. Default `--steps` is rebase,ci,comments (no AI). Review
is not in the thin orchestrator yet (`--with-review` is a usage error). It
emits `run_started` and returns. Exit 0 is every still-needed step submitted or already
succeeded; 1 is something needed left unsubmitted. `pr batch report ID` joins
live queue + git + GitHub.
Per PR, run its printed commands, or submit again on that run:
`pr batch run --continue ID`. To limit a new run:
`pr batch run --checkout DIR --prs o/r#N --select o/r#N=rebase --with-ai=rebase`.

`--with-ai=rebase,ci,comments` restores today's AI argv. `--prs` limits keys;
`--select KEY=STEPS` runs exactly those steps for one PR. `--rebase behind`
also rebases PRs that are only behind their base; by default the rebase step
takes only PRs that conflict with it. `--auto-publish ff` (fast-forward only).
`--no-verify` skips the pre-push hook on publishes the batch makes; persist it
only when the user has already read a hook failure. `--continue ID` is the
idempotent submit: ready jobs on an existing run, no new id.

---

## Cost control

- Prefer `--steps rebase,ci,comments` unless the user asked for more.
- `--select o/r#N=ci` runs one step on one PR without touching the rest.
- `pr batch run --continue ID` submits what is now ready on that run. It does
  not add steps; start a new run to change the set.
- `pr batch cancel RUN_ID` stops the run's queue jobs; a recorded cancel is
  final.

---

## Findings

Read `pr batch report` / `report.md`. Printed commands come from the report;
do not invent flags. Never accept a stale rebase. Some findings have no
command: read the log or wait.

| Finding | Meaning | Command |
|---|---|---|
| `conflict_handwritten` | rebase aborted on a hand-written conflict | `pr update --fix --strategy rebase --no-push --repo-dir WT` |
| `conflict_generated` | rebase aborted; generated files need a declared regenerator | `pr update --fix --strategy rebase --no-push --repo-dir WT` |
| `stale_generated` | rebase left generated files stale | none — regenerate at the rebased tip, commit, then push under the lease |
| `ci_failing` | read-only CI is red | `pr ci --fix --repo-dir WT` |
| `review_findings` | open self-review findings | `pr review --self --fix --repo-dir WT` |
| `threads_need_human` | review comments need a person | `pr comments --fix --repo-dir WT` |
| `closeout_owed` | `pr` still owes a closeout | `pr comments --finish --post --repo-dir WT` |
| `ready_to_push` | local work is ready under the lease | printed `pr push --expect` / `pr update --push-only --expect` |
| `wrong_branch` | worktree is on another branch | `git -C WT switch <branch>` |
| `push_refused` | `publish.plan` refused | refusal names only the rewritten commits: see `ready_to_push` and § Push protocol; otherwise read the refusal |
| `dirty_worktree` | paused rebase or dirty tree | none — stash, or `pr update --abort` when paused |
| `worktree_collision` | another worktree occupies the path | none — `git worktree move` |
| `budget_exhausted` | AI quota or spend limit | none — wait for it to reset |
| `failed_unknown` | unclassified failure | none — read the log path |

`block`/`wait` → item `needs_session`; `act` only → `done`. The report
re-reads `dirty_worktree`, `ci_failing`, and `threads_need_human` and drops
them when the tree is clean, CI is green, or threads are settled.

---

## Stacks

A stacked child rebases onto its still-open parent. Do not wait for the parent
to merge. The child's rebase job is ready after the parent's rebase job
succeeds in the same run; there is no wait-for-merge `stack_wait_base`.

---

## Push protocol

When to push without asking is `git-operations.md` § Pushing; whether to comment
on the PR is `git-workflow/SKILL.md` § A Branch With an Open PR Is Shared. This
section only maps them
onto batch state.

Nothing is pushed unless `--auto-publish ff`, which never force-pushes, so a
rebase always ends with the push still owed. When the user asked for the rebase
(said so, or named the `rebase` step), that request covers every item the run
rebased, so no per-PR prompt is needed; only the user saying not to push
withholds it. A default run they did not ask to rebase is not that request:

- **The lease** — the item's full 40-char `remote_sha` from
  `pr batch status --full`. Never a short SHA, never a push without `--expect`.
- **Clean** — the item is `done`. A `push_refused` naming only the commits the
  rebase rewrote is the expected refusal for a replay, not a blocker.
- **Not clean** — the item is `needs_session` (`stale_generated`, a conflict, a
  dirty tree). Fix and commit in its worktree first.
- **The push** — `pr update --push-only --expect SHA --repo-dir WT`.
  SHA is that `remote_sha` (what origin holds), never local HEAD.

---

## Hand-work reconciliation

Work done in the GitHub UI or another machine does not always match `pr`
state. `pr batch report --offline` skips GitHub; without it the report may
read GitHub. Trust `report.md` over memory of what you posted. Do not clear
closeout debt by editing state files.

---

## Closeout

An item that still owes closeout shows as `closeout_owed` in
`pr batch report` / `report.md`. The printed command is `pr comments --finish --post`
(it no longer files). Run a filing command (`--track <id>`, never `--track-all`)
only when the user explicitly asks. Never file because deferred threads exist.

---

## Rules

- Never kill otto-queue workers to stop a batch; `pr batch cancel RUN_ID`.
