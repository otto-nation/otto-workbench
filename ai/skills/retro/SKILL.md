---
name: retro
description: "Analyze PR review comments to identify gaps in coding rules. Fetches comments from all registered repos, classifies them against existing rules, and proposes specific rule additions or refinements. TRIGGER when: user wants to analyze review patterns for rule gaps, after a batch of PR reviews. SKIP: addressing comments on a specific PR (use pr-comments); memory consolidation (use dream)."
source: otto-workbench/ai/skills/retro/SKILL.md
invocation: "/retro"
trigger: "Run to analyze recent PR review comments for coding rule gaps, after a round of PR reviews has been completed, or when rule coverage feels incomplete. Auto-triggers once 72h and 5 sessions have both passed since the last run and the current RETRO.md is drained."
skip: "Do not use when the user wants to address comments on a specific PR (use pr-comments instead). Do not use for memory consolidation (use dream instead)."
output: "$WORKBENCH_DATA_DIR/retro/RETRO.md"
lifecycle_cadence: "72h"
lifecycle_scope: global
---

# Retro — PR Review Feedback Loop

Analyzes PR review comments (human and bot) to identify gaps, weaknesses, and
false negatives in coding rules. Proposes rule changes at the right level: global
rules in `ai/guidelines/rules/` for cross-project patterns, project rules in each
repo's `AGENTS.md` for repo-specific conventions.

Run manually with `/retro`. Auto-triggers via the Stop hook managed
by `otto-workbench sync`, once 72 hours and 5 sessions have both passed since
the last run **and** the current `RETRO.md` is drained — `should-retro.sh`
gates on all three, so an unread report is not overwritten.

---

## How It Works

Retro runs 4 sequential phases. Execute them in order. Do not skip phases.

```
ORIENT --> CLASSIFY --> PROPOSE --> REPORT
```

---

## Phase 1: ORIENT

**Goal:** Collect PR review comments and cross-reference against current rules.

Run `retro-scan --consume` to produce a structured report:
```bash
retro-scan --consume
```

`--consume` records which local reviews the scan read, so Phase 4 may delete
them, and prints the scan ID that authorises it:

```
<!-- scan-id: a1b2c3d4e5f6 | consumed: 5 -->
```

A first `--consume` (no prior stamp) walks up to 250 merged PRs per repo and
takes tens of minutes. Start it with a long harness job bound (`job_start`
under Pi, `run_in_background` under Claude Code; `timeout_minutes` of 90, or
`timeout_minutes: 0`). A 15-minute cap kills a healthy first scan.

**Keep that ID — Phase 4 requires it.** Without `--consume` nothing is
recorded and Phase 4 deletes nothing, which is the right behaviour for a scan
that is not part of a retro.

To override the scan window (e.g. for debugging or historical analysis):
```bash
retro-scan --since 7d
```

`--since` cannot be combined with `--consume` and is refused: a scan over an
arbitrary window is not the scan a retro completes, and its reviews are not the
retro's to delete.

The report contains:
- **PR Comments by Repo** — substantive review comments from merged PRs since
  last retro, each with: author, body, file/line, direction, nearest matching
  rule (or "none"), and per-repo unmatched comment counts
- **Rules Coverage Summary** — per-rule-file counts of matched comments and gaps
- **Repeated Themes** — rules that matched 2+ comments across different PRs,
  with example comments (use these to prioritize classification)

That scan ID is also this run's trail root. Keep it for the rest of the retro:
the scan is one process, the phases below are yours, and the close is another
process later — passing the ID to each is what files them as one retro rather
than three unrelated commands.

Comment directions:
- `received` — feedback on the user's PR from a reviewer
- `gave` — feedback the user left on someone else's PR
- `observed` — feedback between other contributors

Self-replies (user commenting on their own PR) are automatically filtered out.
Duplicate comments between GitHub and local reviews are deduplicated.

Read all rule files referenced in the report to understand what each rule currently
covers before classifying.

If the scan report is empty (no PR comments found), skip to Phase 4 and record
the timestamp — there's nothing to analyze.

---

## Phase 2: CLASSIFY

**Goal:** Assign a category to each substantive PR comment.

For each comment in the scan report, assign exactly one category:

