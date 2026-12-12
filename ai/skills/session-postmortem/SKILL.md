---
name: session-postmortem
description: "Write a friction-only local session postmortem grounded in the JSONL transcript. TRIGGER when: the user asks for a local or session postmortem, living or final postmortem for this or a past session, or runs /session-postmortem. SKIP: Grafana IRM or production-incident writeups (repo postmortem skill; incident for triage); knowledge-base log lines (wiki-capture)."
source: otto-workbench/ai/skills/session-postmortem/SKILL.md
invocation: "/session-postmortem"
trigger: "Use when the user asks for a local or session postmortem, living or final notes for this session or a past session by id or transcript path, or runs /session-postmortem."
skip: "Do not use for Grafana IRM or production-incident writeups — that is the repo postmortem skill, or incident for triage. Do not use for knowledge-base log lines — that is wiki-capture."
output: "~/.local/state/workbench/sessions/<id>/POSTMORTEM.md"
---

# Session postmortem

A transcript-grounded, **friction-only** postmortem for a Pi or Claude Code
session on this machine. Local state only; never committed. Not a Grafana IRM
postmortem.

## Steps

1. **Resolve the target and mode.**
   - If the user passed a session id or transcript path, use it as `<target>`.
     `is_self` is true only when the resolved id equals the active session id.
   - If no argument was passed, use the active session (`$PI_SESSION_ID` under
     Pi, or the Claude session uuid). If neither is known, ask; never invent an
     id or substitute a branch name, PR number, or date.
   - Set `status` to `final` when the user asked to finalize or when inspecting
     a past/closed session (`is_self` is false); otherwise `living`.
2. **Synthesize with a fresh reader.**
   - **In-session (`is_self` is true) and a subagent tool is available:**
     Dispatch an isolated read-only subagent with `model: standard`. Pass the
     target id, `status`, existing `POSTMORTEM.md` path (if any), and any
     specific incident the operator pointed out. Instruct it to run:
     ```bash
     postmortem-scan <id>
     postmortem-scan <id> --slice <START:END>
     ```
     read the existing `POSTMORTEM.md` if present, read referenced repo or skill
     files to confirm root causes, and return the complete `POSTMORTEM.md`
     content. The parent writes the returned content to
     `~/.local/state/workbench/sessions/<id>/POSTMORTEM.md`.
   - **Cross-session (`is_self` is false) or no subagent tool is available:**
     Run `postmortem-scan <id>` (always from line 1 so full-session churn and
     pre-compaction context stay intact) and `postmortem-scan <id> --slice
     <START:END>` as needed directly, verify root causes against the referenced
     files, and write `~/.local/state/workbench/sessions/<id>/POSTMORTEM.md`.
3. **Update in place on living re-runs.**
   - Read any existing `~/.local/state/workbench/sessions/<id>/POSTMORTEM.md`
     before writing. Advance `scanned_through_line`, upgrade resolved
     `Inference:` / `Needs a human:` items with confirmed facts, preserve
     operator-noted incidents, avoid duplicating existing incidents, and flip
     `status: living` to `final` when finalizing.
   - Populate `branch` from `postmortem-scan`'s `Branch:` metadata when present,
     otherwise `git -C <worktree> branch --show-current` (fallback `unknown`).
4. **Report and stop.**
   - Create `~/.local/state/workbench/sessions/<id>` if absent and write the
     single `POSTMORTEM.md` there. Never copy it into a worktree, `workspace/`,
     or the repo, and leave `pr gc`'s `pr/*/POSTMORTEM.md` and
     `batch/*/POSTMORTEM.md` untouched.
   - Never implement fixes or file tracker issues from this skill. Report the
     written path and a concise list of incidents found.

## `POSTMORTEM.md` contract

```markdown
---
session: <id>
harness: pi | claude
status: living | final
date: <YYYY-MM-DD>
worktree: <path>
branch: <branch>
scanned_through_line: <N>
incidents: <count>
categories: [<distinct categories used, sorted>]
---

# Session postmortem — <short friction summary>

Local to this machine. Not a Grafana IRM postmortem.

**Session goal:** <1–2 sentences of context so a follow-up session understands the incidents>
**Transcript:** `<jsonl-path>` (lines 1–<N>, <C> compactions, <T> human turns)

## Incidents

### 1. [<category>] <short title>
- **Impact:** <high | medium | low> — <concrete cost>
- **Where:** `<file / skill / rule / tool / guard>` (transcript `L33`, `L114`)
- **What happened:** <factual sequence>
- **Root cause:** <verified cause, or `Inference:` / `Needs a human:`>
- **Fix target:** `<exact path or component>` — <behavior to change>, or `None (transient)`

## Fix targets
- [ ] `<path or component>` — <one-line remediation> (Incident #1)
```

### Incident categories

| Category | Meaning |
|---|---|
| `error` | API, provider, tool, or command failure that blocked or derailed work |
| `misdirection` | Pursued the wrong approach, violated a constraint, or worked on the wrong thing before redirection |
| `confusion` | Misread a contract/flag/output, lost context across compaction, or needed repeated user clarification |
| `churn` | Thrashing edits, repeated re-reads, retry loops, or long fruitless tool streaks |
| `guard-friction` | Tripped a guard, hook, timeout, or queue rule (agent broke a rule, or a skill conflicted with a guard) |
| `tooling-gap` | Missing capability, silent truncation, or broken workbench/harness behavior forcing a manual workaround |

### Content rules

- **Friction-only:** No `Work log`, `Remaining`, or `Operator directions`
  section. Mention a user direction only inside an incident where violating or
  clarifying it caused friction.
- **Root-cause grouping:** Collapse related errors and retries into one incident
  citing all relevant transcript lines.
- **Filter routine noise:** Expected TDD red→green failures (such as `pytest`
  failing twice while writing code, even when listed in `## Churn`) and a single
  self-corrected `ENOENT` are not incidents. If no material friction occurred,
  write `No material friction observed.` under `## Incidents` and omit
  `## Fix targets`.
- **Epistemic discipline:** Facts cite line numbers, files, or outputs;
  hypotheses begin with `Inference:`; unverified gaps begin with
  `Needs a human:`. Never mention that an agent wrote the file.
