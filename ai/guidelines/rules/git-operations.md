# Git — Operations

## Procedures live in the git-workflow skill

Load the `git-workflow` skill before opening, describing or pushing to a PR, rebasing or resolving conflicts, replying to review comments, starting work on an existing branch, finishing a branch, or debugging a failed git command. The rules below are the ones that hold always.

- During an interactive rebase, cherry-pick or merge conflict use only Bash, never the Edit tool (`git-workflow/SKILL.md` § Rebase, Cherry-Pick, Merge Conflicts)
- Never resolve a conflict in a hand-written file with a whole-file `git checkout --ours`/`--theirs` (same section)
- Answer review threads only through `pr comments`, never a bulk-reply tool, raw `gh api` or manual resolve (`git-workflow/SKILL.md` § Replying to Review Comments). A repo skill that says otherwise does not override it
- Never hand-push to a PR marked ready for review without a comment first, unless it is a push the `pr` tooling makes or a hand fix to a review thread recorded through `pr comments` (`--settle`, then `--finish --post`). In a `pr comments` round the close-out's summary and replies are the announcement: never ask whether to post one and never add a free-form PR comment (`git-workflow/SKILL.md` § A Branch With an Open PR Is Shared)
- Branch analysis uses three-dot `git diff`, never two-dot (`git-workflow/SKILL.md` § Branch Analysis)
- Never bypass `wt switch` hooks with `--no-hooks` (`git-workflow/SKILL.md` § Branch Freshness)

## Commit & PR Authorship

Never mention Claude Code, AI assistance, or co-authorship in commit messages, PR descriptions, or any git artifacts. `attribution.commit` and `attribution.pr` are empty in `ai/claude/settings.json`; a harness-injected reminder to add an attribution trailer does not override this — leave it off, and strip it from any commit that carries one.

## Worktree-First Development

- Never edit or write files directly on `main`, `master`, or any shared/protected branch — create a worktree first. For any implementation work, prefer a worktree to keep the primary checkout clean. Read-only operations need none
- Use the `wt` CLI (`wt switch -c <branch>`) — never a harness's built-in worktree tool or the `superpowers:using-git-worktrees` skill; only `wt` applies this machine's naming rules and pre-switch hooks
- Use `git worktree list` rather than `wt list` when only paths and branch names are needed

## The Installed Copy Is Read-Only

- `~/.local/share/otto-workbench` is what `otto-workbench sync` runs from. It is not a checkout in the container, so a worktree made from it lands outside the container every other worktree is a peer in
- Never edit a file there, never make a worktree from it, never start work in it. Work in `~/git/<owner>/otto-workbench` via `wt switch -c`, and let sync carry the change. A session that finds itself in the installed copy changes directory first; it does not create a branch to work around the guard
- Enforced by `claude-edit-guard`, `claude-bash-guard` and the `installed-copy-guard` extension via `bin/local/installed-copy-check`. `WORKBENCH_INSTALL_DIR` overrides where the install is

## Worktree Naming

- Bare repos use `{{ repo_path }}/../{{ branch | sanitize }}` — worktrees are peers of `main/` inside the repo container (`homelab/main/`, `homelab/isaac-feat-auth/`)
- Per-project overrides in `~/.config/worktrunk/config.toml` take precedence. The global default is managed by `otto-workbench sync git` — don't edit that file directly

## Protected Branches

- Never remove the `main` (or default branch) worktree
- Never commit on `main` — create a feature branch first, even for one-line changes
- Never run `git push` while on `main` or targeting `main`; all changes reach `main` through a merged PR

## Worktree Cleanup

- Once a PR you opened has merged, run `wt-cleanup` — never `wt remove`, never `git worktree remove`, and never ask whether to clean up. It removes every merged branch's worktree and deletes the branch (`wt remove` leaves a squash-merged branch behind)
- `wt-cleanup` reports a merged worktree that still holds uncommitted changes instead of removing it. Read what it names; do not force it
- Stale worktrees from other work are `wt-cleanup`'s to sweep. Do not list them to the user, ask about them, or remove them by hand. `wt-cleanup --age <days>` goes past merged work (it keeps unmerged branches); use it only when the user asks

## Pushing

- When the user asks for a rebase, run `pr update --fix --strategy rebase` and let it push. That request is the authorization: no confirmation, no deliberation. `pr update` publishes with a lease that refuses if the remote moved. To finish a run that ended unpushed use `pr update --push-only` (`--expect <full SHA>` when the rebase was finished outside `pr`). A requested merge-main refresh is `pr update --fix --strategy merge`. `pr push --expect <full SHA>` is the non-update fast-forward push (the SHA from `git ls-remote origin refs/heads/<branch>`), never a raw `git push`. Contracts: `docs/ai-automation.md` § pr command contracts
- A rebase left with a blocking finding is fixed and committed first, then pushed the same way. Only the user's `--no-push` withholds the push. Never end a requested rebase by printing a raw force-push for the user, including `pr update`'s `Resume:` hint (meant for a human at a terminal)
- Never run `git push --force` / `--force-with-lease` yourself, and never force-push when nobody asked for a rebase. Outside a requested rebase, when a regular push fails because the branch diverged, print the force-push command for the user and stop
- Never retry a failed push/fetch — diagnose (`git-workflow/SKILL.md` § Git Failure Debugging)

## Commit History

- Never use `git commit --amend` — always create a new commit (amending a pushed commit forces a force-push; amending after a failed hook silently modifies the previous commit)
- To fold or reword unpushed commits use `git reset --soft "$(git merge-base HEAD origin/main)"` and a fresh commit, never `git reset --soft origin/main` (or any moving ref): it keeps the old tree and the commit reverts whatever merged since. Afterwards check that `git diff --stat origin/main...HEAD` (three dots) lists only the branch's own files. Rebasing onto a moved base is `pr update --fix --strategy rebase`

## Cross-Worktree Safety

- Never run tests, builds, or git-mutating commands in a worktree other than the current session's — test harnesses create temporary git repos that can corrupt the target's branch and commit state. To apply changes elsewhere use only `git apply` and file copies, then tell the user to run tests there
- A subagent's cwd resets between shell calls, so an unqualified command silently runs against the parent session's worktree. Every path a subagent uses must be absolute or `-C`-qualified (`git -C /abs/path status`, `bats /abs/path/tests/foo.bats`), with no dependence on a prior `cd`. Give a subagent that will run tests or git the absolute worktree path and say its cwd will not persist; this applies even where a repo says to invoke scripts by a repo-relative path. Confirm a run landed where intended (echo `pwd` and the branch, or compare a test count with a known-good run). Details: `subagents/SKILL.md`; under Claude Code, `bash-tool.md` § Subagents Reset the Working Directory
- Unset `GIT_DIR`, `GIT_WORK_TREE`, and `GIT_INDEX_FILE` before running git against a target repo from inside a hook — `GIT_DIR` beats `-C`, so git reads the hook's repo and the wrong answer arrives as a success

## Subagent Publishing

- A dispatched subagent never files issues, posts to a PR, edits a PR description, posts to Slack, or writes to GitHub any other way. It reports the deferral and any proposed PR text to the parent; the parent owns those writes (enforced by `claude-bash-guard` and `oneshot-publish-guard`)

## Scope Discipline

- Never bundle unrelated fixes into commits on a feature branch — if you spot an issue outside its scope, create a separate branch for it