| Category | Meaning | When to assign |
|----------|---------|----------------|
| `rule-gap` | No existing rule covers this | Nearest rule is "none" or very weak match, and the comment identifies a generalizable pattern |
| `rule-refinement` | Existing rule is too vague or narrow | Nearest rule matches but doesn't address the specific concern |
| `false-negative` | Rule exists but wasn't followed | Nearest rule clearly covers this, but the code still violated it |
| `project-rule` | Applies to one repo, not globally | Pattern could recur in the same repo and references project-internal packages, APIs, infra, or domain conventions |
| `one-off` | Context-specific, doesn't generalize | Feedback is about this specific PR's requirements or design choices |
| `noise` | Not actionable | Remaining style nits, questions answered in-thread, approval-adjacent |

### Scope discipline

"Repo-specific" is not "one-off." A comment is `one-off` only if the pattern
cannot recur — a design decision unique to one PR, a question answered in-thread.
If the feedback identifies a pattern that could recur in the same repo (e.g.,
"use the pagination helper," "don't rename Temporal activities"), classify it as
`project-rule` or `rule-gap`, not `one-off`.

### Priority elevation

- Comments that appear 2+ times across different PRs in the same category get
  elevated — these are patterns, not one-offs
- `false-negative` findings are high-priority — they mean existing rules aren't
  working, which is worse than missing rules
- `project-rule` findings with 2+ occurrences in the same repo are strong
  candidates — they indicate a real gap in that project's conventions

---

## Phase 3: PROPOSE

**Goal:** Draft concrete rule changes for each actionable finding.

### Rule placement

Before drafting a proposal, determine where the rule belongs. Walk this decision
tree for each finding — stop at the first match:

1. **References project-internal packages, APIs, or infrastructure?** (e.g.,
   `lib-go/pkg/pagination`, Temporal activities, specific DB schemas, internal
   service names) → **Project rule** for that repo's `AGENTS.md`
2. **Language-general pattern observed only in one project's domain?** (e.g.,
   "verify covering index exists for query access patterns") → **Project rule**
   unless evidence spans 2+ repos, in which case promote to global
3. **Universal language or workflow pattern?** (e.g., Go import ordering,
   non-deterministic test assertions, error propagation) → **Global rule** in
   `ai/guidelines/rules/`
4. **Machine-specific tooling concern?** → **Machine-local rule** via
   `workbench-rules add`

Project rules go in the target repo's `AGENTS.md`
under `## Conventions`. If the repo has neither, flag it in the report — retro does not create files, but
should note when one is needed.

### For `rule-gap` (global):
- Identify which rule file the new bullet should go in (or whether a new file is needed)
- Draft the rule text: one actionable bullet with rationale
- Specify where in the file it should be added (after which existing bullet)

