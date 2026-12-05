# Generated Project Artifacts

Context files other tools in this workbench regenerate for you. Each is written
on a schedule and read at session start; none is authored by hand.

"In the project" below means the worktree, never a bare-repo container. A session
that started at a container is told so — a `Session root:` line under Claude Code, a
`container_context` section under Pi — and that message names the worktree. Read every
project artifact, and run every git and repo command, there. The repo's own
`AGENTS.md` is among what such a session is missing under Claude Code — read it
from that worktree before acting on the repo.

`AGENTS.md` is the only name for a repo's agent guidance. Never create a
`CLAUDE.md`, not even a pointer to `AGENTS.md`: Claude Code reads `AGENTS.md`
only when no `CLAUDE.md` exists anywhere in the directory chain, so one at any
level shadows the sibling `AGENTS.md` and Claude Code silently ignores it. A
repo that still has one folds it into `AGENTS.md` and deletes it. The user-level
`~/.claude/CLAUDE.md` is Claude Code's own path and is not covered by this.

## Machine Profile

If `~/.claude/machine/machine.md` exists, read it at session start — it contains
hardware, OS, runtime versions, Docker setup, Git identity, and the project registry.
Use it to answer environment questions without re-discovering system state. Check
`<!-- last-updated -->`: if more than 7 days ago, mention it may be stale and suggest
refreshing it. Claude Code owns the regeneration — a Stop hook rewrites the file every
24h and `/machine` there forces it — so under any other harness the file is whatever
Claude Code last wrote, and the staleness check is the part that matters.

## Project Anatomy

If `.claude/anatomy.md` exists in the project, read it before exploring unfamiliar parts of the codebase. It contains a file index with descriptions and token estimates — use it to decide which files to open instead of browsing blindly. Claude Code owns the regeneration — a Stop hook rewrites it and `/anatomy` there forces a refresh — so under any other harness, read it and say if it looks stale rather than trying to refresh it.

Run `resolve-architecture` to locate the project's `architecture.md` — it prints the active path (committed `<worktree>/.agents/architecture.md` or private `<container>/architecture.md`) and exits 2 when none exists. When one exists, read it alongside anatomy.md — it contains architecture narrative, service identity, and known constraints that anatomy.md does not capture. Never put `architecture.md` under `workspace/` (that directory is for plans and specs). Check the `<!-- last-reviewed: -->` date at the top: if it is more than 14 days ago, note that architecture.md may be stale. Fourteen because that is when the `architecture` skill becomes triggerable — a notice that fired later would leave the file stale by its own definition with nothing saying so. When working on infrastructure tasks, explicitly state which service you are targeting and confirm its software identity against architecture.md before writing any tasks or config. `docs/architecture.md` is product install/sync narrative when it exists — different audience, do not copy it here.

## Ceiling Debt

If `.claude/ceiling-debt.md` exists in the project, read it at session start — it
lists deliberate simplifications marked with `// ceiling:` comments. Each entry names
the tradeoff and the upgrade trigger. Entries flagged **no-trigger** are rot risk;
entries flagged **permanent** are accepted for good and are not debt. Claude Code owns
the regeneration — a Stop hook rewrites it and `/ceiling-debt` there forces a refresh —
so under any other harness, read it and treat a missing entry as one nobody has scanned
for yet.

## Knowledge Base

Run `wiki path` when a task looks like it has been investigated before. It prints the
project's knowledge base directory, or exits 2 when there is none — in which case there is
nothing here to do. When one exists, read its `_index.md` and open any article bearing on
the task before starting. Unlike the artifacts above, this one is authored: it holds what
previous sessions concluded, not a regenerated view of the tree. An empty index is not
"nothing here to do": log a `QUERY_GAP` or `SESSION_OBSERVATION` naming the missing
topic, and offer `/wiki ingest` to the user (or `/wiki ingest --no-compile` if only
staging a source). Do not run ingest as a side effect of unrelated work. `wiki-capture`
only logs against existing articles, so an empty wiki stays empty until a session
ingests a source or logs an observation for `/wiki compile`.

During the session, append an entry to the knowledge base's `_log.md` when you find
something that contradicts an article, fills a gap, or supersedes what is recorded.
Both kinds use `[DATE] KIND:` at the start of the line (optional leading bullet):

```
[DATE] QUERY_GAP: "{question}"

[DATE] SESSION_OBSERVATION: {what was learned}
  Context: {what prompted it}
  Articles: [[existing-article]] if any
```

Log the observation and stop there. Do not write or edit articles as a side effect of
unrelated work. `/wiki compile` processes `SESSION_OBSERVATION` entries and a later
`COMPILE:` line drains them; `wiki lint` reports remaining observations as unprocessed.
`QUERY_GAP` entries stay open until a matching `GAP_RESOLVED:` names the same question.

## Reuse Level

If `reuse.level` is set in `~/.config/workbench/config.yml`, read it at session
start — it controls how aggressively the reuse ladder (in `general.md`) is enforced:

| Level | Behavior |
|---|---|
| **lite** | Build what's asked, name the lazier alternative in one line. User picks |
| **full** | Enforce the reuse ladder. Stdlib and native first. Shortest diff (default) |
| **ultra** | Challenge the requirement. Deletion before addition. Ship the one-liner |

Every level governs implementation, never the recommendation: the design you
recommend is the best long-term one at every level
(`general.md` § Choosing What to Recommend), and the level then decides how lean
its implementation is.

When `reuse.level` is unset, the level is the value of `reuse.default` in the
same file, and `full` when that is unset too. Change either with
`otto-workbench config set reuse.level ultra` (or `reuse.default`), which every harness
can run. Claude Code also has `/reuse lite|full|ultra` and
`/reuse default lite|full|ultra`, which do the same thing.
