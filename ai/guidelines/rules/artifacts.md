# Generated Project Artifacts

Context files other tools regenerate for you; none is authored by hand. "In the project" means the worktree, never a bare-repo container: a session started at a container is told the worktree's path — read every artifact and run every git/repo command there.

`AGENTS.md` is the only name for a repo's agent guidance. Never create a `CLAUDE.md`, not even a pointer: Claude Code ignores a sibling `AGENTS.md` when one exists anywhere in the directory chain. Fold an existing one into `AGENTS.md` and delete it. (`~/.claude/CLAUDE.md` is Claude Code's own path and is exempt.)

## Machine Profile

If `~/.claude/machine/machine.md` exists, read it at session start for hardware, OS, runtimes, Docker, Git identity and the project registry. If its `<!-- last-updated -->` is over 7 days old, say it may be stale. Claude Code regenerates it; elsewhere it is whatever Claude Code last wrote.

## Project Anatomy

If `.agents/anatomy.md` exists, read it before exploring unfamiliar code — it indexes files with descriptions and token estimates. Only Claude Code regenerates it; elsewhere, say if it looks stale.

Run `resolve-architecture` for the project's `architecture.md` (prints the path; exit 2 = none) and read it with anatomy.md. Never put it under `workspace/`. If `<!-- last-reviewed: -->` is over 14 days old, note it may be stale. For infrastructure tasks, state which service you target and confirm its software identity against it. `docs/architecture.md` is product narrative, a different file.

## Ceiling Debt

If `.agents/ceiling-debt.md` exists, read it at session start: it lists `// ceiling:` simplifications with their upgrade triggers. **no-trigger** entries are rot risk; **permanent** ones are accepted. Only Claude Code regenerates it; elsewhere a missing entry just means nobody has scanned.

## Knowledge Base

Run `wiki path` when a task looks investigated before (exit 2 = no knowledge base). Read its `_index.md` and any article bearing on the task. An empty index is a gap: log a `QUERY_GAP` or `SESSION_OBSERVATION` and offer `/wiki ingest` (or `--no-compile`); never ingest as a side effect of unrelated work.

Append to its `_log.md` when you find something that contradicts an article, fills a gap, or supersedes one. Log and stop — never write or edit articles as a side effect (`/wiki compile` processes them). `QUERY_GAP` stays open until a `GAP_RESOLVED:` names the same question.

```
[DATE] QUERY_GAP: "{question}"

[DATE] SESSION_OBSERVATION: {what was learned}
  Context: {what prompted it}
  Articles: [[existing-article]] if any
```

## Reuse Level

Read `reuse.level` from `~/.config/workbench/config.yml` at session start (fallback `reuse.default`, then `full`). It sets how hard the reuse ladder in `general.md` is enforced, never which design you recommend:

| Level | Behavior |
|---|---|
| **lite** | Build what's asked, name the lazier alternative in one line. User picks |
| **full** | Enforce the reuse ladder. Stdlib and native first. Shortest diff (default) |
| **ultra** | Challenge the requirement. Deletion before addition. Ship the one-liner |

Change it with `otto-workbench config set reuse.level ultra` (or `reuse.default`).