### For `rule-gap` (project):
- Name the target repo and confirm placement is `AGENTS.md` § Conventions
- Draft the rule text, stripping project-internal references that are obvious in
  context (e.g., don't repeat the package path if the repo only has one pagination helper)
- If the repo has no `AGENTS.md`, note that one should be created first — never a `CLAUDE.md`

### For `rule-refinement` / `false-negative`:

These inherit placement from the existing rule — no placement decision needed.

For `rule-refinement`:
- Quote the current rule text
- Show the proposed edit as old → new
- Explain what the current wording misses

For `false-negative`:
- Quote the rule that should have prevented this
- Propose strengthening: add "MUST"/"NEVER", add an example, make language more specific
- Consider whether the rule is in a file that might not be loaded for the relevant file type (path-scoped frontmatter issue)

### For `project-rule`:
- Name the target repo
- Draft the rule text as an `AGENTS.md` bullet under `## Conventions`
- If the finding also has a weaker global analog (e.g., "check for indexes" is
  global, but "use keyset pagination via X" is project-specific), propose both

Group proposals by placement tier (global first, then by target repo). Include
the source PR comment and PR number as evidence for each proposal.

---

## Phase 4: REPORT

**Goal:** Write the report and record the timestamp.

Write `RETRO.md` to `$RETRO_REPORT_FILE`. That is
`$WORKBENCH_DATA_DIR/retro/RETRO.md`, else
`$XDG_DATA_HOME/workbench/retro/RETRO.md` when `WORKBENCH_DATA_DIR` is unset,
else `~/.local/share/workbench/retro/RETRO.md`.
Create the directory if needed. Never write into a workbench git checkout
(`ai/memory/`, `main/`, or `$OTTO_WORKBENCH`).

### Report format

```markdown
# Retro Report
<!-- generated: YYYY-MM-DD -->
<!-- prs-analyzed: N | findings: N | proposals: N (N global, N project) -->

## Global Proposals

### Rule Gaps (new rules needed)

#### 1. <rule-file> — <short description>
- **Evidence:** PR #N (@reviewer): "<comment text>"
- **Category:** rule-gap
- **Proposed addition:**
  ```
  - <rule text>
  ```
- **Suggested location:** After "<existing bullet text>" in <file>

### Rule Refinements

#### N. <rule-file> — <short description>
- **Evidence:** PR #N (@reviewer): "<comment text>"
- **Category:** rule-refinement
- **Current rule:** "<existing text>"
- **Proposed edit:** "<new text>"

### False Negatives (rule existed but wasn't followed)

#### N. <rule-file> — <short description>
- **Evidence:** PR #N (@reviewer): "<comment text>"
- **Category:** false-negative
- **Existing rule:** "<rule text>" in <file>
- **Proposed strengthening:** "<stronger version>"

## Project Proposals

### <repo-name> (AGENTS.md)

#### N. <short description>
- **Evidence:** PR #N (@reviewer): "<comment text>"
- **Category:** project-rule | rule-gap
- **Proposed convention:**
  ```
  - <rule text>
  ```
- **Note:** <repo> has no AGENTS.md — create one before applying (if applicable)

## Skipped (one-off / noise)
- PR #N: "<comment>" — <reason>
```

### Record what the retro proposed

The trail holds what the scan found. What was proposed from it is worth the same
record — counts, so a later run can be compared against this one rather than
read as prose. The scan ID from Phase 1 is also this run's trail root, so
passing it is what files these under the same retro:

```bash
WORKBENCH_TRAIL_ROOT=<scan-id> otto-log record --script retro \
  --action propose --detail "<one line>" \
  --data rule_gaps=<n> --data refinements=<n> --data project_rules=<n>
```

### Record timestamp and clean up

`retro-complete.sh` records the timestamp and cleans up only the review
directories that this retro's own Phase 1 scan read. Pass the scan ID that
`retro-scan --consume` printed:

```bash
bash ~/.agents/skills/retro/retro-complete.sh a1b2c3d4e5f6
```

The ID is checked against the record at
`~/.local/state/workbench/retro-consumed-reviews.json`. A record written by any
other scan — a debug run, or a retro that was started and abandoned — is
refused rather than honoured, and the completion fails without banking the scan
window. Trace an unexpected record with `otto-log show <its scan-id>`.

The same script first copies `RETRO.md` to `$WORKBENCH_DATA_DIR/retro/archive/<scan-id>.md`. It
does that before the consume and before the stamp, so a completion refused for
a mismatched record still leaves the analysis on disk — the next `retro-scan`
overwrites `RETRO.md` regardless of how this run ended. An archive entry is
never overwritten: a second completion quoting the same ID keeps the copy
written while the analysis was fresh.

A review that was re-run between the scan and this point is kept rather than
deleted: the retro analysed the older one, so the new review is not its to
discard.

### Summary

Print a one-line summary:
```
Retro complete: N PRs analyzed, N findings, N proposals (N global, N project).
Report: $WORKBENCH_DATA_DIR/retro/RETRO.md
```

---

## Safety

- **Read-only by default.** Retro never modifies rule files — it only writes the
  report. The user reviews and applies proposals manually.
- **Drain before the next scan.** When the sitting is done — applied,
  dismissed, or parked in an issue — add `<!-- drained: <scan-id> -->` to
  `RETRO.md` (or remove the file). `should-retro.sh` stays closed until then.
- **Idempotent after drain.** A later retro overwrites RETRO.md with fresh
  results. The report it replaces is not lost: `retro-complete.sh` archives
  each one to `$WORKBENCH_DATA_DIR/retro/archive/<scan-id>.md` first. Read a past window's
  proposals from there rather than re-deriving them from the same PRs.
- **No auto-escalation.** Retro does not create issues, PRs, or branches —
  it produces a document for human review.
