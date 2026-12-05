---
name: architecture
description: "On-demand architecture.md refresh. Reads recent sessions and memory to identify architectural facts that are missing or stale, then proposes specific additions to architecture.md (committed .agents/architecture.md or private <container>/architecture.md). TRIGGER when: user discovers wrong-software assumptions, adds a new service or role, or architecture.md is stale (last-reviewed >14 days). SKIP: memory consolidation (use dream); machine-level facts (use machine)."
source: otto-workbench/ai/skills/architecture/SKILL.md
invocation: "/architecture"
trigger: "Run after discovering wrong-software assumptions, adding a new service or role to a project, when architecture.md last-reviewed date is more than 14 days old, or after discovering container tool constraints."
skip: "Do not use for memory consolidation (use dream instead) or machine-level facts (use machine instead)."
output: ".agents/architecture.md (committed) or <container>/architecture.md (private)"
---

# Architecture — Project Architecture Refresh

Refreshes the project's `architecture.md` with architectural facts discovered in recent sessions.
Lighter than `/dream` — focuses only on `architecture.md`, not memory consolidation.

Run manually with `/architecture` after adding a new service, discovering a wrong-API assumption,
or when `<!-- last-reviewed -->` is more than 14 days old and active work is ongoing.

An `architecture.md` lives in one of two places, chosen by the user on first run (never guessed):

| Mode | Command | Where it lands | Who sees it |
|---|---|---|---|
| Committed with the repo | `resolve-architecture --target committed` | `<worktree>/.agents/architecture.md` | Everyone who clones (tracked in git) |
| Private to this machine | `resolve-architecture --target private` | `<container>/architecture.md` | Only this machine (outside every checkout, survives `wt remove`, impossible to commit) |

Never put `architecture.md` inside `workspace/` — that directory is reserved for plans and specs.

---

## Steps

### 1. Resolve the project root and locate `architecture.md`

```bash
git rev-parse --show-toplevel
resolve-worktree
```

Take the first path printed so memory, transcripts, and `docs/architecture.md` are read from
the working tree (see `ai/skills/analyze-project/SKILL.md` step 1a for the exit-code contract).
`cd` to that working tree, then ask `resolve-architecture` where `architecture.md` lives:

```bash
resolve-architecture
```

Handle the result before doing anything else:
- **Exit 0 (found):** read the printed file path.
  - If stderr warns that **both** committed and private files exist (split state), show both
    paths to the user and ask which one to keep and consolidate into before proposing edits.
- **Exit 2 (FIRST RUN — no `architecture.md` exists):** ask the user to choose **committed**
  or **private** before drafting anything. Do not guess. Once chosen, run:
  ```bash
  resolve-architecture --target committed
  # or:
  resolve-architecture --target private
  ```
  - If `--target private` exits 1 (ordinary clone with no bare-repo container), report the
    error — the user can convert the repo with `wt-init` or choose committed mode — and stop
    until they decide.
  - If committed mode is chosen while standing on `main`/`master`, switch to a feature
    worktree (`wt switch -c <branch>`) before writing; private mode writes at the container
    outside every checkout and needs no branch.

### 2. Read current state

```bash
repo=$(git rev-parse --show-toplevel)

arch=$(resolve-architecture 2>/dev/null) || arch=""
if [[ -n "$arch" ]]; then
  echo "ACTIVE: $arch"
  cat "$arch"
else
  echo "FIRST RUN: no architecture.md"
fi

mem=$(dream-scan --memory-dir "$repo")
if [[ -d "$mem" ]]; then
  ls "$mem"
else
  echo "none"
fi

dream-scan --list-transcripts --days 30 --repo "$repo" | head -5
```

If `docs/architecture.md` exists, read it as product architecture (install/sync,
components). Different audience from agent-facing `architecture.md` — do not copy it.

Note:
- Missing `architecture.md` (`resolve-architecture` exit 2) is a first-run, not a crashed step
- Missing memory directory is `none`, not "no memory to consider"
- The `<!-- last-reviewed: -->` date from `architecture.md` when the file exists
- Which sections exist (Service Stack, Known Constraints, Conventions)
- What's already documented so you don't duplicate it

### 3. Read memory topic files

If step 2 printed `none`, skip this step.

For each file in the project's memory directory, read it and look for entries that describe:
- Software identity or API facts (what something actually is, not what was assumed)
- Infrastructure constraints (tool availability, network topology)
- Architectural decisions that should be stable facts

These may belong in `architecture.md` rather than (or in addition to) memory.

### 4. Read recent sessions

The list from step 2 is already this repo. Extract user turns first (grep, or a
short Python pass over `type=user` / Pi `role=user` records). Do not dispatch a
Carbon (or other) subagent at a pile of jsonl — observed 2026-11-19 through Pi's
`subagent` tool: killed at 300s with no output. Revisit when the model or stall
timeout changes.

The two harnesses write different record shapes — Claude Code writes
`{"type": "user", ...}` and Pi writes `{"type": "message", "message":
{"role": "user"}}`. Scanning the raw text for the phrases below reads both
without having to tell them apart; `ai/lib/core/sessions.py` is what parses
them properly when structure is needed.

For each file, scan for:
- Wrong-software discoveries: "not Synapse", "actually Conduit", "wrong API", "turned out"
- Tool-availability findings: "no curl", "no wget", "doesn't have bash", "minimal image"
- Architectural confirmations: "the convention is", "always goes in", "never edit directly"
- New services or roles mentioned that aren't in `architecture.md`'s Service Stack

Read ONLY the context around matches.

### 5. Build a proposed diff

First-run (no `architecture.md`): propose a new `architecture.md` at the target path chosen
in step 1 (software identity, a pointer at `docs/architecture.md` when that file exists,
known constraints). Do not copy product docs into it.

For each finding NOT already in `architecture.md`:

**Format a proposed addition:**
```
Section: Known Constraints > Software identity
Evidence: [session date, quote]
Proposed addition:
  - <Fact.> <!-- added by /architecture YYYY-MM-DD -->
```

Present all proposed additions and the exact target path before writing anything. For each
one, confirm before applying.

**Do not:**
- Remove or modify existing content (except a confirmed split consolidation)
- Add entries already present (even if worded differently)
- Add session-behavior facts (preferences, decisions) — those belong in memory/
- Treat an unapproved UI preference as architecture

### 6. Apply confirmed additions

After user confirmation for each addition:
1. Write to the resolved path from step 1 (`resolve-architecture`, or `resolve-architecture --target committed` / `resolve-architecture --target private` on first run; create `.agents/` if needed for committed mode; never write under `workspace/`)
2. Insert the bullet or table row in the correct section
3. Update `<!-- last-reviewed: YYYY-MM-DD -->` to today at the top of the file

### 7. Summary

Print:
- Target path and mode (`committed` or `private`)
- How many candidates were found
- How many were added (vs. skipped or deferred)
- New `last-reviewed` date
- FIRST RUN when the file was created

---

## When to use

- After adding a new Ansible role / service to a homelab-style project
- After a session where the agent assumed the wrong software (e.g., Synapse instead of Conduit)
- When `last-reviewed` date is >14 days old and work is active
- After discovering a container lacks a tool you assumed was present

## Output location

- **Committed mode:** `<worktree>/.agents/architecture.md` (tracked in git, shared with everyone who clones).
- **Private mode:** `<container>/architecture.md` (at the bare-repo container outside every checkout, shared across all worktrees, impossible to commit).

`resolve-architecture` is the single owner of both paths.
