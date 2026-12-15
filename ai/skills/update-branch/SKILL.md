---
name: update-branch
description: "Refresh a feature branch onto its base with pr update (rebase or merge-main). TRIGGER when: user asks to rebase a branch, update it onto its base, bring it up to date, catch up with main, merge main in, squash-and-rebase, resolve rebase or merge conflicts with main, says update <branch> and resolve conflicts, or says hand rebase / rebase by hand. SKIP: simple git pull --rebase with no conflicts; commit rewording; merge-queue or CI failures that are not git conflicts; sweeping several PRs (use pr-batch)."
source: otto-workbench/ai/skills/update-branch/SKILL.md
invocation: "/update-branch [branch]"
trigger: "Use when the user asks to rebase a branch, update it onto its base, bring it up to date, catch up with main, merge main in, squash-and-rebase, resolve conflicts with main, says update <branch> and resolve conflicts, or says hand rebase / rebase by hand."
skip: "Do not use for simple git pull --rebase with no conflicts, commit rewording, merge-queue or CI failures that are not git conflicts, or sweeping several PRs (use pr-batch)."
---

# Update Branch

Catch a branch up with its base. `pr update` chooses rebase vs merge-main
and never treats a failed GitHub read as no PR. Named "rebase" is still a
rebase (`--strategy rebase`). Finish without asking: drive a non-zero exit
to the next command below, then report what ran.

Run with `/update-branch` or `/update-branch <branch>`.

## Run

Target the branch's worktree. `wt switch <branch>` creates one if it has none;
it does not change later tool-call cwd. Qualify every `pr` / git command with
`--repo-dir <worktree>` or `--branch <branch>` / `-C <worktree>`. Never `gh -C`
— `gh` has no such flag. `git-operations.md` § Cross-Worktree Safety.

Default is `auto`: do not pass `--strategy` unless they asked for rebase-only
or merge-only. Bare `pr update` is non-AI; an unattended run of this skill
opts into AI with `--fix`.

```bash
pr update --fix --branch <branch>
```

- They said **rebase** — `pr update --fix --strategy rebase --branch <branch>`
- They said **merge main** (or merge the base in) — `pr update --fix --strategy merge --branch <branch>`
- `--no-push` withholds the push
- `--stop-on-conflict --no-push` when they asked only to see conflicts, or for no AI (add `--strategy rebase` or `--strategy merge` when they named that strategy). Do not pass `--fix` on that run
- Finish a paused or held run with `pr update --push-only --branch <branch>` for both rebase and merge
- Abort with `pr update --abort --branch <branch>`
- Background a run that may rebase through the harness job facility with
  `timeout_minutes` 0 — never a bare `timeout <seconds>` wrapper, and never a
  `job_start` timeout other than 0. `general.md` § Waiting on Background Work

Do not preflight with `gh pr view`, a second `git fetch`, or a merge-vs-rebase
look of your own. `--plan` prints the frozen decision without mutating; use it
only when the user asked to see the choice.

A squash the user asked for (or a replay that conflicted commit-after-commit on
the same paths) is `git -C <worktree> reset --soft` of the branch's own commits
to one conventional commit, then `pr update --fix --strategy rebase`. Never
`--amend`, never `git rebase -i`. Do not auto-tidy.

## Exits

`pr update --help` owns the next step. In short:

- **0** — done. Report the JSON. A completed rebase can still hold the push on `files_one_sided` / `files_stale` (see below).
- **3** — conflicts. JSON names `files`. Resolve hunk by hunk with Bash
  (`git-workflow/SKILL.md` § Rebase, Cherry-Pick, Merge Conflicts); never take
  a side whole in a hand-written file. Merge: `--ours` is the feature branch,
  `--theirs` is the base; `git add` then `git commit --no-verify` only while
  `MERGE_HEAD` exists; then `pr update --push-only --branch <branch>`.
  Rebase: after `git rebase --continue`,
  `pr update --push-only --branch <branch>`.
- **4** — hold. Read `reason` in the JSON. Do not merge or rebase around it.
  `unknown_pr`: fix gh/auth/network and retry. `ambiguous_base`: ask, then
  `pr update --fix --strategy rebase --branch <branch>` or
  `pr update --fix --strategy merge --branch <branch>`. A stack whose
  parent was rewritten needs
  `pr update --fix --strategy rebase --fork-point <old parent tip> --branch <branch>`.
  `pr_merged` /
  `pr_closed`: stop. `rebase_with_merges`: they named rebase on a branch that
  already merged trunk.
- **1** — update completed unpushed (`force_pushed` false). Commit the hook
  fix, then `pr update --push-only --branch <branch>`.
- **75** — lock or queue. Retry once it finishes.

An AI-resolved update reports `files_one_sided` / `one_sided_regions` when it
kept one side; check each listed region against both sides. When the base
restructured the file, also check where the kept text landed: the resolver
placed a replayed paragraph under an unrelated heading and duplicated a rule
the base had already condensed (observed 2026-12 on two PRs through
`pr update` on a repo's `AGENTS.md`; re-check when the resolver changes). The
held push is the gate, so fix any defect with a new commit, then
`pr update --push-only --branch <branch>` even if inspection finds none
(unless `--no-push` was requested). `files_stale`
remaining after a completed update is a regenerate-by-hand report, not a
re-run.

## Constraints

- Always `pr update` (two words) to choose; never a raw `git rebase` or
  `git push --force` / `--force-with-lease`. Never `pr-rebase` (the deleted
  backing script). Never the retired rebase subcommand of `pr`. Never end by
  handing the user a raw force-push — `pr update` prints a `Resume:` line when
  a push is refused, and that hint is for a human at a terminal
- `--no-push` is the only run that ends on a printed push command
- Never redirect a run's output into the worktree
- `rebase.squash` (`auto` / `always` / `never`) is `pr update`'s, not this
  skill's. Opt out with `otto-workbench config set rebase.squash never --project`
