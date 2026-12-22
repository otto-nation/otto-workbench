---
title: AI Automation
description: Claude Code integration for coding guidelines, intelligent skills, and AI-powered git automation.
---
<!-- Generated from docs/ai-automation.src.md by bin/local/compose-docs — do not edit. -->

<!-- doc-budget: 935 -->

# AI Automation

Claude Code integration for coding guidelines, intelligent skills, and AI-powered git automation.

This page is the operator's view: what to install, what to run, and what the commands do.
Behaviour that belongs to one module — how findings are numbered, what the publishing gate covers, how a run's bookkeeping is keyed, what a supersession preflight reads — is documented on that module in [AI Libraries](ai-libraries.md), so there is one copy of it and it sits next to the code it describes.

## Setup

First-time setup:

```bash
ai/setup.sh
```

Prompts for confirmation at each step. Safe to re-run. This installs Claude Code configuration, rules, and agents, plus skills — shared between Claude Code (`~/.claude/skills/`) and Pi (`~/.agents/skills/`) from the one `ai/skills/` tree.

rtk and worktrunk install through Homebrew where it is available. On a machine
without it, such as an unprivileged Linux user with no writable brew prefix,
they install through mise (`mise use -g rtk`, `mise use -g worktrunk`). When
neither is present, `install_package` first installs mise itself with its
own installer (`https://mise.run`), so a fresh Linux account needs nothing
beforehand. worktrunk is installed by the git component as well, since that
component configures it and `wt-init` runs it.

`ai/setup.sh` also scaffolds `~/.config/workbench/github.env`, the GitHub PATs `pr create` and `pr describe --post` publish with (`GH_TOKEN`, optional `GH_TOKEN__<ORG>`). See `security-secrets.md` for the two-file secret model. Legacy `~/.config/task/taskfile.env` is still read.

## What Gets Installed

**Claude Code:**
- `~/.claude/settings.json` — permissions and deny rules (merged, not overwritten)
- `~/.claude/CLAUDE.md` — coding guidelines
- `~/.claude/rules/` — language and tool-specific rules (symlinked)

**Skills:** analyze-project, anatomy, architecture, ceiling-debt, ci-failures, diverge, dream, finishing-a-development-branch, git-workflow, host-load, issue-tracker, machine, pr-batch, pr-threads, promote, prototype, reference, retro, self-review, self-review-fix, session-postmortem, standup, subagents, test-verification, update-branch, using-git-worktrees, wiki, wiki-capture, writing-skills — see [Skill Reference](#skill-reference) for invocation, output, and lifecycle details.

**Agents:**

| Agent | Description |
|-------|-------------|
| changelog | Generate categorized release notes and changelogs from git history. Used by task automation. |
| debugger | Systematic code-level bug diagnosis. Read-only — traces through source code to find root causes. Never modifies anything. Dispatch when a bug needs a diagnosis before anyone changes code. Not for a session that will implement the fix: that is superpowers:systematic-debugging, whose last phase implements, and loading both is duplicated process rather than escalation. |
| explain | Fast text-in/text-out explainer. Answers questions from provided input without exploring files or suggesting edits. |
| incident | Structured production incident investigation. Read-only triage — gathers symptoms, checks recent changes, forms ranked hypotheses. Never modifies anything. |
| migrate | Analyze codebases for migration tasks and produce phased upgrade plans. Read-only — plans changes but does not apply them. |
| reviewer | Structured code review for PRs and diffs. Read-only — produces categorized findings (must-fix, should-fix, nit). Never modifies anything. |
| reviewer-lite | Lightweight code reviewer for group and angles phases. Receives pre-collected data — no context gathering needed. Produces categorized findings (must-fix, should-fix, nit). Never modifies anything. |

**MCP Servers:** otto-workbench

## Skill Reference

### `/analyze-project`

Analyze a project's codebase and populate scaffolded AGENTS.md and .claude/rules/ files with project-specific conventions. TRIGGER when: user runs otto-workbench ai init, re-scaffolds with --force, or has empty AGENTS.md or .claude/rules/ sections.

```
/analyze-project
```

**Output:** `AGENTS.md, .claude/rules/`
**Trigger:** Run after otto-workbench ai init scaffolds a project, after --force re-scaffolds, or when AGENTS.md or .claude/rules/ files have empty sections.

### `/anatomy`

Generate or refresh a project file index (.agents/anatomy.md) with per-file descriptions and token estimates. Helps Claude decide what to read before exploring. TRIGGER when: user wants an overview of codebase structure, before exploring an unfamiliar project, or after significant file changes. SKIP: user asks about a specific known file — read it directly.

```
/anatomy
```

**Output:** `.agents/anatomy.md`
**Auto-trigger:** on HEAD change (via Stop hook)
**Trigger:** Run to refresh the project file index before exploring an unfamiliar codebase, or after significant file changes.
**Skip:** Do not use when the user asks about a specific file they already know — just read it directly.

### `/architecture`

On-demand architecture.md refresh. Reads recent sessions and memory to identify architectural facts that are missing or stale, then proposes specific additions to architecture.md (committed .agents/architecture.md or private <container>/architecture.md). TRIGGER when: user discovers wrong-software assumptions, adds a new service or role, or architecture.md is stale (last-reviewed >14 days). SKIP: memory consolidation (use dream); machine-level facts (use machine).

```
/architecture
```

**Output:** `.agents/architecture.md (committed) or <container>/architecture.md (private)`
**Trigger:** Run after discovering wrong-software assumptions, adding a new service or role to a project, when architecture.md last-reviewed date is more than 14 days old, or after discovering container tool constraints.
**Skip:** Do not use for memory consolidation (use dream instead) or machine-level facts (use machine instead).

### `/ceiling-debt`

Scan for ceiling: markers and present the debt ledger. TRIGGER when: user asks about ceilings, deferred simplifications, or technical debt markers. SKIP: general tech debt discussion without ceiling markers.

```
/ceiling-debt
```

**Output:** `ceiling debt ledger to stdout (manual); .agents/ceiling-debt.md (auto)`
**Auto-trigger:** on-stop (via Stop hook)
**Trigger:** ceiling debt, show ceilings, what did we defer, list simplifications, ceiling markers
**Skip:** General tech debt discussion, architecture review, non-code requests

### `/ci-failures [<pr_number_or_run_id_or_branch>]`

Diagnose and fix GitHub Actions CI failures with run-aware progression tracking: fetch, classify, diagnose, fix, push, and monitor across workflow runs. TRIGGER when: user asks about CI failures, broken builds, failing checks, or wants to fix CI on their PR branch; CI checks fail after a push; user asks why CI is red. SKIP: reviewing code (use reviewer or pr review instead); addressing PR review comments (use pr-threads instead).

```
/ci-failures [<pr_number_or_run_id_or_branch>]
```
**Output schema:** `pr ci --tool-schema`
**Trigger:** Use when user asks about CI failures, broken builds, failing checks, or wants to fix CI on their PR branch; CI checks fail after a push; user asks why CI is red.
**Skip:** Do not use for code review (use reviewer or pr review instead); do not use for addressing PR review comments (use pr-threads instead).

### `/diverge`

Generate options from isolated parallel branches, then critique them in a separate pass — for a decision where the first answer is likely an anchor. Runs only when named. TRIGGER when: user types /diverge or asks to run diverge on a problem. SKIP: any request that does not name it; one-canonical-answer questions; bugs with a known root cause; choosing between options the user already listed.

```
/diverge
```
**Trigger:** Use when the user explicitly invokes /diverge or asks to run diverge on an open-ended design, naming or strategy question.
**Skip:** Do not use unless the user names it; do not use for questions with one canonical answer, bugs with a known root cause, or a choice between options already on the table.

### `/dream`

Memory consolidation for Claude Code. Scans session transcripts for corrections, decisions, preferences, and patterns, then merges findings into persistent memory files. TRIGGER when: user asks to consolidate memory, clean up notes, or after sessions with corrections and decisions. SKIP: project architecture facts (use architecture); machine profile updates (use machine).

```
/dream
```

**Output:** `memory/ topic files`
**Auto-trigger:** 24h (via Stop hook, or the maintenance timer)
**Trigger:** Run to consolidate scattered memory notes, after multiple sessions with corrections or decisions, or when MEMORY.md is cluttered. Auto-triggers once 24h and 5 sessions have both passed since the last run.
**Skip:** Do not use for project architecture facts (use architecture instead) or machine profile updates (use machine instead).

### `/finishing-a-development-branch`

Complete a development branch — verify tests, self-review, then open a draft PR. TRIGGER when: implementation is complete and the work needs to reach main, even if the user did not ask for a PR. SKIP: work still in progress; a branch whose PR is already open; the user named a different next step.

```
/finishing-a-development-branch
```
**Trigger:** Use when implementation is complete and the work needs to reach main — including when the user did not ask to finish or open a PR — or when the user asks to finish, wrap up, or ship a branch.
**Skip:** Do not use while work is still in progress, or on a branch whose PR is already open — prefer a follow-up PR — or when the user named a different next step.

### `/git-workflow`

Git and PR procedures: creating and describing a PR with pr create, the PR template, rebasing with pr update, answering review comments, pushing to a branch that has an open PR, keeping a branch fresh, finishing a branch, diagnosing a failed git command, and analysing what a branch holds. TRIGGER when: about to open, describe, update or push to a PR, rebase or resolve conflicts, reply to review comments, start work on an existing branch, or debug a failed push or fetch. SKIP: the always-on prohibitions (never commit on main, never amend, never raw force-push), which are already in context.

```
/git-workflow
```
**Trigger:** Use before opening, describing or pushing to a PR, rebasing, answering review comments, starting work on an existing branch, or debugging a failed git command.
**Skip:** Do not use for the always-on prohibitions, which are already in context, or for work that touches no branch or PR.

### `/host-load`

Diagnose why a herdr Hosts card or Linux user is loaded/strained — read-only, using host-health --json and the Hosts mod thresholds. TRIGGER when: a herdr host, machine, space, or user looks loaded, strained, or under heavy load (agent/agent-maximum, Hosts panel, swap/load on a workbench box). SKIP: production service outage (incident); code bug (debugger); killing or reaping processes.

```
/host-load
```
**Trigger:** Use when a herdr host, machine, space, or Linux user looks loaded, strained, or under heavy load, including Hosts-panel status and names like agent/agent-maximum.
**Skip:** Do not use for a production service outage (use incident) or a code bug (use debugger). Do not kill, reap, or restart anything.

### `/issue-tracker`

Issue tracker conventions: resolving which tracker a repo uses (github, linear, jira), filing, assigning, labelling and linking issues, attaching analysis as a tracker document, and per-provider CLI patterns. TRIGGER when: creating, editing, searching or closing an issue, filing a follow-up or deferred item, attaching an analysis or plan to an issue, or asked which tracker a repo uses. SKIP: opening a PR (see git-workflow); reading an issue a user pasted.

```
/issue-tracker
```
**Trigger:** Use when creating, editing, searching or closing an issue, filing a follow-up or deferred item, attaching an analysis or plan to an issue, or when asked which issue tracker a repo uses.
**Skip:** Do not use when opening a PR (use git-workflow) or when only reading an issue the user pasted.

### `/machine`

Refresh the machine profile (~/.claude/machine/machine.md) — hardware, OS, runtimes, Docker, Git identity, and project registry. TRIGGER when: user upgrades tools, installs new runtimes, or machine.md is stale (>7 days). SKIP: project-specific architecture (use architecture); memory consolidation (use dream).

```
/machine
```

**Output:** `~/.claude/machine/machine.md`
**Auto-trigger:** 24h (via Stop hook)
**Trigger:** Run after upgrading runtimes, installing new tools, or when machine.md last-updated is more than 7 days old. Auto-triggers every 24h.
**Skip:** Do not use for project-specific architecture (use architecture instead) or memory consolidation (use dream instead).

### `/pr-batch`

Sweep many open PRs with pr batch and turn the result into focused per-PR sessions. TRIGGER when: updating, rebasing, triaging or sweeping several open PRs, or running pr batch. SKIP: a single PR (use update-branch, pr-threads, ci-failures).

```
/pr-batch
```
**Trigger:** Use when updating, rebasing, triaging or sweeping several open PRs, or running pr batch.
**Skip:** Do not use for a single PR (use update-branch, pr-threads, or ci-failures instead).

### `/pr-threads [<pr_number_or_branch>]`

Analyze and address PR review comments with lifecycle tracking: fetch, classify, verify, fix, then publish clean rounds directly and draft contested ones for approval. TRIGGER when: user asks about PR comments, review comments, reviewer feedback, or addressing suggestions on a PR; user references a PR with review threads; user asks to analyze, fix, respond to, or resolve review comments. SKIP: initial code review requests (use reviewer or pr review instead); self-review before PR creation (use self-review-fix instead).

```
/pr-threads [<pr_number_or_branch>]
```
**Trigger:** Use when user asks about PR comments, review comments, reviewer feedback, or addressing suggestions on a PR; user references a PR with review threads; user asks to analyze, fix, respond to, or resolve review comments.
**Skip:** Do not use for initial code review requests (use reviewer or pr review instead); do not use for self-review before PR creation (use self-review-fix instead).

### `/promote`

Reviews accumulated Claude Code memories for promotion into durable workbench artifacts — lint rules, scripts, coding rules, hooks. Prioritizes mechanical enforcement over prose. TRIGGER when: user wants to review memories for promotion, or after dream has consolidated corrections. SKIP: direct rule/script edits — just edit them; memory consolidation (use dream).

```
/promote
```

**Output:** `$WORKBENCH_DATA_DIR/promote/PROMOTE.md`
**Auto-trigger:** 7 days (via Stop hook, or the maintenance timer)
**Trigger:** Run to evaluate accumulated memories for promotion into workbench artifacts, or after dream has consolidated several sessions of corrections and decisions. Auto-triggers once 7 days and 10 sessions have both passed since the last run.
**Skip:** Do not use when the user wants to directly edit a rule or script — just edit it. Do not use for memory consolidation (use dream instead).

### `/prototype`

Build a working prototype of a screen, flow, or service, grounded in what the product already is, and show it to the user. Covers the grounding rule (reuse the real UI, styling, data shapes and capabilities; mark anything new), what a prototype contains, where it lives (`prototype new`, in the repo workspace), and how to show it, including over the tailnet when the host has no browser. TRIGGER when: asked for a prototype, mockup, wireframe or design options; designing or redesigning a screen or flow; exploring several directions before anyone builds; a follow-up round on an earlier prototype. SKIP: a one-off fix or small tweak to an existing screen (change the code and show before and after); styling real app code; capturing PR screenshots.

```
/prototype
```
**Trigger:** Use when the user asks for a prototype, mockup, wireframe or design options, or when designing or redesigning a screen, flow or service surface before it is built.
**Skip:** Do not use for a fix or tweak to an existing screen (change the code and show before and after), for styling real app code, or for capturing PR screenshots.

### `/reference`

Show a reference card of all workbench skills, agents, and reuse modes. TRIGGER when: user asks what skills/commands/agents are available, wants a quick reference, or asks how to use the workbench. SKIP: detailed help on a specific skill (invoke that skill directly).

```
/reference
```

**Output:** `formatted reference card to stdout`
**Trigger:** what skills are available, show commands, help, reference card, what can you do
**Skip:** Detailed help on a specific skill — invoke that skill directly

### `/retro`

Analyze PR review comments to identify gaps in coding rules. Fetches comments from all registered repos, classifies them against existing rules, and proposes specific rule additions or refinements. TRIGGER when: user wants to analyze review patterns for rule gaps, after a batch of PR reviews. SKIP: addressing comments on a specific PR (use pr-threads); memory consolidation (use dream).

```
/retro
```

**Output:** `$WORKBENCH_DATA_DIR/retro/RETRO.md`
**Auto-trigger:** 72h (via Stop hook, or the maintenance timer)
**Trigger:** Run to analyze recent PR review comments for coding rule gaps, after a round of PR reviews has been completed, or when rule coverage feels incomplete. Auto-triggers once 72h and 5 sessions have both passed since the last run and the current RETRO.md is drained.
**Skip:** Do not use when the user wants to address comments on a specific PR (use pr-threads instead). Do not use for memory consolidation (use dream instead).

### `/self-review`

The self-review policy before opening a PR: run pr review --self --fix, read what the fix pass did against the diff, and check that a review covers the commit being shipped. TRIGGER when: about to create or mark ready a PR, reading a self-review or fix-pass summary, deciding whether a review is stale after HEAD moved, or on a third review round on one subsystem. SKIP: running the review itself (use self-review-fix); reviewing someone else's PR.

```
/self-review
```
**Trigger:** Use before creating a PR, when reading a self-review or fix-pass result, or when a review may be stale because HEAD moved.
**Skip:** Do not use to run the review (use self-review-fix) or to review someone else's PR.

### `/self-review-fix [branch_name]`

Run self-review and auto-fix findings. Wraps pr review --self --fix --push. Can also fix from an existing review without re-running. TRIGGER when: user asks to self-review a branch, run pre-merge review, or auto-fix findings before PR creation. SKIP: reviewing someone else's PR (use reviewer); addressing existing PR review comments (use pr-threads).

```
/self-review-fix [branch_name]
```
**Trigger:** Use when the user asks to self-review a branch, run a pre-merge review, or auto-fix review findings before creating a PR.
**Skip:** Do not use for reviewing someone else's PR (use reviewer instead). Do not use for addressing existing PR review comments (use pr-threads instead).

### `/session-postmortem`

Write a friction-only local session postmortem grounded in the JSONL transcript. TRIGGER when: the user asks for a local or session postmortem, living or final postmortem for this or a past session, or runs /session-postmortem. SKIP: Grafana IRM or production-incident writeups (repo postmortem skill; incident for triage); knowledge-base log lines (wiki-capture).

```
/session-postmortem
```

**Output:** `~/.local/state/workbench/sessions/<id>/POSTMORTEM.md`
**Trigger:** Use when the user asks for a local or session postmortem, living or final notes for this session or a past session by id or transcript path, or runs /session-postmortem.
**Skip:** Do not use for Grafana IRM or production-incident writeups — that is the repo postmortem skill, or incident for triage. Do not use for knowledge-base log lines — that is wiki-capture.

### `/standup`

Inventory the current user's PRs in this GitHub org and format a standup update (landed, ready for review, ready for re-review, comments needing to be addressed, conflicts, CI failures, conflicts and CI failures, approved, approved with comments, drafts). TRIGGER when: user asks for a standup, standup update, or what landed vs what they are working on. SKIP: reviewing a single PR (use reviewer or pr-threads); sweeping many PRs with pr batch; filing or pushing.

```
/standup
```
**Trigger:** Use when the user asks for a standup, standup update, or a landed vs working-on breakdown of their PRs.
**Skip:** Do not use for reviewing one PR, addressing review comments, or running pr batch.

### `/subagents`

Delegating work to subagents or other AI agents: how to brief them, what stalls them, running several at once, and what to verify afterwards. TRIGGER when: about to dispatch a subagent or another agent, run several agents in one worktree, delegate a rebase, implementation or review, or read back what a subagent returned. SKIP: doing the work directly in this session.

```
/subagents
```
**Trigger:** Use before dispatching a subagent or another AI agent, running agents concurrently, delegating a rebase or implementation, or reviewing what a subagent reported.
**Skip:** Do not use when doing the work directly in this session with no agent dispatched.

### `/test-verification`

Proving a test holds its subject: the revert check, fixtures that mask a condition, restoring a reverted file safely, pinning conditional paths, check-new-tests and the passes-at-base marker, and hand-run drills. TRIGGER when: writing, reviewing or verifying a test, running a revert check, or adding a regression test for a fix. SKIP: reading a suite result (stays in testing.md); running a suite with no new or changed test.

```
/test-verification
```
**Trigger:** Use when writing, reviewing or verifying a test, running a revert check, or adding a regression test for a fix or behaviour change.
**Skip:** Do not use for reading a suite result, which stays in testing.md, or for running a suite when no test was added or changed.

### `/update-branch [branch]`

Refresh a feature branch onto its base with pr update (rebase or merge-main). TRIGGER when: user asks to rebase a branch, update it onto its base, bring it up to date, catch up with main, merge main in, squash-and-rebase, resolve rebase or merge conflicts with main, says update <branch> and resolve conflicts, or says hand rebase / rebase by hand. SKIP: simple git pull --rebase with no conflicts; commit rewording; merge-queue or CI failures that are not git conflicts; sweeping several PRs (use pr-batch).

```
/update-branch [branch]
```
**Trigger:** Use when the user asks to rebase a branch, update it onto its base, bring it up to date, catch up with main, merge main in, squash-and-rebase, resolve conflicts with main, says update <branch> and resolve conflicts, or says hand rebase / rebase by hand.
**Skip:** Do not use for simple git pull --rebase with no conflicts, commit rewording, merge-queue or CI failures that are not git conflicts, or sweeping several PRs (use pr-batch).

### `/using-git-worktrees`

Ensure work happens in an isolated worktree before implementation begins. TRIGGER when: starting feature work that needs isolation, or before executing an implementation plan. SKIP: read-only exploration, which needs no worktree.

```
/using-git-worktrees
```
**Trigger:** Use when starting feature work that needs isolation, before executing an implementation plan, or when the user asks to set up a worktree.
**Skip:** Do not use for read-only work — searching, reading, and exploring are exempt from this machine's worktree rules.

### `/wiki [init|ingest|compile|status|lint|signals|promote|archive] [args]`

Build and maintain a compiled knowledge base — ingest sources, compile them into interlinked articles, query them, and keep them healthy. TRIGGER when: user wants a knowledge base, asks to ingest or compile a source, queries compiled knowledge, or asks about wiki health. SKIP: one-off questions answerable from the codebase; project docs that belong in docs/.

```
/wiki [init|ingest|compile|status|lint|signals|promote|archive] [args]
```

**Output:** `articles in the knowledge base directory; reports to stdout`
**Trigger:** wiki, knowledge base, ingest a source, compile articles, query the wiki, wiki health
**Skip:** Questions answerable directly from the codebase; documentation that belongs in the project's own docs/

### `/wiki-capture`

Reviews sessions on disk since the last capture for anything worth keeping and logs it to the knowledge base, without writing articles. TRIGGER when: a capture is due in a repo with a knowledge base. SKIP: writing or editing articles (use wiki compile); one-off answers already in the codebase.

```
/wiki-capture
```

**Output:** `SESSION_OBSERVATION entries appended to the knowledge base's _log.md`
**Auto-trigger:** 24h (via Stop hook, or the maintenance timer)
**Trigger:** Auto-triggers at session end in repos that have a knowledge base, once 24h and 3 sessions have both passed since the last capture. Reviews transcripts on disk for that repo, not the session that spawned the run.
**Skip:** Never writes or edits an article — /wiki compile processes what this logs, deliberately.

### `/writing-skills`

Write or change a skill in this workbench — SKILL.md frontmatter, the agent: contract, and the generators to re-run. TRIGGER when: creating a skill, editing a SKILL.md, changing lifecycle hooks, or asked how to write a skill. SKIP: invoking an existing skill; authoring a rule (see rules-authoring).

```
/writing-skills
```
**Trigger:** Use when creating a new skill, editing an existing SKILL.md, changing auto-triggered lifecycle behavior, or when the user asks how to write or author a skill.
**Skip:** Do not use for invoking a skill that already exists, or for authoring a coding rule (see rules-authoring.md).

## Session Lifecycle

Skills with a cadence and a `should-<skill>.sh` gate (shown in the table above) auto-trigger from two places — Claude Code's Stop hooks in `settings.json`, and the maintenance timer:

1. **Session exit** — Stop hooks run `should-<skill>.sh` cooldown checks
2. **If due** — `run-auto-task <skill>` detaches a headless `claude -p` session, which inherits the exiting session's working directory and logs to `~/.claude/logs/`
3. **Skill completion** — completion script records a timestamp so the cooldown resets

The headless session runs the full hook set and reaches its own Stop hook, so `run-auto-task` exports `WORKBENCH_AUTO_TASK` and every gate exits 1 when it sees it. That is what stops the cascade. It replaced `--bare`, which skipped hooks but also broke slash-command resolution, so the spawned session answered `Unknown command: /<skill>` and did nothing.

The Stop hook only fires under Claude Code, so the same gates are asked again by `maintenance/bin/run-due-auto-tasks` on the 12h maintenance timer — otherwise a machine working in another harness trips nothing. The gates are cooldowns over file mtimes rather than events, so the timer is a true second caller and not an approximation of one. It starts at most one task per cycle, longest cooldown first, as an otto-queue job keyed by task and UTC day — detached, as the Stop hook does, where no worker can be started — and skips silently where Claude Code is not installed.

Worktree cleanup is not a session hook: each maintenance cycle runs `maintain-repos` (MIDX, commit-graph, promisor-pack compaction) then `plans sync` (plan and spec status from GitHub), then `wt-cleanup` in every registered repo, then prunes the Go build cache and, when enabled or under disk pressure, mise tool versions and Docker images. `otto-workbench maintenance status` shows the last cycle; see [Execution Flow](execution-flow.md).

### Manual triggers

Every lifecycle skill can be run on demand by its invocation in the Skill Reference above.

## Herdr

Selecting `herdr` in `ai/setup.sh` installs [herdr](https://herdr.dev/) with its
own installer (`~/.local/bin/herdr`) and, on every sync, runs `herdr update` and
reinstalls its Pi and Claude Code integrations for whichever harness is
configured. The integrations let herdr resume a Pi or Claude session after its
server restarts; Pi also reports working/blocked/idle directly.

Herdr is an operator tool. Agents get no permission to run it, so it never
competes with `job_start`/`run_in_background` as a way to spawn work.

- Create worktrees with `wt`, not `herdr worktree` — herdr's default
  `~/.herdr/worktrees` sits outside the workbench layout.
- After setup, register a remote machine with
  `herdr machine add <ssh-host> --label <name>`; the reminder prints during
  setup and `otto-workbench ai sync` while none is registered, not during a
  regular `otto-workbench sync`.
- Sync sets the herdr TUI's theme to Gruvbox, following the terminal's light/dark
  appearance: in `~/.config/herdr/config.toml` it owns only `[theme]`'s `name`,
  `auto_switch`, `light_name` and `dark_name` (`gruvbox` / `gruvbox-light`,
  `auto_switch = true`). Every other line — keybindings, `onboarding`,
  `[theme.custom]` — is left as it was. Picking a theme in herdr's Settings turns
  `auto_switch` off; the next `otto-workbench sync` turns it back on. A symlinked or
  unparseable file is left alone with a warning, and a change herdr's
  `herdr config check` rejects is rolled back. The rest of the file is not managed
  yet (#1660).
- The herdr desktop app (`herdr-app`) gets the workbench's Gruvbox themes wherever it is
  installed, herdr selected or not: sync links `ai/herdr/app/themes/<name>.generated.json`
  into `~/.config/herdr-app/themes/` as `<name>.json` and sets only `theme` in
  `~/.config/herdr-app/settings.json` to `{"light": "otto-light", "dark": "otto-dark"}`,
  following the system appearance; its colors come from the pinned `@otto-nation/brand` release (`bin/local/dev-deps` fetches it). Every other setting is left alone. A theme file you
  edited in place is kept with a warning; delete it to get the link back. If the app
  rejects a change it says why in `~/.config/herdr-app/settings.error`.
- Sync also installs the PR board mod (`ai/herdr/app/mods/prs`) into `~/.config/herdr-app/mods/` (and `~/.config/herdr-app-untrusted/mods/` once that exists, so both windows carry the same mods and layouts)
  as a real copy with `_lib/` and `_ui/` inside, keeps edits, and a `workbench` layout (main + PRs, Queue, Hosts, Sessions and Plans toggles that open the board, otto-queue, a per-machine health view, pi sessions and the workspace's plans and specs as right-panel children, with a Full screen button on the board that gives the panel the whole work area; `herdr-app do layout.switch --name workbench`).
  Agents say where they work: in an interactive Pi or Claude Code session, `report-agent-worktree` claims the reached worktree in `workbench-session.lock` (so the board locks its PR and unattended fix passes back off) and, inside a herdr terminal, labels the terminal `otto.worktree=<worktree>` when a tool call targets a worktree other than the session's own checkout (`git -C`, `--repo-dir`, `cd`, `wt switch`, an edited file), clearing both when a session starts.
  `sessions` lists pi and Claude Code sessions per machine (a `pi` or `claude` tag on each row; Claude rows carry the session's title, no TL;DR or PRs, and Open resumes them with `claude --resume`; Rename is pi's only) — interactive sessions active in the last 9 days (every pi session file, and every Claude Code transcript whose `entrypoint` is `cli` or omitted), plus older named and live ones — grouped by repo (every worktree of one repo shares a group): title, TL;DR, PRs, live RSS and idle, and a close-candidate mark for live sessions idle over 16 h and over 200 MB, sorted first. Open brings the live terminal forward or starts `pi --session` in its cwd; Close ends a live session's process (the file stays); Rename names a closed one; Copy ID puts the session id on the clipboard; Show older widens the window and Show automated adds headless Claude transcripts (`entrypoint: sdk-cli`); untitled sessions are titled by their first prompt; a pi started before the extension loaded is found by its cwd and start time. The data is `pi-sessions list --json` (Claude sessions from `$CLAUDE_CONFIG_DIR`, else `~/.claude`), and pi's briefs come from the `session-brief` Pi extension ([extensions README](../ai/pi/extensions/README.md#session-brief)).
  The board refreshes every 3 minutes (remote review listings every 15 s), and the refresh icon at the right of its header pulls everything now. While the machine being polled is busy (1-minute load per core at 1.5, or 3), that machine's timer refreshes (the board and its batch listings) run every 2nd (or 4th) time instead of every time; the refresh icon never waits. Linux only: where `/proc/loadavg` is unreadable every timer runs. The Queue panel lists otto-queue on this computer and every remote (polled every 15 s while shown, refresh icon to pull now). Each row is titled by the entry's label, else a readable queue key, else the command with its path cut to the script name, with `#id · class · key`, a failing exit and any retry below; clicking a row expands its full command, cwd, timings and the last 80 lines of its log, and a live row's Cancel asks for a confirm.
  The board has This/All spaces; Team shows others' PRs and Mine shows yours, never the same PR on both; Team, Mine and the Batch page share one filter bar: Show (Drafts per tab, hidden by default; Landed; Empty lanes; Hide bots on Team), Repo when there is a choice, Label, and Author on Team; each value is included or hidden; active filters are removable tags with Clear on the same row; lanes with no PRs are hidden unless Empty lanes is on; in All spaces a Repo group filters by repository; a click opens the PR (the herdr panel fills with it; fullscreen keeps the list beside it unless the PR is expanded, then the window is that PR; the web keeps the list) with the latest run as a card, a History toggle for the stack (a PR open on several machines lists every machine's runs, the others tagged with their machine; a PR with no run reads "No reviews yet", or "Reviewed on GitHub or another machine" when GitHub shows your review), a click into the review (`← Reviews` returns to the stack), and actions:
  review, re-run, force review (`pr review --force-superseded --full-review`, which reviews the whole PR whatever the prior review says; re-run stays incremental; offered when board `features` include `full-review`), recover, post, dismiss, cancel, and watch. Each but cancel and watch runs
  `pr review --pr N --repo-dir DIR` as a labelled `hc` terminal; watch shows the run output in the pane and can open it as a tab.
  Files is an outline toggle that lists the PR's changed files (from `gh api …/pulls/N/files`, page 1 first then the rest in parallel) and shows a file's diff inline (first 1,500 lines); files marked `linguist-generated` in `.gitattributes` sort last and are left out of the header's file and line counts; Session checks the PR out with `wt switch pr:N` and selects, or opens, a space on that worktree (this machine only). Review is `pr review` with optional `--focus` (Expand / `--expand-focus` when board `features` include `focus-expand` and `focus-out`; Expand runs `pr focus --json --out FILE` in a background `hc` terminal with no deadline and a spinner, reads FILE only after the terminal exits 0, and kills it when the Focus is edited or the PR closed); a click paints the next lane at once (`pendingLane`) until `pr board` confirms. On Team, Review Ready (an unposted run) outranks Needs My Review.
  Mine's Batch button (with "running" beside it while runs are active) opens a Batch page: running runs with Log/Cancel/Kill, a Start form (your shown PRs by repo, under the shared filters, plus steps and AI and push options; it starts one `pr batch run` per repo), and recent runs to look back, where an expanded run offers Open trail when that run has a trail id; Cancel and Kill remain (`pr batch cancel`); a PR's detail header offers Open session only on Mine for its target (`pr target session`); cards show their batch state and a PR's detail has a Batch tab; run, step and item states are `_lib/batch.js` `runStatus`/`stepStatus` and `pr_status.js` `itemStatus`. Cards show state tags (Merged, In merge queue, Draft) top right and every problem as status text in any lane (× Conflicts, × CI failing, … CI running, · CI unknown, · CI loading, ! owed feedback, ! Changes requested), then a running review and the batch state; positive state (CI passing, Approved) shows only in a PR's detail, and every view reads `_lib/pr_status.js` `presentationOf` on `pr board`'s per-row `presentation`; a draft keeps its real CI. Status is fetched in concurrent batches. The web reads the same `pr board` document through the same `_lib` store and model, so it shows owed feedback and lanes as the app does, and publishes each repo as it loads. Owed (Has Comments) is read only while a view shows Mine and is on screen; until it lands the lane reads "Loading comments…", and a failed read shows its reason. The lanes and each lane's Batch shortcut are described in `ai/herdr/app/mods/AGENTS.md`. While repos load, after a second the header reads "… Loading N of M repos" over a thin progress line, a strip beside the filters marks each repo queued (·), loading (…), stale (!) or failed (×); the header's stale · age, failed or N failed is `_lib/load_state.js` `errorsStatus`, shared with the web, and lanes show static dashed placeholders until the first repo lands.
- **PR board on the web** (`ai/herdr/web/`): the same board in a browser or on a phone, for the repos the
  agent's herdr-core terminals sit in. A Bun server (`bun ai/herdr/web/server/main.js`) reuses
  `ai/herdr/app/mods/_lib/` for every fetch and decision, binds `127.0.0.1`, and requires its access
  token (`PR_BOARD_TOKEN`) on every request but `GET /healthz`, `GET /login`, `GET /login.css` and
  `POST /login`; sign in once at `/login` and the browser keeps a host-only session cookie. The filter bar is always drawn above the list, and the refresh icon spins from the click until that manual pull is done (a background pull shows only the load line). Review and post actions (one action bar at every width; on a phone its buttons sit two to a row) go through `POST /api/action` (same gate; a GitHub post asks to confirm). `ai/herdr/web/bin/pr-board-release --out DIR --ref REF` assembles a
  self-contained, offline-startable release tree (no dependencies; brand fonts vendored by `bin/local/sync-web-board-fonts`). Environment, routes, health, auth
  behaviour, tools and memory: [PR board deploy contract](#pr-board-deploy-contract).
- `herdr-app` with no arguments opens the main window through `open -n` and returns, so the
  window is not tied to the terminal and its log stays out of it; a window that already
  answers `herdr-app status` is left alone. With arguments it runs Herdr's own CLI
  unchanged. Sync replaces the `~/.local/bin/herdr-app` link Herdr's installer makes
  (straight to the app binary) with this launcher; `HERDR_APP_BUNDLE` overrides
  `~/Applications/Herdr.app`.
- An isolated untrusted window holds agent machines: launch with `herdr-app-untrusted`
  (`HC_SESSION=untrusted`, `~/.config/herdr-app-untrusted`). It refuses a local
  terminal or `afar` grant. Sync copies appearance keys and `clipboard_write` from the main window, links keys/themes, seeds `shared.json` once. Edit
  appearance in the main window; machines are owned by homelab (`docs/herdr-agents.md`).

### PR board deploy contract

**8.1 Build**

From a checkout (or `git archive` export) of the pinned workbench ref, no network:

```bash
ai/herdr/web/bin/pr-board-release --out DIR --ref REF
```

- `DIR` must not exist or be an empty directory (else exit 2). `REF` must match `^[A-Za-z0-9._/-]+$`
  (exit 2). Copy failure exit 1. Needs bash ≥ 4.3, coreutils `cp`/`find`/`sort`, and `sha256sum` or
  `shasum`. Does not need Bun, node, git, or network. Idempotent in the sense that it refuses rather than
  merges.
- Output (exact):

```
DIR/
  VERSION                                   one line: REF
  MANIFEST.sha256                           "<sha256>  <path>" for every other file, LC_ALL=C sorted
  ai/herdr/app/mods/_lib/*.js               verbatim
  ai/herdr/app/themes/otto-light.generated.json
  ai/herdr/app/themes/otto-dark.generated.json
  ai/herdr/web/package.json
  ai/herdr/web/.bun-version
  ai/herdr/web/server/*.js
  ai/herdr/web/lib/*.js
  ai/herdr/web/public/**                    html, css, js
```

- No `node_modules`, no `.git`, nothing generated at build: CSS is computed from the theme JSON at start.
  The tree can be root-owned and read-only; the server never writes under it.
- Verify: `cd DIR && sha256sum -c MANIFEST.sha256` (or `shasum -a 256 -c`).

**8.2 Entrypoint**

```bash
bun DIR/ai/herdr/web/server/main.js
```

Bun ≥ 1.2; tested with the version in `DIR/ai/herdr/web/.bun-version` (`1.4.2`, the homelab's
`ovis_bun_version`). Working directory irrelevant. Logs to stdout/stderr (journal): one start line
`pr-board <version> listening on http://<host>:<port>`, tool-check warnings, refresh failures. Exits 2 on a
bad configuration (message on stderr), 0 on SIGTERM/SIGINT. No network at start: the first tool call
happens on the first pull, which runs only once a page connects.

**8.3 Environment**

| Var | Required | Default | Meaning |
|---|---|---|---|
| `PR_BOARD_TOKEN` | yes | — | ≥ 32 chars (use `openssl rand -hex 32`); start refused otherwise |
| `PR_BOARD_PORT` | yes | — | integer 0–65535 (0 = any free port, for tests) |
| `PR_BOARD_HOST` | no | `127.0.0.1` | must be `127.0.0.1`, `::1` or `localhost`; anything else refused |
| `PR_BOARD_HC` | no | `hc` (PATH) | path of the herdr-core CLI; on the homelab `/home/<agent>/.local/bin/herdr-core` |
| `PR_BOARD_STATE_DIR` | no | `$XDG_STATE_HOME/pr-board`, else `$HOME/.local/state/pr-board` | created 0700; will hold `actions.jsonl` (later phase; nothing writes it yet) |
| `PR_BOARD_NAME` | no | `this server` | header label and "where" in errors, e.g. `homelab · maximum` |
| `PR_BOARD_ORIGIN` | no (recommended) | — | exact external origin, e.g. `https://prs-maximum.lab.home`; else Origin host must equal `Host` |
| `PR_BOARD_OVIS_URL` | no | — | the agent's Ovis base URL, e.g. `https://ovis-maximum.lab.home/`; will enable "Open in Ovis" (later phase; not read yet) |
| `PR_BOARD_FULL_REFRESH_S` | no | `180` | full pull interval while a page is connected; integer 30–86400, else refused at start |
| `PR_BOARD_LISTING_REFRESH_S` | no | `15` | listing-only pull interval while a page is connected; integer 5–3600, else refused at start; stretched 2× or 4× while the server's host is busy (load per core ≥ 1.5 or ≥ 3) |
| `PR_BOARD_MAX_PROCS` | no | `4` | concurrent child processes; integer 1–32, else refused at start |
| `HOME` | yes (systemd sets it) | — | the agent's home: `gh` auth, `pr`'s state root, the herdr-core socket. Start needs it only when neither `PR_BOARD_STATE_DIR` nor `XDG_STATE_HOME` is set |
| `PATH` | yes | — | must resolve `pr` (workbench, not coreutils), `gh`, `git`, `wt`, and `hc` unless `PR_BOARD_HC` is set; put `$HOME/.local/bin` before `/usr/bin`. Not checked at start: a missing tool shows as a board error on the first pull |
| `HC_SESSION`, `XDG_*` | no | inherited | passed to `hc` unchanged if the agent's core uses them |

Empty string is treated as unset for every optional variable.

**8.4 Tools it shells out to**

All resolved through `PATH` (except `hc` → `PR_BOARD_HC`), run as the agent:

| Tool | Calls (phase) |
|---|---|
| `hc` / `herdr-core` | `ls --json` (repo discovery, 1), `ls --json --label otto.app=pr` + `get <t> --json` (busy, 1), `run --bg --json …` (2, 3, 4), `get <t> --json` (run follow-up, 2), `read <t> --lines 80` (2, 4), `kill <t>` (2), `exec --json --on …` (remote targets only) |
| `gh` | `api …/files`, patch pages (1); `pr board` runs its own `gh` calls as its children; via `wt` (3) |
| `git` | `check-attr -z linguist-generated` (1) |
| `pr` | `pr board --schema-version 1 --checkout DIR --phase listing\|status\|owed [--offline] [--if-changed STAMP]` (app and web: one per target per pull, serialized per machine; `owed` only while a page shows Mine, at most once a minute per repo) (1); `pr review` inside launched terminals (2; post actions need `review-publish` in that machine's board `features`); `pr batch status --list --schema-version 2`, `pr batch status RUN --full --offline --schema-version 2` (`--stages` too for an active run; an older `pr` that rejects it is read again without), `pr batch cancel --kill RUN` (4); `pr batch run --checkout DIR --prs KEYS --steps STEPS --with-ai STEPS --auto-publish ff --select SEL` inside launched terminals (4) |
| `tail` | `tail -n 200 <step log path>` (4; path from `pr batch status`) |
| `wt` | `switch pr:<n> --no-cd --format json` (3) |
| `sh` | `sh -c 'command -v pr; command -v gh; command -v wt; true'` (1) |
| `pi` | started by herdr-core in the Open-for-Review terminal (3) — resolved by the **core's** PATH |

The agent's `pr` must be at or after `d42eb4152` (`pr board --offline`); an older `pr` shows as `outdated` on every repo, never a partial board. Each `pr board` can run up to 4 `gh` children that `PR_BOARD_MAX_PROCS` does not bound.

**Requirement on herdr-core's environment (homelab side).** Terminals started by `hc run` get the core's
environment, not the board's, and local runs are not PATH-wrapped by `hcRunArgv`/`hcBatchArgv` (only remote
ones are). So the agent's `herdr-core.service` environment must resolve `pr`, `gh`, `git`, `wt`, `pi` to the
workbench ones, and carry whatever the AI agents `pr review` and `pr batch run --with-ai`
spawn need (the same credentials reviews already use). Check as the agent:
`herdr-core exec -- sh -c 'command -v pr gh git wt pi'` must print `~/.local/bin/pr` (not `/usr/bin/pr`).

**8.5 Health and auth behaviour to probe**

- `curl -fsS http://127.0.0.1:$PR_BOARD_PORT/healthz` → `200 {"ok":true,"version":"<ref>"}` without a token;
  touches no tool, so it proves the server is up, not that herdr-core or GitHub are.
- `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$PR_BOARD_PORT/` → `401`, and the same for
  `/api/board`. A deploy must fail if either is not `401`. (`/login.css` is public by design; do not probe
  it for `401`.)
- `curl -s -H "Authorization: Bearer $PR_BOARD_TOKEN" http://127.0.0.1:$PR_BOARD_PORT/api/board` → `200`.
- SSE: `/api/events?view=team|mine` (the page's tab; anything else is 400) sends a `: ping` comment every 15 s; Bun's idle timeout is set to 60 s. Caddy flushes
  `text/event-stream` immediately; no `flush_interval` change needed.

**8.6 Memory**

Expected: server RSS 50–100 MB steady with a loaded board (Bun runtime + snapshot of a few hundred PRs ≈ 1–2 MB + files cache
for ≤ 10 PRs). Measured empty, Bun 1.4.4: ≈ 39 MB idle, ≈ 41 MB with a page and SSE client. Children run inside the unit's cgroup: `pr board` (Python, ≈ 60–100 MB per running phase, with up to 4 `gh` children of its own that `PR_BOARD_MAX_PROCS` does not bound; the `owed` phase runs only while a page shows Mine, so a Team-only or idle board never pays for it), `pr batch status` (Python, phase 4, every 15 s per machine while a page is connected), `gh`
(≈ 20–30 MB each), `git`, bounded by `PR_BOARD_MAX_PROCS=4`. Peak cgroup ≈ 250–300 MB during a full pull.
Recommendation: `MemoryMax=384M`, `OOMPolicy=stop`. Terminals launched with `hc run` (reviews, batch runs,
pi) live in herdr-core's cgroup, not the board's. Not re-measured after the shared store; Phase 1's figures stand until Task 11 measures.

**8.7 Behaviour the unit should know**

- Start order: `Wants=herdr-core.service` and `After=herdr-core.service` (§ 7.7).
- Restart: stateless (`actions.jsonl` arrives in a later phase); `Restart=on-failure` is safe. Sessions survive restarts
  (cookie derived from the token). A restart forgets which batch terminal belongs to which repo (the Log
  button), not the runs themselves: those are `pr batch`'s state.
- Polling (board and batch) stops when no page is connected; an idle instance makes no `gh` or `pr` calls; owed (`pr board --phase owed`) runs only while a connected page shows Mine.
- The session cookie gets `Secure` only when the request carries `X-Forwarded-Proto: https`, which Caddy's `reverse_proxy` sends by default.

## Configuration

### GitHub owners

Every GitHub write is checked against `github.owners` and refused elsewhere; unset refuses all. Record yours with `otto-workbench config set github.owners.work '[your-org]'`. Published text may not name an owner in a different group — see `general.md` § Cross-Group References. A login listed in a group is an owner like any organisation, so `@login` is a reference — including the `@reviewer` attributions `pr comments` writes. The policy and where it is enforced: [`gh/owners.py`](ai-libraries.md#ghownerspy).

The user's overrides for publishing anyway are `WORKBENCH_ALLOW_UPSTREAM=1` (target) and `WORKBENCH_ALLOW_CROSS_REF=1` (text). Both are honoured only on user-run Python paths (`gh.client`, Linear, the git hooks); the agent guards never read them, and an agent command that names either is refused.

The global `commit-msg` hook is advisory (`git commit --no-verify` / `-n` skips it). The global `pre-push` hook is the gate: it scans commits new to the destination remote against that destination's owner (`git push --no-verify` skips it). Non-GitHub destinations and unconfigured owners allow. A repo-local `core.hooksPath` (husky and similar) bypasses both hooks, but every push the workbench makes (`pr create`, `pr push`, `pr update`, fix passes) runs the pre-push check itself, `--no-verify` or not. Both fail open when the check cannot run. See [`git/hooks/commit-msg`](../git/hooks/commit-msg) and [`git/hooks/pre-push`](../git/hooks/pre-push). Annotated tag messages are not scanned.

### Which model each phase runs on

`otto-workbench config phases [--json] [DIR]` reports each phase's model and thinking level, and which setting answered. `DIR` names another repo. Example: `otto-workbench config phases --json`. Exit 0 when the config loads (unset tiers are data), 1 when a file cannot be read, 2 on usage. JSON schema and source layers: [`agent/phase_report.py`](ai-libraries.md#agentphase_reportpy). Precedence: [`agent/phases.py`](ai-libraries.md#agentphasespy). Review, plan and escalation phases never run on the light tier or a Haiku model; the same page says what stops the run. To try a model for one run without saving it, pass `pr --phase-model PHASE=MODEL …` (repeatable; the same layer as `WORKBENCH_AI_<PHASE>_MODEL`, so `--model` outranks it). To save one, `otto-workbench config model scout google-vertex/gemini-3.1-pro-preview:medium [--project|--container]` (a phase or a tier; `--unset` clears it; the review floor applies; `--container` suits trying models out). A tier's ordered backups, tried when its model fails with a provider-side error ([`agent/failover.py`](ai-libraries.md#agentfailoverpy) says which failures, and what each attempt records), are `otto-workbench config set models.backups.<tier> '[provider/id, …]'`; how a chain resolves is [`agent/models.py`](ai-libraries.md#agentmodelspy).

### Usage ledger

Every AI call made through the workbench records what it cost. Query the ledger
with `otto-log stats`:

```bash
otto-log stats                      # last 7 days, grouped by script
otto-log stats --since 24h          # any h/d/m window
otto-log stats --by task            # or: script, model, day, phase
otto-log stats --by day --json      # one JSON object per row
```

What is recorded, and what each column means, is documented on
[`agent/usage.py`](ai-libraries.md#agentusagepy).

### Evaluating AI quality

The ledger says what a call cost; the eval harness says what it bought. `eval-models`
runs each case in [`eval/corpus/`](../eval/corpus/) through a throwaway git repo and
scores the result against that case's `manifest.json`.

```bash
eval-models --dry-run                          # validate the corpus, run nothing
eval-models --models claude-sonnet-5,grok-4.7 --runs 3   # compare models
eval-models --compare                          # diff against eval/results/ baselines
eval-models --save-baselines                   # record new baselines
```

A manifest's `task` field picks how its case is run and scored, and each task
pairs a runner with a scorer in `ai/lib/eval/scoring_<task>.py`. What a case of
each task holds is documented on [`eval/task.py`](ai-libraries.md#evaltaskpy);
how each is scored, on the task's own module —
[`review`](ai-libraries.md#evalscoring_reviewpy),
[`ci-fix`](ai-libraries.md#evalscoring_cifixpy),
[`skill`](ai-libraries.md#evalscoring_skillpy),
[`disprove`](ai-libraries.md#evalscoring_disprovepy), [`verify`](ai-libraries.md#evalscoring_verifypy), [`synthesis`](ai-libraries.md#evalscoring_synthesispy). The runner, the fixture repo, and the
statistics over repeated runs are shared and know nothing about any one task.

Landing a case costs a full eval run. `bin/local/validate-eval-baselines` fails
any corpus entry that no baseline in `eval/results/` covers, and
`bin/local/validate-all` discovers it by glob — so a new case is red on pre-push
and in CI from the moment it lands until a baseline records it. That baseline has
to come from a run over the whole corpus: `--save-baselines` rebuilds each
model's file wholesale from the entries of the run it is handed, so
`--entry <new-case> --save-baselines` writes a file holding that one entry and
drops every other. There is no filtered top-up. A name the on-disk baseline
does not yet carry, or a first run under a new backend, is a first floor —
`--save-baselines` records it; `validate-eval-floors` still fails an unfloored
entry on disk. Retire a case by deleting it from `eval/corpus/`, every
`{backend}-{model}.json`, and every stem in `floors.json` together: a floor
with no baseline is dropped, a baseline with no floor is unfloored, a corpus
case with no baseline fails `validate-eval-baselines`. Partial deletion fails
by design.

`--compare` diffs a run against same-backend `{backend}-{model}.json` files
and exits `2` on a regression; `--save-baselines` records the served model and
exits `3` when unresolved or a run never executed; `--seed-floors` rebuilds a
missing `floors.json` from this run's scores, not git history (`best` is the
current values — a decayed run collapses the high-water mark) and warns when
it reseeds. Which metrics gate, and why a dead run is not a score, are on
[`eval/scoring.py`](ai-libraries.md#evalscoringpy). The
[`Eval` workflow](../.github/workflows/eval.yml) runs this weekly and on demand
— not a pull-request check: each run spends real money on real model calls, and
without `ANTHROPIC_API_KEY` it validates the corpus and stops.

### Checking the rules still reach an agent

Every agent the pipeline runs gets its coding rules through an undocumented
`--bare`/`--add-dir` coupling, which can break with no error and no missing file.

```bash
rules-canary            # exit 0 rules arrive, 1 they do not, 2 could not measure
rules-canary --json     # both readings, the delta, and the floor
```

How it measures that, and why it is a difference of two runs, are on
[`eval/rules_canary.py`](ai-libraries.md#evalrules_canarypy). The
[`Eval` workflow](../.github/workflows/eval.yml) runs it ahead of the corpus and
reports it separately — a canary that cannot measure should not cancel the
week's eval.

### Where a review lives: review.json and the rendered review.md

A review is a typed record, `review.json`, written atomically beside
`meta.json` in the review directory. `review.md` is rendered from the two on
every change and carries a "rendered from review.json" banner — edit it and the
next write overwrites the edit; nothing reads it back.

- **What the review says** — summary (an assessment, not a recap), findings
  and their dispositions, questions for the author, what the reviewer
  verified sound, file triage, agent failures, static analysis — is the
  record's ([`review/record.py`](ai-libraries.md#reviewrecordpy)).
- **What the run was** — head SHA, mode, status, dates, generator, the models
  its agents ran on (read once from the usage ledger), the phases that ran or
  were skipped and why, and any coverage gaps — is `meta.json`'s; the header
  at the top of `review.md` is rendered from it. The posted comment does not
  repeat `Models:` or `Phases:` — those stay on the operator ledger.
- **A finding's disposition** — open, fixed, declined, skipped, unreached,
  falsified — replaces the checkbox and annotation ledgers.
  `review-orchestrate --track` files the findings a fix pass left skipped or
  unreached.
- **Agent output** is JSON. Each phase writes one artifact ([`review/artifacts.py`](ai-libraries.md#reviewartifactspy)) — `scout.json`, `holistic.json`, `group-N.json`, `single.json`/`synthesis.json`, `disprove.json` — shaped like the prompt example generated from the dataclass the reader checks. Ingest ([`review/ingest.py`](ai-libraries.md#reviewingestpy)) reads it once: invalid JSON (line and column), a schema violation or a malformed entry (JSON path) is rejected with one repair turn; a second rejection is an agent failure. A `declined` on a finding this run raised is likewise sent back for one repair turn (only a prior-round or open-thread finding can be declined), after which the finding stays open and the trail records it.
- **A review directory with no `review.json`** is stale. The next `pr review` regenerates it from scratch; a re-review of it runs full rather than incremental.
- **A schema-1 `review.json`/`prior.json`** is upgraded on load, keeping posted stable IDs, so re-review stays incremental with prior findings and declines. For that round a finding whose location the old parser never placed is a whole-PR finding. Any other unknown schema is stale. A run interrupted before the upgrade restarts from scratch on resume.
- `pr review --repair` re-syncs when `review.json` already loads. It rebuilds from `group-N.json` only when there is no readable `review.json`, skipping a group file that no longer loads; a directory holding only pre-upgrade `group-N.md` files cannot be rebuilt — re-run the review.
- `pr review --post` posts a draft; `--post --publish E` or `--publish E` alone
  (comment, approve, request_changes, or `verdict`) publishes. Semantics and refusals:
  `cli.review_post` in [ai-libraries](ai-libraries.md).
- `pr review --dismiss` records the latest run as dismissed, with no GitHub
  call. Refused for a run already posted.
- `pr review --list --schema-version 1` rows carry `post` and `history`, and
  the document carries `reviews_root` and `stamp`. `--if-changed STAMP` answers
  `{"unchanged": true}` with no `reviews` when nothing under the reviews root
  changed since the document that carried that stamp. `review.archive_keep`
  (default 3) is how many earlier runs `history` keeps.

A question or verified note anchored inside the diff posts as an inline thread
(`review/notes.py`); the rest stay in the body or `review.md`. Neither is a
finding, so neither counts toward the verdict or reaches a fix pass. A
malformed one is dropped with a warning.

### How self-review rounds converge

A `pr review --self --fix` round ends with a fix commit that moves HEAD. What
keeps the next round from starting over:

- **A qualifying fix commit counts as reviewed.** The header carries
  `covered_sha` when that commit landed on the reviewed commit, checks were
  green, every fix was verified (incl. a test for behaviour changes), it touches only the fixed findings' files
  and their tests, and no file of a finding the pass left unfixed. That SHA
  counts as reviewed; a later review still measures its delta from `head_sha`.
- **Re-reviews do only new work.** Same-HEAD dirty files (including ones the
  last round read that have since been reverted) are incremental; `--force`
  keeps the run full (on a PR run `--force` stays incremental; `--full-review` is the full one). New nits outside the delta are dropped; new nits inside
  it stay as `held_nits` until a full review. A prior decline on an unchanged
  file is restated without an agent. A sticky skip keeps a finding away from
  the fix agent while its anchor is unchanged — it does not settle it.
- **Verify names inherited failures.** A red check re-run at the pass's base
  that was already red becomes `Fix-Checks: preexisting` only when every
  failure is inherited; one new failure keeps it red. The fixes stay and
  publishing is still held.
- **A gate that could not record does not demote.** A failed or malformed
  checklist write leaves items as claimed, unverified (`could not record
  answers … not demoted`). Only a recorded broken verdict demotes.
- **Checks heartbeat.** `fix.verify_timeout` (default 900s) is shared by the
  checks and the base re-run; the re-run gets what remains and is skipped at
  `<= 0`. A timeout reports `timed out after N s`, not red.
  `fix.verify_progress_interval` (default 60s, `<= 0` disables) heartbeats both.
- **`pr fix` skips the review** when only declined, skipped or held findings
  remain.
- **An interrupted pass resumes.** The next run on the same HEAD stashes the
  leftovers and, with `--fix`, resumes the fix step; `--force` or a failed
  set-aside does not resume. A comments `--fix` records leftovers instead and
  resumes matching blobs; see [Closing out comments](#closing-out-comments).
- **A raced commit is recorded** as `head_moved_to`; the review covers the
  pinned head only.

Module detail: [`review/convergence.py`](ai-libraries.md#reviewconvergencepy),
[`fix/baseline.py`](ai-libraries.md#fixbaselinepy),
[`review/fix_logs.py`](ai-libraries.md#reviewfix_logspy).

### Steering a review: focus and the related issue

`pr review --focus TEXT` / `pr review --focus-file PATH` name areas the review
must cover (repeatable; each text is 4 KB, refused when larger, at most 5). Phase 1
(scout/holistic) derives 1–3 more; when neither runs, the writing agent does.
Single, group and synthesis see them — groups only the areas whose paths fall
in their files, plus pathless ones. Scout and holistic see the requested areas
so they complement them. Disprove does not. The writer records coverage per
area. An unassessed area renders *Not assessed this round.* A missing coverage
line gets one repair turn; a second miss is published that way with a warning.
A re-review without `--focus` keeps the prior requested areas and stays
incremental. A different `--focus` replaces them and runs full — that round
has no change set. `--issue` puts the issue's link and body in the prompt,
capped at 8 KB, and synthesis sees it. `pr review --expand-focus` expands `--focus` with `Phase.FOCUS` (`models.deep`); `pr focus --json` previews it (`--out FILE` writes the result atomically to FILE for a mod to read back).

Module detail: [`review/focus.py`](ai-libraries.md#reviewfocuspy), [`review/focus_expand.py`](ai-libraries.md#reviewfocus_expandpy).

### When a re-review is independent of its prior

A non-incremental run with a prior — same HEAD, a different `--focus`, an
unreachable prior SHA, `pr review --full-review` or `--self --force` — is an
independent full review. Prior findings are listed for continuity only, so IDs,
sids and declines carry over; that review's checks are not evidence. The prior
Summary and Agent Failures are never shown to a re-review.

Module detail: [`review/prompt.py`](ai-libraries.md#reviewpromptpy),
[`review/prompt_prior.py`](ai-libraries.md#reviewprompt_priorpy).

### How a review's verdict is decided

`ReviewVerdict` owns the three verdicts in both spellings: the word the line
states (`Request changes`) and the value `pr status` shows (`changes_requested`).
One member owns both, so the markdown cannot say one thing while the dashboard
reports another.

The verdict is derived, never written. One function reads the findings, how the
run ended and its mode:

- A self-review states none — it is advisory and has no PR to approve or block.
- An error run states none, and the line says why (`No part of this review ran`).
- Any open must-fix → Request changes; any open should-fix → Needs discussion;
  otherwise Approve.
- A partial run keeps Request changes / Needs discussion and adds "Review
  incomplete"; where it would approve it states no verdict, because an
  incomplete run cannot vouch that nothing blocks.
- A PR review whose File Triage misses a reviewed non-generated file, or
  leaves a requested focus area unassessed, states no verdict where it would
  approve (`**No verdict.** Approve withheld — incomplete coverage: …`) and
  names the gaps. A blocking verdict stands with "Coverage incomplete".
  Self-reviews are unaffected. The harness checks a triage entry exists, not
  that a file was read; a missing entry gets one repair turn. A file too large
  to pre-collect is read after the agent's first write and triaged with what
  was read. At an effort that skips large files, its entry says it was not
  reviewed, and that entry counts as triaged.

Open means not fixed: declined, skipped and unreached findings still count on
the operator ledger (`review.md`, `pr status`, herdr); declined are counted
apart. Nits and idioms never count. The posted comment uses the same line
shape but only counts findings still asked of the author — declined does not
block Approve there. Agents write none: prompts never see the line, and a
writer's `verdict` key is a schema violation.

An objection to the approach is a must-fix finding about the PR as a whole;
there is no Disapprove.

Posting uses the event the operator chose (`--publish`); `--publish verdict` maps the
posted body's verdict (declined findings do not block) to one. Readiness blocks on open must-fix counts, not
on the verdict.

Review, comments and CI fixes, and `already_addressed` verdicts, are checked by
one verify gate before they land or post: [`fix/gate.py`](ai-libraries.md#fixgatepy).
A verdict the gate could not write down stays unverified and is never demoted.

### What pr update replays

`pr update` skips a prefix already in the base (`git rebase --onto <base>
<fork-point>`) and may fold the rest into one commit first. `rebase.squash`
is `auto`/`always`/`never` (`otto-workbench config set rebase.squash never --project`).
A rewritten stack parent needs `--strategy rebase --fork-point <old parent tip>`.

Where the replay starts: [`rebase/fork_point.py`](ai-libraries.md#rebasefork_pointpy).
When a squash happens: [`rebase/squash.py`](ai-libraries.md#rebasesquashpy).

### Which files the rebase fix pass is allowed to touch

When a rebase's force-push is rejected by a pre-push check, `pr update` runs a
fix pass over the conflicted files, using the project's own check output as the
oracle. The candidate list is every file the rebase resolved a conflict in —
which on a long branch is dozens of files, listed once per conflict rather than
once per file, while the check that failed names two of them.

The pass runs only on the candidates the check output names, matching either the
path or the bare filename so a check that reports a basename still scopes. Each
fix is a whole-file prompt, so the unscoped version spent a call per resolved
file; worse, the backend runs with `acceptEdits` and `Bash(*)`, so handing it a
file the check had no complaint about is an invitation to rewrite a file the
branch never touched. When the output names no candidate at all — a check can
fail without printing a path — every resolved file is still a suspect and the
pass falls back to all of them, recording that it did so, because that is the
expensive path and it should not be invisible in the trail.

A fix that fails records its exit code as a trail error, not only as a console
line. A run where every fix fails is otherwise indistinguishable in the trail
from a run where the fix pass had nothing to do.

### Already addressed, or addressed in response

The `already_addressed` verdict means the code does what the reviewer asked. It
does not mean their comment was moot, and the two are not the same claim.
Triage reads the working tree; a dirty or unpushed tree demotes
`already_addressed` and `invalid` until the tree is pushed. What was wrong was
the reply: a flat `Already addressed` told a reviewer their point needed no
action while the paragraph below it cited a commit made after they made it
([#815](https://github.com/otto-nation/otto-workbench/issues/815)).

So the reply and the summary row ask when the code became true, relative to
when the thread was opened. An addressed row always names a commit — the tree
that satisfies the comment (HEAD, or `--commit`), never a line-history guess:

| The branch shows | Reply | Summary cell |
|---|---|---|
| a commit on the thread's line, dated after the review comment | `Applied:` … `Current behaviour is at <permalink>` | `Fixed in <sha>` when the tree is known, else `Fix applied (commit not recorded)`, counted with the fixes |
| a commit on that line, dated before the comment | `Addressed in <sha>:` … `Current behaviour is at <permalink>` | `Addressed in <sha>` |
| no commit on that line — the code predates the branch | `Addressed in <sha>:` | `Addressed in <sha>` |
| the thread's line no longer means what it did when it was read | `Addressed in <sha>:` | `Addressed in <sha>` |

The newest commit `git log -L` names for the thread's line only dates the
reading and is never cited. Both the line and the date are checked so a rebase
cannot invent a reading — `pr/attribution.py` carries the rules. A missing
timestamp reads as pre-existing: claiming credit needs evidence.

`pr comments --finish` reaches this reply from a second direction. A fixed
thread whose commit the resolver cannot cite — a hook rejected the pass's
commit, so nothing was recorded — is routed here for the linkless body
([#827](https://github.com/otto-nation/otto-workbench/issues/827)). The pass
demonstrably acted on that thread, which is what put it in `fixed`, so it keeps
the in-response reading and names no commit: the one the branch offers for that
line predates the comment and cannot be what carried a fix made after it.

### A rebase renames the held commit, it does not unpublish it

A fix pass that holds its push records the SHA it committed, and the run that
clears the hold often comes *after* a rebase — `pr update --fix` is what a
supersession warning tells the operator to run. The rewrite leaves that SHA
resolvable as an object and contained by no branch, the one shape "has this been
pushed?" answers wrong
([#952](https://github.com/otto-nation/otto-workbench/issues/952)). So `--finish`
follows the rename first, matching an orphan to its replay on patch id — every
pass commits under one static subject, so content is the only field that tells
two of them apart — and cites the branch's own history from there. Nothing
clears on a guess: a commit still on the branch is unpushed for the ordinary
reason, and an orphan with no replay, or with two, holds too and says how to
recover. Re-running `--fix` after a completed pass discards reviewed replies; an interrupted pass resumes on the same HEAD (`--no-resume` starts over). Checkpoint resume skips finished phases. Leftover-adoption (`interrupted-pass.json`, written whenever a comments pass is interrupted) applies unless the pass resumes from a fix-checkpoint at `AGENT_RUNNING` or later (`--no-resume`, HEAD moved, new feedback, or a checkpoint before `AGENT_RUNNING`).

**Plan, implement, verify, escalate (`pr comments --fix`, `pr ci --fix`, `pr update --fix`, `pr review --self --fix`).** When `fix.plan_stage` is on (default) and the plan model can run, comments `--fix` plans each fixable item (deep, read-only), implements from that plan (cheaper), verifies, then escalates anything still going to a person — one deep pass, no retry. High-complexity valids are fixable on this path (the plan may still return `needs_human`); `needs_discussion`, questions, conflicting, and contested stay mechanical hand-backs. Hand-backs carry the escalation's one-sentence reason. Plans are local artifacts and never posted. Off, or if the deep tier cannot run, today's `comments_fix` path. Models: `otto-workbench config phases`. `pr ci --fix` takes the same switch and stages without the escalation: `ci_plan` (deep, read-only) plans each fixable failure and `ci_implement` carries the plan out without being shown the log, which is treated as untrusted input; a plan that hands a failure back is reported as `needs_human`. The pre-push repair in `pr update` does the same with `prepush_plan` and `prepush_implement`, planning against the files the rebase resolved; it has no verify gate, so it does not escalate. The review fix pass stages with `fix_plan`, `fix_implement` and `fix_escalate`: nits and static-analysis violations take the single-agent `fix` path in the same pass and commit, `--model` does not reach the plan or escalate stage, their spend counts against `--max-cost` (neither starts once the review has spent it), a plan's `Test:` line decides whether the change owes a test, and a plan that returns nothing usable leaves the finding open rather than handing it to a person. Other adapters keep today's path until they set `plan_phase`.

### Closing out comments

`--finish --post` refuses before resolving threads when the fix commit is still
unpublished. The last stderr line is `nothing was published: push <sha> first —
pr push --expect <origin tip> — then re-run pr comments --finish --post` (exit
1, no JSON). A successful bare `--finish` also prints no JSON; `--fix --finish`
still does.

`--settle <id>` records a thread that is on the PR even when it is missing from
the fix snapshot (`recorded as … (not in the fix snapshot — taken from the
PR)`). An id found neither place is still refused.

Closeout warns `<id>: left open — <reason>` for FIXED/ALREADY_ADDRESSED threads
it did not resolve. Every reason except `not on the PR` keeps reply debt, so
`pr status` still shows closeout owed. Open unanswered threads with no snapshot
row are listed with `pr comments --fix` or `pr comments --settle`. A comments `--fix` stopped mid-agent records leftovers (`interrupted-pass.json`) and, on the next pass at the same HEAD, resumes matching blobs so they can be committed unless that pass resumes from a fix-checkpoint at `AGENT_RUNNING` or later. An empty round will not commit those leftovers.

### The summary comments are the record, not the state file

The `Review Comments Addressed` comments are what a reviewer reads to confirm
their feedback was accounted for, and they are the one place a cycle is tallied.
A round that still has the last word edits its own summary in place; a round a
reviewer has spoken over posts a new one and links back to the earlier ones. The
record is therefore the *set* of summary comments on the PR, and each rule below
is read against that set rather than against one body — a row is safe when some
comment on the PR still carries it, not only when the newest one does.

Three things follow, and the first two were bugs —
[#714](https://github.com/otto-nation/otto-workbench/issues/714) and
[#712](https://github.com/otto-nation/otto-workbench/issues/712):

**Every outcome is reported, including the ones nobody resolved.** A
`needs_human` thread is the case that took the most operator judgment, so
omitting it is the worst row to lose. It renders as open, with its reason, in
every summary a round posts — an open question a reader has to walk the comment
chain to find is one they will not find. If the operator settled it outside the
tool, `--finish` reconciles the snapshot against GitHub first and grades what
it finds: a reply of ours naming the verdict credits a fix, a bare resolution
records `settled_elsewhere` — no fixed tally, no commit, nothing owed.

**A decomposed comment item reconciles through the comment it came from.** An
item split out of a top-level comment has a synthetic id and no review thread,
so there is no thread state to read it from
([#776](https://github.com/otto-nation/otto-workbench/issues/776)). `--finish`
asks the same question of its source instead: a reply of ours further down the
PR that opens `Applied:` / `Addressed in` / `Already addressed` /
`Suggestion reviewed and determined to be inapplicable` and cites
the source comment's permalink settles the item, exactly as the equivalent reply
on a thread settles a thread. An item that restates an inline thread settles
with that thread, and renders as one row rather than the same point twice under
two outcomes — the thread is the copy that stays, since that is where the reply
lands and where resolution is recorded. An item nothing on GitHub answers still
renders as open and still holds the summary back.

**Rows the local state file cannot account for are carried forward.** State is
per-target and per-worktree, and a round routinely runs without the state that
covered an earlier one: `pr gc`, a pruned state directory, a recreated worktree,
another machine. Overwriting a comment with a body built purely from state then
deletes rounds nobody can recover. So an edit reads its target's body first,
matches it row by row on the thread permalink, and re-emits anything
unaccounted for verbatim, counted as `N carried over` and warned about on the
run. Carrying forward is scoped to the comment being replaced, because that is
the only comment an edit can destroy: a round that posts a new comment takes
nothing away, so it has nothing to carry.

A comment therefore only grows for as long as rounds keep editing it. A row no
later round reproduces keeps its last rendered state rather than vanishing from
the comment holding it — a stale row a reviewer can still read beats a round
nobody can recover.

**An Action cell written by hand is never re-rendered.** Carrying rows forward
protects a row state cannot account for; it cannot protect the Action cell,
because the row key deliberately excludes it — a round changing that cell
(deferred to fixed) has to count as the same row. The Action cell is also the
only cell a person edits, so the two rules once composed into the inverse of the
intent: a hand edit survived exactly as long as local state had lost the thread,
and was overwritten the round state regained it. So each published row is asked
a second question. If its Action cell opens with none of the wordings this
renderer writes, a person wrote it: the published row is re-emitted in the
position its entry would have taken, counted as `N hand-written`, and the run
warns with the cell it kept and the cell it would have written instead. Every
summary comment is searched, not just the newest — a cell edited on round one's
comment is the usual case once round two has posted its own, and the newest
occurrence of a row wins, so restoring a generated cell by hand hands the row
back to the renderer.

The header counts follow the cells. An entry whose row is held drops out of its
own bucket, so a row reading `Superseded — …` no longer sits under a header
reading `1 need discussion` — the contradiction that reopened a question the PR
had closed. Nothing tries to read a classification back out of the prose a human
wrote; the row simply stops being counted as anything but hand-written. Hand a
row back to the renderer by restoring a generated cell on the published comment
with `gh api -X PATCH`.

**A summary that has been answered is reposted, not edited.** GitHub leaves an
edited comment where it was and notifies nobody, so once a reviewer has
commented, submitted a review, or replied on a thread below the summary, editing
it writes the round's outcome somewhere the reader has already scrolled past.
Each round compares the summary's `created_at` against the newest activity that
is not ours — our own thread replies do not count, or the fix pass would trip
the check on itself every round — and posts a fresh comment when it lost the
last word. The fresh body carries the marker, so the next round finds it; the
superseded comment is left untouched as that round's record.

**A fresh summary describes the round that produced it**
([#924](https://github.com/otto-nation/otto-workbench/issues/924)). Restating
every thread the PR ever had made each new comment a complete record and an
unreadable one — the reader could not tell this round's work from what was
settled three rounds ago, and every reviewer was re-notified with mostly stale
content. A row may be left where it was published only when all three hold: some
summary comment on the PR already carries it, the comment this round is writing
is not one of them, and no one but us has spoken on the thread since the newest
summary went up. A thread nobody can date is written rather than skipped, since
"cannot tell" must not read as "settled". The skipped rows are counted in a note
under the table, and the round's own footer links every earlier summary comment
in order, so a reader landing on the newest one can walk the chain back through
the rounds it does not restate.

**A review body is answered in the summary.** GitHub has no reply API for one,
so `pr comments --reply <reviewId | rb-<reviewId> | rb-<reviewId>-<n>>
--body-file F --post` publishes one marked block per review under
`### Replies to review comments`. Without `--post` nothing is stored and the
draft is printed (no body if a push is still pending). A block is written when
no summary holds the review's block, re-rendered on an in-place edit, and
restated on a fresh comment only when the block changed; unlike a row, there
is no activity test. A hand-edited block is kept with a warning unless `--reply`
for that review replaces it. A dismissal reason (operator, fix pass or triage)
adds `Dismissed: <finding> — <reason>`, making a block even with no reply.

### Running from a different directory

When your CWD is not the target repo (e.g., running from a Claude Code session rooted in a different project), pass `--repo-dir` (or `--branch`) to `pr`:

```bash
pr create --draft --closes 941 --repo-dir /path/to/worktree
```

`--branch <b>` from a checkout that is not on `<b>` does not switch the current
tree. What happens instead depends on the command:

| Outcome | Commands |
|---|---|
| Create `<b>`'s worktree | `rebase`, `ci --fix`, `comments --fix`, `fix` |
| Refuse with the `require_worktree` message | `push`, `create`, `describe`, `comments` (dashboard), `comments --triage/--settle/--finish`, `comments --fix --finish`, `comments --reply` to a review body, `rebase --abort/--push-only` |
| Degrade to cached state with a dim note | `status` |
| Work, create nothing | `ci` (dashboard), `review` (the context resolver creates nothing; `review --self` and `review N` still make their own checkouts through review/worktree.py), `gc`, `comments --reply` to a thread |

A related hazard exists one level down, for the AI subprocess: a backend CLI
inherits the launching process's working directory unless it is told otherwise.
Every `ai_backend` entry point therefore takes a required `cwd` — see
[`agent/backend.py`](ai-libraries.md#agentbackendpy).

### When two pr runs race

A second `pr` against the same target or checkout while one still holds the lock
exits 75 (`EX_TEMPFAIL`, the same value as `pr gc` when the GitHub hourly quota
is spent). The error names the owning command; retry once that run finishes.

### pr and the otto-queue

Locked `pr` subcommands wait for an otto-queue slot before they take any lock, so a waiting `pr` holds nothing. Nested heavy holds wait while holding the outer `pr` lock, bounded by `HOLD_WAIT_S` (3600s). The class is `cli.needs.ticket_class` (no locks → none; agent/mixed commands → agent, with inner git push / commit / verify taking nested heavy tickets; pure hook-on pushes → heavy; else light). `pr review`, `--fix` and AI `pr update` (`--fix`) are agent; `pr create` is light, and takes its heavy hold for the push and an agent hold for the title and body (none with both `--title` and `--body`) only while each runs, so a push waiting on the heavy slot holds no agent slot; `pr update --push-only`, `pr push`, and non-AI `pr update` (`--stop-on-conflict`, bare) are heavy. `--no-verify` on a pure push is light (the hook is the 1.5 GiB claim); on an agent command it stays agent. `--no-push` and `--abort` are light, as are plain `pr ci` (including `--wait` polling), `comments --finish`, `review --post` and `gc`; `pr update --plan` takes no ticket. `pr board` holds no lock but takes a light ticket, so its reads (and the web view's loaders that call it) count against the machine's budget; a command declares such a class outright with `Need.queue_class`. A light ticket for a command that holds no lock runs without a ledger row when a slot is free (it still holds the slot; `otto-queue status` does not list it), and takes the ledger path, queued and visible, when every light slot is taken; a light ticket that holds a lock (`pr create`, `pr push --no-verify`, `comments --finish`) always has a row. These held no ticket before. Class limits: heavy 1 (Linux) / 2 (macOS), overridable by `queue.heavy_max`; agent 4 / 6, overridable by `queue.agent_max`; light is every core but one. Within a class, `--priority {high,normal,low}` orders waiting entries with anti-starvation aging (+10 priority grants a 10-minute head start, so hook-on `git commit` runs ahead of fresh pushes while aged entries still promote, and scheduled maintenance submits at `low`); a ticket retried after `tempfail` inherits its prior queue rank for 30 minutes (`queued_at`) instead of re-entering at the tail. An untracked heavy process (a hog) blocks heavy admission until it exits; agent and light still admit. The wait shows as a labelled ticket (`pr comments --fix · repo#123`); `pr batch` supplies its own label. `--no-queue` or `WORKBENCH_PR_NO_QUEUE=1` skips the wait. An agent launch on the local checkout (`pr review`, `--fix`) carries an idempotency key of repo, HEAD, command and flags: an identical launch joins the live one, or returns the finished one's status without running (`--force` runs it again). A launch that names a PR has no key. `OTTO_QUEUE_WAIT_S` bounds the wait in seconds (default an hour); the MCP server sets it to 270, below its 300s tool budget, so a busy machine answers exit 75 instead of being killed mid-wait. A process that already holds `OTTO_QUEUE_ENTRY` (nested under another ticket) runs in place. Exit 75 means no slot came in time; 130 means the wait was cancelled (`otto-queue cancel`, the Herdr queue panel, or Ctrl-C). `ci-check` and `review` run bare queue the same way; `pr ci` / `pr review` / `pr fix` calling them in-process do not queue again.

### pr command contracts

What each `pr` command writes to origin or GitHub and how, what each exit means, and the
next step after one, rendered from the command's `CONTRACT` (`pr <command> --help` prints
the same text). Lease semantics for `pr update` and `pr push` live here and nowhere else.
To finish an update `pr update` completed but did not push, run `pr update --push-only`;
after a conflict stop, resolve, `git rebase --continue` or `git merge --continue`, then the same command (the
stop saved the lease). For an update never started by `pr` (no state), add
`--expect <full SHA>`.

#### pr create contract

Create a pull request for the current branch, or preview it with --dry-run. Pushes HEAD (plain, never forced) then opens a PR; refuses if one already exists.

**Writes remotely**

| Trigger | Writes | Where | How | If refused |
|---|---|---|---|---|
| `(bare invocation)` | refs/heads/<branch> on origin, then a new pull request | origin and GitHub | plain git push (never forced) via pr.branch_sync.sync_branch / git.push.push: git push --set-upstream origin <branch> [--no-verify] when origin has no refs/heads/<branch>; otherwise git push [--no-verify] origin <branch>. Then gh pr create --title … --body-file - --assignee @me --base <base> [--draft]. | a refused push stops before any AI call or PR; git.push.report prints the Resume line. A refused gh pr create leaves the branch already on origin. |
| `--no-verify` | nothing extra: changes how the push runs | origin | adds --no-verify to git push, skipping the git pre-push hook; the self-review gate and the workbench owner check still run | as for the push |

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | PR created (its URL on stdout), or the --dry-run preview printed |  |
| `1` | refused in preflight (a PR already exists for the branch — use pr describe; run from the default branch; origin/<base> missing or unfetched; no commits ahead of the base; a --closes the tracker refuses), no checkout, the self-review gate (no self-review covers HEAD, or --skip-review of a stale review for an owner in review.once_except), the publishing token, the nesting gate, the push (including behind/diverged), content generation on --dry-run, a non-generation content error (template refusal or git failure), or gh pr create. After a successful push, an AI generation failure warns and opens the PR with commit-derived content (exit 0) |  |
| `2` | bad flags, unreadable --body-file, empty --skip-review reason |  |
| `75` | another pr run holds this branch or checkout, or no otto-queue slot came in time; retry once it finishes |  |
| `130` | waiting for an otto-queue slot was cancelled |  |

**Examples**

- `pr create --draft` — push the branch and open a draft PR
- `pr create --draft --closes 941` — the same, closing issue 941 on merge
- `pr create --draft --dry-run` — print title and body; push nothing, create nothing
- `pr create --draft --skip-review "user asked to skip"` — skip the self-review gate when none exists, it covers HEAD, or a review exists and this owner is outside review.once_except

> AI work waits for an otto-queue slot first (exit 75 if none came in time, 130 if cancelled); --no-queue or WORKBENCH_PR_NO_QUEUE=1 skips it.
> Slow or hung? A push that prints '⏱ still pushing <branch>' every minute is slow, not hung: git is waiting on the pre-push hook or the transfer, and the workbench never kills a push (WORKBENCH_PUSH_HEARTBEAT_SECS sets the interval). This repo's own hook bounds each captured step (WORKBENCH_PREPUSH_STEP_TIMEOUT) and names the step it killed. Use --no-verify only for a hook failure already understood (a flake, or a check the branch did not cause), or when pushing a merge commit — never because a push is slow.
> --dry-run takes no lock, pushes nothing and never calls gh.

#### pr status contract

Prints the cached dashboard (CI, review, comments, rebase, push), refreshing push from local git; with --schema-version a PRState document instead.

**Writes remotely:** nothing.

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | dashboard printed; JSON on stdout when there is state |  |
| `1` | the checkout or state could not be read |  |
| `2` | bad pr-level flags |  |

**Examples**

- `pr status` — dashboard on stderr, state dump on stdout
- `pr --schema-version 1 status` — the same, wrapped in a versioned PRState envelope

> Writes nothing remotely. --schema-version is a global flag; any value wraps the dump in {schema_version, state_file, state} (state null when the branch has none). Without it, stdout is the dump itself or empty.

#### pr ci contract

Report CI failures for the branch. --fix diagnoses and applies fixes; --post pushes them. Without --fix, exit 0 even when CI failed — read the JSON.

**Writes remotely**

| Trigger | Writes | Where | How | If refused |
|---|---|---|---|---|
| `--fix --post` | a rebase force-push of refs/heads/<branch> (as pr update --fix) when behind and not --no-rebase, then the fix commit pushed to refs/heads/<branch> | origin | unless --no-rebase, and only when the branch is behind origin/main: rebase.commands.cmd_start(..., RunMode.FIX) — the same force-push as pr update --fix, git push --force-with-lease=refs/heads/<branch>:<expect> (docs/ai-automation.md#pr-update-contract). Then git.land.land -> git.push.push of the fix commit (plain, never forced), gated by --post via core.publishing.enabled(). | A paused conflicted rebase skips the fix pass (exit 1). A refused, failed, or aborted rebase continues the fix pass on the current base. A refused or held push leaves the fix commit local (not exit 1 unless the commit itself failed). |
| `--no-verify` | nothing extra: changes how --fix lands locally | this machine | skips the verify gate (an agent exercising each claimed fix against the tree); every fix lands unverified; not git's pre-push hook | n/a — the flag does not write remotely |

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | report printed; with --fix the fixes landed or there was nothing to fix. Without --fix, 0 even when CI failed — read the JSON. A held or refused push of the fix commit is still 0 |  |
| `1` | no run to report on, --fix without a worktree, a paused rebase in the worktree, a refused commit, or the fix pass failed |  |
| `2` | bad flags |  |
| `75` | another pr run holds this branch or checkout, or no otto-queue slot came in time; retry once it finishes |  |
| `130` | waiting for an otto-queue slot was cancelled |  |

**Examples**

- `pr ci` — print the latest run for the branch
- `pr ci --wait` — poll until the run finishes
- `pr ci --fix --post` — rebase if behind, fix, and push the fix commit
- `pr ci --fix --no-rebase --post` — fix and push without rebasing first

> AI work waits for an otto-queue slot first (exit 75 if none came in time, 130 if cancelled); --no-queue or WORKBENCH_PR_NO_QUEUE=1 skips it.
> Slow or hung? A push that prints '⏱ still pushing <branch>' every minute is slow, not hung: git is waiting on the pre-push hook or the transfer, and the workbench never kills a push (WORKBENCH_PUSH_HEARTBEAT_SECS sets the interval). This repo's own hook bounds each captured step (WORKBENCH_PREPUSH_STEP_TIMEOUT) and names the step it killed. Use --no-verify only for a hook failure already understood (a flake, or a check the branch did not cause), or when pushing a merge commit — never because a push is slow.
> --no-verify here skips the verify gate (an agent exercising each fix), not git's pre-push hook.
> --fix without --post still rebases locally when behind and commits; both pushes are drafted.
> --fix may gh run rerun --failed once when every remaining failure is transient rate-limit infra (not gated by --post).

#### pr review contract

Run the configured review agent on a PR, or handle a mode (--post an existing review as a draft, --publish it, --repair, --summary, --dismiss, --recover, --list). A plain PR run prompts before posting.

**Writes remotely**

| Trigger | Writes | Where | How | If refused |
|---|---|---|---|---|
| `(bare invocation)` | a draft review (PENDING, only you can see it) with inline comments; a second prompt publishes it as a comment | GitHub | review.publish.resolve prompts unless --no-post (or the review binary's --post, which pr review does not reach); then review.publish.post -> cli.review_post -> review.posting._post_and_track; the second prompt -> review.publish.publish_draft(COMMENT). A self-review files no GitHub review (review.run.run_self_review). | declining a prompt leaves the review on disk, unposted; a failed post is not rolled back |
| `--self --fix --push` | the fix commit pushed to refs/heads/<branch> | origin | review.invoke.run forwards --post to orchestrate when may_publish (--push or the binary's --post). fix.engine._land -> git.land.land(gated=True) -> git.push.push, plain, never forced. | a refused or held push leaves the commit local; git.push.report prints Resume on REFUSED/LOST, nothing on HELD |
| `--post` | posts an existing review as a draft; with --publish EVENT, posted published (comment/approve/request_changes) | GitHub | cli.review_modes.post -> core.publishing.call_entry_point(cli.review_post:main). --publish EVENT posts it published; without --publish it is a draft. | no PR number or review file, a review too large for one draft, or an approve/request_changes on a drifted review: exit 1, GitHub unchanged; a failed chunked post is not rolled back |
| `--publish` | publishes the draft recorded for the latest review as EVENT | GitHub | cli.review_modes.publish -> review.publish.publish_draft -> POST pulls/{n}/reviews/{id}/events | no draft recorded, the draft no longer pending on GitHub, or the PR head moved since it was posted: exit 1, GitHub unchanged |
| `--track` | files the finding on the tracker (GitHub or Linear issue) | GitHub or Linear | review.file_tracked.run -> review.finding_issue.file_and_link -> review.issue.create_issue (GitHub through gh.client; Linear through the linear CLI), gated by core.publishing.enabled(). Under pr review, --post is a mode and cannot combine with --track; the publishing spelling is review --self --track ID --post. | without the publishing gate the filing is drafted; a failed create leaves the findings unfiled |

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | review completed (a partial run included), --version printed, a mode succeeded, or --track drafted/filed |  |
| `1` | flag conflicts (--fix without --self, --push without --fix, --recover with --force or --full-review, --no-post with --post, --track with a mode or without --self); no target; a removed subcommand; bad --focus; --expand-focus without --focus; unresolvable --base; every agent failed; no PR/review file for a mode; --publish with no pending draft or a moved head; --post of a too-large draft; a mode with --fix; --fix on a drifted recover; owner boundary |  |
| `2` | bad flags; --if-changed without --schema-version |  |
| `4` | the branch looks superseded; refused before reviewing; JSON names override --force-superseded | `pr review --force-superseded … to review it anyway` |
| `75` | another pr run holds this branch or checkout, or no otto-queue slot came in time; retry once it finishes |  |
| `130` | waiting for an otto-queue slot was cancelled |  |

**Examples**

- `pr review --no-post 42` — review PR 42; do not post and do not prompt
- `pr review --self --fix --push` — self-review, apply findings, push the fix commit
- `pr review --post` — post an existing review as a draft only you can see
- `pr review --post --publish comment` — post an existing review published as a comment
- `pr review --publish approve` — approve with the draft already on GitHub
- `pr review --json-summary 42` — review PR 42; stdout is one REVIEW_SUMMARY:{json} line

> AI work waits for an otto-queue slot first (exit 75 if none came in time, 130 if cancelled); --no-queue or WORKBENCH_PR_NO_QUEUE=1 skips it.
> Slow or hung? A push that prints '⏱ still pushing <branch>' every minute is slow, not hung: git is waiting on the pre-push hook or the transfer, and the workbench never kills a push (WORKBENCH_PUSH_HEARTBEAT_SECS sets the interval). This repo's own hook bounds each captured step (WORKBENCH_PREPUSH_STEP_TIMEOUT) and names the step it killed. Use --no-verify only for a hook failure already understood (a flake, or a check the branch did not cause), or when pushing a merge commit — never because a push is slow.
> Under `pr review`, `--post` names a mode that posts an existing review; the `review` binary's own `--post` (post after running) is not reachable through `pr`.
> A plain PR run prompts before posting a draft and again before publishing it as a comment; --no-post skips both. --force skips the stale/pending prompts, not the post prompts. `--force` still overrides supersession; prefer `--force-superseded`.
> `--full-review` reviews the whole PR and ignores the prior review (a re-review is otherwise incremental from it). `--force` does not imply it on a PR run; on `--self` it does.
> A self-review files no GitHub review.

#### pr comments contract

Fetch and manage PR review threads. Phase flags pick the work; --post publishes it. Without --post, GitHub writes and the held-commit push are drafted.

**Writes remotely**

| Trigger | Writes | Where | How | If refused |
|---|---|---|---|---|
| `--post` | thread replies, thread resolutions, the round summary comment, and (with --track/--track-all at --finish) the tracking issue, and at --finish the PR description's Follow-ups from the branch's ledger | GitHub | REST via pr.comments._gh_post -> gh.client.api (thread replies, issue-comment summary, PR body PATCH); GraphQL via pr.comments.resolve_thread -> gh.client.graphql (resolutions). A --track/--track-all tracking issue at --finish is review.issue.create_issue (GitHub through gh.client; Linear through the linear CLI). The ledger's follow-ups at --finish are written by pr.describe.project_follow_ups (gh pr edit --body-file -). Gated by core.publishing.enabled(). | a failed write is reported per thread (resolve_verified_threads and reply drains continue); nothing already posted is rolled back |
| `--finish --post` | a held fix commit pushed to refs/heads/<branch> | origin | review.closeout.finish_deferred_work checks unanswered handbacks first, then runs push_held_commit -> git.push.push(gated=True), plain, never forced; args=('--no-verify',) when --no-push-verify, and gates on the remote holding the commit before any --post GitHub write. | the summary is not posted (run_threads returns 1). git.push.report prints Resume on REFUSED/LOST; a HELD push prints none. PushBlock.message names pr push --expect then pr comments --finish --post |
| `--fix --post` | the fix commit pushed to refs/heads/<branch> when publishing is still enabled; a hold (discussion still open) leaves it local for --finish --post | origin | fix.engine._land -> git.land.land(gated=True) -> git.push.push, plain, never forced. A publishing hold (pr.triage_round.hold_after_verify / TriagedRound) drafts the push; --finish --post is what lands a held commit. | a refused or held push leaves the commit local (not exit 1 unless the commit itself failed); --finish --post lands a held one |

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | dashboard printed; the chosen phase completed (draft or published); --settle recorded locally |  |
| `1` | no PR; --settle/--reply flag conflicts; --follow-up without --finish or with an invalid spec; missing --reply body; no worktree; unpublished held commit; --finish on an incomplete fetch; finish_deferred_work refused (bad --track, summary refused); fix commit failed; owner boundary |  |
| `2` | bad flags |  |
| `75` | another pr run holds this branch or checkout, or no otto-queue slot came in time; retry once it finishes |  |
| `130` | waiting for an otto-queue slot was cancelled |  |

**Examples**

- `pr comments --triage --post` — classify threads and resolve verified ones on GitHub
- `pr comments --fix --post` — triage, apply mechanical fixes, push if publishing is still enabled
- `pr comments --finish --post` — push a held fix commit, then replies, resolutions, summary
- `pr comments --reply <id> --body-file reply.md --post` — post one thread reply

> AI work waits for an otto-queue slot first (exit 75 if none came in time, 130 if cancelled); --no-queue or WORKBENCH_PR_NO_QUEUE=1 skips it.
> Slow or hung? A push that prints '⏱ still pushing <branch>' every minute is slow, not hung: git is waiting on the pre-push hook or the transfer, and the workbench never kills a push (WORKBENCH_PUSH_HEARTBEAT_SECS sets the interval). This repo's own hook bounds each captured step (WORKBENCH_PREPUSH_STEP_TIMEOUT) and names the step it killed. Use --no-verify only for a hook failure already understood (a flake, or a check the branch did not cause), or when pushing a merge commit — never because a push is slow.
> Without --post, GitHub writes and the held-commit push are drafted.
> --settle writes local state only and refuses --post.
> --no-verify skips the verify gate after --fix, not git's pre-push hook.
> --fix --post does not land a held commit; --finish --post does.

#### pr fix contract

Run the review and CI fix passes from cached state, then revise the PR description. --post publishes what they produce. The comments pass is never run, only hinted.

**Writes remotely**

| Trigger | Writes | Where | How | If refused |
|---|---|---|---|---|
| `--post` | the review and CI fix commits pushed to refs/heads/<branch>, then the PR description | origin and GitHub | forwards --post to the review binary as --self --fix --post (not the pr review --post mode; same land as --self --fix --push in docs/ai-automation.md#pr-review-contract): git.land.land(gated=True) -> git.push.push, plain. Then pr ci --fix --post (docs/ai-automation.md#pr-ci-contract). Then pr describe --post (docs/ai-automation.md#pr-describe-contract). The comments pass is never run; a hint says to run pr comments --fix. | a refused or held push leaves that pass's commit local; a failed describe leaves earlier writes in place. Review exit 4 (superseded) stops before CI and describe. |

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | passes ran or were skipped from cache; the description pass ran |  |
| `1` | any pass failed, or there is no state yet | `no state: run pr ci, pr review or pr comments first` |
| `2` | bad pr-level flags; a bad forwarded flag fails its pass (exit 1) |  |
| `4` | the review pass refused the branch as superseded; the remaining passes did not run | `re-run with --force-superseded to override` |
| `75` | another pr run holds this branch or checkout, or no otto-queue slot came in time; retry once it finishes |  |
| `130` | waiting for an otto-queue slot was cancelled |  |

**Examples**

- `pr fix` — run the passes; draft the review, CI, and description
- `pr fix --post` — publish the review fix commit, CI fix, and PR description

> AI work waits for an otto-queue slot first (exit 75 if none came in time, 130 if cancelled); --no-queue or WORKBENCH_PR_NO_QUEUE=1 skips it.
> --post is forwarded to the review binary and to ci, not through cmd_review, so it is the binary's publish flag (may_publish), not the pr review --post mode.
> A self-review files no GitHub review. argv other than --post is not forwarded to describe.
> `--force` still overrides supersession; prefer `--force-superseded`.
> Slow or hung? A push that prints '⏱ still pushing <branch>' every minute is slow, not hung: git is waiting on the pre-push hook or the transfer, and the workbench never kills a push (WORKBENCH_PUSH_HEARTBEAT_SECS sets the interval). This repo's own hook bounds each captured step (WORKBENCH_PREPUSH_STEP_TIMEOUT) and names the step it killed. Use --no-verify only for a hook failure already understood (a flake, or a check the branch did not cause), or when pushing a merge commit — never because a push is slow.

#### pr update contract

Catch the branch up with its base: rebase or merge-main, chosen mechanically. Never treats a failed GitHub read as no PR. Never edits the PR on GitHub.

**Writes remotely**

| Trigger | Writes | Where | How | If refused |
|---|---|---|---|---|
| `(bare invocation)` | refs/heads/<branch> := rebased or merged HEAD | origin | rebase: git push [--no-verify] --force-with-lease=refs/heads/<branch>:<expect>, where <expect> is origin/<branch> as this checkout saw it before the run's own fetch (empty when origin has no such branch, which creates it). merge: cmd_push_head fast-forward of that same pre-fetch tip (verify=False). The git pre-push hook runs unless --no-verify; the workbench owner check (gh.owner_hooks.refuse_outgoing) runs either way. | origin moved since the lease was taken: git reports stale info, nothing is written, exit 1. Resume line: git ls-remote origin refs/heads/<branch>. A refused pre-push hook leaves the update complete and unpushed (JSON force_pushed false). UNKNOWN / MERGED / CLOSED / ambiguous base: nothing written, exit 4 |
| `--fix` | the same push, after AI conflict resolution | origin | rebase: git push [--no-verify] --force-with-lease=refs/heads/<branch>:<expect> (same lease as the bare invocation). merge: cmd_push_head fast-forward after AI resolve | origin moved since the lease was taken: git reports stale info, nothing is written, exit 1. Resume line: git ls-remote origin refs/heads/<branch>. |
| `--push-only` | refs/heads/<branch> := current HEAD; no update runs | origin | rebase: git push [--no-verify] --force-with-lease=refs/heads/<branch>:<expect>, where <expect> is RebaseSummary.lease_expect that the last update saved in the target's state.json. merge: cmd_push_head fast-forward under that recorded lease | No recorded update: exit 1. A recorded empty lease while origin has the branch: exit 1 ('recorded lease is stale'). origin moved since the lease was taken: git reports stale info, nothing is written, exit 1. Resume line: git ls-remote origin refs/heads/<branch>. |
| `--push-only --expect` | refs/heads/<branch> := current HEAD; no update runs | origin | git push [--no-verify] --force-with-lease=refs/heads/<branch>:<expect>, where <expect> is exactly the SHA given (use the full SHA); no recorded update is needed | origin moved since the lease was taken: git reports stale info, nothing is written, exit 1. Resume line: git ls-remote origin refs/heads/<branch>. |
| `--no-verify` | nothing extra: changes how the push above runs | origin | adds --no-verify to git push, skipping the git pre-push hook; the owner check still runs. For a hook failure already understood — a flake, or a check the branch did not cause | as for the push it modifies |
| `--plan` | nothing | none | prints the frozen plan as JSON; git fetch is skipped; gh pr view still runs | none |
| `--no-push` | local rebase or merge only | none | skips the push after a clean replay or merge; saves the lease in state.json | none |

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | updated (and pushed unless --no-push or a one-sided resolution held the push), or --plan printed |  |
| `1` | pre-flight failure, git error, refused or lost push, missing or stale recorded lease | `read the ✗ line and the Resume line above` → `if the JSON reads "status": "completed" with "force_pushed": false, commit the fix for what the hook named, then: pr update --push-only --branch {branch}` → `if prepare-commit-msg refused a paused step, restore the conflict with git checkout -m -- <path>, or if each listed change is superseded: WORKBENCH_ALLOW_DROPPED_CHANGES=1 pr update --branch {branch}` |
| `2` | unknown flag, invalid combination, or a rebase-only flag on a merge action |  |
| `3` | conflicts need a person; ConflictReport on stdout, its tree says paused or clean | *paused:* `resolve each file in files hunk by hunk (never take a side whole)` → `git -C {worktree} add <file> for each resolved file` → `git -C {worktree} rebase --continue or git -C {worktree} merge --continue (repeat until the update finishes)` → `pr update --push-only --branch {branch} — pushes under the lease saved at the stop` → `(or let pr finish instead: pr update --fix --branch {branch} resumes here)`<br>*clean:* `the update was aborted; HEAD is back at pre_rebase_head` → `pr update --fix --branch {branch} to resolve with AI, or pr update --stop-on-conflict --branch {branch} to pause and resolve by hand` |
| `4` | hold (unknown PR, merged/closed, ambiguous base, rebase_with_merges) or rebase refusal (already landed, unrelated history, conflict budget); JSON on stdout | `read reason or `signal` in the JSON` → `unknown_pr: fix gh/auth/network and retry` → `ambiguous_base: pr update --strategy rebase --branch {branch} or pr update --strategy merge --branch {branch}; with --strategy rebase, a stack whose parent was rewritten needs --fork-point <old parent tip>` → `already_landed usually means delete the branch` → `to rebase anyway: pr update --force-landed --branch {branch}` |
| `75` | another pr run holds this branch or checkout, or no otto-queue slot came in time; retry once it finishes |  |
| `130` | waiting for an otto-queue slot was cancelled |  |

**Examples**

- `pr update --plan` — print the decision, change nothing
- `pr update --strategy merge --branch feat/x` — merge origin/<base> even on a draft
- `pr update --fix` — rebase or merge, AI-resolve conflicts, push under the lease
- `pr update --stop-on-conflict` — pause on conflicts to resolve by hand
- `pr update --push-only` — push what a --no-push run, or a run whose push failed, left
- `pr update --onto origin/release/1.2` — replay or merge a ref, used verbatim
- `pr update --abort` — abort an in-progress rebase or merge

**JSON on stdout:**
- exit 0/1: RebaseOutcome (status, strategy, commits_replayed, conflicts_resolved, files_resolved, files_stale, files_one_sided, one_sided_regions, pre_rebase_head, resolution, fork_point, squashed_commits, force_pushed — only when the push ran)
- exit 3: ConflictReport (status, files, rebase_head, rebase_head_subject, remaining_commits, aborted, tree, classes, files_stale, pre_rebase_head)
- exit 4: RefusalReport (branch, signal, detail, commits_ahead — a count on the git signals, null on pr_merged, which is asked before checkout, pr_number — set on pr_merged only, status, override)
- exit 4 hold: UpdatePlan (action, base, hold_reason, remote_sha, lookup, pr_number, pr_url, target_ref, lease_expect, remembered_tip)

| `classes` | Meaning |
|---|---|
| `regenerate` | A lockfile with a known regenerator: Cargo.lock, Gemfile.lock, bun.lock, bun.lockb, composer.lock, go.sum, package-lock.json, pnpm-lock.yaml, poetry.lock, uv.lock, yarn.lock. Without --fix: rebuilt by its regenerator; the rebase continues only when every conflict in the step is regenerate or accept_theirs and every rebuild succeeds; otherwise the run aborts to a clean tree (exit 3, tree clean), or pauses with --stop-on-conflict (exit 3, tree paused). With --fix: rebuilt by its regenerator, deferred to the end of the step. |
| `accept_theirs` | A generated file (a regenerate=/linguist-generated gitattribute or a generated-file header). Without --fix: the incoming side is staged, then rebuilt by its regenerate= attribute or the declared rebase.regenerate commands (left stale in files_stale when there is neither); the rebase continues only when every conflict in the step is regenerate or accept_theirs and every rebuild succeeds; otherwise the run aborts to a clean tree (exit 3, tree clean), or pauses with --stop-on-conflict (exit 3, tree paused). With --fix: the incoming side is staged, then rebuilt by its regenerate= attribute, the declared rebase.regenerate commands, or the repo's conventional generate task (for example mise); a leftover stale placeholder is not exempt from the survival audit. |
| `delete` | A modify/delete conflict: one side deleted the file. Without --fix: the run aborts to a clean tree (exit 3, tree clean), or pauses with --stop-on-conflict (exit 3, tree paused). With --fix: the deletion is accepted (git rm --force). |
| `binary_error` | A binary file. Without --fix: the run aborts to a clean tree (exit 3, tree clean), or pauses with --stop-on-conflict (exit 3, tree paused). With --fix: never resolved automatically: the rebase pauses with the file in files. |
| `ai_merge` | A hand-written text file. Without --fix: the run aborts to a clean tree (exit 3, tree clean), or pauses with --stop-on-conflict (exit 3, tree paused). With --fix: merged by AI region by region; an answer that loses its markers, keeps a conflict marker, or no longer parses (gofmt -e, ast.parse, bash -n, JSON/YAML/TOML), or a resolution or splice that drops a cleanly merged change, leaves the file unresolved and the rebase paused. |

| `tree` | Meaning |
|---|---|
| `paused` | a rebase or merge is still in the worktree; what was resolved is staged; an auto-stash is held |
| `clean` | the update was aborted; HEAD is at pre_rebase_head |

| `signal` | Meaning |
|---|---|
| `pr_merged` | status already_landed: GitHub reports the PR merged |
| `empty_diff` | status already_landed: the branch has commits but no diff against its base — what a squash merge leaves behind |
| `commits_upstream` | status already_landed: every commit already has an upstream equivalent by patch id (same diff, per `git patch-id`) |
| `no_merge_base` | status unrelated_history: the branch and its base share no commit |
| `conflicts_over_budget` | status conflicts_over_budget: conflicts span more files than automatic resolution should attempt; the rebase was aborted |
| `resolutions_over_budget` | status conflicts_over_budget: the same files conflict commit after commit, past the AI call budget; the rebase was aborted |
| `tracker_refused` | status tracker_unread: GitHub was not asked whether the PR merged (budget latch), so landing could not be ruled out |

> AI work waits for an otto-queue slot first (exit 75 if none came in time, 130 if cancelled); --no-queue or WORKBENCH_PR_NO_QUEUE=1 skips it.
> Slow or hung? A push that prints '⏱ still pushing <branch>' every minute is slow, not hung: git is waiting on the pre-push hook or the transfer, and the workbench never kills a push (WORKBENCH_PUSH_HEARTBEAT_SECS sets the interval). This repo's own hook bounds each captured step (WORKBENCH_PREPUSH_STEP_TIMEOUT) and names the step it killed. Use --no-verify only for a hook failure already understood (a flake, or a check the branch did not cause), or when pushing a merge commit — never because a push is slow.

#### pr push contract

Push HEAD to origin under a lease on the remote tip you planned from. Never rebases, never creates a branch, never edits the PR.

**Writes remotely**

| Trigger | Writes | Where | How | If refused |
|---|---|---|---|---|
| `(bare invocation)` | refs/heads/<branch> := HEAD | origin | git push [--no-verify] --force-with-lease=refs/heads/<branch>:<lease>, where <lease> is the tip origin holds now (read with ls-remote) when it is --expect or an ancestor of --expect (a fast-forward); when origin cannot be asked, --expect itself. Records PushDomain in state.json, no rebase. | origin at neither --expect nor an ancestor of it: refused before pushing (stale --expect), exit 1. origin has no such branch: exit 1 — pr push never creates a branch. origin moves between the read and the push: stale info, nothing written, exit 1. |
| `--no-verify` | nothing extra: changes how the push runs | origin | adds --no-verify to git push, skipping the git pre-push hook; the workbench owner check still runs | as for the push |

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | pushed, and origin holds HEAD |  |
| `1` | refused, lost, unverified, or a rebase is in progress | `git -C {worktree} ls-remote origin refs/heads/{branch}` → `if HEAD belongs on top of what origin holds, run pr update first; otherwise re-run pr push --expect <that SHA>` |
| `2` | --expect missing or empty |  |
| `75` | another pr run holds this branch or checkout, or no otto-queue slot came in time; retry once it finishes |  |

**Examples**

- `pr push --expect 0123456789abcdef0123456789abcdef01234567` — push HEAD if origin still holds that commit, or an ancestor of it
- `pr push --expect <sha> --no-verify` — the same, skipping the pre-push hook

> Slow or hung? A push that prints '⏱ still pushing <branch>' every minute is slow, not hung: git is waiting on the pre-push hook or the transfer, and the workbench never kills a push (WORKBENCH_PUSH_HEARTBEAT_SECS sets the interval). This repo's own hook bounds each captured step (WORKBENCH_PREPUSH_STEP_TIMEOUT) and names the step it killed. Use --no-verify only for a hook failure already understood (a flake, or a check the branch did not cause), or when pushing a merge commit — never because a push is slow.

#### pr describe contract

Revise a PR description against the repo's PR template. Without --post the edit is drafted; --post applies it on GitHub.

**Writes remotely**

| Trigger | Writes | Where | How | If refused |
|---|---|---|---|---|
| `--post` | the PR body (and title with --title) | GitHub | gh pr edit <n> --repo <repo> --body-file - via pr.describe._apply_body (the revision, and a follow-up projection ahead of the HEAD gate when follow-ups are filed). With --title, a second call: gh pr edit <n> --repo <repo> --title <title> via _apply_title. Gated by core.publishing.enabled(); --dry-run never writes. | gh failure: exit 1. A write that already landed (a follow-up projection, or a body edit before a failed title edit) is not rolled back. |

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | description current, revised, or no PR and nothing asked of one |  |
| `1` | no PR for --title/--body/--closes, no worktree, gh failure, could not read the PR body or fetch the PR base, unusable AI output, refused --closes or --body, no publishing token under --post |  |
| `2` | bad flags, unreadable --body-file |  |
| `75` | another pr run holds this branch or checkout, or no otto-queue slot came in time; retry once it finishes |  |
| `130` | waiting for an otto-queue slot was cancelled |  |

**Examples**

- `pr describe` — revise if HEAD moved since the last published pass; draft only
- `pr describe --force --post` — revise regardless of HEAD and apply it on GitHub
- `pr describe --post --closes 941` — apply the revision and link issue 941 to close on merge

> AI work waits for an otto-queue slot first (exit 75 if none came in time, 130 if cancelled); --no-queue or WORKBENCH_PR_NO_QUEUE=1 skips it.
> Without --post the edit is drafted to stderr; the bare invocation writes nothing on GitHub.
> --dry-run prints the revision and records nothing, even with --post.

#### pr stack contract

The repo's PR stack graph (JSON)

**Writes remotely:** nothing.

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | the graph (or one PR's ladder) printed |  |
| `1` | no checkout, or the graph could not be loaded |  |
| `2` | bad pr-level flags |  |

**Examples**

- `pr stack` — the whole repo's graph
- `pr stack --pr 42` — PR 42's ladder, bottom first

> Writes nothing remotely. --repo-dir/--branch/--pr are global flags. stdout is {schema_version, trunk, nodes, cycles}.

#### pr board contract

The PR board document (JSON). Requires the global --schema-version (the versions in board.model.SCHEMA_VERSIONS: 1); without it exits 2.

**Writes remotely:** nothing.

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | a document printed; per-repo failures live in repos[].error |  |
| `1` | a checkout could not be read |  |
| `2` | no --schema-version; --prs without --phase status; --offline without --phase listing |  |

**Examples**

- `pr --schema-version 1 board --checkout ~/git/o/r/main --phase listing` — print the listing document
- `pr --schema-version 1 board --checkout ~/git/o/r/main --phase status --prs 12,15` — status for named PRs

> Writes nothing remotely. --schema-version is a global flag. complete is false for status --prs and owed (clients merge by (repo, number)). Clients hide a row whose effective team lane is landed. The full document carries features (this build's pr capabilities a board consumer drives; currently review-publish, batch-session, target-session, queue-lanes, cache-age, focus-expand, full-review, focus-out and pr-explain).

#### pr models contract

The models a phase can be set to (JSON). Requires --json; without it exits 2. --repo-dir is the global flag.

**Writes remotely:** nothing.

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | a document printed; an unreadable catalogue is ok:false, not a failure |  |
| `1` | a config file could not be read |  |
| `2` | no --json |  |

**Examples**

- `pr models --json` — print the choices for this machine's global config
- `pr models --json --repo-dir ~/git/o/r/main` — print the choices with that checkout's project tiers

**JSON on stdout:** schema 1: phases, tiers, enabled, catalogue

> Writes nothing remotely. --repo-dir is a global flag. stdout is {schema, phases, tiers, enabled, catalogue}. A catalogue that cannot be read is catalogue.ok false with the reason.

#### pr focus contract

Expand a terse review focus into a thorough prompt (JSON). Requires --json and one --focus / --focus-file; --out FILE writes the document to FILE instead of stdout. --repo-dir and --pr are global flags.

**Writes remotely:** nothing.

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | the expanded focus printed, or written to --out |  |
| `1` | GitHub or git metadata could not be read, expansion failed, or --out could not be written (nothing is left at --out) |  |
| `2` | no --json, not exactly one --focus / --focus-file, a blank --out, or the focus text is empty, oversized or unreadable |  |

**Examples**

- `pr --pr 42 focus --focus 'auth races' --json` — expand against PR 42's title, body, and changed files
- `pr focus --focus-file notes.md --json` — expand against the current branch's local change

**JSON on stdout:** schema 1: focus, model

> Writes nothing remotely. --repo-dir and --pr are global flags. stdout is {schema, focus, model}; with --out that document goes to FILE (a sibling temp file, then an atomic replace) and stdout stays empty. Fail-closed: unusable model output is an error, not the raw text, and a failed run writes nothing to FILE.

#### pr explain contract

Explain a pull request's before/after behavior in plain English (JSON). Requires --json and a PR target (--pr); --out FILE writes the document to FILE atomically instead of stdout. --repo-dir and --pr are global flags.

**Writes remotely:** nothing.

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | the explanation printed, or written to --out |  |
| `1` | GitHub metadata could not be read, explanation failed, or --out could not be written (prior --out contents are preserved) |  |
| `2` | no --json, no PR target, or a blank --out path |  |

**Examples**

- `pr --pr 42 explain --json` — print a plain-English before/after summary for PR 42
- `pr --repo-dir /path/to/wt --pr 42 explain --json --out /tmp/explain.json` — write the summary atomically to /tmp/explain.json

**JSON on stdout:** schema 1: repo, number, head_sha, model, generated_at, tldr, before, after

> Writes nothing remotely and holds no repo lock. --repo-dir and --pr are global flags. Fail-closed: unusable model output exits non-zero and leaves --out untouched.

#### pr batch contract

Rebase, CI, comments and (opt-in) self-review across my open PRs. A default run never opens a decision.

**Writes remotely**

| Trigger | Writes | Where | How | If refused |
|---|---|---|---|---|
| `(bare invocation)` | nothing | nowhere | every step runs drafted — nothing is pushed or posted | n/a |
| `run --auto-publish` | a clean fast-forward of refs/heads/<branch> when an item closes with no findings | origin | pr push --expect <remote_sha> (docs/ai-automation.md#pr-push-contract). Never a force push, never a closeout. | a refused push leaves the item unpushed; the run continues |
| `watch --once` | a clean fast-forward of refs/heads/<branch> when an item closes with no findings | origin | pr push --expect <remote_sha> (docs/ai-automation.md#pr-push-contract). Never a force push, never a closeout. | a refused push leaves the item unpushed; the run continues |
| `run --no-verify` | nothing extra: changes how those publish pushes run | origin | skips the pre-push hook on every publish push; persisted so --continue honours it | as for the push |

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | the run is done or cancelled |  |
| `1` | it stopped without settling | `pr batch run --continue ID` |
| `2` | bad flags, missing --checkout/--plan, or an unknown subcommand |  |

**Examples**

- `pr batch run --checkout DIR` — rebase, ci, comments; drafted; no AI, no review
- `pr batch run --checkout DIR --auto-publish ff` — the same, fast-forwarding a clean close
- `pr batch run --continue ID` — submit ready jobs on an existing run

> Slow or hung? A push that prints '⏱ still pushing <branch>' every minute is slow, not hung: git is waiting on the pre-push hook or the transfer, and the workbench never kills a push (WORKBENCH_PUSH_HEARTBEAT_SECS sets the interval). This repo's own hook bounds each captured step (WORKBENCH_PREPUSH_STEP_TIMEOUT) and names the step it killed. Use --no-verify only for a hook failure already understood (a flake, or a check the branch did not cause), or when pushing a merge commit — never because a push is slow.
> Batch declares NO_LOCK; 75 is not an exit. LockBusy on an item is exit 1 (fail), not TEMPFAIL. A default run never opens a decision.

#### pr target contract

One PR target's session: report prints what it waits on (JSON); session opens its pi session. Reads saved state only; --repo-dir/--branch are the global flags.

**Writes remotely:** nothing.

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | a document printed |  |
| `1` | no origin to key the target on; session: no worktree holds the branch, or pi could not start; note: the history could not be written |  |
| `2` | bad flags, an --attach file that is not a file, or a note naming a PR or finding this target does not have, or an empty reason |  |

**Examples**

- `pr target report` — what this branch's PR waits on, and the commands that act on it
- `pr target session` — open this branch's target session in its worktree
- `pr target session --attach /w/plans/p.md` — open the session with a note pointing it at the plan; no turn starts
- `pr target note 7 --finding ci_failing:ci --verdict deferred --reason 'flaky runner'` — record a verdict; changes no state

> Writes nothing remotely. report prints {schema_version, sessions} with at most one entry, in pr batch report's sessions shape.

#### pr gc contract

Deletes stale review and PR-state artifacts on this machine. Reads GitHub (gh pr list/view) whether each PR ended; never writes to GitHub. Deletes local artifacts only.

**Writes remotely:** nothing.

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | sweep finished; cleaned N items, or nothing to clean |  |
| `1` | a local sweep error other than budget |  |
| `2` | bad pr-level flags |  |
| `75` | the GitHub API budget ran out mid-sweep; what was not asked about is left in place — retry after the reset the warning names | `pr gc` |

**Examples**

- `pr gc` — sweep this machine's stale PR artifacts

### otto-queue contract

What `otto-queue` writes (nothing remotely), what each exit means, and the next
step after one, rendered from `cli.otto_queue.CONTRACT` (`otto-queue --help`
prints the same text).

#### otto-queue contract

Run background work through this machine's queue, so it waits for room instead of overloading the host.

**Writes remotely:** nothing.

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | status listed the ledger; cancel stopped a waiting or running entry; run's command succeeded; submit queued or joined the job (its id on stdout), or with --run-here ran it here and it succeeded, or with --follow the job ended 0; wait's entry ended 0 |  |
| `1` | cancel named no live entry (unknown id, or already finished); wait named no entry, or the entry ended without a status; a ticket ended stuck behind an unclaimed job; the ledger could not be opened | `otto-queue status` → `cancel a live id from that list` |
| `2` | no subcommand, run without --ticket, or run with no command after -- |  |
| `69` | submit --queue-only: no worker could take the job, so it was withdrawn and nothing ran; or the ledger could not be opened, so nothing was queued | `run the command yourself` → `or retry once a worker is up` |
| `75` | no slot before --wait, or another process holds the ledger; retry; wait, and submit --follow: the entry did not end before --wait and stays queued, so run `otto-queue wait ID` again | `otto-queue status` → `retry once a slot or the ledger is free` |
| `130` | the entry was cancelled before it ran, or Ctrl-C interrupted the CLI (a waited-on entry is left as it was) |  |

**Examples**

- `otto-queue run --ticket --class light -- pytest tests/foo_test.py` — wait for a light slot, then run pytest here
- `otto-queue run --ticket --label nightly-build -- make` — show a label instead of the command in status
- `otto-queue run --ticket --key review:main -- pr review --self` — join a live review with that key, or reuse a done one's status
- `otto-queue submit --key nightly -- pr gc` — queue pr gc and print its entry id; never runs it here
- `otto-queue submit --run-here --key nightly -- pr gc` — the same, but run it here when no worker can start
- `otto-queue submit --follow -- make build` — queue make build, print its id, wait for it and exit with its status
- `otto-queue wait 12` — wait for entry 12 and exit with its status; runs it here when no worker is alive
- `otto-queue status` — list live entries and recent finished ones
- `otto-queue status --json` — the same, one JSON object per entry
- `otto-queue status --json --slots` — the same, with a leading line of slot counts, the host verdict, and the 24 h failure count
- `otto-queue cancel 12` — stop waiting entry 12, or SIGTERM a running one
- `otto-queue cancel --stuck` — SIGTERM every running entry with no CPU or child progress for queue.stuck_holder_minutes

> run, submit --run-here when it ran the job here, submit --follow, and wait also exit with COMMAND's own status.
> submit --env NAME limits the job's environment to the named variables (plus the queue's own); without it the job inherits the worker's.
> A waiting entry names the entries holding its class's slots and how long each has held one. A holder whose process tree used no CPU and started or ended no process for `queue.stuck_holder_minutes` (default 30) is called out by waiters and `status`, counted from the first time one of them saw it; `cancel --stuck` stops those, and nothing cancels one unasked.
> --key is idempotent: a live match is joined, a done match returns its status, --force runs regardless.
> Admission is machine-wide `otto_queue.admission.QueuePolicy` (`batch.*` in the workbench config), never a repo's.
> The ledger is queue/queue.db under WORKBENCH_STATE_DIR (default ~/.local/state/workbench).

### wiki contract

What `wiki` writes (nothing remotely), what each exit means, and the next
step after one, rendered from `cli.wiki.CONTRACT` (`wiki --help`
prints the same text).

#### wiki contract

Mechanical operations over a compiled knowledge base: locate it, report on it, and write the tree without reading for meaning.

**Writes remotely:** nothing.

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | the subcommand succeeded; lint and index --check also mean no findings |  |
| `1` | a finding was reported (lint findings, stale index), or the operation failed | `wiki lint` → `wiki index` |
| `2` | no subcommand, a required flag or argument is missing, no knowledge base found from DIR/--wiki, or init could not tell where to create one | `wiki init --vault` → `wiki init --in-repo` → `wiki init --wiki DIR` |
| `130` | Ctrl-C interrupted the CLI |  |

**Examples**

- `wiki init --in-repo` — create a knowledge base in the repo
- `wiki path` — print the resolved knowledge base directory
- `wiki status --json` — counts and recent activity as JSON
- `wiki lint --signals` — mechanical findings, then the counted signals
- `wiki signals` — counted evidence lint leaves to the reader
- `wiki sources --new` — raw sources that are new or changed
- `wiki index --check` — report whether the master index is stale
- `wiki backup --list` — list snapshots instead of making one
- `wiki link` — create or remove the browsing symlink named by wiki.link
- `wiki ingest --stage ./notes.md --title Notes --meta topic=auth` — copy a source into raw/ with frontmatter and a real hash
- `wiki archive old-article` — retire an article to archive/, keeping it readable

> Writes stay on this machine: the knowledge base tree (init, ingest, archive, index), wiki.root via set_value when init --vault adopts a vault, the vault folder, backup snapshots, and the browsing symlink that link and init --vault may create.
> lint and index --check exit 1 when they have findings, not only when the write failed.

### otto-log contract

What `otto-log` writes (nothing remotely; `record` and `prune` write the trail
under the state root), what each exit means, and the next step after one,
rendered from `cli.otto_log.CONTRACT` (`otto-log --help` prints the same text).

#### otto-log contract

Query the unified trail root and AI usage across otto-workbench scripts.

**Writes remotely:** nothing.

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | recent, query, show, list or stats printed; record wrote an event; prune dropped expired months |  |
| `1` | the trail files or the usage ledger could not be opened |  |
| `2` | no subcommand, unknown flags, a missing required flag, or --data without key=value |  |

**Examples**

- `otto-log recent` — events from the last hour
- `otto-log recent --since 2h --json` — the last two hours as JSONL
- `otto-log query --script pr --since 1d` — pr events from the last day
- `otto-log show abc123` — the whole command that invocation belongs to
- `otto-log list --repo otto-nation/otto-workbench` — commands that touched that repo
- `otto-log record --script dream --action consolidate` — write one event to the trail
- `otto-log prune --keep 6` — drop trail months older than six
- `otto-log stats --by model --since 24h` — AI cost for the last day, grouped by model

> record and prune write the trail under the state root (WORKBENCH_STATE_DIR, default ~/.local/state/workbench); nothing is written remotely.
> stats reads the usage ledger, a separate monthly store under the same state root.

### workbench-rules contract

What `workbench-rules` writes (nothing remotely), what each exit means, and the next
step after one, rendered from `cli.workbench_rules.CONTRACT` (`workbench-rules --help`
prints the same text).

#### workbench-rules contract

Manage this machine's coding-rule layers, for whichever harnesses are installed.

**Writes remotely:** nothing.

**Exit codes**

| Code | Meaning | Next |
|---|---|---|
| `0` | sync wrote workbench.md; add/list/status/open/project ran |  |
| `1` | the rules tree is missing, AGENTS.md is missing, the cwd is not a repo, no worktree resolved, the instructions resolver failed, or $EDITOR could not be started |  |
| `2` | no command, unknown command, missing args to add or project add, or unknown project subcommand |  |

**Examples**

- `workbench-rules sync` — regenerate workbench.md in the state root
- `workbench-rules add go use-errors.As` — append a rule to go.local.md under the config root
- `workbench-rules list` — list local rule files with line counts
- `workbench-rules status` — show untracked local rule bodies
- `workbench-rules open go` — open go.local.md in $EDITOR
- `workbench-rules project add prefer-AGENTS.md` — append a convention to the current repo's AGENTS.md
- `workbench-rules project show` — print the current repo's AGENTS.md

> Writes nothing remotely.
> add writes <domain>.local.md under the config root (WORKBENCH_CONFIG_DIR/overrides/ai/guidelines/rules, default ~/.config/workbench/overrides/ai/guidelines/rules).
> sync writes workbench.md under the state root (WORKBENCH_STATE_DIR/rules, default ~/.local/state/workbench/rules).
> project add appends to the current repo's AGENTS.md.
> Any domain name is accepted (e.g. general, go). Aliases: ts/js → typescript, py → python, sh/shell → bash, yml → yaml.

### Running a branch's own libraries

The Python entry points take their own pin, since `~/.local/bin/pr` is a symlink into
`main/` and `Path(__file__).resolve()` follows it — see `ai/bin/_libdir.py`:

```bash
WORKBENCH_AI_LIB_DIR=/path/to/worktree pr review --self --fix
```

### How `pr` decides what a bare token is

`pr` reads the delegate's own parser — `value_taking_options` in
[`core/tool_parser.py`](ai-libraries.md#coretool_parserpy) — before deciding whether a
bare token is the command's target or some other flag's argument. Without it,
`pr comments --reply 3777767789` reads the reply ID as a PR number and swallows
it. `PARSER_FACTORIES` in [`ai/lib/cli/dispatch.py`](../ai/lib/cli/dispatch.py)
names each delegate's `build_parser`.

One delegate needs no scan at all. `pr create` declares no positional: its
target comes from the global `--branch`/`--repo-dir`, already resolved into the
context before `cli.pr_create` sees its argv. So `create` declares
`takes_target=False` and the positional scan is skipped for it entirely — every
bare token in `pr create --title "…" --body-file …` belongs to the flag before it,
including a title that happens to be a number.

That leaves `takes_target` a hand-maintained declaration, so the commands it does
*not* excuse are guarded: `status`, `fix` and `gc` have no delegate either, and their
scan is arity-blind for the same reason. A test reads `value_taking_options` off each
of their subparsers — the same function `pr` classifies with — and fails the build the
day one declares an option that consumes a value, naming the two ways out: declare the
command as taking no target, or give it a delegate to read.

### pr batch

Flags, remote writes and exits: [`pr batch` contract](#pr-batch-contract).
Every step is a child `pr` (CI: `ci-check`) with stdin closed. `run` is one-shot:
it plans for itself, submits ready jobs to otto-queue, and returns. Default steps
are `rebase`, `ci`, `comments`, each only where needed. Review is not in the thin
orchestrator yet (`--with-review` is a usage error). `run --prs` reads named PRs by
number in pages sized to stay inside GitHub's request budget; without it the
plan searches every open PR of yours the same way. A PR that needs no step is
still planned when its saved `pr` state owes a closeout, but only when
`comments` is one of the run's steps and there is no `--select`. `rebase` is
needed only when the branch conflicts with its PR's base: `git merge-tree` over
fetched objects (a run keeps them in `refs/pr-batch/`), falling back to GitHub's
merge state, where only `DIRTY` counts. `--rebase behind` takes every branch
behind its base instead (fallback: `BEHIND`, `DIRTY` and `UNKNOWN`); the run
records the choice so `pr batch run --continue ID` keeps it. `comments` is needed when `pr comments`
would find something to answer (`pr.owed_feedback`). `ci` runs `ci-check
--no-rebase --head-sha <planned remote head>` (not `pr ci`) when the rollup
failed, with `--wait` if still running; `--fix` and the rate-limit rerun only
under `--with-ai=ci`. Fork heads skip both. A stacked child rebases onto its
still-open parent; there is no wait-for-merge `stack_wait_base`. Several runs may
share a repo. No start in a dirty worktree except restoring generated files.
`pr batch run --continue ID` is the idempotent submit: ready jobs on an existing
run, no new id. `pr batch cancel` stops that run's queue jobs; a recorded cancel
is final.

`pr batch watch --once` is one poll of that same plan across every
`--checkout` (repeatable; else `batch.watch_checkouts`): your open PRs
(`author:@me`) in those repos, steps rebase/ci/comments with `--with-ai` and
`--auto-publish ff`, then exit. A launchd/systemd timer calls it;
default off (`pr batch watch --install` / `--uninstall`). Clean work
does not notify. A hold pages once; the notification names the PR, the
finding, and `pr target session` (`--repo-dir` when a worktree exists).
Ticks are in `otto-log` (`script=pr-batch-watch`); jobs stay on
the batch run's `events.jsonl`.

`pr batch run` emits `run_started` and returns; it does not wait for jobs or print `run_summary`. Report keys: `run` (`id`,
`status`, `active`, `exit_hint`, `hint`, `pending_requests`, `failed_requests`),
`counts`, `items` (non-terminal), `github`, `sessions` (`pr batch report` only). On a schema-3 run `pr batch status` and `pr batch report` report `counts`, `items[].status`, `items[].steps` and each session's `state` as the queue reads them ([`batch/live_status.py`](ai-libraries.md#batchlive_statuspy): a step whose newest job is running is `running`), and `--full` keeps `run` raw and adds that reading as `live`; both are optional additions, and `pr` ships first. `pr batch status` also adds `items[].stages`, `{step: {name, index, total}}` for each *running* step: the stage it announces as `[i/n] Label…`, read from the trail by the step's otto-queue entry id ([`batch/step_stages.py`](ai-libraries.md#batchstep_stagespy)). It is optional and does not move `schema_version` (still 2): a consumer that does not know it ignores it, a step with no open stage has no entry, and a run whose trail was pruned has none. `status --full --stages` adds the same, keyed by item, as a top-level `stages` (opt-in: it parses the trail). Deploy order: the `pr` side ships first.
Events include `finding_created`, and each is also appended to the run's `events.jsonl` ([`core/run_events.py`](ai-libraries.md#corerun_eventspy)). `pr comments` and `pr ci` (and so batch's comments and CI steps) also append `step_started`/`step_finished` to their target's `events.jsonl` ([`pr/target_events.py`](ai-libraries.md#prtarget_eventspy)); for one PR without a run, `pr target report` prints what it waits on, `pr target session` opens its pi session in the branch's worktree, and `pr target note` records a verdict there ([`batch/target_session.py`](ai-libraries.md#batchtarget_sessionpy)).
`github` is omitted under `--offline`; keys and checkout rules are in [`batch/live.py`](ai-libraries.md#batchlivepy). Step output stays in the run's `logs/`. Each submitted step is an otto-queue job (`pr batch · <step> · <repo>#<n>`). State lives under `~/.local/state/workbench/batch/<run-id>/`; `pr gc` removes finished runs and orphaned `refs/pr-batch/` namespaces ([`batch/gc.py`](ai-libraries.md#batchgcpy)).

### pr status

See the [`pr status` contract](#pr-status-contract).

### pr stack

See the [`pr stack` contract](#pr-stack-contract). Parent authority, in order:
an open native GitHub stack (closed stacks do not count), the PR's base branch
when another open PR owns it, `git.topology.stack_parent`, else the trunk.
Health is `up-to-date`, `needs-rebase`, `has-conflicts`, `base-closed`, or
`unknown`.

### pr board

See the [`pr board` contract](#pr-board-contract). Python owns every fact, lane,
badge, presentation slot and column; no draft CI exemption.
`--if-changed` matching the stamp returns `{schema_version, phase, stamp,
unchanged: true}`.

### The Pi package the sync declares, and who gets it

Pi reads *and writes* `~/.pi/agent/settings.json` — `pi install`, `pi config` and Ctrl+S in `/model` all land there — so `step_pi_settings` ([`ai/pi/steps.sh`](../ai/pi/steps.sh)) merges the workbench's template into that file rather than copying over it. Scalar keys are seeds: one the live file already carries stays as whatever set it first, so a changed template default never reaches a machine that has the key; delete it there to be re-seeded. Model keys come from `models.*` instead (`otto-workbench config models`), and per-model compaction reserves from `context.compact_at` (`otto-workbench config context`, written by `step_pi_compaction` after the package refresh). `models.session: auto` starts Pi on `workbench/auto`, the virtual model the `model-router` extension registers to route each request to a tier, and Claude Code on `opusplan`. On Pi, `workbench/auto` routes only within the vendor of the session's first reply — when `models.deep` and `models.standard` span vendors, turn 0 routes on deterministic signals alone (free-form openers start on `standard`), and `/otto-handoff <tier|model> [goal]` crosses vendors mid-session in a fresh linked session (accepting a substitution offer keeps that session on `workbench/auto`, seeded to the target phase). Skills pass a workbench tier (`deep` / `standard` / `light`) as `model` on the subagent tool. On Pi a dispatch that still names `opus` / `grok` / `gemini` (or a Superpowers tier word) is rewritten onto the matching `models.*` target, unless the user named that alias on this turn.
A `defaultModel` or `enabledModels` entry `pi --list-models` does not list is a
sync warning, not a failure, whoever wrote it. That check (`step_pi_models`)
runs after the package refresh and asks the user's own pi from `$HOME`, so neither
a stale extension clone nor a repo's pinned pi reads as a wrong id. On Claude Code the sync writes `fallbackModel` from the session tier's `models.backups.<tier>` (the standard tier's under `auto`) and withdraws it when there are none, so a hand edit does not survive; Claude Code switches to a fallback for one turn on overload or an unavailable model, not on a rate limit or quota, and takes at most three Claude model ids ([`agent/harness_models.py`](ai-libraries.md#agentharness_modelspy) says what is left out and reported). On `workbench/auto` a provider-side failure (quota, overload, a 5xx, a model not served) moves the request to the next model in the tier's chain, on the conversation's own vendor, and a failed `subagent` result names the next backup for the parent to re-run it on ([`ai/pi/extensions/README.md`](../ai/pi/extensions/README.md) § model-router). AI runs pick
their pi per repo: the managed install, or the repo's mise pin when it is newer
([`agent/pi_binary.py`](ai-libraries.md#agentpi_binarypy)), started as `<node> <pi script>` with a node that is not a mise shim, which would apply the repo's trusted mise `[env]` (its `GOOGLE_CLOUD_PROJECT`, say) to pi itself. A provider with no rows
warns that it did not load: Vertex extensions skip registration without
`GOOGLE_CLOUD_PROJECT` or an ADC file, usually a shell older than `~/.env.local`.

`packages` is reconciled instead, because a list gains an entry without
displacing one. Before declaring one, the sync asks GitHub whether this machine
can fetch it — `gh api repos/<owner>/<repo>`. Three answers, two of which act:

| Verdict | What the sync does |
|---|---|
| the repo answers | declares the package |
| a definitive 404 | withdraws it, so Pi stops retrying a clone it cannot complete |
| no `gh`, no auth, no network | leaves the entry however the live file has it |

The third row is why the check is not a boolean: a sync run offline must neither
install a package it could not verify nor strip one that already works. It asks
about the repo rather than the owning org because a user account's public repo
has no org, and a restricted repo in one this machine belongs to still cannot be
cloned. What extensions expose to a run is decided in
[`agent/backend_pi.py`](ai-libraries.md#agentbackend_pipy); how an existing entry
is recognised is one [`sync-settings.jq`](../ai/pi/sync-settings.jq) documents.

### Five shared foundations under `ai/`

Five modules exist because the same decision was being re-made at every call
site, and the spread was the bug. Each owns its own reference page:

| Module | Takes over | Reference |
|---|---|---|
| `proc` | Running a subprocess, and what a failure is allowed to say — stderr included. | [`core/proc.py`](ai-libraries.md#coreprocpy) |
| `timeouts` | How long a subprocess may run, chosen as a tier rather than a number. | [`core/timeouts.py`](ai-libraries.md#coretimeoutspy) |
| `git_client` | Invoking `git` — `cwd`, capture, non-zero handling, and per-subcommand config. | [`git/client.py`](ai-libraries.md#gitclientpy) |
| `push` | Pushing, and asking the remote whether it actually took it. | [`git/push.py`](ai-libraries.md#gitpushpy) |
| `land` | Committing a pass's work and pushing it, as one act with one result. | [`git/land.py`](ai-libraries.md#gitlandpy) |

They stack: `land` sits on `push` and `git_client`, which sit on `proc`, which
requires a `timeouts` tier on every call — `bin/local/validate-timeouts` enforces
that one across `ai/`, so a new subprocess call cannot skip the question. `pr create`
pushes through `push` by way of `pr.branch_sync`, and a push typed by hand is recorded by the global `pre-push` hook for `pr` to reconcile.

## Guidelines & Rules

The workbench resolves a layered rule system, which every harness it installs
reads from. A later layer wins a name, and the operator's is last:

- **Repo defaults** ([`ai/guidelines/rules/`](../ai/guidelines/rules/)) — path-scoped rules that auto-load based on file type, plus always-on, harness-neutral rules. [`tools.generated.md`](../ai/guidelines/rules/tools.generated.md) and [`git.generated.md`](../ai/guidelines/rules/git.generated.md) are derived from registries and conventions
- **Generated** (`~/.local/state/workbench/rules/`) — `workbench.md`, rewritten on every sync with this machine's paths baked in
- **Operator overrides** (`~/.config/workbench/overrides/ai/guidelines/rules/`) — a same-named `<domain>.md` replaces the layer below, a `<domain>.local.md` is carried alongside it, and a `<domain>.disabled` sentinel suppresses it entirely

`resolve_rules` ([`lib/files.sh`](../lib/files.sh)) merges the three, and each
harness installs that one set the way it wants it — which is what lets a machine
with only one of them installed still get its rules. Add machine-specific rules
with `workbench-rules add <domain> "rule text"`; `list` and `status` show what
this machine has added.

`step_claude_rules` ([`ai/claude/steps.sh`](../ai/claude/steps.sh)) symlinks the
merged set into `~/.claude/rules/`. Pi reads one context file per directory
rather than a rules directory, so `step_pi_guidelines`
([`ai/pi/steps.sh`](../ai/pi/steps.sh)) concatenates the same set — minus
anything `paths:`-scoped or `harness:`-excluded from `pi` — behind the
`ai/pi/AGENTS.head.md` preamble, into `~/.pi/agent/AGENTS.md`.
Write `~/.pi/agent/AGENTS.override.md` to replace it; the workbench never
touches that file. See `rules-authoring.md` § Which harnesses a rule reaches
for the full frontmatter table.

## Scaffolding a New Project

After cloning a repo, scaffold Claude Code configuration for it:

```bash
otto-workbench ai init          # scaffold .claude/ in the current repo
otto-workbench ai init --force  # re-scaffold an existing project
```

This creates a `.claude/` directory with stack-detected rules and a project anatomy file (file index with token estimates), plus a root `AGENTS.md` — the file every harness reads (Claude Code natively from 2.1.277, which otto-workbench's AGENTS.md support assumes; `ai sync` warns on an older one). `AGENTS.md` is the only name `ai init` ever writes, and a `CLAUDE.md` is never created, not even as a pointer: Claude Code reads `AGENTS.md` only when no `CLAUDE.md` exists anywhere in the directory chain, so one at any level hides the sibling `AGENTS.md`. A repo that already has one keeps it untouched — `ai init` writes no `AGENTS.md` beside it (`--force` does, and names the leftover), and the SessionStart hook and `ai sync` suggest folding it into `AGENTS.md` and deleting it. `bin/local/validate-no-claude-md` fails on a tracked `CLAUDE.md`, and `--registered` checks every registered repo. Nothing deletes it for you.
